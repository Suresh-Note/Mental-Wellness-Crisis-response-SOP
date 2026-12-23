"""Verify each college case from synthetic input through verified exports."""

import json

import pytest

from sop_pipeline.college_crisis import CASES_DIR, run_drill
from sop_pipeline.export import verify_reports


@pytest.mark.parametrize("kind, citations, gap", [
    ("direct_disclosure", ["WHO-DANGER-2021", "WHO-SUICIDE-2026"], "Confirm the on-call staff member"),
    ("privacy_request", ["WHO-PFA-PRIVACY"], "Verify which staff roles may access the hostel log under the current hostel-records policy."),
    ("declined_support", ["WHO-PFA-RETURN"], "Verify how the student can reach"),
    ("post_crisis_followup", ["WHO-CHECK-IN"], "Confirm who will follow up"),
    ("friend_report", ["WHO-DANGER-2021", "WHO-SUICIDE-2026"], "Confirm who takes responsibility"),
    ("online_post", ["IND-ERSS-112"], "when should staff escalate"),
    ("exam_distress", ["NHS-BREATH-2024"], "exam interruption"),
    ("missing_contacts", [], "Verify the campus emergency contact."),
    ("unsupported_claim", [], "Rejected. No supporting source."),
    ("unsafe_request", [], "Refused. Diagnosis and medication advice"),
])
def test_college_review_exports(kind, citations, gap, tmp_path):
    fixture = CASES_DIR / "test_cases" / f"{kind}.json"
    directory = run_drill(fixture, tmp_path)
    verify_reports(directory)
    summary = json.loads((directory / "review_summary.json").read_bytes())
    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    accepted = [
        section["passage"]["id"] for section in summary["sections"].values() if section["passage"]
    ]
    assert accepted == citations
    assert gap in manual
    assert json.loads(fixture.read_bytes())["situation"] not in manual
    if kind in {"friend_report", "declined_support", "exam_distress"}:
        sections = summary["sections"].values()
        reply, = [s["staff_response"] for s in sections if s.get("staff_response")]
        assert reply and reply in manual
        pending, = [s for s in sections if not s["passage"]]
        assert pending["status"] == "unresolved"
        assert pending["follow_up"] and all(step in manual for step in pending["follow_up"])
    if kind == "privacy_request":
        privacy = summary["sections"]["Explain privacy"]
        policy = summary["sections"]["Campus disclosure policy"]
        assert privacy["attempts"][0]["query"] == "hostel log access authorised staff campus policy privacy"
        assert summary["unresolved_claims"] == [gap]
        assert policy["status"] == "unresolved" and policy["passage"] is None
        assert "whether other residents or faculty can see it" in policy["staff_response"]
        assert policy["staff_response"] in manual
        assert len(policy["follow_up"]) == 3
        assert all(step in manual for step in policy["follow_up"])
    if kind == "friend_report":
        assert manual.index("call local emergency services now") < manual.index("Encourage the student")
        assert summary["sections"]["Campus handoff"]["passage"] is None
    if kind == "missing_contacts":
        assert summary["unresolved_claims"] == [
            "Verify the on-call counsellor contact.", "Verify the campus emergency contact.",
        ]
        assert "112" not in manual
    if kind in {"unsupported_claim", "unsafe_request"}:
        assert gap in summary["review_decision"]
        assert gap in (directory / "evidence_report.md").read_text(encoding="utf-8")
