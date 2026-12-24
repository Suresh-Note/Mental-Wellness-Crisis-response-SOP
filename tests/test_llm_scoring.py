"""Synthetic model runs. No credentials or network traffic."""

from copy import deepcopy
import json
import sqlite3

from sop_pipeline import cli
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.evidence_cache import EvidenceCache
from sop_pipeline.export import response_visible, verify_reports
from sop_pipeline.providers.hosted import HostedProvider
from sop_pipeline.providers.usage import Usage, counts
from sop_pipeline.agents.wording import Suggestion, Wording, writer_request
from test_groq_clinical import SimulatedGroq, REPLY


class PatchWriter(SimulatedGroq):
    supports_patches = True

    def __init__(self, replacement=None):
        super().__init__()
        self.replacement = replacement or REPLY["suggestions"][0]

    def decide(self, role, context, schema):
        if role == "repair_suggestion":
            self.calls.append((role, deepcopy(context)))
            return schema.model_validate(self.replacement).model_dump()
        data = super().decide(role, context, schema)
        if role == "consultation":
            data["suggestions"][0]["text"] = "Would you like to increase screen use before bed?"
        return data


def test_only_weak_suggestion_is_requested_and_merged_reply_is_reviewed():
    provider = PatchWriter()
    result = build_clinical(provider, consultation_request())
    assert [role for role, _ in provider.calls] == [
        "clinical_review", "consultation", "repair_suggestion", "check_wording",
    ]
    patch = provider.calls[2][1]
    assert [row["citation"] for row in patch["evidence"]] == ["WHO-STRESS-SLEEP"]
    assert "increase screen" not in json.dumps(provider.calls) + json.dumps(result)
    assert provider.calls[-1][1]["candidate"] == REPLY
    assert response_visible(result)
    first, last = result["wording_review"]["attempts"]
    assert first["skipped_review"] == "local_checks" and first["checked"] is False
    assert last["repaired_suggestion"] == 1 and last["checked"]
    assert first["reply_parameters"]["AI05"] < last["reply_parameters"]["AI05"]
    assert result["audit"]["scorecard"]["response"]["score"] == last["reply_score"]
    assert result["audit"]["publication"] == "blocked"
    assert HostedProvider.request_body("repair_suggestion", patch, Suggestion)["max_completion_tokens"] < (
        HostedProvider.request_body("consultation", provider.calls[1][1], Wording)["max_completion_tokens"])


def test_wrong_patch_cannot_be_retained_or_change_citation():
    provider = PatchWriter(REPLY["suggestions"][1])
    result = build_clinical(provider, consultation_request())
    assert not response_visible(result)
    assert result["audit"]["scorecard"]["response"]["score"] is None
    assert all(role != "check_wording" for role, _ in provider.calls)


class DisclosureWriter(SimulatedGroq):
    """A synthetic draft omits the choice about how much to disclose."""
    supports_patches = True
    correct_on_retry = True
    rejected = "Would you like to share your story about work stress with me?"

    def decide(self, role, context, schema):
        if role == "repair_suggestion":
            self.calls.append((role, deepcopy(context)))
            row = REPLY["suggestions"][2]
            if self.correct_on_retry and "change_strategy" in context:
                return deepcopy(row)
            return {**row, "text": self.rejected}
        data = super().decide(role, context, schema)
        if role == "consultation":
            data["suggestions"][2]["text"] = self.rejected
        return data


def test_grounding_repairs_keep_specific_feedback_and_recheck_merged_reply():
    provider = DisclosureWriter()
    result = build_clinical(provider, consultation_request("stress", service_profile="sample"))
    patches = [ctx for role, ctx in provider.calls if role == "repair_suggestion"]
    assert len(patches) == 2
    for ctx in patches:
        assert ctx["suggestion_number"] == 3
        assert [row["citation"] for row in ctx["evidence"]] == ["WHO-PFA-14"]
        sent = HostedProvider.request_body("repair_suggestion", ctx, Suggestion)["messages"]
        payload = json.loads(sent[-1]["content"])
        assert "suggestion 3" in payload["parameter_feedback"]["reply:AI05"][0]
        assert payload["repair_instructions"]
        assert provider.rejected not in json.dumps(sent)
    assert patches[1]["change_strategy"] != patches[0].get("change_strategy")
    assert patches[1]["last_repair_failure"] == "missing_action_or_condition"
    assert provider.calls[-1][0] == "check_wording" and provider.calls[-1][1]["candidate"] == REPLY
    assert response_visible(result)
    assert result["audit"]["context"]["score"] is not None
    assert result["audit"]["publication"] == "blocked"


