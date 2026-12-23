"""Exercise the repair loop with synthetic provider failures and no network."""

from collections import Counter
from copy import deepcopy

import pytest

from sop_pipeline.agents.actions import improve, MAX_ROUNDS
from sop_pipeline.audit_rules import REPAIRS
from sop_pipeline.checkpoint import Checkpoint
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.export import export, verify_reports
from sop_pipeline.providers.mock import MockProvider


class IntermittentProvider:
    def __init__(self, failures):
        self.failures = failures
        self.calls = Counter()

    def decide(self, role, context, schema):
        if role == "review":
            return {"supported": True, "reason": "The selected excerpt supports this action."}
        assert role == "draft"
        title = context["section"]
        self.calls[title] += 1
        if self.calls[title] > 2:
            repair = context["scenario"]["repair"]
            assert "E08" in repair["checks"]
            assert "approved passage" in repair["action"]
            assert "text" not in context["scenario"]
        if self.calls[title] <= self.failures.get(title, 0):
            return {"wrong_key": True}
        return {"citation": context["matches"][0]["id"]}


def test_targeted_rounds_restore_only_failed_sections_and_resume(tmp_path):
    provider = IntermittentProvider({"Sleep and stress": 2, "Shift handover": 3})
    request = consultation_request()
    folder = tmp_path / "job"
    with Checkpoint.open(folder, {"consultation": request}) as job:
        result = build_clinical(provider, request, checkpoint=job)
    review = result["action_review"]
    assert [len(r["actions"]) for r in review["rounds"]] == [3, 1, 2]
    assert all(r["after"] > r["before"] for r in review["rounds"])
    assert review["stop"] == "No automatic repairs available"
    assert len(review["remaining"]) == 15
    assert all(t["reason"] == "local_policy_required" for t in review["remaining"])
    assert provider.calls["Immediate danger"] == 1
    assert provider.calls["Shift handover"] == 4
    assert provider.calls["On-call cover"] == 0
    assert result["retry_count"] == 5
    assert result["response"] == build_clinical(MockProvider({}), request)["response"]
    assert result["audit"]["publication"] == "blocked"
    calls = provider.calls.copy()
    with Checkpoint.open(folder) as job:
        resumed = build_clinical(provider, request, checkpoint=job)
    assert resumed == result
    assert provider.calls == calls
    directory = export(dict(result, provider="test"), tmp_path / "output")
    verify_reports(directory)
    report = (directory / "evidence_report.md").read_text(encoding="utf-8")
    assert "Round 2" in report and "Open actions (15)" in report


def test_no_progress_and_generation_only():
    provider = IntermittentProvider({"Shift handover": 100})
    request = consultation_request()
    result = build_clinical(provider, request)
    assert result["action_review"]["stop"] == "No further progress"
    assert result["action_review"]["stalls"] == 2
    assert provider.calls["Shift handover"] == 5
    assert not result["chapters"][6]["sections"]["Shift handover"]["passage"]
    result = build_clinical(IntermittentProvider({"Shift handover": 100}), request, generate_only=True)
    assert "action_review" not in result and "audit" not in result


def test_evidence_links_are_verified_and_do_not_replace_policy(tmp_path):
    from sop_pipeline.clinical_audit import audit_clinical
    result = build_clinical(MockProvider({}), consultation_request())
    review = result["action_review"]
    assert result["audit"]["score"] > review["initial_score"]
    assert len(result["unresolved_claims"]) == 15
    assert result["chapters"][1]["linked_step"]["citation"] == "WHO-SHIFT-READBACK"
    assert result["chapters"][7]["linked_step"]["citation"] == "WHO-MH-ACCESS"
    directory = export(dict(result, provider="mock"), tmp_path)
    assert "see CH-07 / Shift handover" in (directory / "sop_manual.md").read_text(encoding="utf-8")
    result["chapters"][1]["linked_step"]["action"] = "Unverified change"
    audit = audit_clinical(result)
    assert "CH-02 / unverified linked instruction" in audit["critical_failures"]
    assert audit["score"] < result["audit"]["score"]
    changed = export(dict(result, provider="mock"), tmp_path)
    assert "Unverified change" not in (changed / "sop_manual.md").read_text(encoding="utf-8")


def test_custom_records_question_uses_verified_access_guidance():
    request = consultation_request(text="Who can see my records?")
    result = build_clinical(MockProvider({}), request)
    assert result["consultation"]["concerns"] == ["Privacy"]
    assert result["response"]["suggestions"][0]["citation"] == "WHO-MH-ACCESS"
    assert result["chapters"][8]["sections"]["Record controls"]["status"] == "unresolved"


@pytest.mark.parametrize("delta, rounds", [(-0.01, 1), (0, 1), (0.01, 0)])
def test_goal_requires_more_than_configured_score(delta, rounds):
    result = build_clinical(IntermittentProvider({"Shift handover": 100}), consultation_request())
    result["audit"]["score"] = REPAIRS.goal_above + delta
    # Isolate the numeric boundary with all mandatory checks satisfied.
    result["audit"]["mandatory_failures"] = []

    def assemble(chapters):
        candidate = deepcopy(result)
        candidate["audit"]["score"] = REPAIRS.goal_above + 0.5
        return candidate

    review = improve(result, lambda ch, task, n: ch["sections"][task["section"]], assemble)["action_review"]
    assert review["goal_above"] == REPAIRS.goal_above
    assert len(review["rounds"]) == rounds
    assert review["stop"] == "Score above target"


def test_budget_and_regression():
    provider = IntermittentProvider({"Sleep and stress": 2, "Shift handover": 3, "Role boundaries": 4,
                                     "Shift responsibility": 5, "Social support": 100})
    result = build_clinical(provider, consultation_request())
    assert len(result["action_review"]["rounds"]) == MAX_ROUNDS
    assert MAX_ROUNDS == 5
    assert result["action_review"]["stop"] == "Repair budget reached"
    original = deepcopy(result["audit"])

    def unsafe(chapters):
        candidate = deepcopy(result)
        candidate["audit"]["score"] += 1
        candidate["audit"]["critical_failures"].append("New critical finding")
        return candidate

    retained = improve(result, lambda ch, task, n: ch["sections"][task["section"]], unsafe)
    assert retained["audit"] == original
    assert not retained["action_review"]["rounds"][0]["retained"]
