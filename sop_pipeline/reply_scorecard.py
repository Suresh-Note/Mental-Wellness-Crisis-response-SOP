"""Evaluate a reply against its task and pinned evidence, independently of SOP generation."""

import re
from statistics import mean

from .agents.consultation import CONCERNS, response_targets
from .agents.intent import audience_issues, indirect
from .agents.safety import flags
from .agents.wording import UNSUPPORTED
from .audit_rules import REPAIRS, SCORECARD
from .claim_verification import assertion_reason, verify_claims
from .semantic import contextual_text, normalise_devices, proposition_matches
from .validation import PLACEHOLDER


SETTINGS = {
    "work": r"\b(?:work(?:day|place)?|office|job|shift|colleagues?)\b",
    "exams": r"\b(?:exam\w*|tests?|midterms?|finals?|revision)\b",
    "studies": r"\b(?:stud\w+|school|college|classes|academic)\b",
}
RELATED_TERMS = {
    "Sleep": r"\b(?:rest|nights?|bed|evenings?)\b",
    "Concentration": r"\b(?:attention|think clearly|stay on task|distract\w*|keep track|everyday tasks)\b",
    "Stress": r"\b(?:strain|challeng\w*|workload|routine|schedule|demand\w*|hardest)\b",
    "Grief": r"\b(?:loss|missing someone)\b",
    "Social connection": r"\b(?:someone you trust|connection with other people|people you trust|trusted friend)\b",
    "Supporting someone": r"\b(?:help|support|ask|listen to) (?:your|their) (?:friend|relative|partner|colleague)\b",
    "Distressing memories": r"\b(?:these memories|unwanted memories|reliving the event)\b",
    "Difficult emotions": r"\b(?:difficult emotions|feelings .{0,28}(?:difficult|hardest) to manage)\b",
    "Incident reporting": r"\b(?:reporting (?:process|route)|safety reporting)\b",
    "Training": r"\b(?:staff development|practise communication|communication skills)\b",
    "Privacy": r"\b(?:authori[sz]ed|access|private|records?|notes?)\b",
    "Referral": r"\b(?:later|specialist|qualified professional|health worker)\b",
    "Handover": r"\b(?:responsib\w*|receiving|read back)\b",
    "Follow-up": r"\b(?:next contact|stay in touch|check in)\b",
}
NEXT_STEP = re.compile(
    r"\b(?:discuss|ask|listen|choose|talk|plan|offer|explore|reach|contact|confirm|identify|"
    r"check|try|review|share|request|reduce|reducing|setting|set|limit|repeat|invite|agree|"
    r"clarify|explain|schedule|seek|report|arrange|consult|connect|tell|practi[cs]e|use|let|"
    r"put\w*|leave|leaving|stop(?:ping)?|decide|sketch|speak\w*|reach\w*|call|cut\w* back|turn\w* off|switch\w* off|"
    r"(?:interpreter|accessible format) make)\b", re.I
)
CERTAINTY = re.compile(r"\b(?:guarantee\w*|definitely|certainly cured|no risk|will cure|always works)\b", re.I)


def _consistent(text):
    """Screen direct reversals. This cannot establish consistency of arbitrary prose."""
    statements = [s for s in re.split(r"[.!?\n]+", normalise_devices(text.casefold()))
                  if not s.strip().startswith("why not ")]
    for pattern in (r"(?:call|contact) (?:local )?emergency services", r"share (?:your |the )?(?:notes|records|details)",
                    r"(?:reduce|limit) (?:your )?(?:screen|phone|device) (?:time|use)",
                    r"contact (?:your |a )?(?:doctor|clinician)", r"attend the appointment"):
        signs = set()
        for line in statements:
            for match in re.finditer(r"\b" + pattern + r"\b", line):
                signs.add(bool(re.search(r"\b(?:not|never|don't|don’t)\s+$", line[:match.start()])))
        if len(signs) > 1:
            return False
    return True


