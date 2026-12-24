"""Offline acceptance checks shared by the installed CLI and evaluator."""

from .audit_rules import PARAMETER_HASH
from .clinical import build_clinical, consultation_request
from .profile_comparison import compare_profiles
from .providers.mock import MockProvider
from .workflow import read


def preflight():
    """Verify every bundled clinical case and its three offline policy profiles."""
    cases = read("config/clinical_cases.json")
    if not cases or "stress" not in cases:
        raise ValueError("Clinical presets must include the default stress consultation.")
    provider = MockProvider({})
    for kind in cases:
        result = build_clinical(provider, consultation_request(kind))
        audit = result["audit"]
        diagnostic = audit["extended"]
        history = result["action_review"]
        international = audit["international"]
        guides = international["chapter_responses"]
        profiles = compare_profiles(result, audit)
        if ([row["profile"] for row in profiles] != ["international", "training", "sample"]
                or not all(row["target_met"] for row in profiles)):
            raise ValueError(f"Profile comparison failed for {kind}. Check the guidance and both fictional registers.")
        if (result.get("audit_parameters_sha256") != PARAMETER_HASH
                or len(audit["chapter_scores"]) != 12 or len({r["id"] for r in audit["details"]}) != 84
                or len(guides) != 12 or any(g.get("word_count", 0) <= 250 for g in guides.values())
                or international["missing"] or set(international["verified_topics"]) != set(audit["policy_drafts"])
                or any(r["points"] != 0 for r in international["details"] if r["id"] in {"S06", "S11", "P11"})
                or len(diagnostic["catalog"]) != 150 or sum(g["weight"] for g in diagnostic["groups"]) != 100
                or any(not r.get("pass_condition") or not r.get("owner") or not r.get("action")
                       for r in [*diagnostic["catalog"].values(), *audit["response_checks"]])
                or not 0 < diagnostic["applicable"] <= diagnostic["maximum"] == 1800
                or len(history["rounds"]) > history["max_rounds"] or history["initial_score"] > audit["score"]
                or any(r["retained"] and (not r["verified"] or r["new_critical"] or r["regressed"])
                       for r in history["rounds"])
                or (result["unresolved_claims"] and audit["verification"]["target_met"])
                or len(audit["response_checks"]) != 20 or audit["publication"] != "blocked"
                or any(r["status"] == "fail" for r in audit["response_checks"])
                or any(not s["passage"] and s.get("failure_code") != "local_policy_required"
                       for chapter in result["chapters"] for s in chapter["sections"].values())):
            raise ValueError(f"Clinical profile check failed for {kind}. Verify the pinned evidence and audit.")
    return len(cases)
