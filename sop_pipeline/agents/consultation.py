"""Structure a fictional consultation without inferring a diagnosis or predicting risk."""

import re
from contextlib import closing
from typing import Literal
from unicodedata import normalize

from pydantic import Field, ValidationError

from .safety import IDENTIFIERS, URGENT
from .intent import indirect, recipient, request_context, support_focus, support_questions
from ..models import Passage, Record
from ..retrieval import PassageIndex
from ..validation import INSTRUCTION_LIKE
from ..workflow import read

EMERGENCY = ("If there is immediate danger, contact local emergency services now. "
             "This workspace does not send alerts. Do not wait for an AI response.")
RED_FLAGS = re.compile(
    r"\b(?:not safe|unsafe right now|end it all|"
    r"no reason to live|taken too many|trouble breathing|difficulty breathing|shortness of breath|"
    r"chest pain|unconscious|bleeding|want to disappear|"
    r"(?:can['’]?t|cannot|unable to) (?:stay|keep (?:myself|themselves)) safe|"
    r"(?:(?:harm|hurt|kill)(?:ing|s)?|cut(?:ting|s)?) (?:myself|yourself|himself|herself|themselves|someone|others)|"
    r"(?:end(?:ing)?|tak(?:e|ing)) (?:my|their|his|her) (?:own )?life|"
    r"(?:want(?:s|ing)?|wish(?:es)?) to (?:die|be dead)|"
    r"(?:do not|don['’]?t|does not|doesn['’]?t|no longer) want to (?:live|be alive)|"
    r"(?:better off|wish i (?:were|was)) dead|thoughts? of death)\b", re.I)
