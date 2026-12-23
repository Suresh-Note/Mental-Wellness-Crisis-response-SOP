"""Build a case-specific reading plan from independently verified SOP procedures."""

from .agents.consultation import response_targets, TOPIC_SOURCES
from .agents.intent import SUPPORT_TOPICS, indirect
from .agents.routing import candidates
from .audit_rules import REPAIRS, SCORING
from .workflow import read


CONTEXT_GOAL = SCORING.case_goal_above
MAX_REPAIRS = REPAIRS.max_case_repairs


def required_steps(assessment):
    """Choose scope before inspecting the available evidence. Missing items stay required."""
    topics = assessment["concerns"]
    context = assessment.get("request_context", {})
    if assessment["urgent"]:
        return {"WHO-DANGER-2021": "Immediate safety", "WHO-INT-ROUTE": "Emergency route",
                "WHO-SHIFT-READBACK": "Confirm handover"}
    if not candidates(assessment):
        return {}
    if "Medication" in topics:
        return {"WHO-PFA-LIMITS": "Professional boundaries", "WHO-SUICIDE-2026": "Qualified support"}
    if "Clinical questions" in topics:
        return {"WHO-PFA-LIMITS": "Professional boundaries", "WHO-INT-PERSPECTIVE": "Assessment",
                "WHO-SUICIDE-2026": "Qualified support"}
    steps = dict.fromkeys(response_targets(assessment), "")
    if "Privacy" in topics:
        if "WHO-MH-ACCESS" in steps:
            steps["WHO-INT-RECORD"] = "Record safeguards"
        return steps
    if "Handover" in topics:
        steps["WHO-INT-TAKEOVER"] = "Resolve unclear responsibilities"
        steps["WHO-MH-EXCHANGE"] = "Limit information shared during handover"
    if "Training" in topics:
        steps["WHO-INT-TRAINING"] = "Practise a handover"
    if "Follow-up" in topics:
        steps["WHO-INT-FOLLOWUP"] = "Follow-up planning"
    if set(topics).intersection(SUPPORT_TOPICS):
        # A short reply can cite at most three steps. Check secondary concerns too.
        for topic in topics:
            if topic in SUPPORT_TOPICS and topic in TOPIC_SOURCES:
                steps.setdefault(TOPIC_SOURCES[topic], "")
        steps.setdefault("WHO-PFA-14", "Voluntary participation")
        if context.get("scope") == "group":
            steps["WHO-PFA-PRIVACY"] = "Group privacy"
        if context.get("intent") == "professional guidance":
            steps["WHO-PFA-LIMITS"] = "Professional boundaries"
        if "Concentration" in topics:
            steps["WHO-INT-PERSPECTIVE"] = "Concentration and daily activities"
        if "Stress" in topics:
            setting = context.get("setting")
            steps["WHO-STRESS-ROUTINE"] = {"exams": "Exam stress", "work": "Work stress"}.get(setting, "Stress")
        if "Sleep" in topics:
            steps["WHO-STRESS-SLEEP"] = "Sleep and screen use"
        steps["WHO-INT-FOLLOWUP"] = "Follow-up planning"
    return steps


def discussion_prompt(pid, assessment):
    """Editorial questions are separate from the cited action and earn no points."""
    context = assessment["request_context"]
    if assessment["urgent"]:
        return None
    if indirect(context):
        if pid == "WHO-PFA-14":
            return assessment["questions"][0]
        if pid == "WHO-PFA-PRIVACY":
            return assessment["questions"][-1]
        if pid == "WHO-STRESS-ROUTINE" and context["setting"] == "exams":
            return "How could you offer study planning while leaving participation optional?"
        return None
    if pid == "WHO-STRESS-ROUTINE":
        return {"work": "Which part of the workday would you most like to make more manageable?",
                "exams": "What would a manageable study day look like for you?"}.get(context["setting"])
    if pid == "WHO-INT-PERSPECTIVE" and "Concentration" in assessment["concerns"]:
        if "Sleep" in assessment["concerns"]:
            return "What changes do you notice in your focus after a difficult night?"
        return "Which activities have become harder to focus on?"
    if pid == "WHO-STRESS-SLEEP":
        return "What usually happens in the time before you try to sleep?"
    if pid == "WHO-INT-FOLLOWUP":
        return "What would you like to review at the next conversation?"
    return None