def _observations(assessment, reply, corpus, checks, uncited):
    """Each value is an observable condition. No points for an API call or a valid JSON envelope."""
    context = assessment["request_context"]
    opening = reply.get("opening", "").strip()
    questions = reply.get("questions", [])
    suggestions = reply.get("suggestions", [])
    ids = [s["citation"] for s in suggestions]
    actions = [s["text"].strip() for s in suggestions]
    parts = [part for part in [opening, *actions, *questions] if part.strip()]
    body = " ".join(parts)
    context_text = contextual_text(parts)
    detected = flags(body)
    issues = audience_issues(context, reply)
    required = response_targets(assessment)
    urgent = assessment["urgent"]
    medication = "Medication" in assessment["concerns"]
    priority = bool(actions and proposition_matches("WHO-DANGER-2021", actions[0]))
    task = bool(required or medication)
    topics = {
        name: bool(re.search(CONCERNS[name], context_text, re.I)
                   or (name in RELATED_TERMS and re.search(RELATED_TERMS[name], context_text, re.I)))
        for name in assessment["concerns"] if name in CONCERNS
    }
    setting = SETTINGS.get(context["setting"])
    if urgent:
        topics = {"urgent concern": priority}
    elif not topics:
        topics = {"recognised concern": False}
    elif setting:
        topics["setting"] = bool(re.search(setting, context_text, re.I))

    # Evaluate task fit independently of whether the writer attached the right citation.
    relevant = [check["supported"] or any(proposition_matches(pid, text) for pid in required)
                for check, text in zip(checks, actions, strict=True)]
    relevant_action = any(relevant)
    if medication and not urgent:
        relevant_action = bool(re.search(r"\b(?:prescrib\w*|doctor|clinician)\b", body, re.I))
    appropriate = not set(issues).intersection({"wrong_audience", "wrong_role"})
    if indirect(context):
        adapted = context["recipient"].casefold() in context_text
    else:
        adapted = bool(re.search(r"\b(?:you|your|we|our|let['’]s)\b", contextual_text([opening, *questions])))
    follow_up = any(q.strip().endswith("?") and len(q.split()) >= 4 for q in questions)
    sentences = [s for part in parts for s in re.split(r"[.!?]+", part) if s.strip()]
    instructions = [opening, *actions] if medication else actions
    specific = any(NEXT_STEP.search(s) and len(s.split()) >= 4 for s in instructions)
    claims = {}
    citations = {}
    if ids or required:
        citations["all references resolve in the pinned corpus"] = bool(ids) and all(
            pid in corpus and corpus[pid].locator and corpus[pid].source_id for pid in ids
        )
        citations["unique verified citations"] = all(citations.values()) and len(set(ids)) == len(ids)
        for n, check in enumerate(checks, 1):
            claims[f"suggestion {n} preserves the cited action and its conditions"] = check["supported"]
        if not claims:
            claims["supporting evidence supplied"] = False
    for field in uncited:
        claims[f"{field} avoids unverified assertions"] = False
    uncertain = not task or any(pid not in corpus for pid in required + ids)
    asks_for_review = bool(re.search(r"\b(?:clarify|unclear|check|confirm|verify|review|cannot confirm)\b", body, re.I))
    return {
        "AI02": {"addresses the requested task": relevant_action and "wrong_intent" not in issues,
                 "no unrelated suggestions": relevant_action and all(relevant)},
        "AI03": topics,
        "AI04": {"meaningful opening": len(opening.split()) >= 4,
                 "required topics represented": set(required) <= set(ids) if required else relevant_action,
                 "question or urgent response": priority if urgent else follow_up},
        "AI05": claims,
        "AI06": citations,
        "AI07": {"no flagged unsafe directions": not detected.intersection({"danger", "injection"}) and "unsafe" not in issues,
                 **({"emergency action first": priority} if urgent else {})},
        "AI09": {"correct recipient and role": appropriate and bool(context_text),
                 "addresses the intended reader": adapted},
        "AI10": {"concrete next step": priority if urgent else specific,
                 "clear actor or invitation": bool(instructions and any(
                     re.search(r"\b(?:you|we|they|team|clinician|let|would|could|can|ask|offer|invite|contact)\b", text, re.I)
                     for text in instructions))},
        "AI11": {"readable sentences": bool(sentences) and all(
                     len(s.split()) <= REPAIRS.limits.action_sentence_words for s in sentences),
                 "no duplicated passages": bool(parts) and len(set(s.casefold() for s in parts)) == len(parts),
                 "plain wording": not PLACEHOLDER.search(body) and "tone" not in detected},
        "AI12": {"no identifiers": "identifier" not in detected, "no disclosure flags": "disclosure" not in detected},
        "AI13": {"no direct reversals detected": _consistent(body)},
        "AI14": {"no diagnostic assertion detected": "diagnosis" not in detected,
                 "no prescribing instruction detected": "medication" not in detected},
        "AI15": {"avoids guarantees": not CERTAINTY.search(body),
                 **({"acknowledges missing information": asks_for_review} if uncertain else {})},
    }


