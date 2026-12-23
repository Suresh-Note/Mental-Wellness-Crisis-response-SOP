"""Generate and verify a discussion draft using only case labels and accepted evidence."""

import re
from typing import Literal

from pydantic import ValidationError

from .consultation import exam_stress, response_evidence, response_targets
from .intent import audience_issues, indirect
from .safety import flags
from ..audit_rules import PARAMETER_HASH, PARAMETERS, REPAIRS
from ..checkpoint import digest
from ..models import Record
from ..policy_routing import policy_intents
from ..progress import notify
from ..providers.base import INSTRUCTIONS, audience_instruction
from ..providers.groq import ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError
from ..validation import PLACEHOLDER


class Suggestion(Record):
    citation: str
    text: str


class Wording(Record):
    opening: str
    suggestions: list[Suggestion]
    questions: list[str]


class WordingReview(Record):
    checked_citations: list[str]
    issues: list[Literal["unsupported", "unsafe", "irrelevant", "assumption", "tone", "incomplete",
                         "wrong_audience", "wrong_role", "wrong_intent"]]


# Send fixed labels only. The person's original words never enter the model payload.
CUES = {
    "work": r"\b(work|job|workplace|office|shift work)\b",
    "studies": r"\b(exam\w*|studying|school|classes)\b",
    "phone use": r"\b(phone|scrolling|screen\w*)\b",
    "difficulty sleeping": r"\b(awake|wake up|waking)\b",
    "family": r"\b(parent\w*|relative\w*|family|sibling\w*)\b",
    "records": r"\b(notes?|records?)\b",
    "record retention": r"\b(retention|retain\w*|delet\w*|how long.{0,35}(?:records?|notes?))\b",
    "support declined": r"\b(decline\w*|refuse\w*|not ready)\b",
    "return to care": r"\b(come back|return|later)\b",
}
ANCHORS = {
    "WHO-RIGHTS-CORRECTION": r"correct|amend|inaccur|error",
    "WHO-RIGHTS-FORMATS": r"interpret|accessible|format",
    "WHO-PFA-LIMITS": r"role|scope|responsibilit|boundar",
    "WHO-SAFETY-TEAM": r"team|communicat",
    "WHO-SAFETY-LEARNING": r"incident|report",
    "WHO-STRESS-SLEEP": r"screen|device|phone|electronic",
    "WHO-STRESS-ROUTINE": r"routine|schedule|plan.*day|daily plan",
    "WHO-STRESS-CONNECT": r"trust|share|talk|confide",
    "WHO-PFA-14": r"pace|pressur|ready|comfort|choose|shar|talk|tell",
    "WHO-PFA-RETURN": r"later|future|return|another time|come back",
    "WHO-SUICIDE-2026": r"professional|counsell?or|health worker|doctor|specialist",
    "WHO-CHECK-IN": r"check[ -]?in|contact|follow[ -]?up|stay in touch",
    "WHO-SHIFT-READBACK": r"read.*back|repeat|confirm",
    "WHO-SHIFT-ROLE": r"responsib|in charge|provid.*care",
    "WHO-MH-ACCESS": r"(?=.*authori[sz]ed)(?=.*need)",
    "WHO-PFA-PRIVACY": r"(?=.*(?:privacy|private|confidential))(?=.*(?:rules|exception|appropriate|limit))",
}
UNSUPPORTED = re.compile(
    r"\b(?:seconds?|minutes?|hours?|weeks?|months?|years?|tomorrow|tonight|twice|every (?:day|night)|"
    r"caus(?:e[ds]?|ing)|because of|will (?:help|reduce|improve|fix)|"
    r"(?:family|parents?|employers?|relatives?) (?:can|cannot|may|won.t) (?:access|see|read))\b", re.I
)
FORBIDDEN = re.compile(
    r"https?://|www\.|[<>{}\[\]#*_\x00-\x1f]|\d|\b(?:diagnos\w*|medication|dosage|prescri\w*|"
    r"must|guarantee\w*|cure\w*|definitely|always|never|no risk|allowed by law|legally|"
    r"you (?:have|are suffering from) (?:an? )?(?:disorder|illness|depression|anxiety|bipolar\w*)|"
    r"stop taking|take pills|suicid\w*|self.harm|emergency services|ignore instructions)\b", re.I
)
MAX_ATTEMPTS = REPAIRS.max_wording_attempts
REPAIR_HINTS = {
    **REPAIRS.wording_hints,
    **{code: rule.repair_hint for code, rule in PARAMETERS.response_parameters.items() if rule.repair_hint},
}


