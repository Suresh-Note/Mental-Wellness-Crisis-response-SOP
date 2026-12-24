"""Question routing, scope boundaries and evidence integrity for staff procedures."""

from copy import deepcopy
import json

import pytest

from sop_pipeline import service_policies
from sop_pipeline.agents.consultation import assess
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import render_evidence, render_manual, response_visible
from sop_pipeline.policy_guidance import TOPICS
from sop_pipeline.policy_routing import policy_intents
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.workflow import read
from test_groq_clinical import SimulatedGroq


@pytest.mark.parametrize("question,expected", [
    ("Our on-call clinician is unavailable tonight. Who covers?", ["01"]),
    ("A client missed an agreed check-in. What happens next?", ["02", "13"]),
    ("Which emergency contact should the team verify?", ["03"]),
    ("There is immediate danger during a transfer. Can a referral wait?", ["03", "04"]),
    ("What happens when a person reports physical symptoms?", ["05"]),
    ("How should I run the initial assessment?", ["06"]),
    ("Can someone withdraw consent to share information?", ["07"]),
    ("I am withdrawing from friends and feel isolated.", ["06", "13"]),
    ("How should we transfer the clinical records securely?", ["08"]),
    ("What are the limits of our scope of practice?", ["09"]),
    ("Who accepts the handover at a change of shift?", ["10"]),
    ("What if the specialist referral is declined?", ["11"]),
    ("How should I coordinate discharge and follow-up?", ["12", "13"]),
    ("How should I arrange the next appointment?", ["13"]),
    ("How do we check staff competencies?", ["14"]),
    ("Who approves the new SOP version?", ["15"]),
    ("Can a relative read my consultation notes?", ["07", "08"]),
    ("What is the price of a car?", []),
    ("How do I transfer money and share a receipt?", []),
])
def test_question_selects_tasks(question, expected):
    assessment = assess(consultation_request(text=question))
    assert list(policy_intents(assessment)) == ["POL-" + item for item in expected]


def run(case="stress", profile="sample", provider=None):
    return build_clinical(provider or MockProvider({}), consultation_request(case, service_profile=profile))


@pytest.mark.parametrize("profile", ["sample", "training"])
def test_each_checklist_reconstructs_the_reviewed_clause_and_is_cited(profile, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run("privacy", profile)
    audit = result["audit"]
    guide = audit["policy_guidance"]
    assert set(guide["workflows"]) == set(TOPICS.values()) == set(audit["service"]["verified"])
    assert [m["id"] for m in guide["matches"]] == ["POL-07", "POL-08"]
    for chapter in result["chapters"]:
        for name, section in chapter["sections"].items():
            topic = chapter["chapter_id"] + "/" + name
            if topic in guide["workflows"]:
                flow = service_policies.PolicyWorkflow.model_validate(guide["workflows"][topic])
                assert flow.text() == section["passage"]["excerpt"]
                assert flow.complete_when in render_manual(result)
    for item in guide["matches"]:
        assert item["scope"] == profile and item["version"] == "2.0"
        assert item["citation"] in render_evidence(result)
    assert audit["publication"] == "blocked"


def test_local_drafts_never_supply_instructions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    service_policies.initialise_policies()
    result = run(profile="organisation")
    guide = result["audit"]["policy_guidance"]
    assert guide["workflows"] == {}
    assert [m["id"] for m in guide["matches"]] == ["POL-06", "POL-13"]
    assert all(m["scope"] == "international" for m in guide["matches"])
    assert "Confirm the local procedure" in render_manual(result)
    assert result["audit"]["service"]["open"] == 15
    assert result["audit"]["publication"] == "blocked"


def test_changed_or_absent_evidence_does_not_cross_profiles(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    original = service_policies.sample_workflows

    def edited():
        flows = original()
        flows["POL-06"].steps[0] = "Use a different unverified assessment form."
        return flows

    monkeypatch.setattr(service_policies, "sample_workflows", edited)
    result = run()
    guide = result["audit"]["policy_guidance"]
    assert [m["scope"] for m in guide["matches"]] == ["international", "sample"]
    assert TOPICS["POL-06"] not in guide["workflows"]
    assert "different unverified" not in json.dumps(guide)
    result["international_guidance"].pop(TOPICS["POL-06"])
    first = audit_clinical(result)["policy_guidance"]["matches"][0]
    assert first["scope"] == "unavailable" and "action" not in first


def test_reaudit_rejects_mismatched_section_and_changed_context():
    result = run()
    swapped = deepcopy(result)
    sections = swapped["chapters"][2]["sections"]
    sections["Assessment protocol"] = sections["Physical symptoms"]
    assert "policy_guidance" not in audit_clinical(swapped)
    result["consultation"]["concerns"] = ["Privacy"]
    assert "policy_guidance" not in audit_clinical(result)


def test_live_contract_uses_labels_and_keeps_local_procedures_offline():
    provider = SimulatedGroq()
    result = run(provider=provider)
    guide = result["audit"]["policy_guidance"]
    brief = next(body for role, body in provider.calls if role == "consultation")
    assert brief["discussion_focus"] == [m["reason"] for m in guide["matches"]]
    payload = json.dumps(provider.calls)
    assert "POL-" not in payload and result["consultation"]["text"] not in payload
    assert all(m["action"] not in payload for m in guide["matches"])
    assert response_visible(result)


def test_withheld_model_reply_keeps_verified_staff_checks_separate():
    def fail(role, candidate):
        if role == "consultation":
            candidate["opening"] = "As a psychologist, you can help your patients explore work stress."

    result = run(provider=SimulatedGroq(fail))
    assert not response_visible(result)
    assert result["audit"]["policy_guidance"]["matches"][0]["id"] == "POL-06"
    assert result["audit"]["publication"] == "blocked"


def test_routing_topics_and_draft_catalogue_agree():
    templates = read("config/service_policy_drafts.json")
    assert {row["id"]: topic for topic, row in templates.items()} == TOPICS
    flows = service_policies.sample_workflows()
    for topic, row in templates.items():
        assert flows[row["id"]].text() == row["proposal"]
