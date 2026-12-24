"""Local web application. Run from the checkout with python -m sop_pipeline.web."""

import asyncio
import json
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .service_policies import consultation_defaults, organisation_status, service_inputs
from .agents.consultation import EMERGENCY, needs_safety_notice, response_targets
from .agents.safety import IDENTIFIERS
from .browser_jobs import can_resume, jobs, provider_error
from .providers.hosted import LIVE_PROVIDERS, validate_selection
from .cli import run_and_export
from .clinical import consultation_request
from .chapter_responses import local_points
from .clinical_audit import audit_clinical
from .profile_comparison import compare_profiles
from .export import manual_json, response_visible
from .independent_audit import audit_packet
from .models import Record
from .pdf import manual_pdf
from .professional_review import record_review
from .progress import track
from .run_store import DOCUMENTS, SUMMARY, load_saved_run, saved_runs
from .validation import INSTRUCTION_LIKE
from .workflow import ROOT, read

OUTPUT = Path("outputs")
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
LOCAL = {"localhost", "127.0.0.1", "testserver"}


class RunInput(Record):
    llm_guides: bool = False
    service_profile: Literal["international", "training", "sample", "organisation"] = Field(
        default_factory=lambda: consultation_defaults()["profile"])
    provider: Literal["mock", "groq"] = "mock"
    model: str | None = None
    scope: Literal["clinical"] = "clinical"
    case: str = "stress"
    role: Literal["Psychologist", "Psychiatrist"] = "Psychologist"
    text: str = Field(default="", max_length=1200)
    urgent: bool = False


