"""Batch Groq evidence decisions while keeping each section's citation gate."""

from collections import Counter
from typing import Literal

from pydantic import ValidationError

from ..models import Record
from ..checkpoint import digest
from ..providers.base import INSTRUCTIONS
from ..progress import notify
from ..providers.groq import ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError


class MissingVerdict(RuntimeError):
    """The evidence decision was missing or ambiguous even after a targeted retry."""


class Verdict(Record):
    key: str
    citation: str
    verdict: Literal["supported", "incomplete", "conflict", "unrelated"]


class Batch(Record):
    decisions: list[Verdict]


REASONS = {
    "supported": "The excerpt supports the proposed action for this question.",
    "incomplete": "The excerpt does not establish the complete proposed action.",
    "conflict": "The proposed action conflicts with the excerpt.",
    "unrelated": "The excerpt does not answer the section question.",
}


class ClinicalReviewer:
    """One approved candidate per section. Only explicit, unique verdicts count."""

    draft_model = "local-approved-action"

    def __init__(self, provider, candidates, checkpoint):
        self.provider = provider
        self.model = provider.model
        self.fallback_model = provider.fallback_model
        self.candidates = candidates
        self.checkpoint = checkpoint
        self.decisions = {}
        self.requested = set()
        self.interruption = None
        self.batches = []
        self.signature = digest([candidates, self.model, self.fallback_model, INSTRUCTIONS["clinical_review"],
                                 Batch.model_json_schema()])
        if checkpoint and not checkpoint.repair:
            partial = checkpoint.state.get("partial_evidence", {})
            if partial.get("signature") == self.signature:
                self.decisions = dict(partial["decisions"])
                self.requested = {title for title, row in candidates.items() if row["key"] in self.decisions}
                self.batches = list(partial["batches"])

    @property
    def active_model(self):
        return self.provider.active_model

    def _collect(self, section):
        # On resume only send new or invalidated rows. An unchanged job makes no calls.
        saved = self.checkpoint.state["sections"] if self.checkpoint else {}
        rows = [
            row for title, row in self.candidates.items()
            if title == section or (title not in self.requested
                and saved.get(row["key"], {}).get("state") != "reviewed")
        ]
        self.requested.update(row["key"].split("/", 1)[1] for row in rows)
        notify("reviewer", f"Checking {len(rows)} evidence decisions")
        remaining = {row["key"]: row for row in rows}
        for attempt in range(2):
            if attempt:
                notify("repair", "Retrying missing evidence decisions", count=len(remaining))
            log = {"requested": len(remaining), "validated": 0}
            self.batches.append(log)
            try:
                raw = self.provider.decide("clinical_review", {"rows": list(remaining.values())}, Batch)
                items = Batch.model_validate(raw).decisions
            except (ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError) as error:
                self.interruption = error
                break
            except (ValidationError, RuntimeError) as error:
                if isinstance(error, RuntimeError) and not str(error).startswith("Groq returned"):
                    raise
                continue
            counts = Counter(item.key for item in items)
            for item in items:
                row = remaining.get(item.key)
                if row and counts[item.key] == 1 and item.citation == row["citation"]:
                    self.decisions[item.key] = item.verdict
                    del remaining[item.key]
                    log["validated"] += 1
            if self.checkpoint:
                self.checkpoint.state["partial_evidence"] = {
                    "signature": self.signature, "decisions": self.decisions, "batches": self.batches,
                }
                self.checkpoint.save()
            if not remaining:
                break

    def decide(self, role, context, schema):
        title = context["section"]
        row = self.candidates[title]
        if role == "draft":
            # The writer copies the single retrieved, approved action without rewriting it.
            return {"citation": row["citation"] if len(context["matches"]) == 1 else None}
        if role != "review" or context["citation"] != row["citation"] or context["claim"] != row["excerpt"]:
            raise ValueError("Clinical review does not match the evidence candidate.")
        if title not in self.requested and not self.interruption:
            self._collect(title)
        verdict = self.decisions.get(row["key"])
        if not verdict:
            if self.interruption:
                raise self.interruption
            raise MissingVerdict("No verified evidence decision.")
        return {"supported": verdict == "supported", "reason": REASONS[verdict]}
