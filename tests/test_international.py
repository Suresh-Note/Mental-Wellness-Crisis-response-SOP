"""International procedures must never turn an unresolved service policy into an approval."""

from copy import deepcopy

import pytest

from sop_pipeline import international
from sop_pipeline.audit_rules import RULES
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import export, render_manual, verify_reports
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.workflow import read


@pytest.fixture(scope="module")
def report():
    return build_clinical(MockProvider({}), consultation_request())


def test_scopes_use_same_register_with_independent_local_gates(report):
    audit = report["audit"]
    scope = audit["international"]
    assert 93 < scope["score"] < audit["threshold"] and scope["score"] > audit["score"]
    assert len(scope["verified_topics"]) == scope["local_questions"] == len(report["unresolved_claims"]) == 15
    assert set(scope["verified_topics"]) == set(audit["policy_drafts"])
    assert not scope["missing"]
    assert {r["id"] for r in scope["details"]} == set(RULES)
    assert [(r["chapter"], r["id"]) for r in scope["details"]] == [
        (r["chapter"], r["id"]) for r in audit["details"]
    ]
    assert [c["weight"] for c in scope["checks"]] == [c["weight"] for c in audit["checks"]]
    assert all(r["points"] == 0 for r in scope["details"] if r["id"] in {"P11", "S06", "S11"})
    assert not audit["verification"]["target_met"] and audit["publication"] == "blocked"
    assert len(report["action_review"]["remaining"]) == 15
    assert all(s["attempts"][0]["reviewed_by"] == "deterministic_register"
               for s in report["international_guidance"].values())


@pytest.mark.parametrize("change", ["locator", "source", "acceptance", "question", "procedure", "missing"])
def test_changed_evidence_loses_credit_and_is_withheld(report, change):
    result = deepcopy(report)
    key = "CH-07/On-call cover"
    step = result["international_guidance"][key]
    if change == "missing":
        del result["international_guidance"][key]
    elif change == "source":
        step["source"]["jurisdiction"] = "Local"
    elif change == "acceptance":
        step["attempts"][0]["review"]["supported"] = False
    elif change == "question":
        step["question"] = "Who is on duty today?"
    elif change == "procedure":
        step["passage"]["procedure"]["action"] = "Use an invented rota."
    else:
        step["passage"]["locator"] = "Invented page"
    result["audit"] = fresh = audit_clinical(result)
    assert fresh["score"] == report["audit"]["score"]
    assert fresh["international"]["score"] < report["audit"]["international"]["score"]
    assert fresh["fingerprint"] != report["audit"]["fingerprint"]
    assert key in fresh["international"]["missing"]
    assert "WHO-INT-COVER" not in render_manual(result)


def test_local_question_and_provider_rejection_cannot_be_replaced(report):
    result = deepcopy(report)
    sections = result["chapters"][6]["sections"]
    sections["Shift handover"]["status"] = "unresolved"
    sections["On-call cover"]["question"] = "Unrelated local decision"
    fresh = audit_clinical(result)
    assert {"CH-07/Shift handover", "CH-07/On-call cover"}.issubset(fresh["international"]["missing"])
    assert fresh["international"]["score"] < report["audit"]["international"]["score"]


def test_register_drift_invalidates_service_review(report, monkeypatch):
    def changed(path):
        value = read(path)
        if path.endswith("international_catalog.json"):
            value[0]["status"] = "superseded"
        return value

    monkeypatch.setattr(international, "read", changed)
    audit = audit_clinical(report)
    assert "CH-03/Physical symptoms" in audit["international"]["missing"]
    assert audit["fingerprint"] != report["audit"]["fingerprint"]
    assert audit["publication"] == "blocked"


def test_unapproved_policy_cannot_be_promoted(report, monkeypatch):
    def changed(path):
        value = read(path)
        if path.endswith("service_policy_drafts.json"):
            value["CH-07/On-call cover"]["approved"] = True
        return value

    monkeypatch.setattr(international, "read", changed)
    with pytest.raises(ValueError, match="Invalid service policy draft"):
        audit_clinical(report)


def test_international_exports_keep_two_scopes_and_draft_policy(report, tmp_path):
    directory = export(dict(report, provider="mock"), tmp_path)
    verify_reports(directory)
    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    refs = (directory / "references.md").read_text(encoding="utf-8")
    evidence = (directory / "evidence_report.md").read_text(encoding="utf-8")
    assert "Official service audit" in manual and "International SOP" in manual
    assert manual.count("Draft only, no local approval") == 15
    assert evidence.count("deterministic reference check") == 15
    for section in report["international_guidance"].values():
        pid = section["passage"]["id"]
        assert pid in manual and pid in refs and pid in evidence
    assert "POL-01" in evidence and "POL-01" not in refs
