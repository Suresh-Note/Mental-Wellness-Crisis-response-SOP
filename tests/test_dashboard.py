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


def test_rejected_draft_links_only_the_verified_evidence(request_api, monkeypatch):
    from test_llm_scoring import DisclosureWriter

    provider = DisclosureWriter()
    provider.correct_on_retry = False
    monkeypatch.setattr(cli, "GroqProvider", lambda _: provider)
    path, report, _ = run(request_api, provider="groq", case="stress", service_profile="sample")
    assert report["reply_evidence_gap"]["citation"] == "WHO-PFA-14"
    assert report["reply_evidence_gap"]["chapter"] == "CH-04"
    assert "response" not in report and provider.rejected not in json.dumps(report)
    assert "reply_evidence_gap" not in request_api(path + "/reports/review_summary.json").json()
    attempt = report["wording_review"]["attempts"][-1]
    del attempt["weak_citation"]
    assert web.reply_evidence_gap(report) == report["reply_evidence_gap"]
    report["source_matches"]["WHO-PFA-14"] = False
    assert web.reply_evidence_gap(report) is None


def test_background_job_exports_the_same_question_specific_guides(request_api, monkeypatch):
    from test_chapter_guides import ChapterProvider

    monkeypatch.setattr(cli, "GroqProvider", lambda _: ChapterProvider())
    job = request_api("jobs", {"provider": "groq", "llm_guides": True, "case": "stress"}).json()
    completed = wait_for_job(request_api, job["job"])
    path = "runs/" + completed["run_id"]
    report = request_api(path).json()
    guides = report["audit"]["international"]["chapter_responses"]
    manual = request_api(path + "/reports/sop_manual.json").json()
    assert manual["current"] and len(manual["chapters"]) == 12
    assert "phone use" in guides["CH-03"]["case_lead"]
    blind_path = path + "/reports/independent_audit.json"
    packet = request_api(blind_path).json()
    assert packet["format"] == "independent-sop-review-v2"
    assert packet["manual_order"] == packet["expected_chapters"]
    assert "P11" in packet["review_limits"]["requires_private_records"]
    assert "C07" in packet["review_limits"]["requires_full_text"]
    assert packet["review_limits"]["action_sentence_words"] > 0
    for ch in packet["chapters"]:
        assert ch["plan"]["required_sections"] == [s["title"] for s in ch["sections"]]
        for s in ch["sections"]:
            if s["passage"] is None:
                assert s["retrieval"] is None
                continue
            trace = s["retrieval"]
            assert trace["matches"] == [s["passage"]]
            assert trace["citation"] == ch["plan"]["assigned_passages"][s["title"]]
            assert trace["query"] in (s["passage"], trace.get("planned_query"))
            assert trace["section"] == s["title"] and "reason" not in trace
    assert packet["expected_chapters"] == [ch["chapter_id"] for ch in manual["chapters"]]
    assert len(packet["rubric"]["criteria"]) == 84 and packet["end_marker"]
    assert packet["rubric"]["audit_parameters_file_sha256"] == report["audit_parameters_file_sha256"]
    assert "AI01" not in packet["rubric"]["criteria"]
    assert all(c["reading_guide"]["points"] == guides[c["chapter_id"]]["points"] for c in packet["chapters"])
    for hidden in ("scores", "audit", "writer", "reviewer", "origin", "response", "run_id", "attempts", "publication"):
        assert f'"{hidden}":' not in json.dumps(packet)
    assert report["consultation"]["text"] not in json.dumps(packet)
    assert packet["rubric"]["criteria"]["S03"]["professional_only"]
    assert packet["passages"]["WHO-INT-DISCHARGE"]["excerpt"].startswith("discharge diagnoses")
    single = request_api(blind_path + "?chapter=CH-06").json()
    assert single["expected_chapters"] == ["CH-06"] and single["chapters"] == [packet["chapters"][5]]
    assert "S03" not in single["rubric"]["criteria"] and "WHO-INT-DISCHARGE" not in single["passages"]
    assert request_api(blind_path + "?chapter=CH-99").status_code == 409
    for chapter in manual["chapters"]:
        guide = chapter["reading_guide"]
        assert guide["origin"] == "llm"
        assert guide == guides[chapter["chapter_id"]]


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


