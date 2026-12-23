"""Load a demo, coordinate the three agents, and enforce the retry budget."""

import json
import sysconfig
from pathlib import Path

from pydantic import ValidationError

from .agents import evidence, reviewer, writer
from .agents.revision import failed_attempt, guard_review, repair_context
from .agents.safety import flags
from .models import Passage, Review, Rubric, Source
from .checkpoint import digest
from .providers.base import INSTRUCTIONS, LEGACY_WRITING_PROMPT, Provider
from .progress import notify
from .retrieval import PassageIndex
from .validation import evidence_filter, index_unique, resolve_approved_citations, resolve_questions, validate_corpus

DEMO_CASES = (
    "supported",
    "missing_evidence",
    "retry_recovery",
    "missing_plan_contents",
    "full_handoff",
    "confidentiality_supported",
    "confidentiality_missing_evidence",
)
DEMO_CASE_FILE = "config/handoff_cases.json"

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "data/sources/passages.jsonl").is_file():
    ROOT = Path(sysconfig.get_path("data")) / "share/mental-wellness-sop"


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def read_demo(case):
    cases = read(DEMO_CASE_FILE)
    if case not in cases:
        raise ValueError(f"Missing configuration for demo {case!r}")
    return cases[case]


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
        raise ValueError("Unknown passage in demo exclusion list")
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
    models = [
        attempt["models"][role]
        for chapter in result.get("chapters", [result])
        for section in chapter["sections"].values()
        for attempt in section["attempts"]
        for role in ("evidence", "draft", "review")
        if attempt.get("models", {}).get(role) in (primary, fallback)
    ]
    # A switch can occur after all evidence decisions, during consultation wording.
    for attempt in result.get("wording_review", {}).get("attempts", []):
        models.extend(attempt[role] for role in ("writer", "reviewer") if attempt.get(role) in (primary, fallback))
    if getattr(provider, "active_model", None) == fallback or (models and models[-1] == fallback):
        return {"model": fallback, "rate_limited_model": primary}
    return {"model": primary}


def run(provider: Provider, case: str, chapter_id: str | None = None, *, checkpoint=None):
    if case not in DEMO_CASES:
        raise ValueError("Unknown demo case")

    demo = read_demo(case)
    demo_chapter = demo.get("chapter", "handoff")
    if chapter_id is not None and chapter_id != demo_chapter:
        raise ValueError(f"Demo {case!r} belongs to chapter {demo_chapter!r}, got {chapter_id!r}")
    chapters = read("config/chapters.json")
    if demo_chapter not in chapters:
        raise ValueError(f"Unknown chapter {demo_chapter!r} for demo {case!r}")
    chapter = chapters[demo_chapter]
    rubric = Rubric.model_validate(read("config/rubric.json")).model_dump()
    scenarios = read("data/scenarios.json")
    scenario_id = demo.get("scenario")
    if not isinstance(scenario_id, str) or scenario_id not in scenarios:
        raise ValueError(f"Unknown scenario in demo {case!r}")
    scenario = scenarios[scenario_id]
    questions = resolve_questions(chapter, demo, scenario)
    approved_citations = resolve_approved_citations(chapter)
    sources, available = load_corpus(demo["exclude"], chapter["passage_ids"])
    index = PassageIndex(available)
    chapter_context = {"title": chapter["title"], "objective": chapter["objective"]}
    titles = list(questions)
    sections = {}
    for title, question in questions.items():
        section_scenario = {**scenario, "question": question}
        sections[title] = review_section(
            provider, title, chapter_context, section_scenario, rubric, demo, sources, index, approved_citations[title],
            checkpoint=checkpoint, scope=demo_chapter,
        )

    missing = [section["question"] for section in sections.values() if not section["passage"]]
    status = "supported"
    if missing:
        status = "unresolved" if len(missing) == len(sections) else "partially_supported"
    primary = sections[titles[0]]
    return {
        "chapter_id": demo_chapter,
        "scenario_id": scenario_id,
        "rubric": rubric,
        "chapter": {**chapter, "required_sections": titles},
        "scenario": scenario,
        "case": case,
        "status": status,
        "sections": sections,
        "attempts": [attempt for section in sections.values() for attempt in section["attempts"]],
        "retry_count": sum(section["retry_count"] for section in sections.values()),
        "unresolved_claims": missing,
        "passage": primary["passage"],
        "source": primary["source"],
    }


def run_manual(provider: Provider, *, checkpoint=None):
    chapters = read("config/chapters.json")
    if not chapters:
        raise ValueError("Configure at least one chapter.")
    results = []
    for chapter_id, chapter in chapters.items():
        case = chapter["manual_case"]
        demo = read_demo(case) if case in DEMO_CASES else {}
        if not demo or demo.get("exclude") or "sections" in demo or "initial_query" in demo:
            raise ValueError(f"Manual case for {chapter_id!r} must cover the entire chapter and corpus.")
        results.append(run(provider, case, chapter_id, checkpoint=checkpoint))

    statuses = {result["status"] for result in results}
    status = results[0]["status"] if len(statuses) == 1 else "partially_supported"
    return {
        "case": "complete-manual",
        "status": status,
        "title": "Mental Wellness Crisis Response SOP",
        "chapters": results,
        "retry_count": sum(result["retry_count"] for result in results),
        "unresolved_claims": [question for result in results for question in result["unresolved_claims"]],
    }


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
        content.append(provider.fallback_model)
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
            if not scenario.get("clinical") or (isinstance(error, RuntimeError) and not str(error).startswith("Groq returned")):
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
