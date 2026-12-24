"""Local workers independent of the browser connection. Checkpoints omit credentials."""

from dataclasses import dataclass, field
from pathlib import Path
import re
from threading import BoundedSemaphore, Lock, Thread
import time
from uuid import uuid4

from .agents.consultation import assess
from .checkpoint import Checkpoint
from .cli import run_and_export
from .progress import track
from .providers.hosted import LIVE_PROVIDERS, validate_selection
from .run_store import load_saved_run


def can_resume(result):
    if result.get("provider") not in LIVE_PROVIDERS:
        return False
    trace = result.get("wording_review", {})
    if result.get("consultation", {}).get("reply_mode") == "benchmark" and trace.get("status") == "withheld":
        return False
    attempts = trace.get("attempts", [])
    if trace.get("status") == "withheld" and attempts and not result.get("professional_review"):
        # Allow an explicit new wording attempt, without reopening safety or evidence failures.
        audience = {"wrong_audience", "wrong_role", "wrong_intent"}
        return all(a.get("issues") and set(a["issues"]) <= audience for a in attempts)
    return trace.get("status") in {"rate_limited", "provider_timeout", "provider_unavailable"} or any(
        s.get("failure_code") in {"provider_timeout", "provider_unavailable", "rate_limited", "missing_verdict"}
        for chapter in result["chapters"] for s in chapter["sections"].values()
    )


@dataclass
class Job:
    key: str
    urgent: bool
    events: list = field(default_factory=list)
    status: str = "running"
    run_id: str | None = None
    finished: float | None = None
    message: str = ""

    def view(self, after=0):
        end = len(self.events)
        return dict(job=self.key, status=self.status, urgent=self.urgent, run_id=self.run_id,
                    events=self.events[after:end], cursor=end, message=self.message)


class BrowserJobs:
    def __init__(self):
        self.lock = Lock()
        self.slots = BoundedSemaphore(4)
        self.jobs = {}

    @staticmethod
    def location(output, key):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise KeyError("Unknown job")
        root = Path(output).resolve().parent / ".checkpoints" / "web"
        path = root / key
        if path.is_symlink() or path.resolve().parent != root.resolve():
            raise KeyError("Unknown job")
        return path

    def _restore(self, output, key):
        path = self.location(output, key)
        if not (path / "state.json").is_file():
            raise KeyError("Unknown job")
        state = Checkpoint.read_state(path)
        request = state["request"]
        if state["job"] != key or request.get("browser_job") != key or request["provider"] not in LIVE_PROVIDERS:
            raise ValueError("Invalid browser checkpoint")
        job = Job(key, assess(request["consultation"])["urgent"], status="interrupted")
        if state.get("last_export") and not state.get("browser_running"):
            job.run_id = state["last_export"]
            result, _ = load_saved_run(output / job.run_id)
            job.status = "paused" if can_resume(result) else "done"
        return job

    def _existing(self, output, key):
        path = self.location(output, key)
        return self.jobs.get(path) or self._restore(output, key)

    def read(self, output, key, after):
        with self.lock:
            return self._existing(output, key).view(after)

    def launch(self, output, *, scenario=None, key=None, provider="groq", model=None, llm_guides=False):
        output = Path(output).resolve()
        with self.lock:
            # A finished job can be reopened from disk. Discard old live telemetry.
            self.jobs = {p: j for p, j in self.jobs.items()
                         if j.finished is None or time.monotonic() - j.finished < 900}
            if key is not None:
                previous = self._existing(output, key)
                if previous.status in {"running", "done"}:
                    return previous.view()
                urgent = previous.urgent
            else:
                if provider not in LIVE_PROVIDERS:
                    raise ValueError("Choose Groq for background consultations.")
                validate_selection(provider, model)
                key = uuid4().hex
                urgent = assess(scenario)["urgent"]
            path = self.location(output, key)
            if not self.slots.acquire(blocking=False):
                raise RuntimeError("All local workers are busy. Try again in a moment.")
            job = self.jobs[path] = Job(key, urgent)
            job.events.append({"stage": "started" if scenario else "recovered"})
            worker = Thread(target=self._run, args=(job, path, output, scenario, provider, model, llm_guides), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                self.slots.release()
                self.jobs.pop(path)
                raise
            return job.view()

    def _run(self, job, path, output, scenario, provider, model, llm_guides):
        def send(event):
            with self.lock:
                job.events.append(event)

        request = None if scenario is None else dict(browser_job=job.key, output=str(output),
                                                     provider=provider, consultation=scenario)
        if request and model:
            request["model"] = model
        if request and llm_guides:
            request["llm_guides"] = True
        status, run_id, message = "interrupted", None, ""
        try:
            with Checkpoint.open(path, request) as checkpoint, track(send):
                checkpoint.state["browser_running"] = True
                checkpoint.save()
                saved = checkpoint.state["request"]
                _, directory = run_and_export(saved["provider"], output, checkpoint=checkpoint,
                                              llm_guides=saved.get("llm_guides", False),
                                              consultation=saved["consultation"], model=saved.get("model"))
                result, _ = load_saved_run(directory)
                checkpoint.state["browser_running"] = False
                checkpoint.save()
                status = "paused" if can_resume(result) else "done"
                run_id = result["run_id"]
        except Exception as exc:
            # Never return provider messages, prompts or raw exception data to the browser.
            message = "Run interrupted. Check the provider settings and resume from the last saved step."
            message = provider_error(exc, message)
        finally:
            with self.lock:
                job.status, job.run_id, job.message = status, run_id, message
                job.finished = time.monotonic()
                self.slots.release()


def provider_error(error, default):
    """Only forward fixed, local messages. Never expose API payloads or tokens."""
    text = str(error)
    if text.startswith("Set GROQ_API_KEY"):
        return "Set GROQ_API_KEY in the local .env file or choose Mock."
    return default


jobs = BrowserJobs()