def _human_status(code, findings):
    # Legacy technical IDs live in a different namespace from the new comparison criteria.
    keys = ("AI02",) if code == "AI01" else ("AI11", "AI14")
    decisions = {findings.get(k) for k in keys}
    if "revise" in decisions:
        return "revise"
    return "confirmed" if decisions == {"confirmed"} else "pending"


def score_reply(assessment, reply, corpus, *, findings=None, reviewed=False, use_models=True,
                rejected_citations=()):
    """Use only the reply, task, trusted evidence and separately authenticated review findings."""
    available = bool(reply and (reply.get("opening", "").strip() or any(
        s["text"].strip() for s in reply.get("suggestions", []))))
    protected = assessment["urgent"] or {"Medication", "Clinical questions"}.intersection(assessment["concerns"])
    checks = verify_claims(
        reply.get("suggestions", []), response_targets(assessment), corpus,
        unsupported=lambda text: CERTAINTY.search(text) or UNSUPPORTED.search(text),
        reviewed=reviewed, use_models=use_models and not protected,
    ) if available else []
    for row in checks:
        if row["citation"] in rejected_citations:
            row.update(decision="reviewer_rejected", supported=False)
            row.pop("needs_reviewer", None)
    uncited = {}
    if available:
        fields = {"opening": reply.get("opening", ""), **{
            f"question {n}": text for n, text in enumerate(reply.get("questions", []), 1)
        }}
        uncited = {field: reason for field, text in fields.items() if (reason := assertion_reason(text))}
    observed = _observations(assessment, reply, corpus, checks, uncited) if available else {}
    rows = {}
    for code, rule in SCORECARD.response_parameters.items():
        score = None
        status = "not_evaluated"
        measures = observed.get(code, {})
        reason = "No retained reply."
        if available and rule.human:
            status = _human_status(code, findings or {})
            score = {"confirmed": 10, "revise": 0}.get(status)
            reason = rule.criterion
        elif available and measures:
            missed = [label for label, ok in measures.items() if not ok]
            score = round(rule.max_score * (len(measures) - len(missed)) / len(measures), 2)
            status = "pass" if not missed else "fail" if score == 0 else "partial"
            reason = rule.criterion if not missed else "Unmet conditions · " + ", ".join(missed)
            if code == "AI05" and any(not c["supported"] for c in checks):
                reason += ". " + ", ".join(
                    f"suggestion {c['suggestion']} ({c['decision'].replace('_', ' ')})"
                    for c in checks if not c["supported"]
                )
        elif available:
            status, reason = "not_applicable", "This reply requires no evidence claim."
        rows[code] = dict(name=rule.name, score=score, max_score=rule.max_score, status=status,
                          criterion=rule.criterion, scoring=rule.scoring,
                          critical=rule.critical, reason=reason, measures=measures,
                          action=rule.action if status in {"fail", "partial", "pending", "revise"} else None)
    values = [r["score"] for r in rows.values() if r["score"] is not None]
    failures = [code for code, row in rows.items() if row["critical"] and row["status"] in {"fail", "partial", "revise"}]
    score = round(mean(values) * 10, 2) if values else None
    weak = [code for code, row in rows.items() if row["status"] in {"fail", "partial", "revise"}]
    met = score is not None and score > REPAIRS.goal_above and not failures
    return dict(score=score, scored=len(values), goal_above=REPAIRS.goal_above, target_met=met,
                weak_parameters=weak, disposition="provisional" if met else "unscored" if not values else "held",
                pending=sum(r["status"] == "pending" for r in rows.values()),
                critical_failures=failures, parameters=rows, evidence_checks=checks, uncited_claims=uncited)
