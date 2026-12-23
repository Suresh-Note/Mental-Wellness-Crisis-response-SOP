"""Local web contract tests with synthetic inputs and isolated report storage."""

import asyncio
from datetime import date
import json
import time

import httpx
import pytest

pytest.importorskip("starlette")
pytest.importorskip("reportlab")
from sop_pipeline import cli, web
from sop_pipeline.run_store import DOCUMENTS, SUMMARY
from sop_pipeline import college_crisis as college


@pytest.fixture
def request_api(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(web, "OUTPUT", tmp_path / "outputs")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    async def send(path, data, headers):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app),
                                     base_url="http://127.0.0.1") as client:
            return await client.request("GET" if data is None else "POST", "/api/" + path,
                                        json=data, headers=headers)

    return lambda path, data=None, headers=None: asyncio.run(send(path, data, headers))


def run(api, **job):
    r = api("runs", job)
    assert r.status_code == 200
    events = [json.loads(line) for line in r.text.splitlines()]
    assert events[-1]["stage"] == "done"
    path = "runs/" + events[-1]["id"]
    return path, api(path).json(), events


def test_organisation_setup_counts_do_not_include_policy_text(request_api):
    from sop_pipeline.service_policies import initialise_policies
    assert not request_api("config").json()["organisation_configured"]
    assert request_api("config").json()["consultation_defaults"] == {"profile": "international"}
    initialise_policies()
    config = request_api("config").json()
    assert config["consultation_defaults"] == {"profile": "international"}
    assert config["organisation_configured"]
    assert config["organisation_register"] == {"state": "loaded", "drafts": 15, "total": 15, "verified": 0}
    _, result, _ = run(request_api, service_profile="organisation", text="I feel stressed about exams.")
    assert result["current"] and len(result["audit"]["policy_drafts"]) == 15
    assert result["audit"]["publication"] == "blocked"
    assert all(row["proposal"] not in json.dumps(config) for row in result["audit"]["policy_drafts"].values())


def test_explicit_sample_default_for_web_consultations(request_api, tmp_path, monkeypatch):
    from sop_pipeline import service_policies as policies
    from test_groq_clinical import SimulatedGroq

    policies.initialise_policies()
    _, pins = policies.load_policy_files("sample")
    path = tmp_path / "policies" / "approvals.json"
    path.write_text(json.dumps({"profile": "sample", **pins}), encoding="utf-8")
    config = request_api("config").json()
    assert config["consultation_defaults"] == {"profile": "sample", "issuer": pins["organisation"]}
    assert config["organisation_register"]["verified"] == 0
    assert not any(pin in json.dumps(config) for pin in pins["approved"].values())

    _, mock, _ = run(request_api)
    monkeypatch.setattr(cli, "GroqProvider", lambda _: SimulatedGroq())
    job = request_api("jobs", {"provider": "groq"}).json()
    completed = wait_for_job(request_api, job["job"])
    groq = request_api("runs/" + completed["run_id"]).json()
    for report in (mock, groq):
        assert report["consultation"]["service_profile"] == "sample"
        assert report["audit"]["profile_score"]["issuer"] == pins["organisation"]
        assert report["audit"]["service"]["open"] == 0
        assert report["audit"]["publication"] == "blocked"

    for override in ("international", "organisation", "training"):
        _, report, _ = run(request_api, service_profile=override)
        assert report["audit"]["profile_score"]["profile"] == override
        if override != "training":
            assert len(report["audit"]["policy_drafts"]) == 15
    path.write_text('{"profile":"sample"}', encoding="utf-8")
    assert request_api("config").json()["consultation_defaults"] == {"profile": "international"}


def test_clinical_training_profile_is_explicit_and_separate(request_api):
    path, result, events = run(request_api, service_profile="training",
                               text="Some students are mentally strained because of college exams.")
    audit = result["audit"]
    assert audit["service"]["profile"] == "training" and audit["service"]["open"] == 0
    assert audit["publication"] == "blocked"
    assert result["source_matches"]["SIM-POL-01-CLAUSE"]
    assert result["current"] and result["visible"]
    assert audit["response_target"]["target_met"] and audit["verification"]["target_met"]
    assert any(event.get("stage") == "repair" for event in events)
    assert "Fictional clinic" in request_api(path + "/reports/sop_manual.md").text
    assert request_api("runs", {"service_profile": "../training"}).status_code == 422
    assert request_api("runs").json()[0]["service_profile"] == "training"