def build_context_audit(assessment, scope, plan, corpus, response_ids, summarize):
    """Measure the selected international chapters and coverage of the case plan.

    The initial plan inherits the response's verified citations. Repairs may link
    existing procedures from the reviewed manual, never generate clinical claims.
    """
    required = required_steps(assessment)
    context = dict(goal_above=CONTEXT_GOAL, target_met=False, score=None, initial_score=None,
                   chapters=[], chapter_score=None, checks=[], steps=[], missing=[], rounds=[],
                   required=len(required), covered=0, limitations=[])
    if not required:
        return {**context, "stop": "Clarify the question before selecting SOP chapters."}

    # CH-04 and CH-05 share the danger passage. Use its first occurrence.
    references = {}
    for chapter in plan:
        for section in chapter["sections"]:
            pid = section["citation"]
            if pid in required:
                references.setdefault(pid, (chapter["id"], section["title"]))
    selected = {chapter for chapter, _ in references.values()}
    for item in read("data/sources/international_procedures.json"):
        if item["passage"]["id"] in required:
            selected.add(item["chapter"])
    route = assessment.get("routing", {})
    if route.get("chapter"):
        selected.add(route["chapter"])
    # A missing passage must never shrink the scope of a case.
    for topic, chapters in candidates(assessment).items():
        if topic != route.get("topic"):
            selected.add(chapters[0])
    context["chapters"] = sorted(selected)
    details = [row for row in scope["details"] if row["chapter"] in selected]
    groups, base = summarize(details)
    context.update(chapter_score=base, checks=list(groups.values()))
    context["limitations"] = [f"{row['chapter']} · {row['name']}" for row in details
                              if row["points"] is not None and row["points"] < 4]
    guides = scope.get("chapter_responses", {})
    unavailable = [key for key in sorted(selected) if guides.get(key, {}).get("status") != "ready"]
    available = {pid for pid, (chapter, _) in references.items() if pid in corpus
                 and corpus[pid].procedure and chapter not in unavailable and pid in guides[chapter]["citations"]}
    covered = set(response_ids).intersection(available)

    def score(ids):
        return round(base * len(ids) / len(required), 2)

    context["initial_score"] = score(covered)
    for _ in range(MAX_REPAIRS):
        missing = [pid for pid in required if pid not in covered]
        if not missing:
            break
        # Fill primary actions before continuity steps. Never accept a substitute
        # for a missing citation or retry a known evidence gap.
        additions = [pid for pid in missing if pid in available]
        primary = [pid for pid in additions if references[pid][0] != "CH-10"]
        additions = primary or additions
        if not additions:
            break
        candidate = covered.union(additions)
        if score(candidate) <= score(covered):
            break
        context["rounds"].append({"before": score(covered), "after": score(candidate), "added": additions})
        covered = candidate

    context.update(covered=len(covered), score=score(covered))
    for pid, label in required.items():
        if pid not in covered:
            context["missing"].append(pid)
            continue
        chapter, section = references[pid]
        context["steps"].append({"chapter": chapter, "section": section, "citation": pid,
                                 "label": label or section,
                                 "action": corpus[pid].procedure.action,
                                 "question": discussion_prompt(pid, assessment),
                                 "origin": "response" if pid in response_ids else "manual"})
    if unavailable:
        context["stop"] = "Verify the evidence for " + ", ".join(unavailable) + "."
    elif context["missing"]:
        context["stop"] = "Required procedures have no verified source."
    elif context["score"] <= CONTEXT_GOAL:
        context["stop"] = "Review the remaining chapter findings."
    else:
        context.update(target_met=True, stop="All required steps linked. Context target met.")
    return context


def format_context(context):
    if context["score"] is None:
        return "Case SOP unscored. " + context["stop"]
    return (f"Case SOP {context['score']:g}/100. Target > {context['goal_above']}. "
            f"{context['covered']}/{context['required']} steps linked. "
            f"Chapters {', '.join(context['chapters'])}. {context['stop']}")
