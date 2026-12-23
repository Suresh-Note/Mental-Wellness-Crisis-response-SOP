"""Turn clinical audit findings into bounded repairs or explicit review tasks."""

from copy import deepcopy

from ..audit_rules import DOCUMENT_RULES, REPAIRS
from ..parameter_scores import changed_parameters
from ..progress import notify
from ..validation import valid_evidence
from ..service_policies import service_inputs
from .verification import (
    MAX_ROUNDS, REPAIR_GOAL, approved_repairs, describe_changes, failed_parameters, regressed_parameters,
    snapshot, target_met,
)

MAX_STALLS = REPAIRS.max_stalls
MAX_SECTION_RETRIES = REPAIRS.max_section_retries
PRIORITY_CHAPTERS = {f"CH-{n:02}" for n in REPAIRS.priority_chapters}
REPAIR_CHECKS = REPAIRS.repair_checks
INTERRUPTIONS = {
    "rate_limited": "Provider rate limit reached",
    "provider_unavailable": "Provider unavailable",
}

# Only these chapters can adopt the indicated, independently reviewed instruction.
# Linking it never counts as a second source or fulfils a local policy requirement.
LINKS = {
    target: (link.origin, link.section, tuple(link.checks), link.label)
    for target, link in REPAIRS.linked_steps.items()
}
RETRYABLE = REPAIRS.retryable_failures


def verified_link(key, chapters, plan, corpus, sources):
    if key not in LINKS:
        return None
    origin, title, _, label = LINKS[key]
    section = chapters.get(origin, {}).get("sections", {}).get(title)
    spec = next(c for c in plan if c["id"] == origin)
    row = next((r for r in spec["sections"] if r["title"] == title), None)
    if not row or not section or not valid_evidence(section, row, corpus, sources):
        return None
    passage = section["passage"]
    return {"origin": origin, "section": title, "label": label, "citation": passage["id"],
            **passage["procedure"]}