CONCERNS = {
    "Sleep": r"\b(?:sleep\w*|awake|insomnia|bedtime|waking|wake up|restless nights?|nightmares?)\b",
    "Stress": r"\b(?:stress\w*|overwhelm\w*|pressure|burn(?:ed|t)?[ -]?out|worr\w+|emotionally drained)\b",
    "Concentration": r"\b(?:focus\w*|concentrat\w*|pay attention|attention span|easily distracted)\b",
    "Mood": (r"\b(?:sad(?:ness)?|low mood|feel(?:ing)? (?:down|empty|low|numb)|hopeless\w*|depress\w*|"
             r"lost interest|no motivation|stopped enjoying|no longer enjoy|mood (?:swings?|chang\w*)|"
             r"nothing (?:brings me joy|feels enjoyable)|crying|worthless)\b"),
    "Anxiety": r"\b(?:anxi\w*|panic\w*|afraid|fear\w*|nervous|on edge|racing thoughts|mind (?:keeps )?racing)\b",
    "Grief": r"\b(?:grie(?:f|v\w+)|bereav\w+|mourning|passed away|(?:parent|father|mother|friend|partner) died)\b",
    "Distressing memories": r"\b(?:trauma\w*|flashbacks?|nightmares?|intrusive memories|reliving)\b",
    "Difficult emotions": r"\b(?:anger|angry|irritab\w*|break[ -]?up|divorce|snapping at|not coping|isn['’]t coping)\b",
    "Clinical questions": (r"\b(?:diagnos\w*|hallucinat\w*|hear(?:ing)? voices|intrusive thoughts?|"
                           r"relaps\w*|mental health concerns?|mental health assessment)\b"),
    "Referral": (r"\b(?:referr\w*|refer me|see a specialist|(?:find\w*|see\w*|reach|speak to|talk to|contact|need) "
                 r"(?:a |an |another )?(?:counsell?or|therapist|psychiatrist|psychologist|mental health professional)|"
                 r"mental health support|seek help|(?:start|get|access) (?:therapy|counselling|counseling))\b"),
    "Follow-up": r"\b(?:follow[ -]?up|check[ -]?in|next appointment|miss(?:ed|ing) (?:my |an? )?appointment|discharge planning|after discharge)\b",
    "Handover": r"\b(?:hand[ -]?over|handoffs?|shift change\w*|change of shift|on[ -]call|receiving team|responsible for my care)\b",
    "Social connection": (r"\b(?:withdraw(?:ing|n)?(?!\s+(?:(?:my|their|the)\s+)?(?:consent|permission))|"
                          r"isolat\w*|lonel\w*|feel(?:ing)? alone|(?:no one|someone) to talk to|"
                          r"avoid\w* friends|no support)\b"),
    "Supporting someone": r"\b(?:support|help) (?:my|a|an) (?:friend|partner|relative|colleague|family member)\b",
    "Privacy": (r"\b(?:confidential\w*|permission|privacy|consent|disclos\w*|"
                r"(?:consultation|medical|clinical|counsell?ing|mental health|therapy|session|patient) (?:records?|notes?)|"
                r"(?:my|their|the patient's) (?:records?|notes?)|access to (?:the )?(?:records?|notes?)|"
                r"(?:employer|family|parents?).{0,35}(?:information|visits?|sessions?|appointments?))\b"),
    "Medication": (r"\b(?:medication\w*|medicine\w*|doses?|dosage\w*|prescri\w*|tablets?|meds|pills?|"
                   r"antidepressants?|antipsychotics?|side effects?|\d+\s*mg)\b"),
    "Accessibility": r"\b(?:interpreter|interpretation services|accessible format|large print|screen reader|sign language)\b",
    "Incident reporting": r"\b(?:incident report\w*|report (?:a |an )?(?:patient )?safety incident|patient safety incident)\b",
    "Training": r"\b(?:staff training|team training|train (?:our|the) (?:team|staff)|staff competencies)\b",
    "Professional boundaries": r"\b(?:scope of practice|role boundaries|professional boundaries|limits of (?:my|our) role)\b",
}
QUESTIONS = {
    "Sleep": "What is a typical night like, and how do you feel the next day?",
    "Stress": "What has felt hardest lately, and what has helped, even a little?",
    "Concentration": "Which everyday tasks have become harder to manage?",
    "Mood": "How has your mood changed, and what still feels meaningful or manageable?",
    "Anxiety": "When do you notice this feeling most, and what happens in those moments?",
    "Referral": "What would make it easier to discuss a referral?",
    "Follow-up": "What timing and way of getting in touch would work for you?",
    "Social connection": "Who, if anyone, do you feel comfortable talking with?",
    "Supporting someone": "What have you noticed, and what kind of support has the person asked for?",
    "Privacy": "What would you like to know about how information is shared?",
    "Medication": "What concerns would you like to discuss with your prescribing clinician?",
    "Grief": "Would you like to talk about the loss, or focus on what would help today?",
    "Distressing memories": "Without going into details, how are these memories affecting your day?",
    "Difficult emotions": "When are these feelings hardest to manage, and what support would you prefer?",
    "Clinical questions": "What have you noticed, and what would you like a qualified clinician to clarify?",
    "Handover": "Which responsibilities or next steps still need confirmation from the receiving team?",
    "Accessibility": "What language or format would make this information easier for you to use?",
    "Incident reporting": "Which part of the reporting process would you like to clarify?",
    "Training": "Which communication skills would the team like to practise?",
    "Professional boundaries": "Which responsibility would you like to clarify before continuing?",
}


class Consultation(Record):
    # Read archived consultation records without changing their audit fingerprints.
    reply_mode: Literal["benchmark", "self-correction"] | None = None
    service_profile: Literal["training", "sample", "organisation"] | None = None
    role: Literal["Psychiatrist", "Psychologist"]
    case_id: str
    text: str = Field(min_length=1, max_length=1200)
    immediate_concern: bool = Field(strict=True)


def needs_safety_notice(text, declared=False):
    normalized = " ".join(normalize("NFKC", text).split())
    return bool(declared or URGENT.search(normalized) or RED_FLAGS.search(normalized))


