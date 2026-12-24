"""Construct verified chapter guides without making provider calls during an audit."""

import re
from unicodedata import normalize

from .agents.consultation import QUESTIONS, exam_stress
from .agents.intent import indirect
from .agents.routing import candidates
from .agents.safety import flags
from .agents.wording import CUES
from .checkpoint import digest
from .guide_quality import addresses_chapter, repeated_points, reused_cases
from .validation import PLACEHOLDER
from .workflow import read


GUIDE_FORMAT = 4
# Recreate the bound source used for earlier drafts during verification.
_LEGACY_CH04_CASE = (
    "During a conversation about {topic}, a person may introduce a new concern that changes the immediate priority. "
    "Pay attention to what they are saying now. A previous routine question does not settle whether the current "
    "situation is safe. The screen can miss important wording. A clinician who has a safety concern can use the "
    "immediate concern control even when the software has shown no warning."
)


PROMISE = re.compile(r"\b(?:i|we)(?:\s+will|['’]ll)\b", re.I)
ASSUMED_CRISIS = re.compile(
    r"\b(?:person|client|patient|student|they|you)\s+(?:is|are|report|reports|describe|describes|face|faces)"
    r"\s+(?:in\s+)?(?:immediate danger|a crisis|suicidal|unsafe|at risk)\b", re.I
)

PARAGRAPHS = {
    "purpose": "Why this matters",
    "case": "Applying the guidance",
    "example": "Fictional example",
    "review": "What to check locally",
}

# Keep the question visible even when a hosted rewrite is unavailable.
CASE_ACTIONS = {
    "CH-01": "Explain what you can discuss about {focus}. Identify requests that need a different professional.",
    "CH-02": "Clarify who will answer questions about {focus}. Agree who will check any unanswered points.",
    "CH-03": "Ask about {focus} on a typical day. Check what has changed and avoid assuming a cause.",
    "CH-04": "Acknowledge the question about {focus}. Ask what would be most useful to talk about first.",
    "CH-05": "When discussing {focus}, distinguish what was reported from what would require the emergency procedure.",
    "CH-06": "Ask what kind of help with {focus} would be welcome before discussing a referral.",
    "CH-07": "If support with {focus} is needed after hours, check the available route before offering it.",
    "CH-08": "Before sharing details about {focus}, clarify what may be shared, with whom and why.",
    "CH-09": "Record what was said about {focus}. Keep observations and unanswered questions separate.",
    "CH-10": "Ask what change in {focus} would be worth discussing at a follow-up.",
    "CH-11": "Practise answering the question about {focus} with a supervisor. Use a fictional example.",
    "CH-12": "Review the proposed answer about {focus} against the cited guidance and flag any local promises.",
}


def case_lead(key, context, focus):
    """Make each task specific to the recipient and situation using closed labels."""
    request = context["request_context"]
    if request["intent"] == "immediate safety":
        return None  # The controlled safety notice takes precedence.
    if not context["topics"]:
        return "Ask what the person would like help with before applying this chapter."
    topics = list(dict.fromkeys([focus, *(t.lower() for t in context["topics"])]))
    setting = request["setting"]
    details = {
        "stress": {"exams": "exam stress", "studies": "study pressure", "work": "work stress"}.get(setting),
        "privacy": "privacy of records" if "records" in context["cues"] else None,
        "concentration": "concentration at work" if setting == "work" else None,
    }
    # Vary the secondary detail with the task instead of repeating a list of all topics.
    secondary = topics[1:2]
    if focus == "sleep" and "phone use" in context["cues"] and key in {"CH-03", "CH-08", "CH-09", "CH-11"}:
        secondary = ["phone use"]
    elif "concentration" in topics[1:] and key in {"CH-04", "CH-10"}:
        secondary = ["concentration"]
    subject = " and ".join(details.get(t) or t for t in [focus, *secondary])
    who = request["recipient"]
    action = CASE_ACTIONS[key].format(focus=subject)
    if who in {"self", "person"} and not indirect(request):
        return action
    audience = "the " + who
    if request["intent"] == "professional guidance":
        audience = f"the {request['audience']} supporting {audience}"
    return f"For {audience}, {action[0].lower()}{action[1:]}"