def plan_actions(result, links=None):
    """Classify root causes and put safety-critical repairs before other work."""
    plan, sources, corpus = service_inputs(result["consultation"].get("service_profile"))
    failures = {}
    catalog = result["audit"]["extended"]["catalog"]
    for row in result["audit"]["extended"]["details"]:
        if DOCUMENT_RULES[row["id"]].score.gap(row["points"]):
            failures.setdefault(row["chapter"], {})[row["id"]] = row

    tasks = []
    for chapter, spec in zip(result["chapters"], plan, strict=True):
        key = chapter["chapter_id"]
        if key != spec["id"]:
            raise ValueError("Unexpected chapter order. Rebuild the clinical draft.")
        checks = failures.get(key, {})
        rows = {r["title"]: r for r in spec["sections"]}
        sections = chapter["sections"]
        if set(rows) == set(sections) and list(rows) != list(sections):
            tasks.append(dict(chapter=key, section="Procedure order", reason="incorrect_sequence",
                              checks=[i for i in REPAIR_CHECKS["order"] if i in checks], retry=True,
                              order=list(rows), before_text=" → ".join(sections),
                              action="Restore the approved section order."))
        link = (links or {}).get(key)
        if link and chapter.get("linked_step") != link and any(s["passage"] for s in sections.values()):
            ids = [i for i in (*LINKS[key][2], *REPAIR_CHECKS["links"]) if i in checks]
            if ids:
                tasks.append(dict(chapter=key, section=link["label"], reason="missing_instruction",
                                  checks=ids, action=" ".join(result["audit"]["extended"]["catalog"][i]["action"]
                                                              for i in ids), retry=True, link=link,
                                  before_text="No verified instruction linked here."))
        for title, section in sections.items():
            row = rows[title]
            attempts = section["attempts"]
            # Preserve the original audit trail when it is itself under investigation.
            held = [code for code in REPAIR_CHECKS["review_only"]
                    if title in checks.get(code, {}).get("failed_sections", [])]
            if held:
                for code in held:
                    rule = catalog[code]
                    tasks.append(dict(chapter=key, section=title, retry=False, reason="integrity_review",
                                      action=rule["action"], owner=rule["owner"], checks=[code],
                                      before_text="Review the original trace before any repair."))
                continue
            if section["passage"]:
                # A corrupted locator/metadata can be restored only from an intact, accepted trace.
                if valid_evidence(section, row, corpus, sources) and section["question"] == row["question"]:
                    continue
                p = corpus.get(row["citation"])
                last = attempts[-1] if attempts else {}
                restore = bool(p and last.get("section") == title and last.get("accepted") is True
                               and section.get("question") == row["question"] and not last.get("rejection_code")
                               and last.get("review", {}).get("supported") is True
                               and last.get("matches") == [p.model_dump()] and last.get("claim") == p.excerpt
                               and last.get("citation") == p.id and last.get("procedure") == p.procedure.model_dump())
                tasks.append(dict(chapter=key, section=title, retry=restore,
                                  reason="citation_drift" if restore else "unverified_evidence",
                                  action=("Restore the approved source and procedure." if restore else
                                          "Obtain a fresh evidence review. The original decision cannot be verified."),
                                  checks=[i for i in REPAIR_CHECKS["citation"] if i in checks],
                                  before_text="Source or review could not be verified."))
                continue
            code = section.get("failure_code") or (attempts[-1]["rejection_code"] if attempts else None)
            # Substantive refusals and missing institutional policy are never retried.
            retry = (code in RETRYABLE and row["citation"] in corpus and "E08" in checks
                     and all(a["rejection_code"] in RETRYABLE for a in attempts))
            ids = [i for i in REPAIR_CHECKS["section"]
                   if i in checks and (i != "P11" or row.get("institutional"))]
            if code == "policy_available" and row.get("policy") and row["citation"] in corpus:
                retry = True
                action = "Retrieve the exact policy clause and verify the approval against the register."
            elif retry:
                instructions = [result["audit"]["extended"]["catalog"][i]["action"] for i in ids]
                action = " ".join([RETRYABLE[code], *instructions])
            elif code in INTERRUPTIONS or code == "missing_verdict":
                action = "Resume after checking provider capacity and the missing review decisions."
            else:
                action = " ".join(row.get("follow_up", ["Check the approved passage with a professional reviewer."]))
            tasks.append(dict(chapter=key, section=title, reason=code, checks=ids, action=action,
                              retry=retry, before_text="Awaiting verified evidence."))
    for task in tasks:
        key = task["chapter"]
        task["priority"] = ("safety" if key in PRIORITY_CHAPTERS else
                            "critical" if any(failures[key][i]["critical"] for i in task["checks"]) else "standard")
        if "owner" not in task:
            task["owner"] = ("Repair agent" if task["retry"] else "Service policy owner"
                             if task["reason"] == "local_policy_required" else "Evidence reviewer")
        task["causes"] = {i: failures[key][i]["reason"] for i in task["checks"]}
        task["gaps"] = {i: DOCUMENT_RULES[i].score.gap(failures[key][i]["points"]) for i in task["checks"]}
    return sorted(tasks, key=lambda t: (not t["retry"], ("safety", "critical", "standard").index(t["priority"])))


def repair(chapter, task, regenerate, number, profile=None):
    title = task["section"]
    if "order" in task:
        chapter["sections"] = {name: chapter["sections"][name] for name in task["order"]}
        return "reordered"
    if "link" in task:
        chapter["linked_step"] = task["link"]
        return "linked"
    old = chapter["sections"][title]
    if task["reason"] == "citation_drift":
        plan, sources, corpus = service_inputs(profile)
        spec = next(c for c in plan if c["id"] == task["chapter"])
        row = next(r for r in spec["sections"] if r["title"] == title)
        p = corpus[row["citation"]]
        old.update(passage=p.model_dump(), source=sources[p.source_id].model_dump(mode="json", exclude_defaults=True))
        return "restored"
    fresh = regenerate(chapter, task, number)
    chapter["sections"][title] = {
        **fresh, "attempts": old["attempts"] + fresh["attempts"],
        "retry_count": old["retry_count"] + int(bool(old["attempts"]) or task["reason"] != "policy_available")
                       + fresh["retry_count"],
    }
    return fresh["status"]