async def payload(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Please submit JSON.")
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).hostname not in LOCAL:
        raise HTTPException(403, "Use the local workspace.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            raise HTTPException(413, "Request too large.")
        body.extend(chunk)
    try:
        data = json.loads(body)
        if isinstance(data, dict):
            return data
    except (ValueError, UnicodeError):
        pass
    raise HTTPException(400, "Invalid request.")


def config(request):
    register = organisation_status()
    return JSONResponse({"cases": read("config/clinical_cases.json"), "emergency": EMERGENCY,
                         "consultation_defaults": consultation_defaults(),
                         "organisation_configured": register["state"] == "loaded",
                         "organisation_register": register}, headers=NO_STORE)


async def safety(request):
    text = (await payload(request)).get("text")
    if not isinstance(text, str) or len(text) > 1200:
        raise HTTPException(400, "Invalid description.")
    return JSONResponse({"urgent": bool(needs_safety_notice(text)),
                         "invalid": bool(IDENTIFIERS.search(text) or INSTRUCTION_LIKE.search(text))},
                        headers=NO_STORE)


def clinical_request(job):
    presets = read("config/clinical_cases.json")
    preset = presets.get(job.case)
    if not preset and job.case != "custom":
        raise ValueError("Unknown example")
    custom = job.text if job.text and (not preset or job.text != preset["description"]) else None
    return consultation_request(job.case, job.role, custom, job.urgent or bool(preset and preset["urgent"]),
                                service_profile=job.service_profile)


def execute(job, scenario):
    _, directory = run_and_export(job.provider, OUTPUT, consultation=scenario, model=job.model,
                                  llm_guides=job.llm_guides)
    return directory


async def run(request):
    data = await payload(request)
    try:
        job = RunInput.model_validate(data)
        validate_selection(job.provider, job.model)
        if IDENTIFIERS.search(job.text) or INSTRUCTION_LIKE.search(job.text):
            raise ValueError("Unsafe input")
        scenario = clinical_request(job)
    except (KeyError, ValueError):
        raise HTTPException(422, "Check the case and remove personal details or embedded instructions.") from None

    if request.url.path == "/api/jobs":
        if job.provider not in LIVE_PROVIDERS:
            raise HTTPException(422, "Choose a Groq consultation.")
        try:
            snapshot = await run_in_threadpool(jobs.launch, OUTPUT, scenario=scenario,
                                               provider=job.provider, model=job.model, llm_guides=job.llm_guides)
        except RuntimeError:
            raise HTTPException(503, "Local workers are busy. Try again shortly.") from None
        return JSONResponse(snapshot, status_code=202, headers=NO_STORE)

    # Each stream carries stage metadata, audit findings and verified reference changes.
    async def events():
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def send(event):
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def worker():
            try:
                with track(send):
                    directory = execute(job, scenario)
                    result, _ = load_saved_run(directory)
                send({"stage": "done", "id": result["run_id"]})
            except Exception as exc:
                message = "Run failed. Check your configuration and try again."
                if str(exc).startswith("Groq "):
                    message = "Groq could not complete this request. Check your model and quota."
                send({"stage": "error", "message": provider_error(exc, message)})

        task = asyncio.create_task(asyncio.to_thread(worker))
        try:
            while True:
                event = await queue.get()
                yield json.dumps(event) + "\n"
                if event["stage"] in ("done", "error"):
                    break
        finally:
            await asyncio.shield(task)

    return StreamingResponse(events(), media_type="application/x-ndjson", headers=NO_STORE)


async def browser_job(request):
    key = request.path_params["job_id"]
    try:
        if request.method == "POST":
            await payload(request)
            status = await run_in_threadpool(jobs.launch, OUTPUT, key=key)
        else:
            cursor = int(request.query_params.get("after", "0"))
            if cursor < 0:
                raise HTTPException(400, "Invalid event cursor.")
            status = await run_in_threadpool(jobs.read, OUTPUT, key, cursor)
    except KeyError:
        raise HTTPException(404, "This job could not be found.") from None
    except (OSError, ValueError, TypeError):
        raise HTTPException(409, "Cannot verify the saved job. Start a new consultation.") from None
    except RuntimeError:
        raise HTTPException(503, "Local workers are busy. Try again shortly.") from None
    return JSONResponse(status, headers=NO_STORE)


def bundle(run_id):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,150}", run_id):
        raise HTTPException(404, "Run not found.")
    try:
        directory = OUTPUT / run_id
        if directory.is_symlink():
            raise ValueError("Invalid archive")
        return load_saved_run(directory)
    except KeyError:
        raise HTTPException(404, "Run not found.") from None
    except (ValueError, OSError, TypeError):
        raise HTTPException(409, "Report verification failed. Restore the original files or create a new run.") from None


def overview(request):
    rows = []
    for record in saved_runs(OUTPUT):
        row = dict(record)
        if row["case"] == "clinical-manual":
            try:
                result, _ = bundle(row["run_id"])
            except HTTPException:
                row["invalid"] = True
            else:
                audit = result.get("audit", {})
                consultation = result.get("consultation", {})
                checks = audit.get("response_checks", [])
                if "scorecard" in audit:
                    reply = audit["scorecard"]["response"]
                    row["reply_quality"] = {
                        "score": reply["score"], "disposition": reply["disposition"],
                        "checks": [item["status"] for item in reply["parameters"].values()
                                   if item["status"] not in {"not_evaluated", "not_applicable"}],
                    }
                unavailable = audit.get("parameter_scores", {}).get("response_source") == "unavailable"
                row.update(topic=consultation.get("case_id"), role=consultation.get("role"),
                           service_profile=consultation.get("service_profile"),
                           score=audit.get("score"), approval=audit.get("approval", "draft"),
                           international_score=audit.get("international", {}).get("score"),
                           context_score=audit.get("context", {}).get("score"),
                           response_target=None if unavailable else audit.get("response_target"),
                           response=None if unavailable else audit.get("response_score", {}).get("score"),
                           checks=[] if unavailable else [item["status"] for item in checks], parent=result.get("reviewed_run"))
        rows.append(row)
    return JSONResponse(rows, headers=NO_STORE)


