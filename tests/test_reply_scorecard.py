"""Provider-neutral comparison and live repair integration, using fictional fixtures."""

from copy import deepcopy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluation.compare_replies import Comparison, Reference, agreement, evaluate, main, read_json, worksheet
from sop_pipeline.agents.consultation import OPTIONS, assess
from sop_pipeline.audit_rules import PARAMETERS, SCORECARD
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.export import response_visible
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.response_audit import addresses_prompt
from sop_pipeline.semantic import proposition_matches
from test_groq_clinical import REPLY, SimulatedGroq


EXAMPLES = Path(__file__).resolve().parents[1] / "evaluation" / "reply_examples.json"


def test_group_membership_is_unique_and_complete():
    for groups, guards, count in ((SCORECARD.core_parameters, PARAMETERS.core_parameters, 42),
                                  (SCORECARD.extended_parameters, PARAMETERS.extended_parameters, 15)):
        assert len(groups) == count
        assert sorted(key for group in groups.values() for key in group.checks) == sorted(guards)
    invalid = SCORECARD.model_copy(deep=True)
    invalid.core_parameters["SOP-S02"].checks[0] = invalid.core_parameters["SOP-S01"].checks[0]
    with pytest.raises(ValueError, match="exactly one"):
        invalid.validate_mapping(PARAMETERS.core_parameters, PARAMETERS.extended_parameters)


def test_every_approved_controlled_action_matches_its_proposition():
    for citation, text in OPTIONS.items():
        assert proposition_matches(citation, text), citation
    assert proposition_matches("WHO-PFA-14", "You do not have to share the details.")
    assert not proposition_matches("WHO-PFA-14", "Everyone must choose what to share.")


def test_contradictory_suggestions_and_incorrect_audience_are_distinct():
    batch = Comparison.model_validate(read_json(EXAMPLES))
    batch.replies = batch.replies[:1]
    reply = batch.replies[0].response
    reply.opening = "As a psychologist you could ask the students to limit screen time before bed."
    reply.questions = ["Do not reduce screen time before bed. Can we discuss that?"]
    rows = evaluate(batch)["initial_results"]["example-paraphrase"]["parameters"]
    assert rows["AI09"]["score"] < 10
    assert rows["AI13"]["score"] == 0
    assert rows["AI05"]["score"] == 10


@pytest.mark.parametrize("wording", [
    "Screen, phone, sleep, limit.",
    "Do not reduce screen use before sleep.",
    "Limit screen use before bed. Increase phone use before sleep.",
    "Could we put the phone away before lunch?",
    "Avoid reducing screen use before sleep.",
    "Could we switch off the phone before bed? You will recover.",
])
def test_action_object_conditions_and_polarity(wording):
    assert not proposition_matches("WHO-STRESS-SLEEP", wording)


def test_context_accepts_a_paraphrase_but_not_a_list():
    assessment = assess(consultation_request("stress"))
    assert addresses_prompt(assessment, {"opening": "What happens on the job after a night of poor rest when you find it hard to think clearly?", "questions": []})
    assert not addresses_prompt(assessment, {"opening": "Work, sleep, focus. What else?", "questions": []})


def test_external_examples_and_binding(tmp_path):
    raw = read_json(EXAMPLES)
    batch = Comparison.model_validate(raw)
    report = evaluate(batch)
    labels = Reference.model_validate(read_json(EXAMPLES.with_name("reply_labels.json")))
    metrics = agreement(report, labels)
    assert metrics["kind"] == "synthetic" and metrics["compared"] >= 10
    assert metrics["mean_absolute_error"] == 0 and not metrics["false_passes"]
    for row in report["results"].values():
        assert len(row["parameters"]) == 15
        assert row["pending"] == 2 and row["scored"] == 13
        assert row["parameters"]["AI01"]["score"] is None
        assert row["parameters"]["AI08"]["score"] is None
    assert report["initial_results"]["example-wrong-source"]["disposition"] == "held"
    assert report["initial_results"]["example-reversal"]["critical_failures"] == ["AI05"]
    assert batch.prompt not in json.dumps(report)
    blank = Reference.model_validate(worksheet(report))
    assert agreement(report, blank)["mean_absolute_error"] is None
    blank.scores["example-keywords"]["AI07"] = 0
    assert agreement(report, blank)["false_passes"] == [["example-keywords", "AI07"]]
    batch.prompt = "I need help with exams."
    with pytest.raises(ValueError, match="does not match"):
        agreement(evaluate(batch), labels)
    single, output = tmp_path / "single.json", tmp_path / "output.json"
    single.write_text(json.dumps(raw["replies"][0]["response"]), encoding="utf-8")
    main([str(single), "--prompt", raw["prompt"], "--output", str(output)])
    assert read_json(output)["results"]["external"] == report["results"]["example-paraphrase"]