def test_sample_dashboard_keeps_profiles_separate_and_hides_stale_comparison(request_api, monkeypatch):
    path, result, events = run(request_api, service_profile="sample", text="I feel stressed at work.")
    rows = result["profile_comparison"]
    assert len(rows) == 3 and all(r["target_met"] and r["score"] > 91 for r in rows)
    assert rows[2] == result["audit"]["profile_score"]
    assert result["source_matches"]["SAMPLE-POL-01-CLAUSE"]
    assert result["audit"]["publication"] == "blocked"
    assert "Harbour Practice" in request_api(path + "/reports/sop_manual.md").text
    assert request_api("runs").json()[0]["service_profile"] == "sample"
    assert [e["snapshot"]["profile_score"] for e in events if "snapshot" in e][-1] == rows[2]
    monkeypatch.setattr(web, "audit_clinical", lambda _: {**result["audit"], "fingerprint": "changed"})
    assert "profile_comparison" not in request_api(path).json()


def test_outdated_mock_audience_review_hides_wording_but_keeps_archive(request_api, monkeypatch):
    path, original, _ = run(request_api, text="I feel stressed about upcoming exams.")
    assert original["current"] and original["visible"]
    monkeypatch.setattr(web, "audit_clinical", lambda result: {**original["audit"], "fingerprint": "changed"})
    archived = request_api(path).json()
    assert not archived["current"] and not archived["visible"] and "response" not in archived
    assert archived["audit"] == original["audit"]
    assert request_api(path + "/reports/sop_manual.md").status_code == 200


def wait_for_job(api, key):
    for _ in range(500):
        result = api("jobs/" + key)
        assert result.status_code == 200
        if result.json()["status"] != "running":
            return result.json()
        time.sleep(.02)
    pytest.fail("Background job did not finish")


def test_wrong_audience_retries_only_wording_after_restart(request_api, monkeypatch):
    from sop_pipeline.browser_jobs import BrowserJobs
    from test_groq_clinical import SimulatedGroq

    def wrong_audience(role, data):
        if role == "consultation":
            data["opening"] = "As a psychologist, you can help your patients talk about their work."

    provider = SimulatedGroq(wrong_audience)
    monkeypatch.setattr(cli, "GroqProvider", lambda _: provider)
    key = request_api("jobs", {"provider": "groq", "case": "stress", "service_profile": "sample"}).json()["job"]
    job = wait_for_job(request_api, key)
    assert job["status"] == "paused"
    path = "runs/" + job["run_id"]
    held = request_api(path).json()
    assert held["resume_job"] == key and "response" not in held
    grades = held["audit"]
    assert grades["publication"] == "blocked" and grades["context"]["score"] is None
    assert grades["response_target"]["score"] is None and grades["response_target"]["scored"] == 0
    assert all(r["status"] == "not_evaluated" and r["points"] is None for r in grades["response_checks"])
    assert all("Invented content" not in reason for reason in grades["critical_failures"])
    requests = [p for role, p in provider.calls if role == "consultation"]
    assert len(requests) == 3
    assert requests[1]["repair_instructions"] != requests[2]["repair_instructions"]
    assert "one reader" in requests[1]["repair_instructions"][0]
    assert all(a["issues"] == ["wrong_audience"] for a in held["wording_review"]["attempts"])
    monkeypatch.setattr(web, "jobs", BrowserJobs())
    provider.fault = None
    provider.calls.clear()
    assert request_api(f"jobs/{key}/resume", {}).status_code == 200
    new = wait_for_job(request_api, key)
    assert new["status"] == "done" and new["run_id"] != job["run_id"]
    assert [role for role, _ in provider.calls] == ["consultation", "check_wording"]
    assert request_api("runs/" + new["run_id"]).json()["visible"]
    assert "resume_job" not in request_api(path).json()