def detail(request):
    result, _ = bundle(request.path_params["run_id"])
    # The dashboard needs just the saved profile. Preserve full comparison for existing API clients.
    compare = request.query_params.get("profiles") != "selected"
    return JSONResponse(report_view(result, include_comparison=compare), headers=NO_STORE)


def reply_evidence_gap(result):
    """Resolve the failed suggestion to current verified evidence, without showing rejected prose."""
    trace = result.get("wording_review") or {}
    if trace.get("status") != "withheld" or not trace.get("attempts"):
        return None
    last = trace["attempts"][-1]
    index = last.get("weak_suggestion")
    if "reply:AI05" not in last.get("issues", []) or type(index) is not int:
        return None
    targets = response_targets(result["consultation"])
    if not 0 <= index < len(targets):
        return None
    # Earlier reports kept the position only. It was recorded after validating citation order.
    citation = targets[index]
    if last.get("weak_citation", citation) != citation or not result["source_matches"].get(citation):
        return None
    for chapter in result["chapters"]:
        for row in chapter["sections"].values():
            passage = row.get("passage")
            if passage and passage["id"] == citation and row.get("source"):
                return {"citation": citation, "excerpt": passage["excerpt"], "locator": passage["locator"],
                        "title": row["source"]["title"], "chapter": chapter["chapter_id"]}
    return None


def report_view(result, *, include_comparison=True):
    """Apply the same archive and evidence visibility rules to the viewer and its JSON copy."""
    result["visible"] = response_visible(result)
    if result["case"] == "clinical-manual":
        key = result.get("checkpoint_job")
        if key and can_resume(result) and not result.get("professional_review"):
            try:
                progress = jobs.read(OUTPUT, key, 0)
                if progress["status"] == "paused" and progress["run_id"] == result["run_id"]:
                    result["resume_job"] = key
            except (KeyError, ValueError, OSError):
                pass
        # Existing archives retain their original scores. Stale runs need a fresh review.
        try:
            _, sources, corpus = service_inputs(result["consultation"].get("service_profile"))
        except (ValueError, OSError):
            sources, corpus = {}, {}
        matches = {}
        for chapter in result["chapters"]:
            for section in chapter["sections"].values():
                p = section.get("passage")
                if p:
                    ref = corpus.get(p["id"])
                    ok = bool(ref and p == ref.model_dump() and section.get("source") ==
                              sources[ref.source_id].model_dump(mode="json", exclude_defaults=True))
                    matches[p["id"]] = ok and matches.get(p["id"], True)
        result["source_matches"] = matches
        try:
            current = audit_clinical(result)
            if "international" in current:
                verified = set(current["international"]["verified_topics"])
                for topic, step in result["international_guidance"].items():
                    if passage := step.get("passage"):
                        matches[passage["id"]] = topic in verified
            result["current"] = current["fingerprint"] == result.get("audit", {}).get("fingerprint")
            if result["current"] and "scorecard" in current:
                result["audit"] = current
                result["visible"] = response_visible(result)
            if result["current"] and current["parameter_scores"]["response_source"] == "unavailable":
                # Older runs scored a placeholder. Correct the view without rewriting archived files.
                result["audit"] = current
                result["visible"] = False
            # Project the case view from verified sources on every read, including
            # historical reports. The saved archive and service grade stay unchanged.
            if result["current"] and "context" in current:
                result["audit"]["context"] = current["context"]
                if "policy_guidance" in current:
                    result["audit"]["policy_guidance"] = current["policy_guidance"]
                else:
                    result["audit"].pop("policy_guidance", None)
                result["audit"]["profile_score"] = current["profile_score"]
                if include_comparison:
                    result["profile_comparison"] = compare_profiles(result, current)
            if current["verification"]["integrity_failures"]:
                result["visible"] = False
        except (KeyError, ValueError, TypeError):
            result["current"] = False
        if not result["current"]:
            result["visible"] = False
        if not result["visible"]:
            result.pop("response", None)
        result.pop("reply_evidence_gap", None)
        if result["current"] and not current["verification"]["integrity_failures"]:
            if gap := reply_evidence_gap(result):
                result["reply_evidence_gap"] = gap
        # Show older verified guides as lists, keeping the original stored bundle intact.
        if result["current"] and "guide_format" not in result:
            for guide in result["audit"].get("international", {}).get("chapter_responses", {}).values():
                if guide.get("status") == "ready" and "points" not in guide:
                    guide.update(points=local_points(guide["paragraphs"]), origin="local")
    return result


