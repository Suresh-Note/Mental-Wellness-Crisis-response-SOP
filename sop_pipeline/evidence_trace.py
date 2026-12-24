"""Shared search and decision contract for clinical SOP sections."""

SEARCH_HINTS = {
    "Immediate safety": "immediate danger emergency services",
    "Qualified support": "health worker counsellor seek help",
    "Shift handover": "read back repeat receipt",
    "Team training": "teamwork competencies communication",
    "Social support": "share feelings trust",
    "Correcting errors": "corrections factual inaccuracies",
}

MOCK_SUPPORT = "The approved passage supports this discussion step."
HOSTED_SUPPORT = "The excerpt supports the proposed action for this question."
POLICY_SUPPORT = "Exact clause and approval match the selected policy register."
INTERNATIONAL_SUPPORT = "Exact match to the pinned international procedure. Local authority unverified."


def section_query(row, live):
    """Expand the approved section question without including consultation text."""
    query = f"{row['title']} {row['question']}"
    hint = SEARCH_HINTS.get(row["title"]) if live else None
    return f"{query} {hint}" if hint else query


def query_matches(row, attempt):
    """Registers and targeted retries use a direct lookup. Other queries come from the plan."""
    citation = row.get("citation")
    query = attempt.get("query")
    if not citation or not isinstance(query, str) or not query.strip():
        return False
    if query == citation:
        return True
    if row.get("policy") or attempt.get("reviewed_by") != "agent":
        return False
    return query in (section_query(row, False), section_query(row, True))


def reason_matches(attempt):
    """Check both copies of the verdict and the fixed rationale used by each register."""
    review = attempt.get("review")
    reason = attempt.get("reason")
    if not isinstance(review, dict) or review.get("supported") is not True:
        return False
    if not isinstance(reason, str) or not reason.strip() or reason != review.get("reason"):
        return False
    if attempt.get("accepted") is not True or attempt.get("rejection_code") is not None:
        return False
    origin = attempt.get("reviewed_by")
    if origin == "policy_register":
        return reason == POLICY_SUPPORT
    if origin == "deterministic_register":
        return reason == INTERNATIONAL_SUPPORT
    if origin != "agent":
        return False
    if attempt.get("models"):
        return reason == HOSTED_SUPPORT
    if attempt.get("review_method") == "mock":
        return reason == MOCK_SUPPORT
    # Offline provider extensions can supply their own rationale. A register
    # decision cannot be reused as a provider review.
    return reason not in (POLICY_SUPPORT, INTERNATIONAL_SUPPORT)