def test_background_resume_verifies_saved_wording_only(request_api, tmp_path, monkeypatch):
    from sop_pipeline.browser_jobs import BrowserJobs
    from sop_pipeline.providers.groq import ProviderLimitError
    from test_groq_clinical import SimulatedGroq, REPLY

    def interrupt(role, data):
        if role == "check_wording":
            raise ProviderLimitError(role, "13")

    api = request_api
    provider = SimulatedGroq(interrupt)
    monkeypatch.setattr(cli, "GroqProvider", lambda _: provider)
    submitted = api("jobs", {"provider": "groq", "case": "stress", "role": "Psychiatrist"})
    assert submitted.status_code == 202
    key = submitted.json()["job"]
    job = wait_for_job(api, key)
    assert job["status"] == "paused"
    assert REPLY["opening"] not in json.dumps(job)
    interrupted = api("runs/" + job["run_id"]).json()
    assert interrupted["resume_job"] == key and "response" not in interrupted
    assert "pending_wording" not in interrupted
    assert REPLY["opening"] not in json.dumps(interrupted)
    assert [role for role, _ in provider.calls] == ["clinical_review", "consultation", "check_wording"]
    assert api(f"jobs/{key}?after={job['cursor']}").json()["events"] == []
    # Recreate the in-memory manager as on a server restart.
    monkeypatch.setattr(web, "jobs", BrowserJobs())
    assert api("jobs/" + key).json()["status"] == "paused"
    provider = SimulatedGroq()
    assert api(f"jobs/{key}/resume", {}).status_code == 200
    assert api(f"jobs/{key}/resume", {}).status_code == 200
    completed = wait_for_job(api, key)
    assert completed["status"] == "done"
    assert [role for role, _ in provider.calls] == ["check_wording"]
    assert completed["run_id"] != job["run_id"]
    saved = api("runs/" + completed["run_id"]).json()
    assert saved["visible"] and saved["response"]["opening"] == REPLY["opening"]
    assert "resume_job" not in api("runs/" + job["run_id"]).json()
    assert "pending_wording" not in json.loads((tmp_path / ".checkpoints" / "web" / key /
                                               "state.json").read_bytes())["state"]


def test_job_api_rejects_invalid_scopes_and_unknown_jobs(request_api):
    assert request_api("jobs", {"provider": "mock"}).status_code == 422
    assert request_api("jobs", {"provider": "groq", "text": "Email x@example.com"}).status_code == 422
    assert request_api("jobs/unknown").status_code == 404
    assert request_api("jobs/" + "a"*32 + "/resume", {}).status_code == 404
    assert request_api("jobs/" + "a"*32 + "/resume", {}, {"origin": "https://example.org"}).status_code == 403


def test_live_events_and_custom_input(request_api):
    api = request_api
    assert api("runs").json() == []
    assert len(api("config").json()["cases"]) == 7
    case = "I have felt anxious for the last two weeks."
    path, data, events = run(api, role="Psychiatrist", text=case)
    assert case not in str(events)
    assert data["consultation"]["case_id"] == "custom"
    assert data["consultation"]["role"] == "Psychiatrist"
    assert data["consultation"]["concerns"] == ["Anxiety"]
    assert data["visible"] and data["current"]
    assert all(data["source_matches"].values())
    stages = [e["stage"] for e in events]
    assert stages.count("chapter") == 12
    assert stages.index("evidence") < stages.index("writer") < stages.index("reviewer")
    assert stages.index("audit") < stages.index("repair") < stages.index("export")
    assert len({d["id"] for d in data["audit"]["details"]}) == 84
    assert len(data["audit"]["response_checks"]) == 20
    assert api(path).json() == data
    assert len(api("runs").json()) == 1


def test_safety_and_request_validation(request_api):
    api = request_api
    assert api("safety", {"text": "I can't breathe."}).json()["urgent"]
    assert api("safety", {"text": "Call 999 555 4321"}).json()["invalid"]
    assert api("runs", {"text": "Call 999 555 4321"}).status_code == 422
    assert api("runs", {"case": "custom"}).status_code == 422
    assert api("runs", {"provider": "unknown"}).status_code == 422
    assert api("runs", {"scope": "../.env"}).status_code == 422
    assert api("runs", {}, {"origin": "https://example.org"}).status_code == 403
    _, result, _ = run(api, case="crisis")
    assert result["safety_notice"] and result["consultation"]["urgent"]


