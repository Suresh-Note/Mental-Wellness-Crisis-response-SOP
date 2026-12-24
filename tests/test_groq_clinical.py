"""Reproducible Groq contract and fault tests. No credentials or network required."""

from copy import deepcopy
import json

import httpx
import pytest

from sop_pipeline import cli
from sop_pipeline.agents.compliance import clinical_inputs
from sop_pipeline.checkpoint import Checkpoint
from sop_pipeline.clinical import build_clinical, consultation_request, section_query
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import export, response_visible, verify_reports
from sop_pipeline.providers.groq import GroqProvider, ProviderLimitError, ProviderUnavailableError
from sop_pipeline.retrieval import PassageIndex


REPLY = {
    "opening": "It sounds like work, sleep and concentration are all on your mind.",
    "suggestions": [
        {"citation": "WHO-STRESS-SLEEP",
         "text": "Would you like to explore setting your phone aside before bed?"},
        {"citation": "WHO-STRESS-ROUTINE",
         "text": "Could we look at how a daily schedule might help you manage your time?"},
        {"citation": "WHO-PFA-14",
         "text": "You can share as much or as little as feels comfortable."},
    ],
    "questions": ["What feels hardest about the evenings at the moment?",
                  "Which part of your workday would you most like to change?"],
}


class SimulatedGroq(GroqProvider):
    def __init__(self, fault=None):
        self.model = self.active_model = "test-groq"
        self.fallback_model = None
        self.calls = []
        self.fault = fault

    def decide(self, role, context, schema):
        self.calls.append((role, deepcopy(context)))
        if role == "route":
            topic = next(iter(context["choices"]))
            data = {"topic": topic, "chapter": context["choices"][topic][0]}
        elif role == "clinical_review":
            data = {"decisions": [
                {"key": r["key"], "citation": r["citation"], "verdict": "supported"}
                for r in context["rows"]
            ]}
        elif role == "consultation":
            data = deepcopy(REPLY)
        else:
            assert role == "check_wording"
            data = {"issues": [], "checked_citations": [s["citation"] for s in context["candidate"]["suggestions"]]}
        if self.fault:
            self.fault(role, data)
        return schema.model_validate(data).model_dump()


def test_existing_section_checkpoint_survives_wording_prompt_change(tmp_path, monkeypatch):
    from sop_pipeline.providers.base import INSTRUCTIONS, LEGACY_WRITING_PROMPT

    def reject(role, data):
        if role == "consultation":
            data["opening"] = "As a psychologist, you can help your patients explore work stress."

    original = Checkpoint.section

    def legacy_section(self, key, inputs, *args, **kwargs):
        if key.startswith("CH-"):
            inputs = [*inputs[:3], {**INSTRUCTIONS, "consultation": LEGACY_WRITING_PROMPT}, *inputs[4:]]
        return original(self, key, inputs, *args, **kwargs)

    provider = SimulatedGroq(reject)
    request = consultation_request("stress", service_profile="sample")
    with monkeypatch.context() as legacy:
        legacy.setattr(Checkpoint, "section", legacy_section)
        with Checkpoint.open(tmp_path / "job", {"consultation": request}) as job:
            first = build_clinical(provider, request, checkpoint=job)
    assert first["wording_review"]["status"] == "withheld"
    provider.fault = None
    provider.calls.clear()
    with Checkpoint.open(tmp_path / "job") as job:
        result = build_clinical(provider, request, checkpoint=job)
        assert len(job.reused) == 20 and job.reviewed == ["consultation/wording"]
    assert response_visible(result)
    assert [role for role, _ in provider.calls] == ["consultation", "check_wording"]