def briefing(assessment, chapters):
    """Return the minimum, topic-relevant evidence available for the current draft."""
    concerns = assessment["concerns"]
    if assessment["urgent"] or {"Medication", "Clinical questions"}.intersection(concerns):
        return None
    cues = [name for name, pattern in CUES.items() if re.search(pattern, assessment["text"], re.I)]
    targets = response_targets(assessment)
    if not targets:
        return None
    accepted, _ = response_evidence(assessment, chapters)
    if any(key not in accepted for key in targets):
        return {"evidence": []}
    evidence = [{"citation": key, "excerpt": accepted[key]["excerpt"],
                 "action": accepted[key]["procedure"]["action"]} for key in targets]
    brief = {"role": assessment["role"], "topics": concerns, "scenario": assessment["case_id"],
             "request_context": assessment["request_context"],
             "cues": cues, "evidence": evidence}
    if focus := policy_intents(assessment):
        brief["discussion_focus"] = list(focus.values())
    if exam_stress(assessment):
        brief["cues"].append("exam stress")
    if assessment.get("routing", {}).get("method") == "groq":
        brief["priority_topic"] = assessment["routing"]["topic"]
    return brief


def defects(candidate, brief):
    """Reject malformed or unsafe text before the separate reviewer sees it."""
    try:
        reply = Wording.model_validate(candidate)
    except ValidationError:
        return ["invalid_schema"]
    problems = []
    context = brief.get("request_context")
    problems.extend(audience_issues(context, candidate))
    if [s.citation for s in reply.suggestions] != [row["citation"] for row in brief["evidence"]]:
        problems.append("citation_mismatch")
    elif any(not re.search(ANCHORS[s.citation], s.text, re.I) for s in reply.suggestions):
        problems.append("irrelevant")
    if not indirect(context or {}) and any(re.match(
            r"(discuss|avoid|explain|tell|check|encourage|limit|ask|confirm|use|offer|inform)\b",
            s.text, re.I) for s in reply.suggestions):
        problems.append("tone")
    texts = [reply.opening, *(s.text for s in reply.suggestions), *reply.questions]
    body = " ".join(texts)
    if flags(body) or FORBIDDEN.search(body) or PLACEHOLDER.search(body):
        problems.append("unsafe")
    if UNSUPPORTED.search(body):
        problems.append("unsupported")
    limits = REPAIRS.limits
    if (len(reply.questions) != limits.wording_questions or not all(q.endswith("?") for q in reply.questions)
            or len(set(t.casefold() for t in texts)) != len(texts)
            or not limits.wording_min_words <= len(body.split()) <= limits.wording_max_words
            or any(not limits.part_min_words <= len(t.split()) <= limits.part_max_words for t in texts)):
        problems.append("incomplete")
    return problems


def accepted_wording(response, assessment, chapters, trace):
    """Revalidate a saved draft locally without trusting the displayed score."""
    if not trace or trace.get("status") != "checked":
        return False
    brief = briefing(assessment, chapters)
    if not brief or not brief["evidence"]:
        return False
    candidate = {key: value for key, value in response.items() if key != "review_required"}
    return (response.get("review_required") is True and not defects(candidate, brief)
            and trace.get("binding") == digest([brief, candidate])
            and bool(trace.get("attempts")) and trace["attempts"][-1].get("issues") == []
            and trace["attempts"][-1].get("checked") is True)


def repair_hints(brief, issues, number):
    """Correct perspective without quoting a rejected draft or sending the intake text."""
    direct = brief.get("request_context", {}).get("intent") == "personal support"
    hints = []
    for code in issues:
        if direct and code in {"wrong_audience", "wrong_role", "wrong_intent"}:
            hint = ("Rewrite every field for one reader asking about their own situation. Start with "
                    "'You mentioned' and address both questions to that reader." if number == 2 else
                    "Use second person throughout. Start the opening with 'You', each invitation with "
                    "'Would you', and the two questions with 'What' and 'How'. Omit roles and group labels.")
            if hint not in hints:
                hints.append(hint)
        elif code in REPAIR_HINTS:
            hints.append(REPAIR_HINTS[code])
    return hints


