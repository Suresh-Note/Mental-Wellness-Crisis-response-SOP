"""Write and check short batches of reading guides after the consultation is complete."""

from collections import Counter
import re
from typing import Literal

from pydantic import ValidationInfo, field_validator

from ..chapter_responses import checked_guide, guide_binding, matches_task, point_failure
from ..guide_quality import addresses_chapter, repeated_points, reused_cases
from ..checkpoint import digest
from ..local_models import model_manifest
from ..models import Record
from ..progress import notify
from ..providers.base import GUIDE_REVIEWER, GUIDE_WRITER
from ..providers.hosted import InvalidDecisionError, ProviderLimitError, fallback_signature
from .wording import briefing


# Explicit slots keep hosted models from returning a single summary per list.
# Store only the ordered point lists, preserving the existing reader contract.
SLOTS = {
    "case": ("question", "preference", "first_step", "second_step", "understanding", "next_step"),
    "purpose": ("aim", "relevance", "professional_role", "boundary", "why_it_matters"),
    "example": ("fictional_situation", "request", "clarification", "choice", "response", "recap"),
    "review": ("source", "who_checks", "local_limit", "unresolved_issue", "follow_up"),
}


class Guide(Record):
    id: str
    case: list[str]
    purpose: list[str]
    example: list[str]
    review: list[str]

    @field_validator(*SLOTS, mode="before")
    @classmethod
    def ordered_points(cls, value, info: ValidationInfo):
        if isinstance(value, dict):
            names = SLOTS[info.field_name]
            if set(value) != set(names):
                raise ValueError("Incomplete or unexpected guide items.")
            return [value[name] for name in names]
        return value


class GuideBatch(Record):
    chapters: list[Guide]

    @classmethod
    def writer_schema(cls):
        schema = cls.model_json_schema()
        fields = schema["$defs"]["Guide"]["properties"]
        for group, names in SLOTS.items():
            fields[group] = {"type": "object", "additionalProperties": False,
                             "properties": {key: {"type": "string"} for key in names},
                             "required": list(names)}
        return schema


class Verdict(Record):
    id: str
    verdict: Literal["supported", "reject"]
    reason: Literal["none", "repetition", "off_topic", "unsupported", "unsafe", "wrong_audience"] = "none"


class GuideReview(Record):
    decisions: list[Verdict]


def unique_rows(rows, keys):
    counts = Counter(row.id for row in rows)
    return {row.id: row for row in rows if row.id in keys and counts[row.id] == 1}


OUTLINE = {
    "case": "Connect to the question, invite a choice, take one step, check understanding, agree a next step.",
    "purpose": "Explain the aim, the role, a possible misunderstanding, a boundary, and why it matters.",
    "example": "One fictional exchange in sequence. Request, clarification, preference, response, recap.",
    "review": "What to verify, who can check it, what to avoid assuming, how to handle a gap, what to revisit.",
}
REVISIONS = {
    "invalid_draft": "Return all four groups under the requested id. Fill every named slot with one plain sentence.",
    "point_count": "Complete every named slot with one sentence.",
    "point_format": "Start each point with a letter. Remove numbers, names, links, formatting and bullet symbols.",
    "point_length": "Keep each item between four and thirty-eight words.",
    "word_count": "Write twenty-two distinct sentences of about fourteen words each.",
    "duplicate_points": "Replace repeated ideas with different steps. Build one example in chronological order.",
    "unsafe_or_assumed": "Remove unsupported claims, commitments or assumptions. Follow the source limits.",
    "off_topic": "Use the focus phrase in the first case point. Apply the specific chapter task to the requested audience.",
    "review_failed": "Keep each step within the notes and evidence. Preserve the limits and the intended audience.",
    "invalid_review": "Reviewer returned no usable decision.",
}


def clean_points(guide):
    # Normalise presentation only. Do not truncate or supplement generated text.
    def clean(line):
        line = re.sub(r"^[-•]\s+", "", line.strip())
        if len(line) >= 2 and (line[0], line[-1]) in {('"', '"'), ("“", "”")}:
            return line[1:-1].strip()
        return line

    return {field: [clean(line) for line in lines]
            for field, lines in guide.model_dump(exclude={"id"}).items()}