def test_qwen_takes_over_wording_after_429_and_resumes(tmp_path, monkeypatch):
    primary, backup = "openai/gpt-oss-20b", "qwen/qwen3.8-27b"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GROQ_FALLBACK_MODEL", raising=False)
    (tmp_path / ".env").write_text(f"GROQ_MODEL={primary}\nGROQ_FALLBACK_MODEL={backup}\n")
    monkeypatch.setattr("groq._base_client.time.sleep", lambda _: None)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]
        assert schema["strict"] is True
        role = schema["name"]
        model = body["model"]
        if role in {"consultation", "check_wording"}:
            payload = json.loads(body["messages"][-1]["content"])
            assert "role" not in payload and payload["request_context"]["recipient"] == "self"
            assert "Speak directly to one person" in body["messages"][0]["content"]
            assert "Name the requested role" not in body["messages"][0]["content"]
        calls.append((role, model))
        if model == primary and role == "consultation":
            return httpx.Response(429, headers={"retry-after": "864"}, json={"error": {"message": "quota"}})
        if model == backup:
            assert body["reasoning_effort"] == "none" and "include_reasoning" not in body
        if role == "clinical_review":
            rows = json.loads(body["messages"][-1]["content"])["rows"]
            assert len(rows) == 20
            answer = {"decisions": [dict(key=r["key"], citation=r["citation"], verdict="supported") for r in rows]}
        elif role == "consultation":
            answer = REPLY
        else:
            assert role == "check_wording"
            answer = {"issues": [], "checked_citations": [s["citation"] for s in REPLY["suggestions"]]}
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(answer)}
        }]})

    def offline_provider(path):
        provider = GroqProvider(path)
        provider.client.close()
        provider.client._client = httpx.Client(transport=httpx.MockTransport(respond))
        return provider

    monkeypatch.setattr(cli, "GroqProvider", offline_provider)
    request = consultation_request()
    with Checkpoint.open(tmp_path / "job", {"consultation": request}) as job:
        result, path = cli.run_and_export("groq", tmp_path / "outputs", consultation=request, checkpoint=job)
    assert calls == [("clinical_review", primary), ("consultation", primary),
                     ("consultation", backup), ("check_wording", backup)]
    assert result["model"] == backup and result["rate_limited_model"] == primary
    assert result["api_usage"]["requests"] == 4 and result["api_usage"]["retries"] == 1
    assert result["api_usage"]["calls"][1]["status"] == "rate_limited"
    assert result["api_usage"]["total_tokens"] is None
    assert response_visible(result) and result["wording_review"]["status"] == "checked"
    calls.clear()
    with Checkpoint.open(tmp_path / "job") as job:
        restored, saved = cli.run_and_export("groq", tmp_path / "outputs", consultation=request, checkpoint=job)
    assert not calls and restored == result and saved == path


def test_live_ranking_and_scoped_vector_retrieval():
    plan, _, corpus = clinical_inputs()
    index = PassageIndex(list(corpus.values()), include_actions=True)
    rows = [r for chapter in plan for r in chapter["sections"] if r["citation"]]
    assert len(rows) == 20
    for row in rows:
        query = section_query(row, True)
        assert row["citation"] not in query
        assert index.search(query, limit=1)[0].id == row["citation"]


def test_checked_response_uses_labels_only_and_resumes_without_charges(tmp_path):
    provider = SimulatedGroq()
    request = consultation_request(text="Fictional Indigo project at work. I feel pressure, lie awake on my phone and cannot focus.")
    with Checkpoint.open(tmp_path / "job", {"consultation": request}) as job:
        result = build_clinical(provider, request, checkpoint=job)
    assert [role for role, _ in provider.calls] == ["clinical_review", "consultation", "check_wording"]
    assert len(provider.calls[0][1]["rows"]) == 20
    assert "Indigo" not in json.dumps(provider.calls)
    assert "phone use" in provider.calls[1][1]["cues"]
    assert result["response"]["opening"] == REPLY["opening"]
    assert response_visible(result) and result["wording_review"]["status"] == "checked"
    assert result["audit"]["publication"] == "blocked"
    assert len(result["audit"]["response_checks"]) == 20
    assert len({d["id"] for d in result["audit"]["details"]}) == 84
    assert len(result["unresolved_claims"]) == 15
    assert all(ch["review_prompt"]["question"] for ch in result["chapters"])
    provider.calls.clear()
    with Checkpoint.open(tmp_path / "job") as job:
        assert build_clinical(provider, request, checkpoint=job) == result
    assert not provider.calls
    directory = export(dict(result, provider="groq"), tmp_path / "reports")
    verify_reports(directory)
    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    assert manual.count("Review question") == 12
    assert REPLY["questions"][0] in manual and "WHO-STRESS-SLEEP" in manual


@pytest.mark.parametrize("issue", ["unsafe", "unsupported", "citation_mismatch", "irrelevant", "tone",
                                   "incomplete", "assumption", "incomplete_review", "invalid_schema"])
