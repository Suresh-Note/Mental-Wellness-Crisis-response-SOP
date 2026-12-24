"""Sourced international procedures paired with, but never answering, service-policy questions."""

from contextlib import closing

from .agents.safety import flags
from .audit_rules import RULES
from .checkpoint import digest
from .evidence_trace import INTERNATIONAL_SUPPORT
from .models import Passage, Source
from .providers.mock import MockProvider
from .retrieval import PassageIndex
from .validation import PLACEHOLDER, evidence_filter, index_unique, valid_evidence, validate_corpus
from .workflow import read, review_section


def policy_drafts(plan):
    """Reviewer proposals are never passages, credentials, scores or provider inputs."""
    drafts = read("config/service_policy_drafts.json")
    required = {f"{ch['id']}/{r['title']}": n for n, ch in enumerate(plan, 1)
                for r in ch["sections"] if r.get("institutional")}
    if set(drafts) != set(required):
        raise ValueError("Every local policy question needs exactly one matching draft.")
    for chapter in plan:
        for row in chapter["sections"]:
            if "local_draft" in row:
                drafts[f"{chapter['id']}/{row['title']}"].update(row["local_draft"])
    fields = {"id", "title", "owner", "proposal", "evidence", "test"}
    ids = set()
    for key, draft in drafts.items():
        if (set(draft) != fields | {"checks"}
                or any(not isinstance(draft[f], str) or not draft[f].strip() or flags(draft[f])
                       or PLACEHOLDER.search(draft[f]) for f in fields)
                or draft["id"] in ids or not draft["checks"]
                or any(code not in RULES or RULES[code]["scope"] and required[key] not in RULES[code]["scope"]
                       for code in draft["checks"])):
            raise ValueError(f"Invalid service policy draft for {key}.")
        ids.add(draft["id"])
    return drafts


def guidance_inputs(plan, base_sources):
    """Pin each question, chapter, procedure and full source identity as a unit."""
    additional = [Source.model_validate(row) for row in read("data/sources/international_catalog.json")]
    sources = index_unique([*base_sources.values(), *additional])
    pins = read("config/international_pins.json")
    local = {f"{ch['id']}/{row['title']}" for ch in plan for row in ch["sections"] if row.get("institutional")}
    rows, passages = {}, []
    for entry in read("data/sources/international_procedures.json"):
        key = f"{entry['chapter']}/{entry['title']}"
        if key not in local or key in rows:
            raise ValueError("Unknown or duplicate international guidance topic.")
        p = Passage.model_validate(entry["passage"])
        source = sources.get(p.source_id)
        if (not source or source.jurisdiction != "International guidance"
                or not source.authority.startswith("World Health Organization")
                or not p.procedure or flags(p.procedure.role) or flags(p.procedure.action)
                or pins.get(key) != digest([source.model_dump(mode="json", exclude_defaults=True), entry])):
            continue
        rows[key] = {"title": entry["title"], "question": entry["question"], "citation": p.id}
        passages.append(p)
    validate_corpus(passages, sources)
    eligible, _ = evidence_filter(passages, sources)
    return rows, sources, index_unique(eligible)


def build_guidance(plan, base_sources):
    """Use the deterministic retrieval and citation workflow without any extra provider requests."""
    rows, sources, corpus = guidance_inputs(plan, base_sources)
    if not corpus:
        return {}
    rubric = {**read("config/rubric.json"), "max_retries": 0}
    guidance = {}
    with closing(PassageIndex(list(corpus.values()), include_actions=True)) as index:
        for spec in plan:
            for local in spec["sections"]:
                title = local["title"]
                key = f"{spec['id']}/{title}"
                row = rows.get(key)
                if not row or row["citation"] not in corpus:
                    continue
                citation = row["citation"]
                reviewer = MockProvider({title: {
                    "citation": citation, "queries": [citation],
                    "supported_reason": INTERNATIONAL_SUPPORT,
                    "rejected_reason": "The pinned international passage was not retrieved.",
                }})
                context = {"clinical": True, "question": row["question"], "jurisdiction": "International guidance"}
                section = review_section(reviewer, title, spec, context, rubric, {"initial_query": citation},
                                         sources, index, {citation})
                if section.get("passage"):
                    section["attempts"][-1]["reviewed_by"] = "deterministic_register"
                if valid_evidence(section, row, corpus, sources):
                    guidance[key] = section
    return guidance


def international_chapters(plan, chapters, base_sources, guidance):
    """Build an independent document view. Never overwrite a local or rejected provider section."""
    rows, sources, corpus = guidance_inputs(plan, base_sources)
    specs = {spec["id"]: spec for spec in plan}
    verified = {}
    view = []
    for chapter in chapters:
        key = chapter["chapter_id"]
        sections = dict(chapter["sections"])
        for local in specs.get(key, {}).get("sections", []):
            title = local["title"]
            topic = f"{key}/{title}"
            row = rows.get(topic)
            section = guidance.get(topic)
            original = sections.get(title)
            if not (local.get("institutional") and original and row and section
                    and original.get("failure_code") == "local_policy_required"
                    and original.get("question") == local["question"] and original.get("passage") is None
                    and original.get("follow_up") == local["follow_up"]
                    and section.get("question") == row["question"]
                    and valid_evidence(section, row, corpus, sources)):
                continue
            attempts = section["attempts"]
            if len(attempts) != 1:
                continue
            last = attempts[0]
            if (last.get("reviewed_by") != "deterministic_register" or last.get("section") != title
                    or last.get("query") != row["citation"] or last.get("matches") != [section["passage"]]
                    or last.get("rejection_code") or section.get("failure_code")):
                continue
            sections[title] = section
            verified[topic] = row
        view.append({**chapter, "sections": sections})
    scope = [{**spec, "sections": [
        {**local, **verified.get(f"{spec['id']}/{local['title']}", {})}
        for local in spec["sections"]
    ]} for spec in plan]
    return scope, view, sources, corpus, verified