def test_failed_reply_blocks_verification_even_when_all_sample_policies_match():
    provider = DisclosureWriter()
    provider.correct_on_retry = False
    result = build_clinical(provider, consultation_request("stress", service_profile="sample"))
    trace = result["wording_review"]
    assert trace["status"] == "withheld" and trace["cycle"]["stop"] == "no_progress"
    assert all(a["weak_suggestion"] == 2 and a["weak_citation"] == "WHO-PFA-14"
               for a in trace["attempts"])
    assert trace["cycle"]["best_score"] is not None and trace["cycle"]["retained_score"] is None
    audit = result["audit"]
    assert audit["profile_score"]["matched"] == 15 and audit["profile_score"]["score"] == 100
    assert not audit["profile_score"]["target_met"]
    assert audit["context"]["score"] is None and audit["scorecard"]["response"]["score"] is None
    assert not response_visible(result) and provider.rejected not in json.dumps(result)


def test_repeated_issue_changes_strategy_within_the_repair_budget():
    attempts = []
    requests = set()
    for number in range(1, 7):
        request = writer_request({}, attempts)
        requests.add(json.dumps(request, sort_keys=True))
        attempts.append({"issues": ["unsupported"], "number": number, "reply_score": 80})
    assert len(requests) == 6


def test_evidence_reuse_never_reuses_reply_or_skips_review(tmp_path, monkeypatch):
    provider = SimulatedGroq()
    monkeypatch.setattr(cli, "GroqProvider", lambda path: provider)

    def run(**kwargs):
        provider.calls.clear()
        data, directory = cli.run_and_export(
            "groq", tmp_path, consultation=consultation_request(**kwargs))
        verify_reports(directory)
        return data, [role for role, _ in provider.calls]

    original, _ = run()
    second, calls = run()
    assert calls == ["consultation", "check_wording"]
    assert second["api_usage"]["cached_evidence"] == 20
    assert second["audit"]["scorecard"]["response"] == original["audit"]["scorecard"]["response"]
    _, calls = run(role="Psychiatrist")
    assert calls[0] == "clinical_review"
    _, calls = run(service_profile="sample")
    assert calls[0] == "clinical_review"
    provider.model = provider.active_model = "other-writer"
    _, calls = run()
    assert calls[0] == "clinical_review"
    with sqlite3.connect(tmp_path / "runs.sqlite3") as db:
        db.execute("UPDATE evidence_receipts SET checked = 0")
    _, calls = run()
    assert calls[0] == "clinical_review"


def test_incomplete_evidence_never_populates_cache(tmp_path):
    def incomplete(role, data):
        if role == "clinical_review":
            data["decisions"][0]["verdict"] = "incomplete"

    provider = SimulatedGroq(incomplete)
    provider.evidence_cache = EvidenceCache(tmp_path / "cache.sqlite3")
    for _ in range(2):
        provider.calls.clear()
        build_clinical(provider, consultation_request())
        assert provider.calls[0][0] == "clinical_review"


def test_usage_separates_unknown_counts_from_zero_and_preserves_retry_history():
    model = "openai/gpt-oss-20b"
    usage = Usage()
    with usage.request("consultation", model, False) as call:
        call["status"] = "rate_limited"
    with usage.request("consultation", model, True) as call:
        call.update(status="received", **counts(model, {"prompt_tokens": 100, "completion_tokens": 10}))
    summary = usage.summary()
    assert summary["total_tokens"] == 110 and summary["estimated_usd"] == 0.0000206
    assert summary["unmetered"] == summary["retries"] == 1
    assert summary["requests"] == 2 and Usage(summary).summary() == summary
    assert counts(model, None)["total_tokens"] is None
    assert counts(model, {"total_tokens": 0})["estimated_usd"] is None
