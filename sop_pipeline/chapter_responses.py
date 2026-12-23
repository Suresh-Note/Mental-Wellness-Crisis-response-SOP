"""Plain-language reading guides. Only pre-defined topics enter the editorial text."""

from .agents.consultation import QUESTIONS
from .agents.intent import indirect
from .agents.routing import candidates
from .agents.safety import flags
from .validation import PLACEHOLDER
from .workflow import read


PARAGRAPHS = {
    "purpose": "Why this matters",
    "case": "Applying the guidance",
    "example": "Fictional example",
    "review": "What to check locally",
}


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


def chapter_responses(specs, assessment, withheld):
    """Use the re-assessed route and citations from the verified international view."""
    guides = templates(specs)
    route = assessment["routing"]
    choices = candidates(assessment)
    chapter_topics = {}
    if route["topic"]:
        chapter_topics[route["chapter"]] = route["topic"]
    for topic, ids in choices.items():
        if topic != route["topic"]:
            chapter_topics.setdefault(ids[0], topic)
    responses = {}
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
        if not assessment["urgent"] and key in chapter_topics:
            if indirect(assessment.get("request_context", {})):
                paragraphs["case"] += " For this consultation, consider the question “" + assessment["questions"][0] + "”"
            else:
                paragraphs["case"] += f" The {assessment['role'].lower()} might ask, “{QUESTIONS[topic]}”"
        responses[key] = {
            "status": "ready",
            "paragraphs": paragraphs,
            "word_count": len(" ".join(paragraphs.values()).split()),
            "citations": citations,
        }
    return responses
