"""Case coverage is separate from response quality and operational readiness."""

from copy import deepcopy

import pytest

from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical, summarize
from sop_pipeline.export import render_evidence, render_manual, response_visible
from sop_pipeline.providers.mock import MockProvider
from test_groq_clinical import SimulatedGroq


WORK = "Work has been overwhelming for three weeks. I lie awake scrolling on my phone and I struggle to focus the next day."
GROUP = "Some students are mentally strained because of college exams. How can a psychologist support them?"


def review(text, *, profile="international", provider=None):
    return build_clinical(provider or MockProvider({}), consultation_request(text=text, service_profile=profile))


@pytest.mark.parametrize("live_contract", [False, True])
def test_work_case_plan_verifies_each_addition_without_changing_service(live_contract):
    provider = SimulatedGroq() if live_contract else None
    result = review(WORK, provider=provider)
    audit = result["audit"]
    context = audit["context"]
    assert context["chapters"] == ["CH-03", "CH-04", "CH-10"]
    assert context["score"] > context["goal_above"] == 91 and context["target_met"]
    assert context["covered"] == context["required"] == 5 and not context["missing"]
    assert context["initial_score"] == round(context["chapter_score"] * 3 / 5, 2)
    steps = {s["citation"]: s for s in context["steps"]}
    assert "focus" in steps["WHO-INT-PERSPECTIVE"]["question"]
    assert "workday" in steps["WHO-STRESS-ROUTINE"]["question"]
    assert steps["WHO-INT-FOLLOWUP"]["action"] == result["international_guidance"][
        "CH-10/Follow-up ownership"]["passage"]["procedure"]["action"]
    previous = context["initial_score"]
    for change in context["rounds"]:
        assert change["before"] == previous < change["after"]
        assert all(steps[pid]["origin"] == "manual" for pid in change["added"])
        previous = change["after"]
    selected = [d for d in audit["international"]["details"] if d["chapter"] in context["chapters"]]
    assert previous == context["score"] == summarize(selected)[1]
    assert audit["score"] < 91 and audit["publication"] == "blocked"
    assert audit["response_target"]["target_met"] and audit_clinical(result) == audit
    assert "Case SOP" in render_manual(result) and "WHO-INT-FOLLOWUP" in render_evidence(result)
    if provider:
        assert [role for role, _ in provider.calls] == ["clinical_review", "consultation", "check_wording"]


def test_different_cases_and_policy_profiles_have_independent_grades():
    work = review(WORK)["audit"]
    group = review(GROUP)["audit"]
    training = review(GROUP, profile="training")["audit"]
    assert group["context"]["chapters"] == ["CH-01", "CH-03", "CH-04", "CH-08", "CH-10"]
    assert group["context"]["score"] != work["context"]["score"]
    assert work["score"] == group["score"] < training["score"]
    assert training["context"] == group["context"]
    assert training["publication"] == group["publication"] == "blocked"
    assert "WHO-PFA-PRIVACY" in {s["citation"] for s in group["context"]["steps"]}


def test_missing_case_evidence_cannot_be_recovered_from_local_policy_or_previous_score():
    result = review(WORK, profile="training")
    del result["international_guidance"]["CH-10/Follow-up ownership"]
    result["audit"]["context"]["score"] = 100
    fresh = audit_clinical(result)
    assert "CH-10" in fresh["context"]["chapters"]
    assert fresh["context"]["missing"] == ["WHO-INT-FOLLOWUP"]
    assert fresh["context"]["covered"] == 4 and fresh["context"]["score"] < 91
    assert not fresh["context"]["target_met"] and fresh["publication"] == "blocked"
    assert fresh["response_target"]["target_met"]


def test_case_scope_escalation_unknown_and_handover():
    unknown = review("Who won the cricket match?")["audit"]["context"]
    assert unknown["score"] is None and not unknown["target_met"] and not unknown["rounds"]
    emergency = review("I am stressed and in immediate danger.")["audit"]["context"]
    assert emergency["steps"][0]["citation"] == "WHO-DANGER-2021"
    assert emergency["chapters"] == ["CH-04", "CH-05", "CH-07"]
    assert all(s["question"] is None for s in emergency["steps"])
    transfer = review("How should a clinician confirm a shift handover?")["audit"]["context"]
    assert "WHO-MH-EXCHANGE" in {step["citation"] for step in transfer["steps"]}
    assert "CH-08" in transfer["chapters"] and "CH-03" not in transfer["chapters"]
    assert transfer["limitations"]


@pytest.mark.parametrize("repairable", [True, False])
def test_incomplete_work_answer_is_repaired_or_held(repairable):
    def fault(role, answer):
        if role == "consultation" and (not repairable or sum(r == role for r, _ in provider.calls) == 1):
            answer["opening"] = "It sounds as if your sleep and work routine are on your mind."

    provider = SimulatedGroq(fault)
    result = review(WORK, provider=provider)
    assert result["wording_review"]["attempts"][0]["issues"] == ["AI05"]
    first = result["wording_review"]["attempts"][0]
    feedback = first["feedback"]["AI05"]
    assert first["score"] > 95  # A high average must not hide a missed topic.
    assert (feedback["expected_score"], feedback["actual_score"], feedback["gap"]) == (10, 7, 3)
    assert "daytime concentration" in feedback["reason"]
    retries = [data for role, data in provider.calls if role == "consultation"]
    assert retries[1]["parameter_feedback"] == first["feedback"]
    assert WORK not in str(first["feedback"])
    score = result["audit"]["parameter_scores"]["response_parameters"]["AI05"]
    assert score["initial_score"] == 7 and score["initial_gap"] == 3
    assert score["initial_reason"] == feedback["reason"]
    assert score["re_evaluated_score"] == (10 if repairable else None)
    assert score["gap"] == (0 if repairable else None)
    assert score["corrective_action"]
    assert result["audit"]["context"]["target_met"] is repairable
    assert response_visible(result) is repairable
    if not repairable:
        assert result["audit"]["context"]["score"] is None
        assert "Discussion prompt ·" not in render_manual(result)


def test_context_rechecks_eligibility_independently_from_edited_case_metadata():
    result = review(WORK)
    edited = deepcopy(result)
    edited["consultation"]["related"] = ["CH-03"]
    audit = audit_clinical(edited)
    assert audit["context"]["chapters"] == result["audit"]["context"]["chapters"]
    assert not audit["context"]["target_met"]
    assert audit["publication"] == "blocked"
