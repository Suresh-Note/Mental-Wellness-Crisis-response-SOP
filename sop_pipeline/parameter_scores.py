"""Report earned points by register ID without changing the weighted audits."""

from collections import defaultdict

from .audit_rules import DOCUMENT_RULES, PARAMETERS, PARAMETER_HASH


def comparison(rule, actual, initial, reason, status):
    """Only current observations determine the gap. Historical points are explanatory."""
    gap = rule.score.gap(actual)
    needs_action = bool(gap) or status in {"fail", "revise", "pending"}
    return {
        "expected_score": rule.score.expected, "actual_score": actual, "gap": gap,
        "initial_score": initial, "initial_gap": rule.score.gap(initial),
        "re_evaluated_score": actual if initial is not None else None,
        "reason": reason, "corrective_action": rule.action if needs_action else None,
    }


def response_reason(row, rule):
    if row["status"] == "pending":
        return "Awaiting professional review."
    if row["status"] == "revise":
        return "The professional reviewer requested a revision."
    if row["status"] == "fail":
        measures = row.get("measures", {})
        missing = [name for name, passed in measures.items() if not passed]
        if missing:
            return f"{sum(measures.values())} of {len(measures)} conditions met. Missing " + ", ".join(missing) + "."
        return "The following requirement was unmet. " + rule.pass_condition
    return rule.pass_condition


def changed_parameters(before, after):
    """Record each comparable change, including rejected regressions, at chapter level."""
    prior = {(r["chapter"], r["id"]): r for r in before["extended"]["details"]}
    changes = []
    for row in after["extended"]["details"]:
        code, chapter = row["id"], row["chapter"]
        old = prior.get((chapter, code))
        if not old or old["points"] is None or row["points"] is None or row["points"] == old["points"]:
            continue
        rule = DOCUMENT_RULES[code]
        changes.append({
            "id": code, "chapter": chapter, "expected_score": rule.score.expected,
            "before": old["points"], "after": row["points"],
            "gap_before": rule.score.gap(old["points"]), "gap_after": rule.score.gap(row["points"]),
            "reason": old["reason"], "corrective_action": rule.action,
        })
    return changes


def chapter_score(code, rule, chapters, findings, reasons, initial):
    """Summarise applicable chapters. The original per-chapter values stay available."""
    values = [points for points in chapters.values() if points is not None]
    score = None
    if not chapters:
        status = "not_applicable"
        reason = "No applicable chapter."
    elif not values:
        decisions = {findings.get(f"{chapter}/{code}", "pending") for chapter in chapters}
        status = "confirmed" if decisions == {"confirmed"} else "pending"
        if "revise" in decisions:
            status = "revise"
        reason = {"pending": "Awaiting professional review.", "confirmed": "Confirmed by a professional.",
                  "revise": "A professional requested a revision."}[status]
    else:
        score = round(sum(values) / len(values), 2)
        status = "pass" if score == rule.score.max else "partial"
        if score == 0:
            status = "fail"
        reason = next((f"{key} · {message} {rule.pass_condition}" for key, message in reasons.items()),
                      rule.pass_condition)
    result = {
        "name": rule.name, "score": score, "max_score": rule.score.max,
        "status": status, "by_chapter": chapters,
        "chapter_gaps": {key: rule.score.gap(chapters[key]) for key in reasons},
        **comparison(rule, score, initial, reason, status),
    }
    if rule.score.gap(initial) and score is not None and score > initial:
        result["corrective_action"] = rule.action
    return result


def parameter_scores(audit, trace, findings, initial=None):
    # The diagnostic details already include the core rows. Count each observation once.
    chapters = defaultdict(dict)
    reasons = defaultdict(dict)
    initial = initial or {}
    for row in audit["extended"]["details"]:
        code = row["id"]
        chapters[code][row["chapter"]] = row["points"]
        if DOCUMENT_RULES[code].score.gap(row["points"]):
            reasons[code][row["chapter"]] = row["reason"]

    checks = {row["id"]: row for row in audit["response_checks"]}
    state = trace.get("status") if trace is not None else "controlled"
    if state not in {"checked", "controlled"}:
        source = "unavailable"
    elif checks["AI01"]["status"] != "pass":
        source = "unverified"
    else:
        source = "llm" if state == "checked" else "controlled"

    attempts = [item for item in (trace or {}).get("attempts", []) if item.get("parameter_scores")]
    first = attempts[0]["parameter_scores"] if len(attempts) > 1 else {}
    replies = {}
    for code, rule in PARAMETERS.response_parameters.items():
        row = checks[code]
        actual = row["points"] if source != "unavailable" else None
        status = row["status"] if source != "unavailable" else "not_evaluated"
        reason = response_reason(row, rule) if source != "unavailable" else "No retained reply to score."
        replies[code] = {
            "name": rule.name, "max_score": rule.score.max,
            "score": actual, "status": status,
            **comparison(rule, actual, first.get(code), reason, status),
        }
        if first.get(code) is not None and rule.score.gap(first[code]):
            replies[code]["initial_reason"] = attempts[0].get("feedback", {}).get(code, {}).get("reason")
            replies[code]["corrective_action"] = rule.repair_hint or rule.action
    return {
        "audit_parameters_sha256": PARAMETER_HASH,
        "response_source": source,
        "wording_status": state,
        "writer_model": trace["attempts"][-1].get("writer") if source == "llm" else None,
        "llm_score_out_of_10": audit["response_score"]["score"] if source == "llm" else None,
        "response_checks_scored": sum(item["score"] is not None for item in replies.values()),
        "response_checks_pending": sum(item["status"] == "pending" for item in replies.values()),
        "response_parameters": replies,
        "core_parameters": {
            code: chapter_score(code, rule, chapters[code], findings, reasons[code], initial.get(code))
            for code, rule in PARAMETERS.core_parameters.items()
        },
        "extended_parameters": {
            code: chapter_score(code, rule, chapters[code], findings, reasons[code], initial.get(code))
            for code, rule in PARAMETERS.extended_parameters.items()
        },
    }


def score_report(result, audit):
    """A standalone score sheet with no free-text case or draft."""
    return {
        "run_id": result["run_id"],
        "provider": result.get("provider"),
        "profile": result["consultation"].get("service_profile") or "international",
        "original_parameters_sha256": result.get("audit_parameters_sha256"),
        "same_parameters": result.get("audit_parameters_sha256") == PARAMETER_HASH,
        "version": audit["version"],
        "publication": audit["publication"],
        "professional_review": audit["approval"],
        "service_score_out_of_100": audit["score"],
        "diagnostic_score_out_of_100": audit["extended"]["score"],
        **audit["parameter_scores"],
        **({"scorecard": audit["scorecard"]} if "scorecard" in audit else {}),
    }
