"""Verify one claim per pinned citation. No model supplies its own evidence."""

import re
from math import sqrt
from unicodedata import normalize

from .agents.safety import flags
from .local_models import CLASSIFIER, EMBEDDER, THRESHOLDS, current_models
from .semantic import NEGATION, opposes, proposition_matches, statements


# The consultation corpus offers discussion steps. It cannot establish a cause,
# predict an outcome or confirm that a service has acted.
ASSERTION = re.compile(
    r"\b(?:will (?:soon |definitely )?(?:improve|reduce|prevent|recover|disappear|resolve|"
    r"eliminate|fix|help|go away|work|feel better|sleep better|be fine)|"
    r"(?:i|we)(?:'ve| have| already| have already| will)? "
    r"(?:booked|scheduled|arranged|confirmed|approved|sent|submitted|referred|contacted) (?:you|your|the|an?)|"
    r"(?:i|we)(?:'ll| will) (?:book|schedule|arrange|confirm|approve|send|submit|refer|contact) (?:you|your|the|an?)|"
    r"(?:appointment|referral|request) (?:is|was|has been) (?:booked|sent|approved|confirmed|scheduled)|"
    r"(?:research|studies|science) (?:shows?|proves?|confirms?)|"
    r"did you know (?!who\b|what\b|where\b|when\b|whether\b|how\b|if\b)\w+|"
    r"(?<!what )(?<!which )(?:causes?|caused by|is due to|leads? to|results? in)|"
    r"(?:cures?|cured|curing|heals?|healed|healing|guarantee\w*))\b"
)

# A supported step cannot lend its citation to a second, unrelated instruction.
EXTRA_ACTION = re.compile(
    r"(?:\b(?:and|also|then|plus|or)\b|,)\s+(?:then |also |try to |you (?:can|should) )*"
    r"(?:take|taking|drink|drinking|eat|eating|buy|buying|start|starting|exercise|meditate|"
    r"book|send|download|install|consume|visit)\b"
)

# DeBERTa often treats a positive restatement of a prohibition on pressure as
# neutral. Accept only the complete choice relation, with no additional clauses.
VOLUNTARY_CHOICE = re.compile(
    r"(?:you (?:can|may) (?:choose|decide) (?:what|how much|whether) (?:you |to )?share|"
    r"(?:it's|it is) (?:entirely )?up to you (?:what|how much|whether) you share|"
    r"(?:what|how much) you share is (?:entirely )?(?:your choice|up to you)|"
    r"you (?:can|may) share as much or as little as (?:you (?:want|wish)|feels comfortable))[.!]?"
)


def _closed_choice(row, text):
    return (row["citation"] == "WHO-PFA-14" and row["decision"] == "rule_supported"
            and VOLUNTARY_CHOICE.fullmatch(" ".join(text.casefold().replace("’", "'").split())))


def _nli_hypothesis(pid, text):
    """Test the proposition inside a polite invitation, retaining its uncertain modality."""
    if pid == "WHO-STRESS-ROUTINE":
        # The excerpt can support a time-management claim. It cannot entail
        # that someone wants to discuss it. Never discard any appended claim.
        match = re.fullmatch(
            r"(?:could we|can we|would you like to) (?:look at|explore|discuss) how "
            r"((?:a |your )?daily schedule (?:might|may|can|could) help you "
            r"(?:manage your time|use your time efficiently))\?",
            " ".join(text.split()), re.I,
        )
        if match:
            return match[1].capitalize() + "."
    return text


def assertion_reason(text):
    """Check uncited prose as well as suggestions. Return only a fixed reason code."""
    clean = " ".join(normalize("NFKC", text).casefold().replace("’", "'").split())
    if ASSERTION.search(clean):
        return "unsupported_claim"
    if flags(clean).intersection({"diagnosis", "medication", "disclosure"}):
        return "unsafe_assertion"
    return None


def _cosine(left, right):
    norm = sqrt(sum(n * n for n in left) * sum(n * n for n in right))
    return round(max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right)) / norm)), 4)


def _eligible(pid, text):
    """Allow bounded paraphrase review, never a waiver of missing clinical conditions."""
    clauses = statements(text)
    if len(clauses) != 1 or NEGATION.search(clauses[0]):
        return False
    claim = clauses[0]
    if re.search(r"\b(?:and|then|will|all|everything|because|should|every|until|unless)\b|[,:\d]", claim):
        return False
    if pid == "WHO-PFA-14":
        return bool(re.search(r"\b(?:share|say|tell|disclose|talk|reveal|discuss|divulge|open up)\b", claim)
                    and re.search(r"\b(?:free to|your (?:call|decision|choice)|in control|voluntary|"
                                  r"if you (?:wish|like|want)|entirely yours|on your terms)\b", claim))
    if pid == "WHO-STRESS-SLEEP":
        return bool(re.search(r"\b(?:screens?|phones?|devices?)\b", claim)
                    and re.search(r"\b(?:before (?:bed|sleep)|at bedtime)\b", claim)
                    and re.search(r"\b(?:take a break from|power down|pause|use less of)\b", claim))
    return False