def test_web_uses_one_reply_workflow(request_api):
    path, view, _ = run(request_api)
    assert "reply_mode" not in view["consultation"]
    assert request_api(path).json()["audit"]["scorecard"]["response"]["source"] == "controlled"
    assert request_api("runs", {"reply_mode": "benchmark"}).status_code == 422
    assert request_api("runs", {"reply_mode": "bypass"}).status_code == 422


def test_live_model_pinning_and_key_isolation(request_api, monkeypatch):
    from test_groq_clinical import SimulatedGroq

    key = "synthetic-groq-key"
    monkeypatch.setenv("GROQ_API_KEY", key)
    config = request_api("config")
    assert config.status_code == 200 and key not in config.text
    large = "openai/gpt-oss-120b"
    for invalid in ({"provider": "unknown"},
                    {"provider": "unknown", "model": large},
                    {"provider": "mock", "model": large},
                    {"provider": "groq", "model": "unlisted"}):
        assert request_api("jobs", invalid).status_code == 422
        assert request_api("runs", invalid).status_code == 422
    monkeypatch.setattr(cli, "GroqProvider", lambda _: SimulatedGroq())
    path, report, _ = run(request_api, provider="groq", model=large)
    assert report["selected_model"] == report["model"] == large
    assert report["wording_review"]["attempts"][0]["writer"] == large


def test_groq_background_job_resumes_with_pinned_model(request_api, monkeypatch):
    from sop_pipeline.browser_jobs import BrowserJobs
    from sop_pipeline.providers.hosted import ProviderLimitError
    from test_groq_clinical import SimulatedGroq

    def stop(role, answer):
        if role == "check_wording":
            raise ProviderLimitError(role, "21")

    provider = SimulatedGroq(stop)
    model = "openai/gpt-oss-120b"
    monkeypatch.setattr(cli, "GroqProvider", lambda _: provider)
    key = request_api("jobs", {"provider": "groq", "model": model, "case": "stress"}).json()["job"]
    assert wait_for_job(request_api, key)["status"] == "paused"
    monkeypatch.setattr(web, "jobs", BrowserJobs())
    provider.fault = None
    provider.calls.clear()
    request_api("jobs/" + key + "/resume", {})
    final = wait_for_job(request_api, key)
    assert final["status"] == "done"
    saved = request_api("runs/" + final["run_id"]).json()
    assert saved["provider"] == "groq"
    assert saved["selected_model"] == saved["model"] == model
    assert [role for role, _ in provider.calls] == ["check_wording"]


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


@pytest.mark.parametrize("profile", ["sample", "training", "international"])
def test_dashboard_requests_only_the_selected_profile(request_api, monkeypatch, profile):
    path, full, events = run(request_api, service_profile=profile, text="I feel stressed at work.")
    monkeypatch.setattr(web, "compare_profiles", lambda *_: pytest.fail("Unexpected policy replay"))
    selected = request_api(path + "?profiles=selected").json()
    assert "profile_comparison" not in selected
    assert selected["audit"]["profile_score"]["profile"] == profile
    snapshot = next(event["snapshot"] for event in reversed(events) if "snapshot" in event)
    scope = selected["audit"]["international"] if profile == "international" else selected["audit"]
    assert snapshot["chapters"] == scope["chapter_scores"]
    assert snapshot["profile_score"] == selected["audit"]["profile_score"]
    assert selected["audit"] == full["audit"]
    assert selected["visible"] == full["visible"]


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
    assert request_api(path + "/reports/scorecard.json").status_code == 404
    assert request_api(path + "/reports/sop_manual.md").status_code == 200
    manual = request_api(path + "/reports/sop_manual.json").json()
    assert manual["current"] is False and manual["publication"] == "blocked"
    for chapter in manual["chapters"]:
        assert chapter["reading_guide"] == {"status": "withheld"}
        assert all("international_guidance" not in s and "workflow" not in s for s in chapter["sections"])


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


