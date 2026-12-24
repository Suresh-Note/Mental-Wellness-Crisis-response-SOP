"""Record a local, content-bound review. This is not an identity verification service."""

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field

from .agents.safety import IDENTIFIERS
from .clinical_audit import audit_clinical
from .export import export, verify_reports
from .models import Record


class ProfessionalReview(Record):
    fingerprint: str
    reviewer_reference: str = Field(min_length=3, max_length=80)
    role: Literal["Psychiatrist", "Psychologist"]
    reviewed_on: date
    decision: Literal["approve", "revise", "reject"]
    notes: str = Field(min_length=12, max_length=1200)
    findings: dict[str, Literal["confirmed", "revise"]]


def validate_review(data, fingerprint, items):
    review = ProfessionalReview.model_validate(data)
    if review.fingerprint != fingerprint or not set(review.findings).issubset(items):
        raise ValueError("Review does not match the current draft and checks.")
    if review.decision == "approve" and set(review.findings) != set(items):
        raise ValueError("Complete every finding before approval.")
    if review.reviewed_on > date.today() or IDENTIFIERS.search(review.reviewer_reference + " " + review.notes):
        raise ValueError("Use a valid date and a non-identifying reviewer reference.")
    if review.decision == "approve" and "revise" in review.findings.values():
        raise ValueError("Review still requests revisions.")
    return review.model_dump(mode="json")


def review_file(directory: Path, path: Path, *, template=False):
    verify_reports(directory)
    result = json.loads((directory / "review_summary.json").read_bytes())
    if result["case"] != "clinical-manual":
        raise ValueError("Choose a professional SOP draft.")
    if template:
        audit = audit_clinical(result)
        form = {"fingerprint": audit["fingerprint"], "role": "", "reviewer_reference": "",
                "reviewed_on": date.today().isoformat(), "decision": "", "notes": "",
                "findings": dict.fromkeys(audit["review_items"], "")}
        with path.open("x", encoding="utf-8") as handle:
            json.dump(form, handle, indent=2)
        return path
    return record_review(result, json.loads(path.read_bytes()), directory.parent)


def record_review(result, data, output):
    """Apply the same review gates for CLI and browser, without changing the original."""
    if result.get("case") != "clinical-manual":
        raise ValueError("Choose a professional SOP draft.")
    audit = audit_clinical(result)
    decision = validate_review(data, audit["fingerprint"], audit["review_items"])
    reply_failures = audit.get("scorecard", {}).get("response", {}).get("critical_failures")
    failed_guard = any(
        check["critical"] and check["status"] in {"fail", "not_evaluated"} for check in audit["response_checks"]
    )
    if decision["decision"] == "approve" and (reply_failures or failed_guard or audit["verification"]["integrity_failures"]):
        raise ValueError("Response checks failed. Record revisions instead.")
    result = dict(result)
    parent = result["run_id"]
    for field in ("run_id", "created_at", "report_sha256", "document_state", "generation_only"):
        result.pop(field, None)
    result.update(professional_review=decision, publication_requested=False, reviewed_run=parent)
    return export(result, output)