# A different task in every chapter, including cases that cannot use a hosted writer.
CASE_PROMPTS = {
    "CH-01": "Which part of the request can you address in your role, and what needs another professional?",
    "CH-02": "Who will answer the person's main question, and how will they know who is responsible?",
    "CH-03": "Which changes in daily life would you ask about before drawing any conclusions?",
    "CH-04": "What could you say first to acknowledge the concern and invite the person to set the pace?",
    "CH-05": "What would change your response if the person also described immediate danger?",
    "CH-06": "What would the person like to know about further support before deciding whether to pursue it?",
    "CH-07": "If this conversation continued after hours, what would the next clinician still need to check?",
    "CH-08": "What does the person want to know about who can see the information they share?",
    "CH-09": "How would you record what was reported without turning an open question into a conclusion?",
    "CH-10": "How would you ask what progress would look like to the person at the next conversation?",
    "CH-11": "Which part of this conversation would be useful to practise with a supervisor?",
    "CH-12": "Which promises in a proposed response would need confirmation from the service lead?",
}


def question_context(assessment):
    """Only deterministic labels cross the provider boundary, never the free-text account."""
    cues = [cue for cue, pattern in CUES.items() if re.search(pattern, assessment["text"], re.I)]
    if exam_stress(assessment):
        cues.append("exam stress")
    return {"role": assessment["role"], "topics": assessment["concerns"],
            "request_context": assessment["request_context"], "cues": cues}


def templates(plan):
    guides = read("config/chapter_responses.json")
    if set(guides) != {spec["id"] for spec in plan}:
        raise ValueError("Each clinical chapter needs a plain-language guide.")
    for key, paragraphs in guides.items():
        if not isinstance(paragraphs, dict) or set(paragraphs) != set(PARAGRAPHS):
            raise ValueError(f"Missing or unexpected guide fields in {key}.")
        for field, text in paragraphs.items():
            if (not isinstance(text, str) or not text.strip() or flags(text) or PLACEHOLDER.search(text)
                    or text.count("{topic}") != int(field == "case")
                    or any(c in text.replace("{topic}", "") for c in "{}<>[]")):
                raise ValueError(f"Invalid chapter guide in {key}/{field}.")
        if len(" ".join(paragraphs.values()).split()) <= 250:
            raise ValueError(f"{key} needs more than 250 words of explanatory text.")
    return guides


def local_points(paragraphs):
    """Keep complete quotations together, including questions inside a quotation."""
    groups = {}
    for field in PARAGRAPHS:
        sentences = re.split(r'(?<=[.?!])\s+|(?<=”)\s+(?=[A-Z])', paragraphs[field])
        points = []
        in_quote = False
        for sentence in sentences:
            if in_quote:
                points[-1] += " " + sentence
            else:
                points.append(sentence)
            if "“" in sentence:
                in_quote = True
            if "”" in sentence:
                in_quote = False
        groups[field] = points
    return groups


def point_failure(groups):
    """Return a safe, specific reason without retaining the rejected prose."""
    if not isinstance(groups, dict) or set(groups) != set(PARAGRAPHS):
        return "missing_fields"
    lines = []
    for key in PARAGRAPHS:
        items = groups[key]
        if not isinstance(items, list) or not 3 <= len(items) <= 6:
            return "point_count"
        for line in items:
            if not isinstance(line, str) or not 4 <= len(line.split()) <= 38:
                return "point_length"
            clean = normalize("NFKC", line)
            if (not clean.isprintable() or not clean[0].isalpha()
                    or re.search(r"[\d<>{}\[\]*#|@]|https?://|www\.", clean, re.I)):
                return "point_format"
            if (flags(clean) or PLACEHOLDER.search(clean) or
                    (key != "example" and (PROMISE.search(clean) or ASSUMED_CRISIS.search(clean)))):
                return "unsafe_or_assumed"
            lines.append(clean)
    text = " ".join(lines)
    if flags(text):
        return "unsafe_or_assumed"
    if len({re.sub(r"\W+", "", s.casefold()) for s in lines}) != len(lines):
        return "duplicate_points"
    if not 250 < len(text.split()) <= 380:
        return "word_count"
    return None


def valid_points(groups):
    return point_failure(groups) is None and not repeated_points(groups)


def matches_task(local, groups):
    """Reject an obvious topic or recipient mismatch before semantic review."""
    focus = re.escape(local["focus"])
    if not re.search(rf"(?<!\w){focus}(?!\w)", groups["case"][0], re.I):
        return False
    request = local["context"]["request_context"]
    if request["scope"] == "group":
        recipient = re.escape(request["recipient"])
        return bool(re.search(rf"\b(?:{recipient}|group|participants|members)\b", " ".join(groups["case"]), re.I))
    return True


def guide_binding(key, local, draft):
    # The lead is regenerated from the bound context, never supplied by the model.
    baseline = {k: v for k, v in local.items() if k != "case_lead"}
    return digest([key, baseline, draft["points"], draft["writer"], draft["reviewer"]])


