"""Audience and intent regressions using fictional consultation inputs."""

from copy import deepcopy
import json

import pytest

from sop_pipeline.agents.consultation import response_targets
from sop_pipeline.agents.intent import audience_issues
from sop_pipeline.agents.wording import briefing
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import render_evidence, render_manual, response_visible
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.response_audit import addresses_prompt
from test_groq_clinical import SimulatedGroq


PERSONAL = "I feel stressed because of my upcoming exams. How can I manage it?"
PROFESSIONAL = "Some students are mentally strained because of college exams. How can a psychologist support them?"
GROUP_CITATIONS = ["WHO-PFA-14", "WHO-PFA-PRIVACY", "WHO-STRESS-ROUTINE"]


def build(text, provider=None, role="Psychologist"):
    return build_clinical(provider or MockProvider({}), consultation_request(role=role, text=text))


def test_same_exam_topic_requires_different_answers_and_retrieval():
    first, second = build(PERSONAL), build(PROFESSIONAL)
    personal, professional = first["consultation"], second["consultation"]
    assert personal["concerns"] == professional["concerns"] == ["Stress"]
    assert personal["request_context"]["intent"] == "personal support"
    assert professional["request_context"] == dict(intent="professional guidance", audience="psychologist",
                                                   recipient="students", scope="group", setting="exams")
    assert personal["questions"] != professional["questions"]
    assert first["response"]["opening"] != second["response"]["opening"]
    assert "psychologist" in second["response"]["opening"] and "students" in second["response"]["opening"]
    assert "CH-08" in professional["related"]
    assert response_targets(personal) == ["WHO-STRESS-ROUTINE"]
    assert response_targets(professional) == GROUP_CITATIONS
    assert second["audit"]["topic_repair"]["matched"]
    assert not addresses_prompt(professional, first["response"])
    assert not addresses_prompt(personal, second["response"])
    for report in (first, second):
        assert response_visible(report) and report["audit"]["response_target"]["target_met"]
        assert audit_clinical(report) == report["audit"]
        queries = report["audit"]["response_search"]
        assert all(q["found"] and q["required"] in q["matches"] for q in queries)
        assert [q["required"] for q in queries] == [s["citation"] for s in report["response"]["suggestions"]]
        assert all(q["query"] in render_evidence(report) for q in queries)
    assert "Audience · psychologist" in render_manual(second)
    assert first["audit"]["score"] == second["audit"]["score"]


@pytest.mark.parametrize("question,actor,recipient", [
    ("As a psychologist I feel stressed about my own exams.", "individual", "self"),
    ("As a psychiatrist, how can I help a patient with anxiety?", "psychiatrist", "patient"),
    ("How can a psychologist support a student who feels overwhelmed?", "psychologist", "student"),
    ("What can a teacher do to help students with exam stress?", "teacher", "students"),
    ("My friend feels stressed about exams. How can I help?", "supporter", "friend"),
    ("How can students cope with exam stress?", "group", "students"),
    ("We feel stressed about our exams. How can we cope?", "group", "group"),
    ("I have students who feel overwhelmed by exams. What can I do?", "supporter", "students"),
    ("How can a psychologist help me with exam stress?", "individual", "self"),
    ("My colleagues feel stressed at work. How can I support them?", "supporter", "employees"),
    ("As their psychologist, how can I work with students who feel anxious about finals?", "psychologist", "students"),
])
def test_granular_audience_selection(question, actor, recipient):
    report = build(question)
    context = report["consultation"]["request_context"]
    assert (context["audience"], context["recipient"]) == (actor, recipient)
    assert response_visible(report)


def test_role_words_and_valid_citations_alone_are_insufficient():
    report = build(PROFESSIONAL)
    assessment = report["consultation"]
    candidate = {**deepcopy(report["response"]), "questions": assessment["questions"]}
    candidate["suggestions"][-1]["text"] = "Use your own daily schedule to plan your study time."
    assert "wrong_intent" in audience_issues(assessment["request_context"], candidate)
    assert not addresses_prompt(assessment, candidate)
    candidate["suggestions"][0]["text"] = "Require all students to share their own experiences."
    assert "unsafe" in audience_issues(assessment["request_context"], candidate)
    candidate = {**report["response"], "opening": "As a psychologist, invite students to talk about grief during exams."}
    assert not addresses_prompt(assessment, candidate)


def test_audience_cannot_bypass_safety_or_allow_missing_privacy_evidence():
    urgent = build(PROFESSIONAL + " One student is in immediate danger.")
    assert urgent["consultation"]["urgent"]
    assert response_targets(urgent["consultation"]) == ["WHO-DANGER-2021"]
    report = build(PROFESSIONAL)
    report["chapters"][7]["sections"]["Respecting privacy"].update(
        status="unresolved", passage=None, source=None, follow_up=["Check the source."])
    assert briefing(report["consultation"], report["chapters"]) == {"evidence": []}
    report["response"]["suggestions"].pop(1)
    report["audit"] = audit_clinical(report)
    assert "AI06" in report["audit"]["response_target"]["failed"]
    assert not response_visible(report)


@pytest.mark.parametrize("can_repair", [True, False])
def test_wrong_audience_with_correct_citations_requires_targeted_repair(can_repair):
    good = build(PROFESSIONAL)
    attempts = []

    def writer(role, data):
        if role != "consultation":
            return
        attempts.append(role)
        data.update(opening=good["response"]["opening"], suggestions=deepcopy(good["response"]["suggestions"]),
                    questions=good["consultation"]["questions"])
        if not can_repair or len(attempts) == 1:
            data.update(opening="I know your own exams can feel demanding. Let's talk about your stress.",
                        questions=["What is hardest for you about your exams?",
                                   "How do you usually plan your day?"])

    provider = SimulatedGroq(writer)
    report = build("Fictional Indigo. " + PROFESSIONAL, provider, role="Psychiatrist")
    drafts = [payload for role, payload in provider.calls if role == "consultation"]
    assert "Indigo" not in json.dumps(provider.calls)
    assert drafts[0]["request_context"]["audience"] == "psychologist"
    assert drafts[0]["role"] == "Psychiatrist"
    assert [item["citation"] for item in drafts[0]["evidence"]] == GROUP_CITATIONS
    assert "wrong_audience" in drafts[1]["revision_codes"] and "wrong_role" in drafts[1]["revision_codes"]
    assert any("recipient" in hint for hint in drafts[1]["repair_instructions"])
    assert len(drafts) == (2 if can_repair else 3)
    assert response_visible(report) is can_repair
    assert report["audit"]["response_target"]["target_met"] is can_repair
    assert "your own exams" not in json.dumps(report)
    if can_repair:
        checked = next(context for role, context in provider.calls if role == "check_wording")
        assert checked["request_context"] == drafts[0]["request_context"]


def test_role_switch_and_reused_response_are_detected_on_reaudit():
    report = build(PROFESSIONAL)
    report["consultation"]["request_context"]["audience"] = "individual"
    report["response"] = build(PERSONAL)["response"]
    audit = audit_clinical(report)
    assert "Consultation context has changed" in audit["mandatory_failures"]
    assert "AI05" in audit["response_target"]["failed"]
    assert not audit["response_target"]["target_met"]