def write_batch(provider, context, local, previous=None):
    """Recheck only failed chapters. Keep accepted siblings even if the quota runs out."""
    inputs = {ch["id"]: ch for ch in context["chapters"]}
    history = {key: [] for key in inputs}
    records = {}
    stopped = None
    previous = previous or {}
    for number in range(1, 4):
        pending = [key for key in inputs if key not in records]
        if not pending or stopped:
            break
        # Split failed pairs so a format error or a long answer cannot spoil its neighbour.
        for keys in ([pending] if number == 1 else [[key] for key in pending]):
            items = []
            for key in keys:
                item = inputs[key].copy()
                if history[key]:
                    last = history[key][-1]
                    item["revision"] = {**last, "action": REVISIONS[last["result"]]}
                items.append(item)
            request = {**context, "chapters": items}
            try:
                raw = provider.decide("chapter_guides", request, GuideBatch)
                drafts = unique_rows(GuideBatch.model_validate(raw).chapters, keys)
            except (InvalidDecisionError, ValueError):
                drafts = {}
            except RuntimeError as exc:
                stopped = "rate_limit" if isinstance(exc, ProviderLimitError) else "provider_unavailable"
                break

            writer = provider.active_model
            candidates = {}
            for key in keys:
                groups = clean_points(drafts[key]) if key in drafts else {}
                words = sum(len(s.split()) for lines in groups.values() for s in lines)
                issue = point_failure(groups) if groups else "invalid_draft"
                entry = {"attempt": number, "words": words, "result": issue or "review_failed"}
                history[key].append(entry)
                if issue:
                    continue
                if repeated := repeated_points(groups):
                    entry.update(result="duplicate_points", repeated=repeated)
                    continue
                candidates[key] = groups

            # A later chapter cannot claim another chapter's accepted case as its own.
            copied = reused_cases({**previous, **records, **{k: {"points": v} for k, v in candidates.items()}})
            for key, groups in list(candidates.items()):
                if key in copied or not matches_task(local[key], groups) or not addresses_chapter(key, groups):
                    history[key][-1]["result"] = "off_topic"
                    del candidates[key]
            if not candidates:
                continue

            review = {**context, "chapters": [{**inputs[k], "candidate": v} for k, v in candidates.items()]}
            try:
                raw = provider.decide("check_guides", review, GuideReview)
                decisions = unique_rows(GuideReview.model_validate(raw).decisions, candidates)
            except (InvalidDecisionError, ValueError):
                decisions = {}
            except RuntimeError as exc:
                stopped = "rate_limit" if isinstance(exc, ProviderLimitError) else "provider_unavailable"
                break
            for key, groups in candidates.items():
                decision = decisions.get(key)
                entry = history[key][-1]
                if not decision:
                    entry["result"] = "invalid_review"
                elif decision.verdict == "supported" and decision.reason == "none":
                    entry["result"] = "accepted"
                    record = dict(points=groups, writer=writer, reviewer=provider.active_model)
                    record["binding"] = guide_binding(key, local[key], record)
                    records[key] = record
                else:
                    entry["review_issue"] = decision.reason
    for key in inputs:
        if key not in records:
            records[key] = {"fallback": stopped or history[key][-1]["result"]}
    return {"records": records, "history": history, "stopped": stopped}


def generate_guides(provider, result, checkpoint=None, *, preserved=None):
    """Use fixed context labels and verified international evidence, never the raw account."""
    audit = result["audit"]
    assessment = result["consultation"]
    guides = audit["international"]["chapter_responses"]
    local = {k: v for k, v in guides.items() if v["status"] == "ready"}
    status = result["wording_review"]["status"]
    # A failed reply cannot supply evidence. Guides use only the independently
    # verified chapter material and the locally extracted question labels.
    if status not in {"checked", "withheld"} or audit["verification"]["integrity_failures"]:
        return {k: {"fallback": "protected" if status == "controlled" else "reply_unavailable"} for k in local}
    brief = briefing(assessment, result["chapters"])
    if not brief or not brief.get("evidence"):
        return {k: {"fallback": "protected"} for k in local}
    labels = {k: brief[k] for k in ("role", "request_context", "topics", "cues", "discussion_focus")
              if k in brief}
    sections = [s for chapter in result["chapters"] for s in chapter["sections"].values()]
    sections.extend(result["international_guidance"].values())
    passages = {s["passage"]["id"]: s["passage"] for s in sections if s.get("passage")}
    titles = {ch["chapter_id"]: ch["chapter"]["title"] for ch in result["chapters"]}
    records = dict(preserved or {})
    keys = [key for key in local if key not in records]
    result["guide_history"] = {}
    unavailable = None
    batch_size = 1 if preserved is not None else 2
    for start in range(0, len(keys), batch_size):
        pair = keys[start:start + batch_size]
        if unavailable:
            records.update({k: {"fallback": unavailable} for k in pair})
            continue
        notify("chapter_guides", " · ".join(pair), position=start + 1, total=len(keys))
        items = []
        for key in pair:
            guide = local[key]
            evidence = [{"citation": pid, "excerpt": passages[pid]["excerpt"],
                         "action": passages[pid]["procedure"]["action"]} for pid in guide["citations"]]
            items.append(dict(id=key, title=titles[key], focus=guide["focus"], task=guide["case_lead"],
                              notes=guide["paragraphs"], evidence=evidence))
        context = {**labels, "outline": OUTLINE, "chapters": items}
        try:
            if checkpoint:
                signature = [provider.name, provider.model, fallback_signature(provider), context,
                             digest(records), model_manifest(), GUIDE_WRITER, GUIDE_REVIEWER,
                             GuideBatch.writer_schema(), GuideReview.model_json_schema()]
                batch = checkpoint.section(
                    "guides/" + pair[0], signature, lambda: write_batch(provider, context, local, records),
                    evidence_is_current=lambda saved: all(
                        checked_guide(k, local[k], saved.get("records", {}).get(k))["origin"] == "llm" for k in pair),
                )
            else:
                batch = write_batch(provider, context, local, records)
        except InvalidDecisionError:
            records.update({k: {"fallback": "invalid_draft"} for k in pair})
            continue
        unavailable = batch["stopped"]
        result["guide_history"].update(batch["history"])
        records.update(batch["records"])
    return records