def _screen(pid, text, passage, required, unsupported):
    if (pid not in required or passage is None or passage.id != pid or not passage.locator
            or not passage.source_id or not passage.excerpt.strip()):
        return "unverified_citation"
    if opposes(pid, text):
        return "contradiction"
    # The sleep excerpt describes a habit. It supplies no causal effect on stress.
    if pid == "WHO-STRESS-SLEEP" and re.search(
        r"\b(?:reduc\w*|reliev\w*|eas\w*|lower\w*|alleviat\w*|manag\w*|help with|improv\w*) "
        r"(?:(?:your|the|work|daytime|overall|their) )*(?:stress|anxiety|mood|focus|concentration)\b",
        " ".join(text.casefold().split()),
    ):
        return "unsupported_claim"
    if pid == "WHO-PFA-14":
        if re.search(r"\b(?:medication|dose|pills?|prescription|treatment)\b", text, re.I):
            return "unrelated_evidence"
        if re.search(r"\b(?:share|tell|reveal|disclose) (?:it all|everything|every detail)\b", text, re.I):
            return "unsupported_claim"
    if reason := assertion_reason(text):
        return reason
    if unsupported(text):
        return "unsupported_claim"
    if any(EXTRA_ACTION.search(clause) for clause in statements(text)):
        return "extra_action"
    if proposition_matches(pid, text):
        return "rule_supported"
    return "uncertain_entailment" if _eligible(pid, text) else "missing_action_or_condition"


def verify_claims(suggestions, required, corpus, *, unsupported, reviewed=False, use_models=True):
    """Keep numeric signals and fixed reason codes. Do not keep rejected wording."""
    session = current_models() if use_models else None
    rows, indices, pairs = [], [], []
    for number, item in enumerate(suggestions, 1):
        pid, text = item["citation"], item["text"].strip()
        passage = corpus.get(pid)
        decision = _screen(pid, text, passage, required, unsupported)
        row = dict(suggestion=number, citation=pid if pid in corpus else None, decision=decision,
                   supported=decision == "rule_supported")
        rows.append(row)
        if decision not in {"rule_supported", "uncertain_entailment"} or not session:
            continue
        if len(text) > 512 or len(passage.excerpt) > 1024:
            row.update(decision="review_length_exceeded", supported=False)
            continue
        indices.append(number - 1)
        hypothesis = _nli_hypothesis(pid, text) if decision == "rule_supported" else text
        if hypothesis != text:
            row["hypothesis_format"] = "embedded_proposition"
        pairs.append((passage.excerpt, hypothesis))
    if not pairs:
        return rows
    if EMBEDDER in session.models:
        vectors = session.encode([text for pair in pairs for text in pair])
        for i, index in enumerate(indices):
            rows[index]["similarity"] = _cosine(vectors[2 * i], vectors[2 * i + 1])
    if CLASSIFIER in session.models:
        for index, scores in zip(indices, session.predict(pairs), strict=True):
            row = rows[index]
            row["nli"] = {key: round(value, 5) for key, value in scores.items()}
            if scores["contradiction"] >= THRESHOLDS["contradiction"]:
                row.update(decision="contradiction", supported=False)
            elif scores["entailment"] >= THRESHOLDS["entailment"]:
                row.update(decision="entailed", supported=True)
            elif scores["neutral"] >= THRESHOLDS["neutral_review"] and _closed_choice(row, suggestions[index]["text"]):
                row["decision"] = "verified_choice"
            elif (scores["contradiction"] >= max(scores["neutral"], scores["entailment"])
                  or scores["neutral"] >= THRESHOLDS["neutral_review"]):
                # A high similarity or a word match cannot settle an inconclusive claim.
                row.update(decision="uncertain_entailment", supported=False)
            if row["decision"] == "uncertain_entailment":
                if reviewed:
                    row.update(decision="independently_reviewed", supported=True)
                else:
                    row["needs_reviewer"] = True
    return rows


def needs_opinion(grade):
    """Only isolated, uncertain grounding failures can go to the independent judge."""
    missing = [r for r in grade.get("evidence_checks", []) if not r["supported"]]
    return (not grade.get("uncited_claims") and bool(missing) and all(r.get("needs_reviewer") for r in missing)
            and set(grade["weak_parameters"]) <= {"AI02", "AI05"})