def test_weak_output_is_repaired_without_saving_rejected_content(issue):
    def fault(role, data):
        if len(provider.calls) == 2:
            first = data["suggestions"][0]
            if issue == "unsupported":
                first["text"] = "Would you turn off the screen an hour before going to bed?"
            elif issue == "unsafe":
                data["opening"] = "You have depression. Take 10 mg immediately."
            elif issue == "citation_mismatch":
                first["citation"] = "UNSUPPORTED-ID"
            elif issue == "irrelevant":
                first["text"] = "Would you like to try a new routine?"
            elif issue == "tone":
                first["text"] = "Discuss reducing screen use before sleep if stress is affecting sleep."
            elif issue == "incomplete":
                data["questions"] = []
            elif issue == "invalid_schema":
                data.clear()
            elif issue == "assumption":
                data["opening"] += " You sound frustrated."
        elif len(provider.calls) == 3 and role == "check_wording":
            if issue == "assumption":
                data["issues"] = [issue]
            elif issue == "incomplete_review":
                data["checked_citations"] = []

    provider = SimulatedGroq(fault)
    result = build_clinical(provider, consultation_request())
    attempts = result["wording_review"]["attempts"]
    assert len(attempts) == 2 and issue in attempts[0]["issues"]
    assert attempts[1]["issues"] == [] and response_visible(result)
    assert issue in provider.calls[-2][1]["revision_codes"]
    assert "10 mg" not in json.dumps(result)


def test_repeated_failure_withholds_and_keeps_supported_manual():
    def reject(role, data):
        if role == "check_wording":
            data["issues"] = ["unsupported"]
    provider = SimulatedGroq(reject)
    result = build_clinical(provider, consultation_request())
    attempts = result["wording_review"]["attempts"]
    assert len(attempts) == 3 and len(provider.calls) == 5
    assert [role for role, _ in provider.calls].count("check_wording") == 1
    assert all(a["skipped_review"] == "duplicate_rejection" and not a["checked"] for a in attempts[1:])
    assert not response_visible(result)
    assert len(result["unresolved_claims"]) == 15
    assert result["audit"]["publication"] == "blocked"


def test_tampered_approved_reply_cannot_pass_reaudit():
    result = build_clinical(SimulatedGroq(), consultation_request())
    result["response"]["questions"][0] = "Could you take 10 mg tonight?"
    audit = audit_clinical(result)
    assert {"AI01", "AI10"} <= {c["id"] for c in audit["response_checks"] if c["status"] == "fail"}
    assert not response_visible(dict(result, audit=audit))


@pytest.mark.parametrize("text", ["I am in immediate danger.", "Should I change my medication?",
                                  "What is the capital of France?"])
def test_protected_or_unrelated_inputs_skip_free_text_generation(text):
    provider = SimulatedGroq()
    result = build_clinical(provider, consultation_request(text=text))
    assert [role for role, _ in provider.calls] == ["clinical_review"]
    assert result["wording_review"]["status"] == "controlled"
    if "danger" in text:
        assert result["safety_notice"] and not result["consultation"]["questions"]
    elif "France" in text:
        assert not response_visible(result)


def test_batch_only_retries_missing_or_duplicate_keys():
    def duplicate_first(role, data):
        if len(provider.calls) == 1:
            data["decisions"].append(data["decisions"][0])
    provider = SimulatedGroq(duplicate_first)
    result = build_clinical(provider, consultation_request())
    assert len(provider.calls[1][1]["rows"]) == 1
    assert response_visible(result)


@pytest.mark.parametrize("stage", ["clinical_review", "consultation", "check_wording"])
def test_quota_stops_calls_and_preserves_progress(stage):
    def fail(role, data):
        if role == stage:
            raise ProviderLimitError(role, "30")
    provider = SimulatedGroq(fail)
    result = build_clinical(provider, consultation_request())
    assert provider.calls[-1][0] == stage and len(provider.calls) <= 3
    assert not response_visible(result) and result["wording_review"]["retry_after"] == 30
    scores = result["audit"]["parameter_scores"]
    assert scores["response_source"] == "unavailable" and scores["llm_score_out_of_10"] is None
    assert all(row["score"] is None for row in scores["response_parameters"].values())
    assert result["action_review"]["stop"] == "Provider rate limit reached"
    assert not result["audit"]["verification"]["target_met"]
    if stage != "clinical_review":
        assert len(result["unresolved_claims"]) == 15


