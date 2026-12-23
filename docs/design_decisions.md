# Design decisions

## Scope and chapter choices

The working audience is staff preparing handoffs at mental health establishments in India. Discharge planning covers when the process applies and what the plan should describe. Confidentiality covers recipients and purpose for one care-related disclosure exception. These chapters share a handoff scenario type and can use statutory passages with exact locators.

## Three agents and local search

Query selection, step drafting, and evidence review use separate prompts and schemas. The agents pass decisions through a local Python controller. A one-retry budget bounds cost and runtime. Exact provision and passage ID matches rank first so that an explicit reference cannot be replaced by a nearby subsection.

The local SQLite vector database ranks free-text queries by cosine similarity alone. TF-IDF vectors and a small alias map keep offline runs repeatable without downloading an embedding model. This limits recall when wording differs substantially. Clinical searches use the section title and question, then check the nearest passages against the approved citation. An unsuccessful search gets one exact lookup. Similarity alone cannot establish support for a claim.

## Cited procedures instead of excerpts alone

Each publishable passage pairs the exact source excerpt with a curated role and action. The Writer assembles that step after retrieval. The Reviewer assesses the proposed citation against the question and rubric. The controller also checks the citation against the approval list for that section. This lets search find related material while the workflow rejects a citation that applies to a different question. The evidence report preserves the query, ranked candidates, and reason for every decision.

For the `retry_recovery` case, the first query intentionally retrieves a related passage that answers a different question. A refined query finds the supporting provision. The `missing_plan_contents` case shows that a chapter can preserve one supported step while recording a separate unresolved question.

## Commands and deliverables

The full manual command runs the configured chapters in order. The case command demonstrates individual success, recovery, or unresolved behavior. The operator can inspect readable Markdown and the structured review summary from the same run. The full manual, operator instructions, and developer instructions serve different audiences.
