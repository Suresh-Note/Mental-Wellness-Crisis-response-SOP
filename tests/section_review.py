"""Small section-level fixtures for ranking, rejection and export regressions."""

from contextlib import closing

from sop_pipeline import workflow
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.retrieval import PassageIndex


def decisions():
    def item(citation, query):
        return dict(citation=citation, queries=[query], supported_reason="Matching source.",
                    rejected_reason="This source does not answer the question.")

    return {
        "Applicability": {**item("MHCA-98-3", "discharge planning applicability"),
                          "related_citation": "MHCA-98-2"},
        "Plan contents": item("MHCA-98-2", "treatment services provided"),
    }


def review(provider=None, *, exclude=(), initial_query=None, both=False, checkpoint=None):
    """Run the shared review engine with two neighbouring passages, without a web or CLI case."""
    fixtures = decisions()
    provider = provider or MockProvider(fixtures)
    sources, passages = workflow.load_corpus(exclude, ["MHCA-98-3", "MHCA-98-2"])
    questions = {"Applicability": "Does discharge planning apply to all discharges?"}
    if both:
        questions["Plan contents"] = "What should the discharge plan describe?"
    chapter = {"title": "Citation tests", "objective": "Verify the selected source."}
    rubric = workflow.read("config/rubric.json")
    sections = {}
    with closing(PassageIndex(passages)) as index:
        for title, question in questions.items():
            sections[title] = workflow.review_section(
                provider, title, chapter, {"question": question}, rubric,
                {"initial_query": initial_query} if initial_query else {},
                sources, index, {fixtures[title]["citation"]}, checkpoint=checkpoint, scope="test",
            )
    first = sections["Applicability"]
    return {**first, "case": "citation-test", "chapter": chapter, "provider": "mock",
            "scenario": {"description": "Synthetic citation test."}, "sections": sections,
            "unresolved_claims": [s["question"] for s in sections.values() if not s["passage"]]}
