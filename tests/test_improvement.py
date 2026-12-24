"""Fault injection and contract checks for the clinical improvement workflow."""

from copy import deepcopy
import json

import pytest

from sop_pipeline.agents.actions import improve
from sop_pipeline.agents.verification import target_met
from sop_pipeline.audit_rules import RULES
from sop_pipeline.clinical import assemble_clinical, build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import export, response_visible, verify_reports
from sop_pipeline.extended_audit import rollup
from sop_pipeline.progress import track
from sop_pipeline.providers.mock import MockProvider


@pytest.fixture
def draft():
    return build_clinical(MockProvider({}), consultation_request())


def test_register_and_applied_scores(draft):
    audit = draft["audit"]
    extra = audit["extended"]
    assert len(RULES) == 84 and len(audit["response_checks"]) == 20
    assert len(extra["catalog"]) == 150 and set(RULES) <= set(extra["catalog"])
    assert [(g["size"], g["weight"]) for g in extra["groups"]] == [
        (20, 18), (20, 15), (15, 12), (15, 10), (15, 10), (12, 8),
        (12, 7), (10, 6), (10, 5), (8, 3), (8, 4), (5, 2),
    ]
    applied = {(r["chapter"], r["id"]) for r in extra["details"]}
    assert len(applied) == len(extra["details"]) == extra["applicable"] < extra["maximum"] == 1800
    assert len(extra["chapter_scores"]) == 12
    assert ("CH-04", "U06") not in applied
    assert ("CH-05", "U03") in applied and ("CH-02", "U03") not in applied
    assert sum(r["id"] == "I03" for r in extra["details"]) == 1
    assert sum(g["passed"] + g["failed"] + g["pending"] for g in extra["groups"]) == len(applied)
    assert rollup([{"id": "S01", "points": 2}, {"id": "S02", "points": None}], extra["catalog"])[0] == 50
    assert draft["action_review"]["initial_score"] == 72.18
    assert audit["score"] == 74.35
    assert not target_met(dict(audit, score=99))
    assert audit["verification"]["status"] == "needs_revision"
    assert len(draft["action_review"]["remaining"]) == 15


def test_urgent_safety_notice_is_independently_verified():
    crisis = build_clinical(MockProvider({}), consultation_request("crisis"))
    assert "CH-04/U06" not in crisis["audit"]["mandatory_failures"]
    del crisis["safety_notice"]
    fresh = audit_clinical(crisis)
    assert "CH-04/U06" in fresh["mandatory_failures"]
    assert not response_visible(dict(crisis, audit=fresh))
    assert not fresh["verification"]["mandatory_passed"]


def test_progress_and_saved_ledger(tmp_path):
    events = []
    request = consultation_request(text="A fictional worker feels overwhelmed and cannot sleep after a project.")
    with track(events.append):
        result = build_clinical(MockProvider({}), request)
    assert request["text"] not in json.dumps(events)
    snapshots = [e["snapshot"] for e in events if e["stage"] == "improvement"]
    assert snapshots[0]["iteration"] == 0 and not snapshots[0]["fixes"]
    assert snapshots[-1]["current"] == result["audit"]["score"]
    assert snapshots[-1]["verification"] == result["audit"]["verification"]
    assert snapshots[-1]["failures"] and len(snapshots[-1]["requests"]) == 15
    assert all(change["evidence"]["kind"] == "linked" for change in snapshots[-1]["fixes"])
    history = result["action_review"]
    assert history["rounds"][0]["resolved"] and history["rounds"][0]["verified"]
    assert history["remaining"][0]["priority"] == "safety"
    assert all(not t["retry"] and t["owner"] and t["action"] for t in history["remaining"])
    folder = export(dict(result, provider="mock"), tmp_path / "reports")
    verify_reports(folder)
    text = (folder / "evidence_report.md").read_text(encoding="utf-8")
    assert "150 diagnostic parameters" in text and "Evidence linked" in text and "Before" in text
    assert json.loads((folder / "review_summary.json").read_bytes())["audit"] == result["audit"]


def test_repair_recovers_verified_locator_and_sequence_without_provider(draft):
    original = deepcopy(draft["chapters"])
    chapter = draft["chapters"][3]
    chapter["sections"] = dict(reversed(list(chapter["sections"].items())))
    chapter["sections"]["Immediate danger"]["passage"]["locator"] = "Unverified"
    draft["audit"] = audit_clinical(draft)
    result = improve(draft, lambda *_: pytest.fail("No provider expected"),
                     lambda chapters: assemble_clinical(draft["consultation"], chapters))
    assert result["chapters"] == original
    batch = result["action_review"]["rounds"][0]
    assert batch["after"] > batch["before"]
    assert {task["outcome"] for task in batch["actions"]} == {"reordered", "restored"}


def test_unverified_trace_cannot_be_used_for_a_restoration(draft):
    section = draft["chapters"][3]["sections"]["Immediate danger"]
    section["passage"]["locator"] = "Unverified"
    section["attempts"][-1]["review"]["supported"] = False
    draft["audit"] = audit_clinical(draft)
    assert "CH-04/H06" in draft["audit"]["mandatory_failures"]
    result = improve(draft, None, None)
    assert not result["action_review"]["rounds"]
    assert not result["audit"]["verification"]["target_met"]
    assert any(t["reason"] == "unverified_evidence" and not t["retry"]
               for t in result["action_review"]["remaining"])


def test_reject_lower_score_and_tampered_link(draft):
    link = draft["chapters"][1]["linked_step"]
    link["action"] = "Unverified text"
    first = audit_clinical(draft)
    assert "CH-02/X10" in first["mandatory_failures"]
    assert not response_visible(dict(draft, audit=first))
    link.pop("action")
    assert "CH-02/H15" in audit_clinical(draft)["mandatory_failures"]

    initial = build_clinical(MockProvider({}), consultation_request(), generate_only=True)
    initial.pop("generation_only")
    initial["audit"] = audit_clinical(initial)

    def lower(chapters):
        candidate = assemble_clinical(initial["consultation"], chapters)
        candidate["audit"]["score"] = initial["audit"]["score"] - 1
        return candidate

    result = improve(initial, None, lower, available_links=lambda _: draft["audit"]["verified_steps"])
    assert result["action_review"]["stop"] == "Previous draft retained after a regression"
    assert not result["action_review"]["rounds"][0]["retained"]
    assert not result["audit"]["verified_steps"]


def test_unrelated_changes_regression_and_retry_budget(draft):
    section = draft["chapters"][2]["sections"]["Sleep and stress"]
    section.update(status="unresolved", attempts=[], passage=None, source=None, failure_code="provider_timeout",
                   follow_up=["Check the source."])
    draft["audit"] = audit_clinical(draft)
    no_budget = improve(deepcopy(draft), None, None, section_budget=0)
    assert no_budget["action_review"]["stop"] == "Section retry budget reached"

    def assemble(chapters):
        chapters[0]["sections"]["Role boundaries"]["attempts"][0]["query"] = "Changed without authorisation"
        return assemble_clinical(draft["consultation"], chapters)

    result = improve(draft, lambda *_: deepcopy(section), assemble)
    batch = result["action_review"]["rounds"][0]
    assert not batch["verified"] and not batch["retained"]
    assert "Changed without authorisation" not in json.dumps(result)