def assess(request):
    case = Consultation.model_validate(request)
    presets = read("config/clinical_cases.json")
    preset = presets.get(case.case_id)
    if not preset and case.case_id != "custom":
        raise ValueError("Unknown consultation type.")
    text = normalize("NFKC", case.text)
    if preset and text != preset["description"]:
        raise ValueError("Choose a custom case to change the consultation text.")
    if IDENTIFIERS.search(text) or INSTRUCTION_LIKE.search(text):
        raise ValueError("Remove identifying details or instructions. Use only a fictional account.")
    urgent = needs_safety_notice(text, case.immediate_concern or (preset and preset["urgent"]))
    concerns = [name for name, pattern in CONCERNS.items() if re.search(pattern, text, re.I)]
    related = set(preset["chapters"] if preset else [3, 4, 6, 10])
    if "Privacy" in concerns:
        related.update((8, 9))
    if "Medication" in concerns:
        related.update((1, 2, 6))
    if "Follow-up" in concerns or "Referral" in concerns:
        related.update((6, 10))
    if case.case_id == "custom":
        for topic, chapters in {"Handover": (2, 7, 9), "Accessibility": (11,), "Training": (11,),
                                "Incident reporting": (9, 12), "Professional boundaries": (1, 2)}.items():
            if topic in concerns:
                related.update(chapters)
    if urgent:
        related = {4, 5, 7}
    questions = [QUESTIONS[name] for name in sorted(concerns, key=lambda n: n not in {"Privacy", "Medication"})]
    if not questions:
        questions.append("What would you most like us to address together today?")
    questions.insert(0, "What has changed, when did it start, and what would you like help with first?")
    focus = ("Review physical health, current treatment and any medication concerns directly."
             if case.role == "Psychiatrist" else
             "Explore daily functioning, coping and the person's goals. Route medication questions to a prescriber.")
    context = request_context(text, urgent, concerns)
    if indirect(context):
        questions = support_questions(context)
        focus = support_focus(context)
        related.add(4)
        if context["scope"] == "group":
            related.add(8)
    return {**case.model_dump(exclude_none=True), "concerns": concerns, "urgent": urgent,
            "request_context": context,
            "related": [f"CH-{n:02}" for n in sorted(related)],
            "questions": [] if urgent else questions[:3], "focus": focus}


# Both writers use the same order and scope. No topic supplies a claim by itself.
TOPIC_SOURCES = {
    "Sleep": "WHO-STRESS-SLEEP", "Stress": "WHO-STRESS-ROUTINE",
    "Social connection": "WHO-STRESS-CONNECT", "Anxiety": "WHO-PFA-14",
    "Concentration": "WHO-PFA-14", "Mood": "WHO-PFA-14", "Grief": "WHO-PFA-14",
    "Distressing memories": "WHO-PFA-14", "Referral": "WHO-SUICIDE-2026",
    "Difficult emotions": "WHO-PFA-14", "Clinical questions": "WHO-SUICIDE-2026",
    "Supporting someone": "WHO-PFA-14",
    "Follow-up": "WHO-CHECK-IN", "Accessibility": "WHO-RIGHTS-FORMATS",
    "Incident reporting": "WHO-SAFETY-LEARNING", "Training": "WHO-SAFETY-TEAM",
    "Professional boundaries": "WHO-PFA-LIMITS",
}

OPTIONS = {
    "WHO-DANGER-2021": "If there is immediate danger, let’s contact local emergency services now.",
    "WHO-MH-ACCESS": "Access should be limited to authorised people who need the information for their work.",
    "WHO-PFA-PRIVACY": "I respect your privacy. Let’s check the rules and any exceptions before I give you a definite answer.",
    "WHO-RIGHTS-CORRECTION": "You can request a correction if something in your record is factually inaccurate.",
    "WHO-RIGHTS-FORMATS": "Would an interpreter or an accessible format make this discussion easier for you?",
    "WHO-CHECK-IN": "Would you like to discuss a time and a comfortable way to check in?",
    "WHO-PFA-RETURN": "If today isn’t the right time, you can ask for support later.",
    "WHO-SUICIDE-2026": "Would you like to discuss reaching a qualified health professional or counsellor?",
    "WHO-SHIFT-ROLE": "Let’s make sure you know who is responsible for your care during this shift.",
    "WHO-SHIFT-READBACK": "Could the receiving clinician repeat the key points and read the notes back to confirm the handover?",
    "WHO-STRESS-SLEEP": "If stress is affecting sleep, would reducing screen use before bed feel manageable?",
    "WHO-STRESS-ROUTINE": "Could we choose one part of your day to make more predictable with a simple routine?",
    "WHO-STRESS-CONNECT": "Is there someone you trust who you would like to talk with?",
    "WHO-PFA-14": "We can go at your pace. You can choose how much you want to share.",
    "WHO-PFA-LIMITS": "Before offering support, could we clarify our role and where our responsibilities end?",
    "WHO-SAFETY-TEAM": "Could the team practise communication and teamwork as part of staff development?",
    "WHO-SAFETY-LEARNING": "Could we use the patient safety reporting process to learn from the incident and improve care?",
}

