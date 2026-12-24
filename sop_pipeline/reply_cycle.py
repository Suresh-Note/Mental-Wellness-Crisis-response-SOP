"""Shared decisions for live writing, offline replay and model comparison.

Only rubric-derived observations travel between attempts. Rejected prose never
goes into the audit trail, a subsequent model prompt, or a public report.
"""

from .audit_rules import REPAIRS, SCORECARD
from .providers.base import ACTION_FOCUS


REPLY_MODE = "self-correction"
MAX_REPAIRS = min(5, REPAIRS.max_rounds, REPAIRS.max_wording_attempts - 1)


def repair_feedback(grade):
    """Build actionable, provider-independent feedback without quoting a reply."""
    feedback = {}
    for code in grade["weak_parameters"]:
        rule = SCORECARD.response_parameters[code]
        if rule.human:
            continue
        row = grade["parameters"][code]
        feedback["reply:" + code] = {
            "parameter": code, "name": rule.name, "requires_reverification": True,
            "actual_score": row["score"], "expected_score": rule.max_score,
            "gap": round(rule.max_score - row["score"], 2), "reason": row["reason"],
            "corrective_action": rule.action,
        }
        if code == "AI05":
            if fields := grade.get("uncited_claims"):
                feedback["reply:" + code]["uncited_claims"] = fields
                feedback["reply:" + code]["corrective_action"] = (
                    "Remove unverified assertions from " + ", ".join(fields)
                    + ". Use a neutral acknowledgement or open question. " + rule.action
                )
            errors = [
                {"failed_suggestion": c["suggestion"], "citation": c["citation"],
                 "failure_type": c["decision"], "action": ACTION_FOCUS.get(c["citation"], rule.action)}
                for c in grade.get("evidence_checks", []) if not c["supported"]
            ]
            if errors:
                feedback["reply:" + code]["claims"] = errors
    return feedback


def record_grade(attempt, grade):
    attempt.pop("reply_feedback", None)
    if grade.get("uncited_claims"):
        attempt["uncited_claims"] = grade["uncited_claims"]
    if grade.get("evidence_checks"):
        attempt["evidence_checks"] = grade["evidence_checks"]
    attempt.update(
        reply_score=grade["score"], weak_parameters=grade["weak_parameters"],
        critical_failures=grade["critical_failures"],
        reply_parameters={key: item["score"] for key, item in grade["parameters"].items()},
    )
    if feedback := repair_feedback(grade):
        attempt["reply_feedback"] = feedback


def _rank(attempt):
    # A rejected draft can be the most informative failed attempt. It is never
    # eligible to be released, even when it has the highest numeric average.
    score = attempt.get("reply_score")
    blocked = bool(attempt["issues"] or attempt.get("critical_failures"))
    return (not blocked, score is not None, -len(attempt.get("critical_failures", [])),
            score if score is not None else -1, -len(attempt["issues"]))


def best_attempt(attempts):
    return max(attempts, key=_rank)


def stop_reason(attempts, *, retryable=True):
    if not attempts[-1]["issues"]:
        return "target_met"
    if not retryable:
        return "review_required"
    if len(attempts) - 1 >= MAX_REPAIRS:
        return "repair_limit"
    if len(attempts) - best_attempt(attempts)["number"] >= REPAIRS.max_stalls:
        return "no_progress"
    return None


def cycle_summary(attempts, stop):
    """A best attempt is diagnostic only until all checks pass."""
    best = best_attempt(attempts) if attempts else {}
    first = attempts[0] if attempts else {}
    kept = bool(best and not best["issues"] and not best.get("critical_failures")
                and (best.get("reply_score") or 0) > REPAIRS.goal_above)
    return {
        "mode": REPLY_MODE, "stop": stop, "goal_above": REPAIRS.goal_above,
        "max_repairs": MAX_REPAIRS,
        "repairs": max(0, len(attempts) - 1),
        "initial_score": first.get("reply_score"), "best_score": best.get("reply_score"),
        "initial_writer": first.get("writer"), "best_writer": best.get("writer"),
        "retained_score": best.get("reply_score") if kept else None,
        "best_attempt": best.get("number"), "target_met": kept,
        "retained_attempt": best.get("number") if kept else None,
        "weak_parameters": best.get("weak_parameters", []),
    }
