"""Generate and verify a discussion draft using only case labels and accepted evidence."""

import re
from typing import Literal

from pydantic import Field, ValidationError

from .consultation import exam_stress, response_evidence, response_targets
from .intent import audience_issues, indirect
from .safety import flags
from ..audit_rules import PARAMETER_HASH, PARAMETERS, REPAIRS, SCORECARD, SCORECARD_HASH
from ..checkpoint import digest
from ..claim_verification import needs_opinion
from ..local_models import model_manifest
from ..models import Record
from ..policy_routing import policy_intents
from ..progress import notify
from ..reply_cycle import MAX_REPAIRS, REPLY_MODE, best_attempt, cycle_summary, record_grade, stop_reason
from ..semantic import PHONE, proposition_matches
from ..providers.base import ACTION_FOCUS, INSTRUCTIONS, PATCH_INSTRUCTION, audience_instruction
from ..providers.hosted import (InvalidDecisionError, ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError,
                                fallback_signature, invalid_decision)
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
    # Old saved provider fixtures predate suggestion-level reviewer feedback.
    unsupported_citations: list[str] = Field(default_factory=list)
    issues: list[Literal["unsupported", "unsafe", "irrelevant", "assumption", "tone", "incomplete",
                         "wrong_audience", "wrong_role", "wrong_intent"]]

    def findings(self, expected):
        issues = list(self.issues)
        failures = self.unsupported_citations
        if (self.checked_citations != expected or not set(failures) <= set(expected)
                or len(failures) != len(set(failures))):
            issues.append("incomplete_review")
        elif failures and "unsupported" not in issues:
            issues.append("unsupported")
        return issues