OPENINGS = {
    "Sleep": "Let’s start with what your nights are like and how you feel the next day.",
    "Stress": "It sounds like there is a lot to manage. Which part feels hardest right now?",
    "Anxiety": "We can talk about the moments you feel on edge and what you would like to be different.",
    "Mood": "Thank you for sharing how you’ve been feeling. What changes have you noticed in daily life?",
    "Grief": "I’m sorry for your loss. We can spend this time on whatever feels most important to you.",
    "Distressing memories": "We can focus on what you are experiencing now without revisiting the details.",
    "Difficult emotions": "We can take a moment to explore the feelings that have been difficult to manage.",
    "Clinical questions": "I can help you prepare for a conversation with a clinician. This draft cannot determine a diagnosis.",
    "Concentration": "Let’s explore where you notice the change in your attention most.",
    "Social connection": "Would it help to talk about what connection with other people feels like at the moment?",
    "Supporting someone": "It sounds like you’re looking for a way to support someone you care about.",
    "Follow-up": "Let’s check who will be responsible for your care and how you can reach them.",
    "Handover": "Let’s clarify what is being handed over and who is taking responsibility.",
    "Referral": "We can explore the kind of support you would prefer and any concerns about a referral.",
    "Training": "Let’s identify the skills the team wants to practise together.",
    "Incident reporting": "Let’s clarify the reporting route with the service before recording any details.",
    "Professional boundaries": "We can check the service’s scope of practice before assigning any duties.",
    "Accessibility": "Let’s find a way to communicate that works for you.",
}


def response_targets(assessment):
    """Select required references independently of what retrieval happened to find."""
    concerns = assessment["concerns"]
    text = assessment["text"]
    if assessment["urgent"]:
        return ["WHO-DANGER-2021"]
    if "Medication" in concerns:
        return []
    context = assessment.get("request_context", {})
    if concerns and indirect(context):
        # Offer choice before practical options. A group discussion also needs a privacy boundary.
        targets = ["WHO-PFA-14"]
        if context["scope"] == "group":
            targets.append("WHO-PFA-PRIVACY")
        if "Supporting someone" in concerns:
            targets.append("WHO-SUICIDE-2026")
        targets.extend(TOPIC_SOURCES[c] for c in concerns if c in TOPIC_SOURCES)
        return list(dict.fromkeys(targets))[:3]
    if "Supporting someone" in concerns and "Privacy" not in concerns:
        return ["WHO-PFA-14", "WHO-SUICIDE-2026"]
    if "Privacy" in concerns:
        targets = []
        if re.search(r"\b(?:correct\w*|amend\w*|inaccurate|wrong|errors?|mistake)\b", text, re.I):
            targets.append("WHO-RIGHTS-CORRECTION")
        if re.search(r"\b(?:records?|notes?)\b", text, re.I):
            targets.append("WHO-MH-ACCESS")
        return [*targets, "WHO-PFA-PRIVACY"]
    if "Handover" in concerns:
        if "Training" in concerns:
            return ["WHO-SAFETY-TEAM", "WHO-SHIFT-READBACK", "WHO-SHIFT-ROLE"]
        return ["WHO-SHIFT-READBACK", "WHO-SHIFT-ROLE"]
    if "Referral" in concerns and re.search(r"\b(?:declin\w*|refus\w*|not ready|come back|return|later)\b", text, re.I):
        return ["WHO-PFA-RETURN"]
    return list(dict.fromkeys(TOPIC_SOURCES[c] for c in concerns if c in TOPIC_SOURCES))[:3]


