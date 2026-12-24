# Design decisions

## Scope and chapter choices

Psychologists and psychiatrists use this workspace to review fictional consultations.
Every consultation produces the same 12-chapter structure from `config/clinical_manual.json`.
The selected question changes the proposed response and the chapters linked to the case.
International guidance and local service policies have separate evidence requirements.
The training clinic and sample organisation let reviewers test policy matching with
fictional records. Neither profile can authorise publication.

## Three agents and local search

Query selection, step drafting, and evidence review use separate prompts and schemas. The agents pass decisions through a local Python controller. The section retrieval budget allows one retry. Reply repairs use a separate budget. Exact provision and passage ID matches rank first so that an explicit reference cannot be replaced by a nearby subsection.

The local SQLite vector index ranks free-text queries by cosine similarity. TF-IDF vectors and a small alias map keep offline runs repeatable without downloading an embedding model. Cached local semantic models can also help rank and check differently worded suggestions. Clinical searches use the section title and question, then check the nearest passages against the approved citation. An unsuccessful search gets one exact lookup. Similarity alone cannot establish support for a claim.

## Cited procedures instead of excerpts alone

Each publishable passage pairs the exact source excerpt with a curated role and action. The Writer assembles that step after retrieval. The Reviewer assesses the proposed citation against the question and rubric. The controller also checks the citation against the approval list for that section. This lets search find related material while the workflow rejects a citation that applies to a different question. The evidence report preserves the query, ranked candidates, and reason for every decision.

When a search misses the approved passage, the controller retries by exact ID.
If the source is absent, the section stays unresolved and other sections continue.
The review records the evidence available at the time of the decision.

## Commands and deliverables

The default CLI command and dashboard both use the clinical pipeline. The CLI defaults
to offline Mock for repeatability. The dashboard opens on the Groq model menu and
starts a live request only after submission. Markdown reports and the JSON summary
share a run ID. Saved exercise reports remain readable without retaining the old generators.
