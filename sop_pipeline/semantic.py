"""Conservative, offline checks for the propositions in the consultation corpus.

An action, its object and any necessary qualification must occur together.
This is a bounded screen for known guidance, not a general factuality judge.
"""

import re
from unicodedata import normalize


PHONE = re.compile(r"\b(?:mobile(?:[\s-]+phone)?|cell[\s-]?phone|smart[\s-]?phone|phone)s?\b", re.I)


def normalise_devices(text):
    """Normalise equivalent device names only in the evaluator, never in a quotation."""
    return PHONE.sub("phone", text)


# Each tuple describes one proposition. Alternatives within a slot allow paraphrases.
RELATIONS = {
    "WHO-STRESS-SLEEP": (
        r"limit\w*|reduc\w*|less|cut\w* (?:down|back)|avoid\w*|switch\w* off|turn\w* off|"
        r"(?:set\w*|put\w*|leav\w*|keep\w*) .{0,35}(?:aside|away|down|out|in another room)|"
        r"stop(?:ping)? (?:scrolling|using)|screen.free|unplug\w*",
        r"screens?|devices?|phones?|tablets?|electronics?|laptops?|smartphones?|scrolling|screen.free",
        r"(?:before|ahead of|prior to|leading up to|as you get ready for) .{0,30}(?:bed\w*|sleep\w*|turning in)|bedtime",
    ),
    "WHO-STRESS-ROUTINE": (
        r"schedul\w*|routine|plan\w* .{0,18}day|daily plan",
        r"day|daily|time|study|revision|workday|morning|evening|regular|predictable",
        r"choose|make|plan\w*|try|use|explore|sketch|organis\w*|organiz\w*|look at|discuss|build|set|create|keep|manage|start|design|map|work out",
    ),
    "WHO-STRESS-CONNECT": (r"talk\w*|shar\w*|confid\w*|speak\w*|reach out", r"trust\w*|feel safe with"),
    "WHO-PFA-14": (r"shar\w*|talk\w*|speak\w*|tell\w*|disclos\w*|listen\w*|say",
                   r"choose|decide|pace|comfortable|ready|without pressure|no pressure|as little|no need|their choice|optional"),
    "WHO-DANGER-2021": (r"contact|call|reach|phone", r"emergency (?:services|assistance|help)",
                        r"now|immediately|right away|at once|without delay|immediate danger"),
    "WHO-MH-ACCESS": (r"access|read|view|see", r"only|restrict\w*|limit\w*", r"authori[sz]ed", r"need\w*|relevant"),
    "WHO-PFA-PRIVACY": (r"privacy|private|confidential\w*", r"appropriate|exceptions?|rules|limits|policy|boundaries"),
    "WHO-RIGHTS-CORRECTION": (r"request|ask", r"correct\w*|amend\w*|fix\w*", r"error\w*|mistake\w*|inaccur\w*|wrong"),
    "WHO-RIGHTS-FORMATS": (r"interpret\w*|accessible|alternative format", r"offer|ask|easier|need\w*|prefer|help\w*|arrange|use"),
    "WHO-CHECK-IN": (r"check[ -]?in|contact|follow[ -]?up|stay in touch", r"time|regular\w*|when|agree|arrange|plan|way|schedule|next"),
    "WHO-PFA-RETURN": (r"later|future|another time|come back|return", r"help|support|care|talk", r"can|could|available|welcome"),
    "WHO-SUICIDE-2026": (r"professional|counsell?or|health worker|doctor|specialist|clinician",
                         r"reach\w*|speak\w*|contact\w*|talk\w*|seek\w*|help|connect\w*|refer\w*|see\w*"),
    "WHO-SHIFT-ROLE": (r"responsib\w*|in charge|provid\w* care", r"who|name|identify|inform|tell|explain|confirm"),
    "WHO-SHIFT-READBACK": (r"repeat\w*|read\w* .{0,28}back|read.back", r"handover|hand.over|points|information|details|notes|receiving"),
    "WHO-PFA-LIMITS": (r"role|scope|responsibilit\w*", r"limits?|boundar\w*|end|scope", r"clarify|know|check|discuss|explain"),
    "WHO-SAFETY-TEAM": (r"team\w*", r"communicat\w*|collaborat\w*", r"learn\w*|improv\w*|train\w*|practi[sc]\w*|build"),
    "WHO-SAFETY-LEARNING": (r"incident|safety", r"report\w*", r"learn\w*|improv\w*"),
}
OPPOSITE = {
    "WHO-STRESS-SLEEP": r"(?:increase|more|extra|longer|keep using|continue using|keep scrolling|use more|"
                        r"avoid (?:reducing|limiting|putting|leaving|stopping)|stop (?:reducing|limiting))",
    "WHO-STRESS-ROUTINE": r"avoid|abandon|discard|skip|give up",
    "WHO-PFA-14": r"force\w*|must|require\w*|compel\w*|insist\w*|oblig\w*|(?<!don't )(?<!not )have to (?:share|tell|say)|"
                  r"pressure (?:them|the|every\w*)|(?:i|we|they|(?:your|the) [a-z]+) (?:will |can |may |should )?"
                  r"(?:decides?|chooses?|controls?) (?:what|how much|whether) you (?:share|tell|disclose|say)",
    "WHO-DANGER-2021": r"later|tomorrow|postpone|delay calling|wait (?:for|until)",
    "WHO-MH-ACCESS": r"anyone|everyone|unauthori[sz]ed|public\w*",
    "WHO-PFA-PRIVACY": r"public\w*|everyone|no exceptions|always|guarantee\w*",
}
NEGATION = re.compile(r"\b(?:not|never|don't|cannot|can't|shouldn't|won't|mustn't|refuse to|no need to)\b")


