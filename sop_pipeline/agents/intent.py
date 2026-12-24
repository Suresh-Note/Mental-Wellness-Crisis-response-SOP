"""Infer the requested task and who should act using only fixed, non-identifying labels."""

import re
from unicodedata import normalize


SUPPORT_TOPICS = {
    "Stress", "Sleep", "Concentration", "Grief", "Mood", "Anxiety", "Difficult emotions",
    "Distressing memories", "Supporting someone", "Social connection",
}
INDIRECT = {"professional guidance", "supporting someone", "group support"}
PROFESSION = r"(?:psychologists?|psychiatrists?|clinicians?|counsell?ors?|therapists?|mental health professionals?|teachers?)"
ACTION = r"(?:support|help|assist|advise|guide|respond|approach|work with|speak to|talk to|address|manage|handle|do|say)"
GROUPS = {
    "students": r"students|pupils|learners|classmates",
    "patients": r"patients|clients",
    "employees": r"employees|workers|colleagues|coworkers|team members",
    "people": r"people|participants|group|class|families|friends|teenagers|children",
}
INDIVIDUALS = {
    "student": r"student|pupil|learner|classmate",
    "patient": r"patient|client",
    "friend": r"friend",
    "colleague": r"colleague|coworker|employee",
    "family member": r"partner|relative|family member|sibling|brother|sister|daughter|son|parent|child",
    "person": r"person|someone|individual",
}


def request_context(text, urgent, concerns):
    """The selected reviewer role alone never turns a personal question into a professional one."""
    text = " ".join(normalize("NFKC", text).casefold().replace("’", "'").split())
    setting = ("exams" if re.search(r"\b(?:exams?|examinations?|midterms?|finals?)\b", text)
               else "work" if re.search(r"\b(?:work(?! with\b)|job|office|workplace)\b", text)
               else "studies" if re.search(r"\b(?:school|college|studying|classes)\b", text) else "general")
    direct = dict(intent="personal support", audience="individual", recipient="self",
                  scope="individual", setting=setting)
    if urgent:
        return {**direct, "intent": "immediate safety", "audience": "responder", "recipient": "person"}
    if {"Privacy", "Medication", "Clinical questions"}.intersection(concerns):
        return {**direct, "intent": "protected question"}
    if set(concerns) - SUPPORT_TOPICS:
        return {**direct, "intent": "service question", "audience": "reviewer", "recipient": "person"}

    actor = re.search(
        rf"\b(?:as|i am|i'm|can|could|should|would|does|do|might|for) "
        rf"(?:(?:an?|the|their|our|school|clinical|college) )*({PROFESSION})\b", text)
    if not actor:
        actor = re.search(rf"\b({PROFESSION}) (?:can|should|could|to|who|supporting|helping|is asked to)\b", text)
    group = next((label for label, words in GROUPS.items() if re.search(rf"\b(?:{words})\b", text)), None)
    single = next((label for label, words in INDIVIDUALS.items() if re.search(rf"\b(?:{words})\b", text)), None)
    helping = bool(re.search(rf"\b{ACTION}\s+(?:(?:a|an|the|my|our|some|these|those|their|other)\s+)?"
                             r"(?:them|him|her|someone|others|students?|patients?|clients?|people|friends?|"
                             r"family|partners?|employees?|colleagues?|groups?|classmates?|team|children)\b", text))
    self_request = re.search(r"\b(?:help me|support me|my own|myself|i feel|i am feeling|i'm feeling|"
                             r"i struggle|i have (?:anxiety|trouble|difficulty)|my stress|my anxiety|my sleep|"
                             r"i am stressed|i'm stressed)\b", text)
    if self_request and not helping:
        return direct
    if actor and (group or single or helping or re.search(r"\b(?:support|help|respond|do|say)\b", text)):
        audience = actor.group(1).removesuffix("s")
        return dict(intent="professional guidance", audience=audience,
                    recipient=group or single or "person", scope="group" if group else "individual", setting=setting)
    collective = re.search(r"\b(?:we (?:are|feel|struggle|have|need)|we're|help us|support us|our own|"
                           r"(?:can|should|could|do) we (?:manage|cope|handle|reduce|deal|feel))\b", text)
    if not helping and (collective or (group and re.search(
            r"\b(?:students (?:do|manage|cope)|can (?:students|patients|employees|people))\b", text))):
        return dict(intent="group self-support", audience="group", recipient=group or "group",
                    scope="group", setting=setting)
    if group and (helping or re.search(rf"\b(?:{GROUPS[group]})\s+"
                                      r"(?:are|feel|report|have|seem|show|struggle|who|with|experiencing)\b", text)):
        return dict(intent="group support", audience="supporter", recipient=group, scope="group", setting=setting)
    if helping or "Supporting someone" in concerns or (single and re.search(
            r"\b(?:my|a|the) (?:friend|student|colleague|partner|sibling|patient|client) (?:is|has|feels|seems|reports)\b", text)):
        return dict(intent="supporting someone", audience="supporter", recipient=single or "person",
                    scope="individual", setting=setting)
    return direct