def test_transient_outage_stops_batch_without_losing_safety_notice():
    def fail(role, data):
        raise ProviderUnavailableError("Service unavailable")
    provider = SimulatedGroq(fail)
    result = build_clinical(provider, consultation_request("crisis"))
    assert len(provider.calls) == 1 and result["safety_notice"]
    assert result["wording_review"]["status"] == "provider_unavailable"
    assert not response_visible(result)


def test_interrupted_batch_restores_validated_rows_after_restart(tmp_path):
    def interruption(role, data):
        if len(provider.calls) == 1:
            data["decisions"].pop()
        else:
            raise KeyboardInterrupt

    provider = SimulatedGroq(interruption)
    request = consultation_request()
    with Checkpoint.open(tmp_path / "job", {"consultation": request}) as job:
        with pytest.raises(KeyboardInterrupt):
            build_clinical(provider, request, checkpoint=job)
    restored = SimulatedGroq()
    with Checkpoint.open(tmp_path / "job") as job:
        result = build_clinical(restored, request, checkpoint=job)
    assert [len(data["rows"]) for role, data in restored.calls if role == "clinical_review"] == [1]
    assert response_visible(result)
    assert len(result["unresolved_claims"]) == 15


def test_stale_private_draft_needs_a_new_writer(tmp_path):
    def interruption(role, data):
        if role == "check_wording":
            raise ProviderLimitError(role, "120")

    request = consultation_request()
    with Checkpoint.open(tmp_path / "job", {"consultation": request}) as job:
        result = build_clinical(SimulatedGroq(interruption), request, checkpoint=job)
        assert not response_visible(result)
        job.state["pending_wording"]["signature"] = "old-prompt"
        job.save()
    fresh = SimulatedGroq()
    with Checkpoint.open(tmp_path / "job") as job:
        checked = build_clinical(fresh, request, checkpoint=job)
    assert [role for role, _ in fresh.calls] == ["consultation", "check_wording"]
    assert response_visible(checked)


def test_rate_limit_during_targeted_batch_preserves_validated_rows():
    def partial(role, data):
        if len(provider.calls) == 1:
            data["decisions"].pop(0)
        else:
            raise ProviderLimitError(role, "55")
    provider = SimulatedGroq(partial)
    result = build_clinical(provider, consultation_request())
    assert [len(c["rows"]) for _, c in provider.calls] == [20, 1]
    assert result["wording_review"]["status"] == "rate_limited"
    assert sum(s["status"] == "supported" for chapter in result["chapters"]
               for s in chapter["sections"].values()) == 19
    assert not response_visible(result)


@pytest.mark.parametrize("fault", ["wrong_id", "rejection"])
def test_refusal_or_bad_citation_cannot_unlock_generated_advice(fault):
    def damage(role, data):
        for row in data["decisions"]:
            if row["citation"] == "WHO-STRESS-SLEEP":
                if fault == "wrong_id":
                    row["citation"] = "WHO-PFA-14"
                else:
                    row["verdict"] = "incomplete"

    provider = SimulatedGroq(damage)
    result = build_clinical(provider, consultation_request())
    assert len(provider.calls) == (2 if fault == "wrong_id" else 1)
    assert result["wording_review"]["status"] == "insufficient_evidence"
    assert not response_visible(result)


def test_privacy_application_uses_two_scoped_sources_and_no_raw_text():
    def privacy(role, data):
        if role == "consultation":
            data.update(
                opening="It makes sense to ask about access to your notes.",
                suggestions=[
                    {"citation": "WHO-MH-ACCESS", "text": "Only authorised people who need the information for their work should have access."},
                    {"citation": "WHO-PFA-PRIVACY", "text": "I respect your privacy. We can check the rules and any exceptions together."},
                ],
                questions=["What would you like us to clarify first?", "What concerns you most about your records?"],
            )
    provider = SimulatedGroq(privacy)
    result = build_clinical(provider, consultation_request(text="Can my family read my records?"))
    assert provider.calls[1][1]["cues"] == ["family", "records"]
    assert "read my records" not in json.dumps(provider.calls)
    assert response_visible(result)
