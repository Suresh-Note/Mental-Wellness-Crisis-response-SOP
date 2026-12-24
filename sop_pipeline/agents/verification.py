"""Independent repair checks and progress reports. Never include free text from intake or a model."""

from ..audit_rules import DOCUMENT_RULES, PARAMETERS, REPAIRS
from ..progress import notify
from ..validation import valid_evidence
from ..service_policies import service_inputs

REPAIR_GOAL = REPAIRS.goal_above
MAX_ROUNDS = REPAIRS.max_rounds
WORDING_GATES = {code for code, rule in PARAMETERS.extended_parameters.items() if rule.blocks_wording}


def target_met(audit):
    return audit["score"] > REPAIR_GOAL and not audit["mandatory_failures"]


def failed_parameters(audit):
    return {f"{r['chapter']}/{r['id']}" for r in audit["extended"]["details"]
            if DOCUMENT_RULES[r["id"]].score.gap(r["points"])}


def regressed_parameters(before, after):
    """Compare like-for-like checks. Some diagnostics cease to apply after a repair."""
    def scores(audit):
        values = {(row["chapter"], row["id"]): row["points"] for row in audit["extended"]["details"]}
        values.update({("response", row["id"]): row["points"] for row in audit["response_checks"]})
        return values

    previous, candidate = scores(before), scores(after)
    return sorted(f"{chapter}/{code}" for chapter, code in previous.keys() & candidate.keys()
                  if previous[chapter, code] is not None
                  and (candidate[chapter, code] is None or candidate[chapter, code] < previous[chapter, code]))


def verification(audit):
    """Technical readiness is separate from professional review and publication."""
    # Service policy gaps block the manual. Integrity problems also block the wording.
    integrity = [ref for ref in audit["extended"]["critical_failures"] if ref.split("/")[1] in WORDING_GATES]
    return {"goal_above": REPAIR_GOAL, "target_met": target_met(audit),
            "integrity_failures": integrity,
            "mandatory_passed": not audit["mandatory_failures"],
            "failed_parameters": len(failed_parameters(audit)),
            "response_failures": [r["id"] for r in audit["response_checks"] if r["status"] in {"fail", "revise"}],
            "status": "ready_for_professional_review" if target_met(audit) else "needs_revision"}


def approved_repairs(previous, candidate, actions):
    """Re-read the approved register and compare the entire change set to the plan."""
    plan, sources, corpus = service_inputs(previous["consultation"].get("service_profile"))
    before = {c["chapter_id"]: c for c in previous["chapters"]}
    after = {c["chapter_id"]: c for c in candidate["chapters"]}
    if ([c["chapter_id"] for c in candidate["chapters"]] != [c["id"] for c in plan]
            or candidate["consultation"] != previous["consultation"]):
        return False
    changed = {(a["chapter"], a["section"]) for a in actions if "link" not in a and "order" not in a}
    links = {a["chapter"] for a in actions if "link" in a}
    ordered = {a["chapter"]: a["order"] for a in actions if "order" in a}
    for spec in plan:
        key = spec["id"]
        old, new = before[key], after[key]
        if any(old.get(k) != new.get(k) for k in ("chapter", "scenario", "review_prompt")):
            return False
        if new.get("linked_step") != old.get("linked_step") or key in links:
            if (key not in links or not new.get("linked_step")
                    or new["linked_step"] != candidate["audit"]["verified_steps"].get(key)):
                return False
        if list(new["sections"]) != ordered.get(key, list(old["sections"])):
            return False
        for row in spec["sections"]:
            title = row["title"]
            section = new["sections"].get(title)
            if (key, title) not in changed:
                if section != old["sections"].get(title):
                    return False
            elif not section or section.get("question") != row["question"]:
                return False
            elif section.get("passage") and not valid_evidence(section, row, corpus, sources):
                return False
            elif section.get("status") == "supported" and not section.get("passage"):
                return False
    return True


def describe_changes(actions, candidate, retained):
    """Only show content from retained, independently verified evidence."""
    chapters = {ch["chapter_id"]: ch for ch in candidate["chapters"]}
    for item in actions:
        chapter = chapters[item["chapter"]]
        if not retained:
            item["after_text"] = "Candidate discarded. Previous draft retained."
            continue
        if "order" in item:
            item["after_text"] = " → ".join(item["order"])
            continue
        if "link" in item:
            step = item["link"]
            section = chapters[step["origin"]]["sections"][step["section"]]
        else:
            section = chapter["sections"][item["section"]]
        passage = section.get("passage")
        if passage:
            proc = passage["procedure"]
            item["after_text"] = f"{proc['role']} · {proc['action']}"
            item["evidence"] = {"id": passage["id"], "locator": passage["locator"],
                                "source": passage["source_id"], "kind": "linked" if "link" in item else "retrieved"}
        else:
            item["after_text"] = "Still awaiting verified evidence."


def snapshot(audit, initial, rounds, tasks, stage, stop=None):
    latest = rounds[-1] if rounds else {}
    # Send only register labels, scores, and approved changes. No raw model output.
    rows = audit["extended"]["details"]
    failures = [r for r in rows if DOCUMENT_RULES[r["id"]].score.gap(r["points"])]
    catalog = audit["extended"]["catalog"]
    profile = audit.get("profile_score")
    chapter_audit = audit["international"] if profile and profile["profile"] == "international" else audit
    snapshot = dict(initial=initial, current=audit["score"], goal=REPAIR_GOAL, iteration=len(rounds),
                    profile_score=profile,
                    international=audit.get("international", {}).get("score"),
                    context=audit.get("context", {}).get("score"),
                    context_met=audit.get("context", {}).get("target_met", False),
                    context_goal=audit.get("context", {}).get("goal_above"),
                    response=audit.get("scorecard", {}).get("response", audit.get("response_target", {})).get("score"),
                    limit=MAX_ROUNDS, chapters=chapter_audit["chapter_scores"], diagnostic=audit["extended"]["score"],
                    issues=len(failures), mandatory=len(audit["mandatory_failures"]), stop=stop,
                    verification=audit["verification"], remaining=len(tasks),
                    fixes=[{k: task[k] for k in ("chapter", "section", "before_text", "after_text", "evidence")
                            if k in task} for task in latest.get("actions", [])],
                    failures=[dict(chapter=r["chapter"], id=r["id"], name=catalog[r["id"]]["name"],
                                   reason=r["reason"], action=catalog[r["id"]]["action"]) for r in failures],
                    requests=[dict(chapter=t["chapter"], section=t["section"], reason=t["reason"], action=t["action"])
                              for t in tasks if not t["retry"]])
    notify("improvement", stage, snapshot=snapshot)