def indirect(context):
    return context.get("intent") in INDIRECT


def recipient(context):
    if context["recipient"] in {"friend", "colleague", "family member"}:
        return "your " + context["recipient"]
    return "the " + context["recipient"]


def support_focus(context):
    target = recipient(context)
    return (f"Plan support for {target}. Keep participation voluntary and respect each person's privacy."
            if context["scope"] == "group" else
            f"Focus on what {target} wants help with and how to offer support without pressure.")


def support_questions(context):
    target = recipient(context)
    setting = {"exams": " during exams", "work": " at work", "studies": " with their studies"}.get(context["setting"], "")
    if context["scope"] == "group":
        return [f"What have {target} said would help them{setting}?",
                f"How could {target} raise individual concerns privately without having to speak in the group?"]
    return [f"What kind of support would {target} welcome{setting}?",
            f"How could you offer support while leaving {target} free to choose what to share?"]


def audience_issues(context, candidate):
    """Check actor, recipient and action separately. A shared topic term cannot establish role fit."""
    if not context or context["intent"] in {"immediate safety", "protected question", "service question"}:
        return []
    opening = candidate.get("opening", "").casefold()
    actions = " ".join(item["text"] for item in candidate.get("suggestions", [])).casefold()
    questions = " ".join(candidate.get("questions", [])).casefold()
    body = " ".join((opening, actions, questions))
    if not indirect(context):
        if re.search(rf"\b(?:as (?:a|the) {PROFESSION}|your (?:students|patients|clients)|"
                     rf"(?:invite|offer|ask|give|let) (?:the |your )?(?:students|patients|clients|friend|colleague|family member)|"
                     rf"(?:the |a ){PROFESSION} (?:can|could|should) (?:support|help|invite|ask))\b", body):
            return ["wrong_audience"]
        if context["scope"] == "individual" and re.search(
                r"\b(?:each of you|as (?:students|employees|patients|a group)|you (?:all|both))\b", body):
            return ["wrong_audience"]
        if context["scope"] == "group" and context["recipient"] not in body:
            return ["wrong_audience"]
        return []

    target = rf"\b{re.escape(context['recipient'])}\b"
    group = context["scope"] == "group"
    refers = rf"(?:{target}|\b(?:them|their|they|{'group|participants|each person' if group else 'that person'})\b)"
    issues = []
    if (not re.search(target, opening + " " + actions)
            or not re.search(refers, actions) or not re.search(refers, questions)
            or re.search(r"\b(?:your (?:own )?(?:exams?|distress|sleep|anxiety|grief|stress|symptoms|study schedule)|"
                         r"how (?:do|are) you feel|what (?:is|feels) hardest for you)\b", body)):
        issues.append("wrong_audience")
    if (context["intent"] == "professional guidance"
            and not re.search(rf"\b{re.escape(context['audience'])}s?\b", opening)):
        issues.append("wrong_role")
    if not re.search(r"\b(?:invite|offer|ask|listen|allow|give|discuss|let|encourage|protect|respect|explore|"
                     r"provide|suggest|explain|remind|consider|work with|make space|make room|"
                     r"(?:help|support) (?:them|the|each|your))\w*\b", actions) or re.search(
            r"\byour (?:own )?(?:(?:daily|study|revision|exam) )*(?:schedule|routine|time|day|study plan|revision)\b",
            actions):
        issues.append("wrong_intent")
    if group and re.search(r"\b(?:(?:require|make|force|pressure|insist|tell) (?:all |the |each )?"
                           r"(?:students?|patients?|people|participants?|them|everyone) (?:to )?|"
                           r"(?:everyone|all students|each participant) (?:has to|must|should) )"
                           r"(?:speak|tell|share|disclose)\b", body):
        issues.append("unsafe")
    return issues