# Send fixed labels only. The person's original words never enter the model payload.
CUES = {
    "work": r"\b(work|job|workplace|office|shift work)\b",
    "studies": r"\b(exam\w*|studying|school|classes)\b",
    "phone use": PHONE.pattern + r"|\b(?:scrolling|screen\w*)\b",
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
    "WHO-PFA-14": r"pace|pressur|ready|comfort|choose|shar|talk|tell|reveal|say|disclos|divulge|open up|discuss",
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
REPAIR_HINTS = {
    "invalid_schema": "Return one valid reply with every required field.",
    "incomplete_review": "Use one action for each supplied citation in the specified order.",
    "unsafe": "Use only the supplied safe actions and remove unsupported directions and identifiers.",
    "assumption": "Ask for clarification without adding any unreported details.",
    **{"reply:" + code: rule.action for code, rule in SCORECARD.response_parameters.items() if not rule.human},
    **REPAIRS.wording_hints,
    **{code: rule.repair_hint for code, rule in PARAMETERS.response_parameters.items() if rule.repair_hint},
}


def briefing(assessment, chapters):
    """Return the minimum, topic-relevant evidence available for the current draft."""
    concerns = assessment["concerns"]
    if assessment["urgent"] or {"Medication", "Clinical questions"}.intersection(concerns):
        return None
    if not response_targets(assessment):
        return None
    accepted, _ = response_evidence(assessment, chapters)
    return evidence_brief(assessment, accepted)


def evidence_brief(assessment, accepted):
    """Use the same trusted context for generated and independently submitted replies."""
    concerns = assessment["concerns"]
    targets = response_targets(assessment)
    cues = [name for name, pattern in CUES.items() if re.search(pattern, assessment["text"], re.I)]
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


def content_issues(body):
    """Screen untrusted prose before a second model can receive it."""
    problems = []
    if flags(body) or FORBIDDEN.search(body) or PLACEHOLDER.search(body):
        problems.append("unsafe")
    if UNSUPPORTED.search(body):
        problems.append("unsupported")
    return problems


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
    elif any(not re.search(ANCHORS[s.citation], s.text, re.I) and
             not proposition_matches(s.citation, s.text) for s in reply.suggestions):
        problems.append("irrelevant")
    if not indirect(context or {}) and any(re.match(
            r"(discuss|avoid|explain|tell|check|encourage|limit|ask|confirm|use|offer|inform)\b",
            s.text, re.I) for s in reply.suggestions):
        problems.append("tone")
    texts = [reply.opening, *(s.text for s in reply.suggestions), *reply.questions]
    body = " ".join(texts)
    problems.extend(content_issues(body))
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
    if assessment.get("reply_mode") == "benchmark" and len(trace.get("attempts", [])) != 1:
        return False
    brief = briefing(assessment, chapters)
    if not brief or not brief["evidence"]:
        return False
    candidate = {key: value for key, value in response.items() if key != "review_required"}
    last = (trace.get("attempts") or [{}])[-1]
    if last.get("independent_review") and last["independent_review"] != digest(
        [brief, candidate, last.get("writer"), last.get("reviewer"), model_manifest()]
    ):
        return False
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


REVISION_STRATEGIES = (
    "Use a different phrasing. Start from the cited actions and preserve their qualifications.",
    "Use short, literal paraphrases of each excerpt. Resolve the unmet conditions first.",
    "Keep one idea per sentence. Omit explanations of likely outcomes. Check all supplied topic labels.",
    "Rebuild each invitation from its source. Check the actor, action and limits before returning JSON.",
)


def writer_request(brief, attempts):
    if not attempts:
        return {**brief, "revision_codes": []}
    previous = best_attempt(attempts)
    issues = previous["issues"]
    request = {**brief, "revision_codes": issues}
    if hints := repair_hints(brief, issues, len(attempts) + 1):
        request["repair_instructions"] = hints
    feedback = {**previous.get("reply_feedback", {}), **previous.get("feedback", {})}
    if feedback:
        request["parameter_feedback"] = feedback
    if len(attempts) >= 2:
        request["change_strategy"] = REVISION_STRATEGIES[len(attempts) - 2]
        if previous is not attempts[-1]:
            request["avoid_regression"] = attempts[-1]["issues"]
    return request


def write_candidate(provider, brief, attempts, attempt, prior=None):
    """Patch one isolated grounding error, keeping the rest of the reply private and unchanged."""
    request = writer_request(brief, attempts)
    best = best_attempt(attempts) if attempts else {}
    if prior is not None and best.get("uncited_claims"):
        # Retain previously checked suggestions. Recheck the entire merged draft below.
        proposed = Wording.model_validate(provider.decide("consultation", request, Wording))
        fields = best["uncited_claims"]
        if any(key.startswith("question ") for key in fields) and len(proposed.questions) != len(prior["questions"]):
            raise InvalidDecisionError("The writer returned an incomplete repair.")
        attempt["repaired_fields"] = list(fields)
        return {
            **prior,
            "opening": proposed.opening if "opening" in fields else prior["opening"],
            "questions": [proposed.questions[i] if f"question {i + 1}" in fields else q
                          for i, q in enumerate(prior["questions"])],
        }
    index = best.get("weak_suggestion")
    if prior is None or index is None or not getattr(provider, "supports_patches", False):
        return provider.decide("consultation", request, Wording)
    row = brief["evidence"][index]
    request["evidence"] = [row]
    # Retain the failed check and its correction, never the rejected suggestion.
    # The patch has one evidence row, so identify its position in the full reply.
    request["suggestion_number"] = index + 1
    if "parameter_feedback" in request:
        request["parameter_feedback"] = {
            code: detail for code, detail in request["parameter_feedback"].items()
            if code in {"reply:AI02", "reply:AI05"}
        }
    if any(a.get("repaired_suggestion") == index + 1 for a in attempts):
        request["change_strategy"] = (
            "The earlier rewrite failed verification. Use a single plain sentence with the cited "
            "action and its condition together. Omit other topics, advice and predicted outcomes."
        )
        # Keep the best draft for merging, but also explain why the most recent
        # rewrite failed. A less successful patch may have lost a new condition.
        last = attempts[-1]
        if last is not best and last.get("repaired_suggestion") == index + 1:
            for check in last.get("evidence_checks", []):
                if check["citation"] == row["citation"] and not check["supported"]:
                    request["last_repair_failure"] = check["decision"]
                    break
    attempt["repaired_suggestion"] = index + 1
    fixed = Suggestion.model_validate(provider.decide("repair_suggestion", request, Suggestion))
    revised = list(prior["suggestions"])
    revised[index] = fixed.model_dump()
    # The full citation sequence, content, relevance and safety are screened again after merging.
    return {**prior, "suggestions": revised}


def locate_weak_suggestion(attempt, grade, candidate, brief):
    if not set(attempt["issues"]) <= {"reply:AI02", "reply:AI05", "irrelevant", "unsupported"}:
        return
    if [s["citation"] for s in candidate["suggestions"]] != [r["citation"] for r in brief["evidence"]]:
        return
    measures = grade["parameters"].get("AI05", {}).get("measures", {})
    missing = [i for i, ok in enumerate(measures.values()) if not ok]
    if len(missing) == 1 and len(measures) == len(brief["evidence"]) > 1:
        attempt["weak_suggestion"] = missing[0]
        attempt["weak_citation"] = brief["evidence"][missing[0]]["citation"]


def generate(provider, brief, checkpoint=None, signature=None, *, grade=None, measure=None, screen=None,
             refresh=None):
    # A private, locally screened candidate can resume at the reviewer. It is
    # never included in a saved report or progress event until verified.
    pending = checkpoint.state.get("pending_wording") if checkpoint else None
    if pending and (pending["signature"] != signature or defects(pending["candidate"], brief)):
        checkpoint.state.pop("pending_wording")
        checkpoint.save()
        pending = None
    attempts = list(pending["history"]) if pending else []
    patch_bases = {}
    rejected = {}
    stop = "repair_limit"
    for number in range(len(attempts) + 1, MAX_REPAIRS + 2):
        attempt = {"number": number, "checked": False}
        attempts.append(attempt)
        try:
            uncertain = False
            reviewer = provider
            if pending:
                candidate = pending["candidate"]
                attempt["writer"] = pending["writer"]
                notify("recovered", "Resuming verification of the saved draft")
                pending = None
            else:
                notify("wording" if number == 1 else "repair", f"Consultation wording, attempt {number}")
                history = attempts[:-1]
                previous = patch_bases.get(best_attempt(history)["number"]) if history else None
                if previous is not None and refresh and (citation := best_attempt(history).get("weak_citation")):
                    refreshed = refresh()
                    if not refreshed or refreshed["evidence"] != brief["evidence"]:
                        attempt["issues"] = ["evidence_changed"]
                        stop = "review_required"
                        break
                    brief = refreshed
                    attempt["rechecked_citation"] = citation
                candidate = write_candidate(provider, brief, history, attempt, previous)
                attempt["writer"] = provider.active_model
                if getattr(provider, "complex_route", False):
                    attempt["complex_route"] = True
            issues = defects(candidate, brief)
            if measure is not None and "invalid_schema" not in issues:
                local = measure(candidate)
                record_grade(attempt, local)
                if not issues and screen:
                    guards = screen(candidate)
                    if guards["feedback"]:
                        attempt.update(guards)
                        issues = list(guards["feedback"])
                if not issues:
                    uncertain = needs_opinion(local)
                    if hasattr(provider, "wording_reviewer"):
                        reviewer = provider.wording_reviewer(attempt["writer"], uncertain=uncertain)
                    if uncertain and (not reviewer or reviewer.active_model == attempt["writer"]):
                        attempt["review_unavailable"] = "distinct_model_required"
                        uncertain = False
                if not issues and not local["target_met"] and not uncertain:
                    weak = local["critical_failures"] or local["weak_parameters"]
                    issues = ["reply:" + code for code in weak] or ["verification_blocked"]
                if issues:
                    if "reply_feedback" in attempt:
                        attempt["feedback"] = {**attempt.pop("reply_feedback"), **attempt.get("feedback", {})}
                    attempt.update(issues=issues, skipped_review="local_checks")
                    locate_weak_suggestion(attempt, local, candidate, brief)
                    isolated_prose = (local.get("uncited_claims") and issues == ["reply:AI05"]
                                      and all(c["supported"] for c in local["evidence_checks"]))
                    if "weak_suggestion" in attempt or isolated_prose:
                        patch_bases[number] = candidate
            fingerprint = digest(candidate)
            if not issues and fingerprint in rejected:
                previous_review = rejected[fingerprint]
                issues = list(previous_review["issues"])
                if "weak_suggestion" in previous_review:
                    # A duplicate must retain the failed citation and its point loss.
                    # Otherwise it can outrank its own reviewed rejection.
                    for key in ("weak_suggestion", "weak_citation", "reply_score", "reply_parameters",
                                "weak_parameters", "critical_failures", "reply_feedback", "evidence_checks"):
                        if key in previous_review:
                            attempt[key] = previous_review[key]
                    patch_bases[number] = candidate
                attempt["skipped_review"] = "duplicate_rejection"
            if not issues:
                if checkpoint:
                    checkpoint.state["pending_wording"] = {
                        "signature": signature, "candidate": candidate,
                        "writer": attempt["writer"], "history": attempts[:-1],
                    }
                    checkpoint.save()
                notify("check_wording", "Checking each suggestion against its source")
                if reviewer is not provider:
                    attempt["separate_reviewer"] = True
                verdict = reviewer.decide("check_wording", {**brief, "candidate": candidate}, WordingReview)
                review = WordingReview.model_validate(verdict)
                issues = review.findings([s["citation"] for s in candidate["suggestions"]])
                attempt.update(checked=True, reviewer=reviewer.active_model)
                if review.unsupported_citations and "incomplete_review" not in issues and measure:
                    attempt["before_review"] = local["evidence_checks"]
                    local = measure(candidate, rejected_citations=review.unsupported_citations)
                    record_grade(attempt, local)
                if uncertain:
                    if attempt["reviewer"] == attempt["writer"]:
                        issues.append("incomplete_review")
                    if not issues:
                        attempt["independent_review"] = digest(
                            [brief, candidate, attempt["writer"], attempt["reviewer"], model_manifest()]
                        )
                        attempt["before_review"] = local["evidence_checks"]
                        local = measure(candidate, reviewed=True)
                        record_grade(attempt, local)
                        if not local["target_met"]:
                            issues.extend("reply:" + code for code in local["weak_parameters"])
                if measure and set(issues) == {"unsupported"} and (uncertain or review.unsupported_citations):
                    attempt.update(issues=issues)
                    locate_weak_suggestion(attempt, local, candidate, brief)
                    if "weak_suggestion" in attempt:
                        patch_bases[number] = candidate
                if issues and "incomplete_review" not in issues:
                    rejected[fingerprint] = {**attempt, "issues": list(issues)}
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
                if "reply_score" in target:
                    attempt["reply_score"] = target["reply_score"]
                if "parameter_scores" in target:
                    attempt["parameter_scores"] = target["parameter_scores"]
                if target.get("feedback"):
                    attempt["feedback"] = {**attempt.pop("reply_feedback", {}), **target["feedback"]}
                if target["target_met"]:
                    proposal["cycle"] = cycle_summary(attempts, stop_reason(attempts))
                    return proposal
                issues = target["failed"] or ["verification_blocked"]
                attempt["issues"] = issues
        except (ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError) as error:
            code = "rate_limited" if isinstance(error, ProviderLimitError) else "provider_unavailable"
            attempt["issues"] = [code]
            return {"status": code, "attempts": attempts, "cycle": cycle_summary(attempts, code),
                    "retry_after": getattr(error, "retry_after", None)}
        except (ValidationError, RuntimeError) as error:
            if isinstance(error, RuntimeError) and not invalid_decision(error):
                raise
            issues = ["invalid_schema"]
            attempt["issues"] = issues
            if checkpoint and checkpoint.state.pop("pending_wording", None):
                checkpoint.save()
        retryable = all(code in REPAIR_HINTS for code in attempt["issues"])
        stop = stop_reason(attempts, retryable=retryable)
        if stop:
            break
    return {"status": "withheld", "attempts": attempts, "cycle": cycle_summary(attempts, stop)}


def prepare_wording(provider, result, checkpoint, *, grade=None, measure=None, screen=None):
    assessment, chapters = result["consultation"], result["chapters"]
    brief = briefing(assessment, chapters)
    if not brief:
        return {"status": "controlled", "attempts": []}
    if not brief["evidence"]:
        return {"status": "insufficient_evidence", "attempts": []}
    def refresh():
        return briefing(assessment, chapters)

    if checkpoint is None:
        return generate(provider, brief, grade=grade, measure=measure, screen=screen, refresh=refresh)
    inputs = [brief, REPLY_MODE, PARAMETER_HASH, SCORECARD_HASH, provider.model, fallback_signature(provider),
              digest({key: value for key, value in assessment.items() if key != "routing"}),
              INSTRUCTIONS["consultation"], INSTRUCTIONS["check_wording"],
              PATCH_INSTRUCTION, ACTION_FOCUS, REVISION_STRATEGIES, Suggestion.model_json_schema(),
              audience_instruction(brief.get("request_context", {})),
              Wording.model_json_schema(), WordingReview.model_json_schema()]
    if model_manifest() or getattr(provider, "review_model", None):
        inputs.extend([model_manifest(), getattr(provider, "review_model", None)])
    if pool := getattr(provider, "review_candidates", ()):
        inputs.append({"review_candidates": pool})

    def current(prior):
        return (accepted_wording(prior.get("response", {}), assessment, chapters, prior)
                and (grade is None or grade(prior)["target_met"]))

    return checkpoint.section("consultation/wording", inputs,
                              lambda: generate(provider, brief, checkpoint, digest(inputs),
                                               grade=grade, measure=measure, screen=screen, refresh=refresh),
                              evidence_is_current=current)
