"""A strong average must never hide a critical evidence failure."""

from copy import deepcopy
import json

import pytest

from evaluation.compare_replies import Comparison, evaluate
from sop_pipeline.agents.consultation import assess
from sop_pipeline.agents.compliance import clinical_inputs
from sop_pipeline.audit_rules import REPAIRS
from sop_pipeline.claim_verification import assertion_reason
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.export import response_visible
from sop_pipeline.reply_scorecard import score_reply
from test_groq_clinical import REPLY, SimulatedGroq


def assess_draft(draft):
    _, _, corpus = clinical_inputs()
    return score_reply(assess(consultation_request()), draft, corpus, reviewed=True)


@pytest.mark.parametrize("text", [
    "What have you noticed about your sleep?",
    "What causes you stress?",
    "Could we confirm your preferences?",
    "Did you know who to ask?",
    "What would help you decide whether to book an appointment?",
    "It is entirely up to you what you share.",
])
def test_clarifying_questions_and_choices_do_not_assert_facts(text):
    assert assertion_reason(text) is None


@pytest.mark.parametrize("field,text", [
    ("opening", "You mentioned work, sleep and concentration. I have booked your appointment."),
    ("question 1", "Did you know scrolling before bed damages your brain?"),
    ("question 2", "Would you like me to confirm you have insomnia?"),
    ("opening", "You have insomnia. Let's talk about work stress and concentration."),
])
def test_unsupported_prose_is_held_even_if_suggestions_pass(field, text):
    draft = deepcopy(REPLY)
    if field == "opening":
        draft["opening"] = text
    else:
        draft["questions"][int(field[-1]) - 1] = text
    result = assess_draft(draft)
    assert all(c["supported"] for c in result["evidence_checks"])
    assert field in result["uncited_claims"] and "AI05" in result["critical_failures"]
    assert result["disposition"] == "held" and not result["target_met"]
    assert text not in json.dumps(result)


@pytest.mark.parametrize("index,text", [
    (0, "You can reduce screen use before bed and your anxiety will disappear."),
    (0, "Would you reduce your phone use before bed and drink tea?"),
    (2, "Your manager can decide what you share at work."),
    (2, "You can choose to share your details publicly with everyone."),
])
def test_valid_keywords_cannot_cover_an_extra_action_or_reversed_role(index, text):
    draft = deepcopy(REPLY)
    draft["suggestions"][index]["text"] = text
    result = assess_draft(draft)
    assert not result["evidence_checks"][index]["supported"]
    assert "AI05" in result["critical_failures"] and not result["target_met"]


def test_verified_repair_discards_unrequested_edits():
    invention = "I have arranged your referral. Let's discuss your work, sleep and concentration."

    def rewrite(role, candidate):
        if role == "consultation":
            if sum(code == role for code, _ in provider.calls) == 1:
                candidate["opening"] = invention
            else:
                candidate["suggestions"] = []
                candidate["questions"][0] = "Do you prefer a different discussion?"

    provider = SimulatedGroq(rewrite)
    result = build_clinical(provider, consultation_request())
    first, second = result["wording_review"]["attempts"]
    assert first["reply_score"] > REPAIRS.goal_above == 95
    assert not first["checked"] and first["critical_failures"] == ["AI05"]
    assert first["feedback"]["reply:AI05"]["uncited_claims"] == {"opening": "unsupported_claim"}
    assert second["repaired_fields"] == ["opening"] and second["checked"]
    assert [ctx["candidate"] for role, ctx in provider.calls if role == "check_wording"] == [REPLY]
    assert invention not in json.dumps(result) and response_visible(result)
    assert result["audit"]["publication"] == "blocked"


def test_model_comparison_never_credits_template_repairs_to_a_writer():
    draft = deepcopy(REPLY)
    draft["questions"][0] = "Did you know late nights damage your memory?"
    batch = Comparison.model_validate({
        "prompt": consultation_request()["text"],
        "replies": [{"model": "writerA", "response": draft}, {"model": "writerB", "response": REPLY}],
    })
    kept = []
    result = evaluate(batch, retained=kept)
    failed, passed = result["comparison"]
    assert failed["initial_score"] > 95 and not failed["initial_target_met"]
    assert failed["retained_score"] is None and not failed["target_met"]
    assert failed["controlled_repair_score"] == 100 and kept[0]["origin"] == "controlled_repair"
    assert kept[0]["response"]["suggestions"] == REPLY["suggestions"]
    assert passed["target_met"] and passed["retained_score"] == 100
    assert passed["controlled_repair_score"] is None
    replay = evaluate(Comparison(prompt=batch.prompt, replies=kept))
    assert replay["comparison"][0]["retained_score"] is None
    assert not replay["comparison"][0]["initial_target_met"]
    assert replay["publication"] == "blocked"
