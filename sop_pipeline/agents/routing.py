"""Choose the first chapter from eligible options without sending raw intake text."""

import re

from ..models import Record
from ..progress import notify
from ..providers.base import ROUTE_INSTRUCTION
from ..providers.hosted import (HostedProvider, LIVE_PROVIDERS, ProviderLimitError, ProviderTimeoutError,
                                ProviderUnavailableError, fallback_signature)
from ..workflow import read
from .consultation import QUESTIONS, exam_stress
from .intent import indirect
from .wording import CUES


class RouteChoice(Record):
    topic: str
    chapter: str


# Only known, locally detected topics can affect priority. The router never assigns urgency.
CHAPTERS = {
    "Sleep": (3,), "Stress": (3,), "Concentration": (3,), "Mood": (3, 4),
    "Grief": (4, 10), "Anxiety": (3, 4), "Distressing memories": (4, 3),
    "Difficult emotions": (4, 3), "Supporting someone": (4, 6),
    "Social connection": (10, 4), "Handover": (7, 2), "Follow-up": (10,),
    "Referral": (6,), "Accessibility": (11,), "Training": (11,),
    "Incident reporting": (12, 9), "Professional boundaries": (1, 2),
}
PROTECTED = {"Medication": 6, "Clinical questions": 3, "Privacy": 8}

# Second pass for common paraphrases. A setting such as an exam alone is not a symptom.
PARAPHRASES = {
    "Stress": (r"\b(?:(?:emotionally|mentally|psychologically) (?:strain\w*|drain\w*|exhaust\w*|"
               r"distress\w*|tired|overload\w*|burden\w*)|(?:under|feeling|feel) (?:a lot of |great )?strain|"
               r"can(?:not|'t) cope|too much to (?:cope with|handle|manage)|distressed|burning out|"
               r"(?:exam\w*|academic|work|job) (?:strain|tension)|feeling tense)\b"),
    "Sleep": r"\b(?:toss(?:ing)? and turn(?:ing)?|up all night|can't switch off at night|wide awake|restless at night)\b",
    "Anxiety": r"\b(?:overthink\w*|constant dread|feeling (?:uneasy|jittery)|mind (?:won't|will not) slow down)\b",
    "Concentration": r"\b(?:can't think straight|mind (?:keeps )?wander\w*|losing track of (?:things|tasks))\b",
    "Mood": r"\b(?:feeling blue|tearful|nothing (?:is|feels) fun|i feel miserable)\b",
    "Social connection": r"\b(?:cut off from (?:people|friends|everyone)|nobody to talk to|feel disconnected)\b",
    "Referral": r"\b(?:get professional help|find a mental health provider|talk to a professional)\b",
}


def recover_topic(assessment):
    if assessment["urgent"] or assessment["concerns"] or assessment["case_id"] != "custom":
        return None
    text = " ".join(assessment["text"].lower().replace("’", "'").split())
    topics = [name for name, pattern in PARAPHRASES.items() if re.search(pattern, text)]
    if not topics:
        return None
    return {**assessment, "concerns": topics}


def candidates(assessment):
    if assessment["urgent"]:
        return {"Immediate safety": ["CH-04"]}
    topics = assessment["concerns"]
    for topic, chapter in PROTECTED.items():
        if topic in topics:
            return {topic: [f"CH-{chapter:02}"]}
    return {topic: [f"CH-{n:02}" for n in CHAPTERS[topic]] for topic in topics if topic in CHAPTERS}


def routing_input(assessment):
    choices = candidates(assessment)
    eligible = {key for chapters in choices.values() for key in chapters}
    titles = {ch["id"]: ch["title"] for ch in read("config/clinical_manual.json") if ch["id"] in eligible}
    cues = [key for key, pattern in CUES.items() if re.search(pattern, assessment["text"], re.I)]
    payload = {"role": assessment["role"], "cues": cues, "choices": choices, "chapters": titles}
    if indirect(assessment["request_context"]):
        payload["request_context"] = assessment["request_context"]
    return payload


