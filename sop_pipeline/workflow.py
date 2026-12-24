"""Load evidence, coordinate the three agents and enforce the retry budget."""

import json
import sysconfig
from pathlib import Path

from pydantic import ValidationError

from .agents import evidence, reviewer, writer
from .agents.revision import failed_attempt, guard_review, repair_context
from .agents.safety import flags
from .models import Passage, Review, Source
from .checkpoint import digest
from .providers.base import INSTRUCTIONS, LEGACY_WRITING_PROMPT
from .providers.hosted import fallback_signature, invalid_decision
from .progress import notify
from .validation import evidence_filter, index_unique, validate_corpus

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "data/sources/passages.jsonl").is_file():
    ROOT = Path(sysconfig.get_path("data")) / "share/mental-wellness-sop"


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def load_corpus(excluded_ids, passage_ids=None):
    sources = index_unique(
        Source.model_validate(row) for row in read("data/sources/catalog.json")
    )
    path = ROOT / "data/sources/passages.jsonl"
    passages = [
        Passage.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    validate_corpus(passages, sources)
    known_ids = {passage.id for passage in passages}
    if set(excluded_ids) - known_ids:
        raise ValueError("Unknown passage in exclusion list")
    scope = known_ids if passage_ids is None else set(passage_ids)
    if unknown_ids := scope - known_ids:
        raise ValueError(f"Unknown chapter passages: {', '.join(sorted(unknown_ids))}")
    available_ids = scope - set(excluded_ids)
    return sources, [passage for passage in passages if passage.id in available_ids]


def citation_decision(selected, citation, approved_citations, review):
    if selected is None:
        if citation or review.supported:
            return "citation_not_retrieved", "No valid retrieved citation."
        return "no_citation", review.reason
    if selected.procedure is None:
        return "missing_procedure", "The cited passage has no curated procedure."
    if selected.id not in approved_citations:
        return "citation_out_of_scope", f"{selected.id} is outside the approved evidence for this section."
    if not review.supported:
        return "review_rejected", review.reason
    return None, review.reason


def retrieve_evidence(index, query, sources, scenario, approved_citations):
    """Apply the same clinical scope to new attempts and checkpoint replays."""
    eligible, withheld = evidence_filter(index.search(query), sources)
    if not scenario.get("clinical"):
        return eligible, withheld
    matches = []
    for passage in eligible:
        if passage.id in approved_citations:
            matches.append(passage)
        else:
            withheld[passage.id] = "outside_section_scope"
    return matches, withheld


def review_attempt(provider, context, index, criteria, approved_citations, sources):
    models = {}
    notify("evidence", context.get("section", ""))
    query = context.get("initial_query") or evidence.choose_query(provider, context)
    if context["scenario"].get("clinical") and flags(query):
        return failed_attempt(ValueError("Unsafe query")), None
    if not context.get("initial_query") and hasattr(provider, "active_model"):
        models["evidence"] = provider.active_model
    matches, withheld = retrieve_evidence(index, query, sources, context["scenario"], approved_citations)
    context["matches"] = [passage.model_dump() for passage in matches]

    if matches:
        notify("writer", context.get("section", ""))
        draft = writer.draft(provider, context)
        if context["scenario"].get("clinical") and draft["citation"] and flags(draft["citation"]):
            return failed_attempt(ValueError("Unsafe citation")), None
        if hasattr(provider, "active_model"):
            models["draft"] = getattr(provider, "draft_model", provider.active_model)
        selected = next((passage for passage in matches if passage.id == draft["citation"]), None)
        notify("reviewer", context.get("section", ""))
        review = reviewer.review(provider, {
            "section": context["section"],
            "chapter": context["chapter"],
            "scenario": context["scenario"],
            "matches": [selected.model_dump()] if selected else [],
            "criteria": criteria,
            **draft,
        })
        if hasattr(provider, "active_model"):
            models["review"] = provider.active_model
        if context["scenario"].get("clinical"):
            review = guard_review(draft, review)
        rejection, reason = citation_decision(selected, draft["citation"], approved_citations, review)
    else:
        draft = {"claim": None, "citation": None, "procedure": None}
        selected = None
        reason = "The search returned no source passages."
        rejection = "no_search_results"
        if withheld:
            reason = "All retrieved passages were withheld: " + ", ".join(f"{key} ({code})" for key, code in withheld.items())
            rejection = "no_eligible_passages"
        review = Review(supported=False, reason=reason)

    accepted = rejection is None
    attempt = {
        "query": query,
        "matches": context["matches"],
        **draft,
        "review": review.model_dump(),
        "reviewed_by": "agent" if matches else "pipeline",
        "accepted": accepted,
        "reason": reason,
        "rejection_code": rejection,
    }
    if withheld:
        attempt["withheld_passages"] = withheld
    if models:
        attempt["models"] = models
    return attempt, selected if accepted else None


def model_metadata(provider, result):
    """Use decision order so returning to the primary is reflected on checkpoint replay."""
    primary = getattr(provider, "model", None)
    fallback = getattr(provider, "fallback_model", None)
    if not fallback:
        return {"model": primary}
    configured = (primary, fallback, getattr(provider, "second_fallback", None))
    models = [
        attempt["models"][role]
        for chapter in result.get("chapters", [result])
        for section in chapter["sections"].values()
        for attempt in section["attempts"]
        for role in ("evidence", "draft", "review")
        if attempt.get("models", {}).get(role) and attempt["models"][role] in configured
    ]
    # A switch can occur after all evidence decisions, during consultation wording.
    for attempt in result.get("wording_review", {}).get("attempts", []):
        # A second opinion uses a separate provider instance. Its model never
        # indicates that the writer exhausted its quota or changed models.
        separate = attempt.get("separate_reviewer") or attempt.get("independent_review")
        roles = ("writer",) if separate else ("writer", "reviewer")
        models.extend(attempt[role] for role in roles if attempt.get(role) and attempt[role] in configured)
    final = models[-1] if models else getattr(provider, "active_model", primary)
    if final != primary:
        if (getattr(provider, "complex_route", False)
                or any(a.get("complex_route") for a in result.get("wording_review", {}).get("attempts", [])
                       if a.get("writer") == final)):
            return {"model": final, "model_route": "complex_task"}
        return {"model": final, "rate_limited_model": primary}
    return {"model": primary}


def review_section(provider, title, chapter, scenario, rubric, demo, sources, index, approved_citations,
                   *, checkpoint=None, scope=None):
    def generate():
        return _review_section(provider, title, chapter, scenario, rubric, demo, sources, index, approved_citations)

    if checkpoint is None:
        return generate()
    approved = [
        (passage.model_dump(), sources[passage.source_id].model_dump(mode="json", exclude_defaults=True))
        for passage_id in sorted(approved_citations)
        if (passage := index.passages.get(passage_id)) is not None
    ]
    key = f"{scope}/{title}"
    # Consultation wording is downstream of evidence review. A wording-only edit
    # must not invalidate every clinical section or use the model quota again.
    prompts = {k: v for k, v in INSTRUCTIONS.items() if k not in {"consultation", "check_wording"}}
    metadata = [type(provider).__name__, getattr(provider, "model", None),
                getattr(provider, "fixtures", {}).get(title)]
    content = [title, chapter, scenario, rubric, demo, sorted(approved_citations), approved]
    if hasattr(provider, "fallback_model"):
        content.append(fallback_signature(provider))
    inputs = [*metadata, prompts, *content]
    prior = checkpoint.state["sections"].get(key)
    if prior and prior.get("state") == "reviewed" and prior.get("inputs") != digest(inputs):
        legacy = [*metadata, {**INSTRUCTIONS, "consultation": LEGACY_WRITING_PROMPT}, *content]
        if prior.get("inputs") == digest(legacy):
            inputs = legacy

    def evidence_is_current(result):
        for attempt in result["attempts"]:
            matches, withheld = retrieve_evidence(index, attempt["query"], sources, scenario, approved_citations)
            if [passage.model_dump() for passage in matches] != attempt["matches"]:
                return False
            if withheld != attempt.get("withheld_passages", {}):
                return False
        return True

    return checkpoint.section(key, inputs, generate, evidence_is_current=evidence_is_current)


def _review_section(provider, title, chapter, scenario, rubric, demo, sources, index, approved_citations):
    history = []
    accepted = None
    for _ in range(1 + rubric["max_retries"]):
        context = {"section": title, "chapter": chapter, "scenario": scenario, "history": list(history)}
        if not history and "initial_query" in demo:
            context["initial_query"] = demo["initial_query"]
        if scenario.get("clinical"):
            repair_context(context, approved_citations)
        try:
            attempt, accepted = review_attempt(provider, context, index, rubric["criteria"], approved_citations, sources)
        except (ValidationError, RuntimeError) as error:
            if not scenario.get("clinical") or (isinstance(error, RuntimeError) and not invalid_decision(error)):
                raise
            attempt, accepted = failed_attempt(error), None
        attempt["section"] = title
        history.append(attempt)
        if accepted or (scenario.get("clinical") and attempt["rejection_code"] == "review_rejected"):
            break

    return {
        "question": scenario["question"],
        "status": "supported" if accepted else "unresolved",
        "attempts": history,
        "retry_count": len(history) - 1,
        "passage": accepted.model_dump() if accepted else None,
        "source": sources[accepted.source_id].model_dump(mode="json", exclude_defaults=True) if accepted else None,
    }
