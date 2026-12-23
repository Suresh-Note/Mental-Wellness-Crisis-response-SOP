"""Offline acceptance checks shared by the installed CLI and evaluator."""

from .audit_rules import PARAMETER_HASH
from .clinical import build_clinical, consultation_request
from .profile_comparison import compare_profiles
from .providers.mock import MockProvider
from .workflow import DEMO_CASES, read, run, run_manual


def evaluate(case, result):
    retrieved = sorted({
        passage["id"]
        for attempt in result["attempts"]
        for passage in attempt["matches"]
    })
    checks = {
        "chapter": (result["chapter_id"], case.get("expected_chapter", "handoff")),
        "question": (result["scenario"]["question"], case["question"]),
        "retrieved passages": (retrieved, sorted(case["expected_passages"])),
        "published citation": ((result["passage"] or {}).get("id"), case["expected_citation"]),
        "status": (result["status"], case["expected_status"]),
        "retry count": (result["retry_count"], case["expected_retries"]),
        "unresolved questions": (result["unresolved_claims"], case["expected_unresolved"]),
    }
    if "expected_sections" in case:
        checks["section outcomes"] = ({
            title: {
                "status": section["status"],
                "citation": (section["passage"] or {}).get("id"),
                "retries": section["retry_count"],
            }
            for title, section in result["sections"].items()
        }, case["expected_sections"])
    if "expected_attempt_rankings" in case:
        rankings = [[passage["id"] for passage in attempt["matches"]] for attempt in result["attempts"]]
        checks["per-attempt ranking"] = (rankings, case["expected_attempt_rankings"])
    return [
        f"{label}: expected {expected!r}, got {actual!r}"
        for label, (actual, expected) in checks.items()
        if actual != expected
    ]


def load_evaluation_cases():
    cases = read("evaluation/cases.json")
    if sorted(case["case"] for case in cases) != sorted(DEMO_CASES):
        raise ValueError("Evaluation cases must cover every bundled demo exactly once")
    return cases


def preflight():
    cases = load_evaluation_cases()
    provider = MockProvider(read("config/mock_responses.json"))
    for kind in read("config/clinical_cases.json"):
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
    for case in cases:
        errors = evaluate(case, run(provider, case["case"]))
        if errors:
            raise ValueError(f"{case['case']}: " + ", ".join(errors))
    manual = run_manual(provider)
    if manual["status"] != "supported":
        raise ValueError("The bundled full manual contains unresolved sections.")
    return len(cases)