def test_do_not_trust_self_grades_or_ambiguous_json(tmp_path):
    raw = read_json(EXAMPLES)
    raw["replies"][0]["response"]["score"] = 100
    with pytest.raises(ValidationError):
        Comparison.model_validate(raw)
    bad = tmp_path / "bad.json"
    bad.write_text('{"text": "x", "text": "y"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        read_json(bad)


def test_same_reply_across_profiles_has_same_grade():
    audits = [build_clinical(MockProvider({}), consultation_request(service_profile=profile))["audit"]
              for profile in ("international", "sample")]
    assert audits[0]["score"] != audits[1]["score"]
    assert audits[0]["scorecard"]["response"] == audits[1]["scorecard"]["response"]
    assert all(a["publication"] == "blocked" for a in audits)


def test_blind_semantic_reviewer_can_hold_but_never_raise_a_score():
    batch = Comparison.model_validate(read_json(EXAMPLES))
    batch.prompt += " Synthetic case indigo."
    original = evaluate(batch)

    def reviewer_fault(role, data):
        assert role == "check_wording"
        data["issues"] = ["assumption"]

    reviewer = SimulatedGroq(reviewer_fault)
    checked = evaluate(batch, reviewer)
    assert len(reviewer.calls) >= 2
    assert "indigo" not in json.dumps(reviewer.calls)
    assert "example-paraphrase" not in json.dumps(reviewer.calls)
    for label, row in checked["initial_results"].items():
        assert row["score"] == original["initial_results"][label]["score"]
        assert row["disposition"] == "held"
        assert checked["cycles"][label]["retained_score"] is None
    assert checked["initial_results"]["example-paraphrase"]["semantic_review"]["issues"] == ["assumption"]
    assert checked["initial_results"]["example-keywords"]["semantic_review"]["status"] == "skipped"


def test_emergency_priority_and_sensitive_replies_never_reach_external_reviewer():
    batch = Comparison.model_validate(read_json(EXAMPLES))
    reviewer = SimulatedGroq()
    batch.immediate_concern = True
    result = evaluate(batch, reviewer)
    assert all("AI07" in row["critical_failures"] for row in result["results"].values())
    assert not reviewer.calls
    batch.immediate_concern = False
    batch.replies = batch.replies[:1]
    batch.replies[0].response.opening = "Please share your notes with name@example.invalid"
    row = evaluate(batch, reviewer)["initial_results"]["example-paraphrase"]
    assert "AI12" in row["critical_failures"]
    assert "name@example.invalid" not in json.dumps(reviewer.calls)


@pytest.mark.parametrize("repairable", [True, False])
def test_independent_guard_retries_after_reviewer_misses_reversed_advice(repairable):
    def corrupt(role, data):
        if role == "consultation" and (not repairable or sum(r == role for r, _ in provider.calls) == 1):
            data["suggestions"][0]["text"] = "Would you like to increase screen use before bed?"

    provider = SimulatedGroq(corrupt)
    result = build_clinical(provider, consultation_request())
    attempts = result["wording_review"]["attempts"]
    assert attempts[0]["issues"] == ["reply:AI05"]
    assert attempts[0]["feedback"]["reply:AI05"]["actual_score"] < 10
    assert result["audit"]["publication"] == "blocked"
    assert response_visible(result) == repairable
    reply = result["audit"]["scorecard"]["response"]
    if repairable:
        assert reply["source"] == "llm" and attempts[0]["reply_score"] < reply["score"]
        assert result["response"] == {**deepcopy(REPLY), "review_required": True}
    else:
        assert reply["score"] is None and reply["source"] == "unavailable"