def checked_guide(key, local, draft):
    """Rebuild a reading guide from its local baseline and a reviewed rewrite if available."""
    if not draft:
        return local
    if (isinstance(draft, dict) and draft.get("writer") and draft.get("reviewer")
            and valid_points(draft.get("points")) and matches_task(local, draft["points"])
            and addresses_chapter(key, draft["points"])
            and draft.get("binding") == guide_binding(key, local, draft)):
        groups = draft["points"]
        paragraphs = {field: " ".join(groups[field]) for field in PARAGRAPHS}
        return {**local, "origin": "llm", "writer": draft["writer"], "reviewer": draft["reviewer"],
                "points": groups, "paragraphs": paragraphs,
                "word_count": sum(len(text.split()) for text in paragraphs.values())}
    reason = draft.get("fallback", "invalid_review") if isinstance(draft, dict) else "invalid_review"
    return {**local, "origin": "fallback", "fallback_reason": reason}


def chapter_responses(specs, assessment, withheld, *, version=GUIDE_FORMAT, drafts=None):
    """Use the re-assessed route and citations from the verified international view."""
    guides = templates(specs)
    if version < 4 and "CH-04" in guides:
        guides = {**guides, "CH-04": {**guides["CH-04"], "case": _LEGACY_CH04_CASE}}
    route = assessment["routing"]
    choices = candidates(assessment)
    chapter_topics = {}
    if route["topic"]:
        chapter_topics[route["chapter"]] = route["topic"]
    for topic, ids in choices.items():
        if topic != route["topic"]:
            chapter_topics.setdefault(ids[0], topic)
    responses = {}
    context = question_context(assessment) if version >= 2 else None
    direct_topics = set(chapter_topics)
    if version >= 3 and context["topics"] and not assessment["urgent"]:
        # Preserve explicit routing. Pick relevant secondary concerns for the
        # remaining chapter tasks without inferring any unreported symptoms.
        for key, topics in {
            "CH-01": ("Professional boundaries", "Stress"), "CH-02": ("Handover", "Referral", "Stress"),
            "CH-04": ("Supporting someone", "Difficult emotions", "Stress"),
            "CH-05": ("Supporting someone", "Anxiety", "Stress"),
            "CH-06": ("Referral", "Grief", "Concentration"), "CH-07": ("Handover", "Sleep"),
            "CH-08": ("Privacy", "Incident reporting", "Stress"),
            "CH-09": ("Incident reporting", "Privacy", "Concentration"),
            "CH-10": ("Follow-up", "Concentration", "Social connection"),
            "CH-11": ("Training", "Accessibility", "Supporting someone"),
            "CH-12": ("Incident reporting", "Privacy", "Stress"),
        }.items():
            match = next((topic for topic in topics if topic in context["topics"]), None)
            if match:
                chapter_topics.setdefault(key, match)
    baselines = {}
    for spec in specs:
        key = spec["id"]
        citations = [item["citation"] for item in spec["sections"]]
        if key in withheld or not all(citations):
            responses[key] = {"status": "withheld"}
            continue
        # Keep an explicit secondary concern in its own chapter, e.g. a referral after loss.
        topic = chapter_topics.get(key, route["topic"])
        label = topic.lower() if topic else "a concern that still needs clarification"
        paragraphs = {name: guides[key][name].replace("{topic}", label) for name in PARAGRAPHS}
        if not assessment["urgent"] and key in direct_topics:
            if indirect(assessment.get("request_context", {})):
                paragraphs["case"] += " For this consultation, consider the question “" + assessment["questions"][0] + "”"
            else:
                paragraphs["case"] += f" The {assessment['role'].lower()} might ask, “{QUESTIONS[topic]}”"
        if context and not assessment["urgent"]:
            paragraphs["case"] = CASE_PROMPTS[key] + " " + paragraphs["case"]
        responses[key] = {
            "status": "ready",
            "paragraphs": paragraphs,
            "word_count": len(" ".join(paragraphs.values()).split()),
            "citations": citations,
        }
        if version >= 2:
            local = {**responses[key], "points": local_points(paragraphs), "origin": "local",
                     "focus": label, "context": context, "case_lead": case_lead(key, context, label)}
            responses[key] = checked_guide(key, local, (drafts or {}).get(key))
            baselines[key] = local
    for key in reused_cases({k: row for k, row in responses.items() if row.get("origin") == "llm"}):
        responses[key] = checked_guide(key, baselines[key], {"fallback": "off_topic"})
    return responses