def improve(result, regenerate, assemble, *, available_links=None, section_budget=MAX_SECTION_RETRIES,
            provider_stop=None):
    """Preserve the best draft, limiting both repair rounds and provider work."""
    rounds = []
    initial = result["audit"]["score"]
    initial_parameters = {
        code: item["score"] for group in ("core_parameters", "extended_parameters")
        for code, item in result["audit"]["parameter_scores"][group].items() if item["score"] is not None
    }
    stalls = spent = 0
    stop = None
    while True:
        before = result["audit"]
        notify("diagnosis", "Identifying failed checks and missing sources")
        links = available_links(result["chapters"]) if available_links else {}
        tasks = plan_actions(result, links)
        pending = [task for task in tasks if task["retry"]]
        snapshot(before, initial, rounds, tasks, "Planning targeted repairs")
        interruption = next((INTERRUPTIONS[t["reason"]] for t in tasks if t["reason"] in INTERRUPTIONS), None)
        if target_met(before):
            stop = "Score above target"
        elif provider_stop == "provider_timeout":
            stop = "Provider timeout budget exhausted"
        elif interruption:
            stop = interruption
        elif not pending and any(t["reason"] == "missing_verdict" for t in tasks):
            stop = "Evidence review budget exhausted"
        elif not pending:
            stop = "No automatic repairs available"
        elif len(rounds) >= MAX_ROUNDS:
            stop = "Repair budget reached"
        elif stalls >= MAX_STALLS:
            stop = "No further progress"
        elif spent >= section_budget:
            stop = "Section retry budget reached"
        if stop:
            break

        number = len(rounds) + 1
        notify("repair", f"Round {number}", count=len(pending))
        chapters = deepcopy(result["chapters"])
        by_id = {ch["chapter_id"]: ch for ch in chapters}
        actions = []
        for task in pending:
            if spent >= section_budget:
                break
            chapter = by_id[task["chapter"]]
            if task["reason"] in RETRYABLE or task["reason"] == "policy_available":
                spent += 1
            outcome = repair(chapter, task, regenerate, number, result["consultation"].get("service_profile"))
            actions.append({**task, "outcome": outcome})
            section = chapter["sections"].get(task["section"], {})
            if section.get("failure_code") in INTERRUPTIONS:
                break

        notify("verification", "Checking citations, safety and cross-chapter consistency")
        candidate = assemble(chapters)
        after = candidate["audit"]
        new_critical = sorted((set(after["critical_failures"]) - set(before["critical_failures"])) |
                              (set(after["mandatory_failures"]) - set(before["mandatory_failures"])))
        verified = approved_repairs(result, candidate, actions)
        tied_but_weaker = (after["score"] == before["score"] and
                           len(failed_parameters(after)) > len(failed_parameters(before)))
        regressed = regressed_parameters(before, after)
        regression = (after["score"] < before["score"] or tied_but_weaker
                      or bool(new_critical or regressed) or not verified)
        full_points = {f"{r['chapter']}/{r['id']}" for r in after["extended"]["details"] if r["points"] == 4}
        resolved = [] if regression else sorted(failed_parameters(before) & full_points)
        describe_changes(actions, candidate, not regression)
        rounds.append(dict(before=before["score"], after=after["score"], actions=actions,
                           parameter_changes=changed_parameters(before, after),
                           retained=not regression, verified=verified, resolved=resolved,
                           new_critical=new_critical, regressed=regressed, chapter_scores=after["chapter_scores"]))
        if regression:
            stop = "Previous draft retained after a regression"
            break
        progress = after["score"] > before["score"] or len(failed_parameters(after)) < len(failed_parameters(before))
        stalls = 0 if progress else stalls + 1
        result = candidate

    result["action_review"] = dict(goal_above=REPAIR_GOAL, initial_score=initial, rounds=rounds,
                                   initial_parameters=initial_parameters if rounds else {},
                                   stop=stop, remaining=tasks, stalls=stalls, section_retries=spent,
                                   section_budget=section_budget, max_rounds=MAX_ROUNDS)
    return result
