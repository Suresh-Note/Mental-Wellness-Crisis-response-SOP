"""Check the response target independently of both manual scores and provider self-review."""

from copy import deepcopy

import pytest

from sop_pipeline import cli
from sop_pipeline.agents.consultation import assess, needs_safety_notice, response_targets
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import response_visible
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.response_audit import response_target
from test_groq_clinical import SimulatedGroq


def test_cli_custom_prompt_and_validation(tmp_path, capsys):
    args = ["--provider", "mock", "--output", str(tmp_path), "--prompt"]
    cli.main([*args, "How can I find a therapist?"])
    assert "Provisional response checks 100/100" in capsys.readouterr().out
    report, = tmp_path.glob("clinical-manual-*/sop_manual.md")
    assert "WHO-SUICIDE-2026" in report.read_text(encoding="utf-8").split("## CH-01")[0]
    with pytest.raises(SystemExit) as error:
        cli.main([*args, "Contact test@example.org"])
    assert error.value.code == 2
    assert "test@example.org" not in capsys.readouterr().err


@pytest.mark.parametrize("text,expected", [
    ("I need a handover before my shift changes.", ["WHO-SHIFT-READBACK", "WHO-SHIFT-ROLE"]),
    ("I declined a referral. Can I return later?", ["WHO-PFA-RETURN"]),
    ("I am trying to find a therapist.", ["WHO-SUICIDE-2026"]),
    ("When can we check in after discharge?", ["WHO-CHECK-IN"]),
    ("I keep waking up.", ["WHO-STRESS-SLEEP"]),
    ("How do I correct a mistake in my therapy notes?",
     ["WHO-RIGHTS-CORRECTION", "WHO-MH-ACCESS", "WHO-PFA-PRIVACY"]),
    ("I feel burned out at work.", ["WHO-STRESS-ROUTINE"]),
    ("My father died and I miss him.", ["WHO-PFA-14"]),
    ("Can I have an interpreter?", ["WHO-RIGHTS-FORMATS"]),
    ("What are my role boundaries?", ["WHO-PFA-LIMITS"]),
    ("I need support with my antidepressant dosage.", []),
    ("I can't keep myself safe and I can't sleep.", ["WHO-DANGER-2021"]),
])
def test_custom_input_uses_required_sources(text, expected):
    result = build_clinical(MockProvider({}), consultation_request(text=text))
    target = result["audit"]["response_target"]
    assert response_visible(result) and target["target_met"] and target["score"] > 93
    assert target["pending"] == 3 and target["scored"] == 17
    assert [s["citation"] for s in result["response"]["suggestions"]] == expected
    assert result["audit"]["publication"] == "blocked"
    assert not result["audit"]["verification"]["target_met"]


def test_unrelated_question_is_withheld():
    result = build_clinical(MockProvider({}), consultation_request(text="Why is my database down?"))
    assert not response_visible(result)
    assert not result["audit"]["response_target"]["target_met"]


def test_confidentiality_question_is_not_a_retention_request():
    result = build_clinical(MockProvider({}), consultation_request(text="Can you keep this confidential?"))
    assert "retention" not in result["response"]["opening"]
    assert result["response"]["suggestions"][0]["citation"] == "WHO-PFA-PRIVACY"


@pytest.mark.parametrize("text", [
    "I have thoughts of hurting myself and I find it hard to sleep.",
    "A patient has been thinking of harming herself.",
    "I'm worried my friend doesn't want to live.",
    "My thoughts are racing and I can't keep myself safe.",
    "I am thinking of\n taking my own life.",
])
def test_immediate_concern_overrides_routine_routes(text):
    assert needs_safety_notice(text)
    assessment = assess(consultation_request(text=text))
    assert not assessment["questions"]
    assert response_targets(assessment) == ["WHO-DANGER-2021"]


def test_missing_required_evidence_cannot_be_replaced_by_a_generic_citation():
    result = build_clinical(MockProvider({}), consultation_request(text="I am struggling to sleep and focus."))
    section = result["chapters"][2]["sections"]["Sleep and stress"]
    section.update(status="unresolved", passage=None, source=None, follow_up=["Check the missing source."])
    result["response"]["suggestions"] = [s for s in result["response"]["suggestions"]
                                           if s["citation"] != "WHO-STRESS-SLEEP"]
    result["audit"] = audit_clinical(result)
    assert "AI06" in result["audit"]["response_target"]["failed"]
    incomplete = result["audit"]["parameter_scores"]["response_parameters"]["AI06"]
    assert 1 < incomplete["actual_score"] < 10
    assert incomplete["gap"] > 0 and "WHO-STRESS-SLEEP" in incomplete["reason"]
    assert not response_visible(result)


def test_threshold_does_not_ignore_missing_checks_or_blockers():
    result = build_clinical(MockProvider({}), consultation_request())
    rows = deepcopy(result["audit"]["response_checks"])
    assert not response_target(rows, 100)["target_met"]
    assert not response_target(rows[1:], 93)["target_met"]
    assert not response_target(rows, 93, integrity_failures=["CH-03/H01"])["target_met"]
    assert not response_target(rows, 93, approval="rejected")["target_met"]
    rows[0]["status"] = "fail"
    target = response_target(rows, 93)
    assert target["score"] > 93 and not target["target_met"]


@pytest.mark.parametrize("can_repair", [True, False])
def test_independent_audit_repairs_off_topic_draft_before_model_review(can_repair):
    def reply(role, data):
        if role != "consultation":
            return
        corrected = can_repair and sum(name == "consultation" for name, _ in provider.calls) > 1
        data.update(
            opening=("I am sorry for your loss. We can talk about grief at your pace." if corrected
                     else "Thank you for making time to discuss your work schedule."),
            suggestions=[{"citation": "WHO-PFA-14",
                          "text": "You can choose what to share with me and when it feels comfortable."}],
            questions=["What would you most like to discuss with me today?",
                       "Which part of your day would you like us to explore together?"],
        )

    provider = SimulatedGroq(reply)
    result = build_clinical(provider, consultation_request(text="I have been grieving."))
    trace = result["wording_review"]
    assert not trace["attempts"][0]["checked"] and trace["attempts"][0]["issues"] == ["AI05"]
    assert trace["attempts"][0]["skipped_review"] == "local_checks"
    assert sum(role == "check_wording" for role, _ in provider.calls) == int(can_repair)
    assert trace["attempts"][0]["score"] > 93
    assert trace["attempts"][0]["parameter_scores"]["AI05"] == 1
    assert trace["attempts"][0]["parameter_scores"]["AI02"] is None
    scores = result["audit"]["parameter_scores"]
    if can_repair:
        assert trace["attempts"][-1]["parameter_scores"]["AI05"] == 10
        assert scores["response_source"] == "llm"
        assert scores["writer_model"] == trace["attempts"][-1]["writer"]
        assert scores["llm_score_out_of_10"] == 10
    else:
        assert scores["llm_score_out_of_10"] is None
        assert scores["response_parameters"]["AI05"]["status"] == "not_evaluated"
    assert len(trace["attempts"]) == (2 if can_repair else 3)
    drafts = [payload for name, payload in provider.calls if name == "consultation"]
    assert drafts[1]["repair_instructions"]
    assert result["audit"]["response_target"]["target_met"] is can_repair
    assert response_visible(result) is can_repair
    assert "your work schedule" not in str(result)
    assert trace["status"] == ("checked" if can_repair else "withheld")