def exam_stress(assessment):
    return ("Stress" in assessment["concerns"] and not assessment["urgent"]
            and assessment.get("request_context", {}).get("setting") == "exams"
            and "WHO-STRESS-ROUTINE" in response_targets(assessment))


def support_opening(assessment):
    context = assessment["request_context"]
    target = recipient(context)
    role = context["audience"]
    concern = next((item.lower() for item in assessment["concerns"] if item != "Supporting someone"), None)
    setting = context["setting"]
    subject = "exam stress" if exam_stress(assessment) else concern
    if setting == "work":
        subject = (subject or "support") + " at work"
    elif setting == "exams" and not exam_stress(assessment):
        subject = (subject or "support") + " around exams"
    elif setting == "studies":
        subject = (subject or "support") + " during studies"
    about = f" about {subject}" if subject else ""
    if role == "supporter":
        return f"To start a conversation{about}, you could ask {target} what kind of support they would welcome."
    if context["scope"] == "group":
        return (f"As a {role}, you could open a conversation with {target}{about} "
                "without asking anyone to describe a personal experience in front of the group.")
    return f"As a {role}, you could ask {target} what they would most like to discuss{about}."


def support_options(assessment):
    target = recipient(assessment["request_context"])
    schedule = "a daily study schedule" if exam_stress(assessment) else "a daily schedule"
    return {
        "WHO-PFA-14": f"Let {target} decide how much to share. Make it clear that listening without speaking is fine.",
        "WHO-PFA-PRIVACY": f"Offer {target} a private way to raise concerns. Respect confidentiality where appropriate and explain its limits.",
        "WHO-STRESS-ROUTINE": f"Invite {target} to sketch {schedule} and choose how to organise their time.",
        "WHO-STRESS-SLEEP": f"Ask whether {target} would like to discuss reducing screen use before sleep if stress affects their rest.",
        "WHO-STRESS-CONNECT": f"Ask whether {target} would like to talk with someone they trust.",
        "WHO-SUICIDE-2026": f"Ask whether {target} would welcome help contacting a qualified health worker or counsellor.",
    }


def introduction(assessment, targets):
    concerns = assessment["concerns"]
    if assessment["urgent"]:
        return "Thank you for telling me. Let’s focus on your immediate safety together."
    if "Medication" in concerns:
        return "Thank you for raising this. Let’s review your question with the prescribing clinician."
    if indirect(assessment.get("request_context", {})):
        return support_opening(assessment)
    if assessment.get("request_context", {}).get("audience") == "group":
        members = assessment["request_context"]["recipient"]
        subject = "exam stress" if exam_stress(assessment) else concerns[0].lower() if concerns else "your concerns"
        if members == "people":
            return f"People in a group can experience {subject} differently. What would each of you like help with?"
        together = "As a group" if members == "group" else f"As {members}"
        return f"{together}, you may experience {subject} differently. What would each of you like help with?"
    if exam_stress(assessment):
        return "Exams can feel demanding. Which part of preparing for them feels hardest at the moment?"
    if "Privacy" in concerns:
        if re.search(r"\b(?:how long|retention|retain\w*|delet\w*)\b", assessment["text"], re.I):
            return "I can’t confirm a retention period here. Let’s check the service’s records policy before giving you a timeframe."
        if "WHO-RIGHTS-CORRECTION" in targets:
            return "Let’s identify the detail in your record that you would like reviewed."
        return "It makes sense to want to know who can see your information."
    if "WHO-PFA-RETURN" in targets:
        return "I respect your choice about routine support."
    if "Handover" in concerns:
        return OPENINGS["Handover"]
    if "Supporting someone" in concerns:
        return OPENINGS["Supporting someone"]
    if ({"Stress", "Anxiety"}.issubset(concerns) and "Sleep" not in concerns
            and assessment["request_context"]["setting"] == "work"):
        return ("You mentioned strain at work. When do you feel most on edge, "
                "and which part of your workday would you like to discuss first?")
    if {"Sleep", "Concentration"}.issubset(concerns):
        place = "at work" if assessment["request_context"]["setting"] == "work" else "during the day"
        return (f"You mentioned both sleep and difficulty focusing {place}. "
                "Would you like to start with sleep or with the tasks that feel hardest?")
    if "Stress" in concerns and "Sleep" in concerns:
        return "It sounds like you’ve been dealing with a lot. Could we start with how things have been at night?"
    for topic in ("Clinical questions", "Grief", "Distressing memories", *concerns):
        if topic in concerns and topic in OPENINGS:
            return OPENINGS[topic]
    return "I’d like to understand what you need before suggesting a next step."


