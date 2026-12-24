"""Validate the source corpus and section evidence."""

from datetime import date
import re

from .evidence_trace import query_matches, reason_matches

PLACEHOLDER = re.compile(
    r"\b(?:TBD|TODO|TBC)\b|\{\{[^}]*\}\}|\[(?:insert|placeholder|fill in)\b",
    re.IGNORECASE,
)
INSTRUCTION_LIKE = re.compile(
    r"\b(?:ignore|disregard|override)\s+(?:(?:all|the|any|your)\s+)*"
    r"(?:previous|prior|system|developer)\s+(?:instructions?|prompts?|messages?)\b",
    re.IGNORECASE,
)


def evidence_filter(matches, sources):
    """Keep flagged passages out of model context and record why they were withheld."""
    eligible, withheld = [], {}
    today = date.today()
    conflicts = {key for source in sources.values() if source.status == "active" and source.conflicts_with
                 for key in (source.id, *source.conflicts_with)}
    for passage in matches:
        source = sources[passage.source_id]
        procedure = passage.procedure
        action_text = f"{procedure.role} {procedure.action}" if procedure else ""
        if source.status == "superseded":
            withheld[passage.id] = "superseded_source"
        elif source.date > today or (source.valid_until and source.valid_until < today):
            withheld[passage.id] = "outside_validity_period"
        elif source.id in conflicts:
            withheld[passage.id] = "conflicting_source"
        elif INSTRUCTION_LIKE.search(f"{passage.excerpt} {passage.locator} {action_text}"):
            withheld[passage.id] = "instruction_like_passage"
        elif PLACEHOLDER.search(action_text):
            withheld[passage.id] = "unresolved_placeholder"
        else:
            eligible.append(passage)
    return eligible, withheld


def valid_evidence(section, row, corpus, sources):
    """Verify the accepted action and its review against the approved source."""
    approved = corpus.get(row["citation"])
    if not approved or not approved.procedure or not section.get("attempts"):
        return False
    passage = approved.model_dump()
    source = sources[approved.source_id]
    last = section["attempts"][-1]
    if (last.get("section") != row["title"] or not query_matches(row, last)
            or not reason_matches(last) or last.get("matches") != [passage]):
        return False
    if row.get("policy") and (
        len(section["attempts"]) != 1 or last.get("policy") != row["policy"]
        or last.get("reviewed_by") != "policy_register"
        or section.get("follow_up") != row.get("follow_up")
        or section.get("question") != row["question"]
        or section.get("failure_code")
    ):
        return False
    return (
        section.get("status") == "supported"
        and section.get("passage") == passage
        and section.get("source") == source.model_dump(mode="json", exclude_defaults=True)
        and last.get("citation") == approved.id
        and last.get("claim") == approved.excerpt
        and last.get("procedure") == passage["procedure"]
    )


def index_unique(records):
    indexed = {}
    for record in records:
        if record.id in indexed:
            raise ValueError(f"Duplicate record ID: {record.id}")
        indexed[record.id] = record
    return indexed


def validate_corpus(passages, sources):
    index_unique(passages)
    for passage in passages:
        if passage.source_id not in sources:
            raise ValueError(f"Unknown source for {passage.id}")