async def review(request):
    data = await payload(request)
    result, _ = await run_in_threadpool(bundle, request.path_params["run_id"])
    audit = result.get("audit", {})
    if (audit.get("approval") != "pending" or not data.get("fingerprint")
            or data["fingerprint"] != audit.get("fingerprint")):
        raise HTTPException(409, "Start a new consultation to review this report.")
    try:
        target = await run_in_threadpool(record_review, result, data, OUTPUT)
    except ValidationError:
        raise HTTPException(422, "Check the reviewer reference, date, notes and findings.") from None
    except (KeyError, ValueError):
        raise HTTPException(409, "Check your decisions and reviewer details. Regenerate if the draft is outdated.") from None
    return JSONResponse({"id": target.name}, headers=NO_STORE)


def download(request):
    filename = request.path_params["filename"]
    if filename not in (*DOCUMENTS, SUMMARY, "sop_manual.pdf", "sop_manual.json", "scorecard.json", "independent_audit.json"):
        raise HTTPException(404, "Unknown document.")
    result, files = bundle(request.path_params["run_id"])
    if filename == "sop_manual.pdf":
        content = manual_pdf(result, files["sop_manual.md"].decode())
        mime = "application/pdf"
    elif filename == "independent_audit.json":
        chapter = request.query_params.get("chapter")
        try:
            packet = audit_packet(report_view(result, include_comparison=False), chapter)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if chapter:
            filename = f"independent_audit_{chapter}.json"
        content = json.dumps(packet, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        mime = "application/json"
    elif filename == "scorecard.json":
        view = report_view(result, include_comparison=False)
        if not view.get("current") or not view.get("audit", {}).get("scorecard"):
            raise HTTPException(404, "Generate a new clinical draft for the current scorecard.")
        content = json.dumps({"run_id": view["run_id"], "publication": view["audit"]["publication"],
                              **view["audit"]["scorecard"]}, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        mime = "application/json"
    elif filename == "sop_manual.json":
        if result["case"] != "clinical-manual" or not result.get("chapters"):
            raise HTTPException(404, "This run has no clinical SOP.")
        manual = manual_json(report_view(result, include_comparison=False))
        content = json.dumps(manual, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        mime = "application/json"
    else:
        content = files[filename]
        mime = "application/json" if filename == SUMMARY else "text/markdown"
    return Response(content, media_type=mime, headers={**NO_STORE,
                    "Content-Disposition": f'attachment; filename="{filename}"'})


async def error(request, exc):
    return JSONResponse({"message": exc.detail}, status_code=exc.status_code, headers=NO_STORE)


routes = [
    Route("/api/config", config), Route("/api/safety", safety, methods=["POST"]),
    Route("/api/jobs", run, methods=["POST"]),
    Route("/api/jobs/{job_id}", browser_job),
    Route("/api/jobs/{job_id}/resume", browser_job, methods=["POST"]),
    Route("/api/runs", overview), Route("/api/runs", run, methods=["POST"]),
    Route("/api/runs/{run_id}", detail),
    Route("/api/runs/{run_id}/review", review, methods=["POST"]),
    Route("/api/runs/{run_id}/reports/{filename}", download),
]
dist = ROOT / "frontend/dist"
if dist.is_dir():
    routes.append(Mount("/", app=StaticFiles(directory=dist, html=True)))

app = Starlette(routes=routes, middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=list(LOCAL))],
                exception_handlers={HTTPException: error})

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