@pytest.mark.parametrize("profile", ["international", "sample"])
def test_sop_json_matches_all_viewer_chapters(request_api, profile):
    path, view, _ = run(request_api, service_profile=profile)
    audit = view["audit"]
    sheet = request_api(path + "/reports/scorecard.json")
    assert sheet.status_code == 200 and sheet.headers["cache-control"] == "no-store"
    assert sheet.json() == {**audit["scorecard"], "run_id": view["run_id"], "publication": "blocked"}
    assert view["consultation"]["text"] not in sheet.text
    report = request_api(path + "/reports/sop_manual.json")
    assert report.status_code == 200 and report.headers["content-type"] == "application/json"
    assert report.headers["content-disposition"] == 'attachment; filename="sop_manual.json"'
    assert report.headers["cache-control"] == "no-store"
    manual = report.json()
    assert manual["run_id"] == view["run_id"] and manual["current"]
    assert manual["publication"] == audit["publication"] == "blocked"
    assert manual["chapter_count"] == len(manual["chapters"]) == 12
    assert [ch["chapter_id"] for ch in manual["chapters"]] == [f"CH-{n:02}" for n in range(1, 13)]
    assert "consultation" not in manual and "response" not in manual and '"attempts":' not in report.text
    for ch, original in zip(manual["chapters"], view["chapters"], strict=True):
        key = ch["chapter_id"]
        assert ch["title"] == original["chapter"]["title"]
        assert ch["description"] == original["scenario"]["description"]
        assert ch["reading_guide"] == audit["international"]["chapter_responses"][key]
        assert ch["scores"] == {"international": audit["international"]["chapter_scores"][key],
                                "service": audit["chapter_scores"][key]}
        assert ch["review_prompt"] == original.get("review_prompt")
        assert ch["linked_step"] == audit["verified_steps"].get(key)
        assert [s["title"] for s in ch["sections"]] == list(original["sections"])
        for section in ch["sections"]:
            title = section["title"]
            topic = f"{key}/{title}"
            assert section["passage"] == original["sections"][title]["passage"]
            assert section.get("workflow") == audit["policy_guidance"]["workflows"].get(topic)
            assert section.get("policy_draft") == audit["policy_drafts"].get(topic)
            if topic in audit["international"]["verified_topics"]:
                assert section["international_guidance"]["passage"] == view["international_guidance"][topic]["passage"]
                if not section["passage"]:
                    assert section["status"] == "pending"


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
    assert api(path + "/reports/sop_manual.json").status_code == 409
    assert api("runs").json()[0]["invalid"]
    directory.rename(tmp_path / "moved")
    assert api(path).json()["run_id"] == data["run_id"]
    assert api(path + "/reports/sop_manual.json").json()["chapter_count"] == 12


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


def test_groq_requires_credentials_only_on_submit(request_api, monkeypatch):
    def missing(*args):
        raise ValueError("Set GROQ_API_KEY for the Groq provider.")

    monkeypatch.setattr(cli, "GroqProvider", missing)
    config = request_api("config").json()
    assert "campus" not in config and "handoffs" not in config
    assert "stress" in config["cases"]
    response = request_api("runs", {"provider": "groq", "case": "stress"})
    assert "Set GROQ_API_KEY" in response.text
    assert request_api("runs").json() == []


@pytest.mark.parametrize("scope", ["college-manual", "campus", "retry_recovery", "missing_evidence", "supported"])
def test_retired_scope_cannot_generate_another_report(request_api, scope, monkeypatch):
    monkeypatch.setattr(cli, "GroqProvider", lambda _: pytest.fail("Unexpected Groq request"))
    for endpoint in ("runs", "jobs"):
        assert request_api(endpoint, {"scope": scope, "provider": "groq"}).status_code == 422
    assert request_api("runs").json() == []