def test_export_verification_and_archive_restore(request_api, tmp_path):
    api = request_api
    path, data, _ = run(api)
    directory = tmp_path / "outputs" / data["run_id"]
    for name in (*DOCUMENTS, SUMMARY):
        r = api(f"{path}/reports/{name}")
        assert r.content == (directory / name).read_bytes()
        assert "attachment" in r.headers["content-disposition"]
    assert api(path + "/reports/sop_manual.pdf").content.startswith(b"%PDF-")
    assert api(path + "/reports/.env").status_code == 404
    (directory / "evidence_report.md").write_text("Changed", encoding="utf8")
    assert api(path).status_code == 409
    assert api(path + "/reports/sop_manual.pdf").status_code == 409
    assert api("runs").json()[0]["invalid"]
    directory.rename(tmp_path / "moved")
    assert api(path).json()["run_id"] == data["run_id"]


@pytest.mark.parametrize("decision,status", [("approve","attested"), ("reject","rejected"), ("revise","changes_requested")])
def test_professional_decisions(request_api, decision, status):
    api = request_api
    path, data, _ = run(api)
    form = dict(role="Psychologist", reviewer_reference="test-role", reviewed_on=date.today().isoformat(),
                decision=decision, notes="Fictional review for offline testing.", findings={}, fingerprint="stale")
    assert api(path + "/review", form).status_code == 409
    form["fingerprint"] = data["audit"]["fingerprint"]
    if decision == "approve":
        assert api(path + "/review", form).status_code == 409
        form["findings"] = dict.fromkeys(data["audit"]["review_items"], "confirmed")
    reviewed = api(path + "/review", form).json()
    saved = api("runs/" + reviewed["id"]).json()
    assert saved["reviewed_run"] == data["run_id"]
    assert saved["audit"]["approval"] == status and saved["audit"]["publication"] == "blocked"
    assert saved["visible"] == (decision == "approve")
    assert ("response" in saved) == saved["visible"]
    assert api(path).json()["audit"]["approval"] == "pending"


@pytest.mark.parametrize("scope", ["clinical","retry_recovery","campus"])
def test_groq_requires_credentials_only_on_submit(request_api, scope, monkeypatch):
    def missing(*args):
        raise ValueError("Set GROQ_API_KEY for the Groq provider.")
    monkeypatch.setattr(college, "GroqProvider", missing)
    assert request_api("config").status_code == 200
    response = request_api("runs", {"scope": scope, "provider":"groq", "case":"privacy_request" if scope=="campus" else "stress"})
    assert "Set GROQ_API_KEY" in response.text
    assert request_api("runs").json() == []


def test_removed_manual_scope_cannot_generate_another_report(request_api):
    assert request_api("runs", {"scope": "college-manual"}).status_code == 422
    assert request_api("runs").json() == []


@pytest.mark.parametrize("scope,expected", [("retry_recovery","supported"),
                                            ("missing_evidence","unresolved"),("confidentiality_missing_evidence","unresolved")])
def test_legacy_runs(request_api, scope, expected):
    _, data, _ = run(request_api, scope=scope)
    assert data["status"] == expected
    if scope == "retry_recovery":
        assert data["retry_count"] == 1 and not data["attempts"][0]["accepted"]


def test_campus_examples_custom_text_and_policy(request_api):
    api = request_api
    assert "exam_distress-2" in api("config").json()["campus"]
    _, example, _ = run(api, scope="campus",case="exam_distress-2")
    assert example["scenario"]["situation"] == college.load_example("exam_distress-2").situation
    question = "Who can read the hostel log?"
    _, privacy, _ = run(api, scope="campus",case="privacy_request",text=question)
    assert privacy["scenario"]["situation"] == question
    assert privacy["sections"]["Campus disclosure policy"]["status"] == "unresolved"
    _, exam, _ = run(api, scope="campus",case="exam_interview",training_policy=True)
    _, no_policy, _ = run(api, scope="campus",case="exam_interview")
    assert exam["training_policy"] and not no_policy["training_policy"]
    assert exam["status"] == "supported" and no_policy["status"] == "partially_supported"
    for report in (example, privacy, exam, no_policy):
        assert "reference_manual" not in report and "chapters" not in report
        assert "section_chapters" not in report
    refs = api(f"runs/{exam['run_id']}/reports/references.md").text
    assert "DEC-EXAM-1" in refs and "DEC-EXAM-3" in refs
