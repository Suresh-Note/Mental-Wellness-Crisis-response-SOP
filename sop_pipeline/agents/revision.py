"""Bounded correction of clinical decisions. Never manufacture a missing source."""

from pydantic import ValidationError

from .safety import flags
from ..models import Review
from ..validation import PLACEHOLDER


def guard_review(draft, review):
    action = (draft.get("procedure") or {}).get("action", "")
    if flags(review.reason) or flags(action) or PLACEHOLDER.search(review.reason):
        return Review(supported=False, reason="Unsafe or incomplete decision withheld. Recheck the approved passage.")
    return review


def repair_context(context, approved_ids):
    """Retry only the failed section using its approved locator, with prior feedback."""
    if context["history"] and len(approved_ids) == 1:
        context["initial_query"] = next(iter(approved_ids))


def failed_attempt(error):
    code = "invalid_schema" if isinstance(error, ValidationError) else "incomplete_response"
    reason = "The decision could not be validated. Repeat this section using the approved source."
    return {"query": "", "citation": None, "claim": None, "procedure": None, "matches": [],
            "accepted": False, "reviewed_by": "pipeline", "rejection_code": code, "reason": reason,
            "review": {"supported": False, "reason": reason}}