def ambiguous(assessment, choices):
    return (assessment["case_id"] == "custom" and not assessment["urgent"]
            and len({ch for ids in choices.values() for ch in ids}) > 1)


def apply_route(assessment, route):
    """Recheck the closed choice set during audit and restore the same order and questions."""
    choices = candidates(assessment)
    if not isinstance(route, dict) or set(route) != {"topic", "chapter", "method"}:
        raise ValueError("Invalid clinical route.")
    topic = route["topic"]
    chapter = route["chapter"]
    method = route["method"]
    if method == "recovered":
        recovered = recover_topic(assessment)
        if recovered is None:
            raise ValueError("Unverified topic recovery.")
        checked = apply_route(recovered, {**route, "method": "local"})
        return {**checked, "routing": route}
    if not choices:
        if route != {"method": "clarify", "topic": None, "chapter": None}:
            raise ValueError("Unsupported consultation route.")
        return {**assessment, "routing": route}
    first = next(iter(choices))
    if (not isinstance(topic, str) or chapter not in choices.get(topic, [])
            or method not in ("local", "fallback", *LIVE_PROVIDERS)
            or (method != "local" and not ambiguous(assessment, choices))
            or (method not in LIVE_PROVIDERS and (first != topic or choices[first][0] != chapter))):
        raise ValueError("Unexpected clinical routing decision.")
    result = {**assessment, "routing": route, "related": sorted(set(assessment["related"]) | {chapter})}
    if assessment["case_id"] == "custom" and not assessment["urgent"]:
        topics = [topic, *(item for item in assessment["concerns"] if item != topic)]
        result["concerns"] = topics
        if not indirect(assessment["request_context"]):
            result["questions"] = [assessment["questions"][0], *(QUESTIONS[item] for item in topics[:2])]
            if exam_stress(result):
                result["questions"][0] = "Which exam would you like to plan for first?"
    return result


def repair_unmatched(assessment, target):
    """Retry only a failed topic match. Leave safety decisions and unresolved questions intact."""
    if assessment["routing"]["method"] != "clarify" or (target and (
            target["target_met"] or not {"AI05", "AI06"}.intersection(target["failed"]))):
        return assessment
    notify("repair", "Rechecking unmatched wording against the approved topic vocabulary")
    recovered = recover_topic(assessment)
    if not recovered:
        notify("routing", "Clarification required. No supported topic on the second pass.")
        return assessment
    topic, chapters = next(iter(candidates(recovered).items()))
    notify("routing", f"Recovered · {chapters[0]} · {topic}")
    return apply_route(assessment, {"method": "recovered", "chapter": chapters[0], "topic": topic})


def route_consultation(provider, assessment, checkpoint=None):
    context = routing_input(assessment)
    choices = context["choices"]
    if not choices:
        notify("routing", "No direct match. Checking the draft for relevance.")
        return apply_route(assessment, {"method": "clarify", "chapter": None, "topic": None})
    first = next(iter(choices))
    route = {"topic": first, "chapter": choices[first][0], "method": "local"}
    if isinstance(provider, HostedProvider) and ambiguous(assessment, choices):
        def choose():
            raw = provider.decide("route", context, RouteChoice)
            choice = RouteChoice.model_validate(raw).model_dump()
            if choice["chapter"] not in choices.get(choice["topic"], []):
                raise ValueError("Route outside the approved choices.")
            return choice

        inputs = [provider.model, fallback_signature(provider), ROUTE_INSTRUCTION, context]
        try:
            decision = checkpoint.section("consultation/route", inputs, choose) if checkpoint else choose()
            route = {**decision, "method": provider.name}
        except (ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError, ValueError):
            route["method"] = "fallback"
        except RuntimeError as error:
            if not str(error).startswith("Groq "):
                raise
            route["method"] = "fallback"
    result = apply_route(assessment, route)
    notify("routing", f"{route['method']} · {route['chapter']} · {route['topic']}")
    return result