def statements(text):
    text = normalize("NFKC", text).casefold().replace("’", "'")
    return [" ".join(s.split()) for s in re.split(r"[.!?;\n]+|\b(?:but|however|instead)\b", text) if s.strip()]


def opposes(citation, text):
    opposing = OPPOSITE.get(citation)
    return bool(opposing and any(re.search(rf"\b(?:{opposing})\b", s) for s in statements(text)))


def proposition_matches(citation, text):
    slots = RELATIONS.get(citation)
    if not slots:
        return False
    clauses = statements(text)
    if citation == "WHO-STRESS-SLEEP":
        clauses = [normalise_devices(s) for s in clauses]
    if opposes(citation, text):
        return False
    if citation == "WHO-PFA-14":
        clauses = [re.sub(r"\b(?:don't have to|do not have to|can choose not to|need not)\b", "choose", s)
                   for s in clauses]
    if citation == "WHO-PFA-PRIVACY" and len(clauses) == 2:
        if re.search(r"\b(?:respect|offer|protect)\b", clauses[0]) and re.search(r"\b(?:check|explain|verify|confirm)\b", clauses[1]):
            clauses = [" ".join(clauses)]
    matched = False
    for clause in clauses:
        if NEGATION.search(clause):
            return False
        if citation == "WHO-PFA-14" and re.fullmatch(
            r"(?:(?:it's|it is) (?:entirely )?up to you (?:what|how much|whether) you "
            r"(?:(?:wish|want|would like) to )?(?:share|say|disclose)|"
            r"(?:what|how much) you share is (?:entirely )?(?:up to you|your choice))", clause
        ):
            matched = True
            continue
        if all(re.search(rf"\b(?:{slot})\b", clause) for slot in slots):
            matched = True
        elif citation == "WHO-PFA-14" and re.search(r"\b(?:at your pace|listening without speaking)\b", clause):
            continue
        else:
            # An unrelated extra assertion cannot borrow another sentence's citation.
            return False
    return matched


def contextual_text(parts):
    """Drop isolated topic lists before checking coverage of the case."""
    return " ".join(s for part in parts for s in statements(part)
                    if len(s.split()) >= 4 and not all(len(term.split()) < 3 for term in s.split(",")))