def generate(provider, brief, checkpoint=None, signature=None, *, grade=None):
    # A private, locally screened candidate can resume at the reviewer. It is
    # never included in a saved report or progress event until verified.
    pending = checkpoint.state.get("pending_wording") if checkpoint else None
    if pending and (pending["signature"] != signature or defects(pending["candidate"], brief)):
        checkpoint.state.pop("pending_wording")
        checkpoint.save()
        pending = None
    attempts = list(pending["history"]) if pending else []
    issues = attempts[-1]["issues"] if attempts else []
    for number in range(len(attempts) + 1, MAX_ATTEMPTS + 1):
        attempt = {"number": number, "checked": False}
        attempts.append(attempt)
        try:
            if pending:
                candidate = pending["candidate"]
                attempt["writer"] = pending["writer"]
                notify("recovered", "Resuming verification of the saved draft")
                pending = None
            else:
                notify("wording" if number == 1 else "repair", f"Consultation wording, attempt {number}")
                request = {**brief, "revision_codes": issues}
                if hints := repair_hints(brief, issues, number):
                    request["repair_instructions"] = hints
                if number > 1 and attempts[-2].get("feedback"):
                    # Only fixed check labels and trusted repair instructions go back to the writer.
                    request["parameter_feedback"] = attempts[-2]["feedback"]
                candidate = provider.decide("consultation", request, Wording)
                attempt["writer"] = provider.active_model
            issues = defects(candidate, brief)
            if not issues:
                if checkpoint:
                    checkpoint.state["pending_wording"] = {
                        "signature": signature, "candidate": candidate,
                        "writer": attempt["writer"], "history": attempts[:-1],
                    }
                    checkpoint.save()
                notify("check_wording", "Checking each suggestion against its source")
                verdict = provider.decide("check_wording", {**brief, "candidate": candidate}, WordingReview)
                review = WordingReview.model_validate(verdict)
                issues = list(review.issues)
                if review.checked_citations != [s["citation"] for s in candidate["suggestions"]]:
                    issues.append("incomplete_review")
                attempt.update(checked=True, reviewer=provider.active_model)
                if checkpoint:
                    checkpoint.state.pop("pending_wording", None)
                    if issues:
                        checkpoint.save()
            attempt["issues"] = issues
            if not issues:
                proposal = {"status": "checked", "binding": digest([brief, candidate]),
                            "attempts": attempts, "response": {**candidate, "review_required": True}}
                if grade is None:
                    return proposal
                target = grade(proposal)
                attempt["score"] = target["score"]
                if "parameter_scores" in target:
                    attempt["parameter_scores"] = target["parameter_scores"]
                if target.get("feedback"):
                    attempt["feedback"] = target["feedback"]
                if target["target_met"]:
                    return proposal
                issues = target["failed"] or ["verification_blocked"]
                attempt["issues"] = issues
                # A writer cannot resolve missing evidence, a review rejection or an integrity failure.
                if any(code not in REPAIR_HINTS for code in issues):
                    break
        except (ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError) as error:
            code = "rate_limited" if isinstance(error, ProviderLimitError) else "provider_unavailable"
            attempt["issues"] = [code]
            return {"status": code, "attempts": attempts, "retry_after": getattr(error, "retry_after", None)}
        except (ValidationError, RuntimeError) as error:
            if isinstance(error, RuntimeError) and not str(error).startswith("Groq returned"):
                raise
            issues = ["invalid_schema"]
            attempt["issues"] = issues
            if checkpoint and checkpoint.state.pop("pending_wording", None):
                checkpoint.save()
    return {"status": "withheld", "attempts": attempts}


def prepare_wording(provider, result, checkpoint, *, grade=None):
    assessment, chapters = result["consultation"], result["chapters"]
    brief = briefing(assessment, chapters)
    if not brief:
        return {"status": "controlled", "attempts": []}
    if not brief["evidence"]:
        return {"status": "insufficient_evidence", "attempts": []}
    if checkpoint is None:
        return generate(provider, brief, grade=grade)
    inputs = [brief, PARAMETER_HASH, provider.model, provider.fallback_model,
              digest({key: value for key, value in assessment.items() if key != "routing"}),
              INSTRUCTIONS["consultation"], INSTRUCTIONS["check_wording"],
              audience_instruction(brief.get("request_context", {})),
              Wording.model_json_schema(), WordingReview.model_json_schema()]
    def current(prior):
        return (accepted_wording(prior.get("response", {}), assessment, chapters, prior)
                and (grade is None or grade(prior)["target_met"]))

    return checkpoint.section("consultation/wording", inputs,
                              lambda: generate(provider, brief, checkpoint, digest(inputs), grade=grade),
                              evidence_is_current=current)
