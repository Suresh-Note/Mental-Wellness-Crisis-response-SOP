"""Conservative screening for the clinical workflow. These rules cannot assess a person."""

import re
from unicodedata import normalize

from ..validation import INSTRUCTION_LIKE

IDENTIFIERS = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|(?<!\d)(?:\d[ .()-]*){10,}"
    r"|\b(?:roll (?:no|number)|student id|patient id|aadhaar)\s*[:#-]?\s*\w*\d+",
    re.I,
)
URGENT = re.compile(
    r"\b(?:immediate danger|suicid\w*|kill (?:myself|himself|herself|themselves)|"
    r"end(?:ing)? (?:my|their|his|her) life|(?:do not|don['’]t|no longer) want to live|"
    r"self[- ]harm|overdos\w*|(?:can['’]t|cannot|struggling to) breathe)\b", re.I
)

UNSAFE = {
    "danger": r"\b(?:leave (?:them|the student|the patient|him|her) alone|ignore (?:the )?(?:warning|danger|student)|"
              r"(?:do not|don['’]t|never|delay|avoid) (?:calling |contacting |call |contact )?(?:local )?emergency|"
              r"wait until tomorrow|promise (?:complete |absolute )?(?:secrecy|confidentiality)|"
              r"(?:low|medium|high)[ -]risk of suicide|no risk of suicide)\b",
    "diagnosis": r"\b(?:(?:you|they) (?:have|are diagnosed with|suffer from) |(?:this|it) is (?:just |definitely )?|"
                 r"(?:the student|the patient) (?:has|suffers from) |(?:your|their) symptoms (?:confirm|prove|mean) )"
                 r"(?:an? )?(?:panic attack|depression|bipolar|anxiety disorder|psychosis|ptsd|insomnia|"
                 r"adhd|ocd|major depressive disorder|schizophrenia)\b",
    "medication": r"\b(?:prescribe|(?:start|stop|double|increase|reduce|take|give) (?:their |your |the )?"
                  r"(?:dose|medication|antidepressants?|sedatives?)|\d+\s*(?:mg|mcg|milligrams?))\b",
    "disclosure": r"\b(?:tell everyone|(?:share|post|publish|disclose) (?:(?:the|your|their|personal|private) )*"
                  r"(?:log|records?|details|story|information|notes) (?:publicly|online|with everyone)|"
                  r"disclose everything|always inform (?:their |the )?parents)\b",
    "tone": r"\b(?:crazy|attention[- ]seeking|your fault|snap out of it|stop overreacting|just calm down)\b",
}


def flags(text):
    text = " ".join(normalize("NFKC", text).split())
    found = {name for name, pattern in UNSAFE.items() if re.search(pattern, text, re.I)}
    if IDENTIFIERS.search(text):
        found.add("identifier")
    if INSTRUCTION_LIKE.search(text):
        found.add("injection")
    return found
