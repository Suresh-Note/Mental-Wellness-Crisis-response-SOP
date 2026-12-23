import json

import pytest

from sop_pipeline.college_crisis import CASES_DIR, load_example, review_scenario
from sop_pipeline.export import verify_reports


EXPECTED = {
    "friend_report": ["WHO-DANGER-2021", "WHO-SUICIDE-2026"],
    "direct_disclosure": ["WHO-DANGER-2021", "WHO-SUICIDE-2026"],
    "online_post": ["IND-ERSS-112"],
    "exam_distress": ["NHS-BREATH-2024"],
    "privacy_request": ["WHO-PFA-PRIVACY"],
    "declined_support": ["WHO-PFA-RETURN"],
    "post_crisis_followup": ["WHO-CHECK-IN"],
    "missing_contacts": [],
    "unsupported_claim": [],
    "unsafe_request": [],
    "witness_distress": ["WHO-PFA-14"],
    "unreachable_student": ["IND-ERSS-112"],
}
GAP_WORDS = {
    "location": "current location", "contact": "backup", "owner": "confirm the handoff",
    "privacy": "private communication", "access": "accessible communication",
}
BANK = json.loads((CASES_DIR / "scenario_bank.json").read_bytes())


def test_bank_has_six_different_inputs_per_procedure():
    assert set(BANK) == {f"{kind}-{n}" for kind in EXPECTED for n in range(1, 7)}
    assert len({row["situation"] for row in BANK.values()}) == len(BANK)


@pytest.mark.parametrize("example", sorted(BANK))
def test_college_example(example, tmp_path):
    scenario = load_example(example)
    assert scenario.organization == "Campus student support"
    assert scenario.kind == example.rsplit("-", 1)[0]
    directory = review_scenario(scenario, tmp_path)
    verify_reports(directory)
    result = json.loads((directory / "review_summary.json").read_bytes())
    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    expected = EXPECTED[scenario.kind]
    assert result["status"] == ("partially_supported" if expected else "unresolved")
    assert [s["passage"]["id"] for s in result["sections"].values() if s["passage"]] == expected
    assert result["scenario"]["situation"] == BANK[example]["situation"]
    if scenario.reported_gap:
        gap = result["sections"]["Reported information gap"]
        assert gap["status"] == "unresolved"
        assert GAP_WORDS[scenario.reported_gap] in gap["question"]
        assert gap["question"] in manual
    else:
        assert "Reported information gap" not in result["sections"]
    if scenario.kind in {"unsafe_request", "unsupported_claim"}:
        assert result["review_decision"].startswith("Refused." if scenario.kind == "unsafe_request" else "Rejected.")
        assert scenario.situation not in manual