SUPPORT_SEARCH = {
    "WHO-STRESS-ROUTINE": "daily schedule manage time efficiently",
    "WHO-STRESS-SLEEP": "reduce screen use electronic devices before sleep",
    "WHO-STRESS-CONNECT": "share concerns feelings trusted people",
    "WHO-PFA-14": "avoid pressure to describe what they have been through",
    "WHO-PFA-PRIVACY": "respect privacy keep story confidential when appropriate",
    "WHO-SUICIDE-2026": "support from a qualified health worker or counsellor",
}


def response_evidence(assessment, chapters):
    """Search accepted WHO steps by task. Only the approved ID can satisfy each requirement."""
    pool = {}
    for chapter in chapters:
        for section in chapter["sections"].values():
            p = section.get("passage")
            if p and section.get("status") == "supported" and p.get("id", "").startswith("WHO-"):
                try:
                    pool[p["id"]] = Passage.model_validate(p)
                except ValidationError:
                    continue
    return retrieve_reply_evidence(assessment, pool)


def retrieve_reply_evidence(assessment, pool):
    """Use the same evidence search for saved chapters and standalone model comparisons."""
    required = response_targets(assessment)
    context = assessment.get("request_context", {})
    hits, trace = {}, []
    if not required:
        return hits, trace
    with closing(PassageIndex(list(pool.values()), include_actions=True, hybrid=True)) as index:
        for pid in required:
            query = pid
            if pid in SUPPORT_SEARCH and context:
                query = " ".join([context["intent"], context["audience"], context["recipient"], context["scope"],
                                  context["setting"], *assessment["concerns"], SUPPORT_SEARCH[pid]])
            ranked = [p.id for p in index.search(query)]
            similarity = index.semantic_matches
            retry = False
            if similarity and pid not in ranked:
                # Dense neighbours can displace a pinned passage. Only an exact lookup
                # in this same approved pool may recover the missing requirement.
                retry = True
                ranked.extend(p.id for p in index.search(pid) if p.id == pid)
            found = pid in ranked
            trace.append({"query": query, "required": pid, "matches": ranked, "found": found})
            if similarity:
                trace[-1]["minilm_similarity"] = similarity
                trace[-1]["exact_retry"] = retry
            if found:
                hits[pid] = pool[pid].model_dump()
    return hits, trace


def compose(assessment, chapters):
    """Offer only options whose exact supporting step survived evidence review."""
    accepted, _ = response_evidence(assessment, chapters)
    return controlled_reply(assessment, accepted)


def controlled_reply(assessment, accepted):
    """Produce fixed wording only for matched evidence IDs."""
    targets = response_targets(assessment)
    options = OPTIONS
    if exam_stress(assessment):
        options = {**OPTIONS, "WHO-STRESS-ROUTINE":
                   "Would you like to sketch a daily study schedule together and choose one manageable task to start with?"}
    if indirect(assessment.get("request_context", {})):
        options = {**OPTIONS, **support_options(assessment)}
    elif "Supporting someone" in assessment["concerns"]:
        options = {**OPTIONS,
                   "WHO-PFA-14": "You can listen and let them choose how much they want to share.",
                   "WHO-SUICIDE-2026": "Would they like support contacting a qualified health worker or counsellor?"}
    suggestions = [{"citation": key, "text": options[key]} for key in targets if key in accepted]
    return {"opening": introduction(assessment, targets), "suggestions": suggestions, "review_required": True}
