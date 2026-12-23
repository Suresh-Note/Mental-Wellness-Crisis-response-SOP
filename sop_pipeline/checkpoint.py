"""Durable section boundaries for one CLI or browser review job."""

from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class Checkpoint:
    def __init__(self, path, state, repair):
        self.path = path
        self.state = state
        self.reused = []
        self.reviewed = []
        self.repair = repair

    def save(self):
        temporary = self.path / "state.tmp"
        state = self.state
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump({"sha256": digest(state), "state": state}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.path / "state.json")

    @staticmethod
    def read_state(path):
        envelope = json.loads((Path(path) / "state.json").read_bytes())
        state = envelope["state"]
        if state.get("version") != 1 or digest(state) != envelope["sha256"]:
            raise ValueError("Unsupported or damaged checkpoint")
        return state

    @classmethod
    @contextmanager
    def open(cls, path, request=None, repair=None):
        path = Path(path)
        if request is not None:
            path.mkdir(parents=True, exist_ok=False)
        elif not (path / "state.json").is_file():
            raise ValueError(f"No checkpoint found at {path}")
        # A process exit releases this lock even if it occurs during a provider call.
        with closing(sqlite3.connect(path / "writer.lock", timeout=0)) as lock:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as error:
                raise ValueError(f"Cannot lock checkpoint {path}: {error}") from error
            if request is None:
                state = cls.read_state(path)
            else:
                state = {"version": 1, "job": request.get("browser_job") or uuid4().hex,
                         "request": request, "sections": {}}
            job = cls(path, state, repair)
            if repair:
                if repair not in state["sections"]:
                    raise ValueError(f"Unknown section {repair!r}. Choose from {list(state['sections'])}")
                state["sections"][repair]["state"] = "repair_requested"
            job.save()
            yield job

    def section(self, key, inputs, generate, *, evidence_is_current=None):
        records = self.state["sections"]
        prior = records.get(key, {})
        signature = digest(inputs)
        if prior.get("state") == "reviewed" and prior["inputs"] == signature:
            result = prior["result"]
            if evidence_is_current is None or evidence_is_current(result):
                self.reused.append(key)
                return result
        record = {**prior, "inputs": signature, "state": "in_progress", "revision": prior.get("revision", 0) + 1}
        record.pop("error_type", None)
        records[key] = record
        self.save()
        try:
            result = generate()
        except (RuntimeError, ValueError, OSError) as error:
            record.update(state="failed", error_type=type(error).__name__)
            self.save()
            raise
        record.update(state="reviewed", result=result)
        self.reviewed.append(key)
        self.save()
        return result

    def finish(self, result, output):
        from .export import export

        if self.repair and self.repair not in self.reviewed:
            raise ValueError(f"Repair section {self.repair!r} is no longer in the selected scope")
        revisions = {key: self.state["sections"][key]["revision"] for key in self.reused + self.reviewed}
        identity = digest([self.state["job"], revisions, result])[:32]
        result = {**result, "checkpoint_job": self.state["job"], "section_revisions": revisions}
        directory = export(result, output, run_id=f"{result['case']}-{identity}")
        self.state["last_export"] = directory.name
        self.save()
        return directory
