"""Expose 42 service criteria, 15 technical groups and 15 independent reply criteria."""

from collections import defaultdict
from statistics import mean

from .audit_rules import DOCUMENT_RULES, PARAMETERS, SCORECARD, SCORECARD_HASH, SCORING
from .reply_scorecard import score_reply


def _groups(groups, by_check, findings):
    """Use only measured observations. A failed check remains visible after grouping."""
    output = {}
    for code, group in groups.items():
        values, gaps, pending, confirmed = [], [], [], []
        for check in group.checks:
            for item in by_check[check]:
                ref = f"{item['chapter']}/{check}"
                if item["points"] is None:
                    decision = findings.get(ref)
                    if decision == "confirmed":
                        confirmed.append(ref)
                    elif decision == "revise":
                        gaps.append(ref)
                    else:
                        pending.append(ref)
                else:
                    values.append(item["points"])
                    if item["points"] < 4:
                        gaps.append(ref)
        status = "not_applicable"
        if gaps:
            status = "partial" if any(values) else "fail"
        elif pending:
            status = "pending"
        elif values or confirmed:
            status = "pass" if values else "confirmed"
        output[code] = {
            "name": group.name, "checks": group.checks, "status": status, "max_score": 4,
            "conditions": {key: DOCUMENT_RULES[key].pass_condition for key in group.checks},
            "score": round(mean(values), 2) if values else None,
            "scored": len(values), "gaps": gaps, "pending": pending,
        }
    return output


def build_scorecard(audit, assessment, reply, corpus, findings, *, independent=False):
    technical = defaultdict(list)
    for item in audit["extended"]["details"]:
        technical[item["id"]].append(item)
    core = _groups(SCORECARD.core_parameters, technical, findings)
    for item in core.values():
        item["category"] = PARAMETERS.core_parameters[item["checks"][0]].category
    # These are the same observations and category weights used for the official
    # audit. Grouping them for display must not award a second set of points.
    source = audit["parameter_scores"]["response_source"]
    if source == "controlled":
        reply = {"questions": assessment["questions"], **reply}
    if source not in {"controlled", "llm"}:
        reply = None
    comparison = score_reply(assessment, reply, corpus, findings=findings,
                             reviewed=source == "llm" and independent, use_models=source == "llm")
    return {
        "version": SCORECARD.version, "sha256": SCORECARD_HASH,
        **({"local_models": audit["local_models"]} if "local_models" in audit else {}),
        "response": {**comparison, "source": source,
                     "writer": audit["parameter_scores"]["writer_model"]},
        "service": {"parameters": core, "score": audit["score"],
                    "categories": {key: value.model_dump() for key, value in SCORING.categories.items()}},
        "diagnostics": {"parameters": _groups(SCORECARD.extended_parameters, technical, findings)},
    }
