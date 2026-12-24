# Developer manual

## Default professional profile

Read [clinical workflow](clinical_workflow.md) for data handling, sources and scoring.
`clinical.py` assembles the professional draft, `agents/consultation.py` analyses fictional
input and composes discussion options, and `agents/compliance.py` applies the international
allowlist. `agents/safety.py` and `agents/revision.py` guard model decisions. `clinical_audit.py`
and `response_audit.py` evaluate the final candidate using the [audit parameters](../config/audit_parameters.json).
`professional_review.py` handles review records. `frontend/src/` contains the dashboard views.
Keep local legal and campus sources outside the clinical allowlist.
Run `python -m pytest -q tests/test_clinical.py` for the professional regression suite.

### Chapter guides

For audited clinical runs the desktop form and CLI request hosted chapter writing.
Low-level callers set `llm_guides=True` explicitly. `agents/chapter_guides.py` sends
pairs of eligible chapters using only fixed intake labels, reviewed notes and chapter
evidence. It never uses a failed consultation reply as input. The reviewer receives
only locally screened candidates. A repeated case list or failed decision selects
the local guide. A missing source withholds the affected chapter.

`chapter_responses.py` rebuilds the guide without network access. Each reviewed draft
is bound to the chapter, local context, citations, content and model IDs. The audit
regenerates the opening action from the context. Keep the original paragraph format
for archived audits and use the four lists in `points` for new readers.
Run `python -m pytest -q tests/test_chapter_guides.py tests/test_routing_chapters.py`
to exercise the hosted contract with simulated responses.

### Reply evaluation and repair

Hosted consultation drafts use a per-run **EvidenceModels** session.
Model weights are shared under a lock. Embeddings and NLI outputs live only for
the run. The session reads local snapshots and never downloads during a consultation.
The model manifest records revisions and cutoffs for replay. A changed or missing
required revision makes the run stale. Old archives without a manifest stay on
the rules-only path. A fresh run can adopt newly installed weights.

1. **retrieval.py** combines lexical and MiniLM neighbours by reciprocal rank.
   The semantic shortlist uses a 0.35 cosine cutoff. A missing required hit
   gets an exact ID retry in the same approved pool. A neighbour cannot replace it.
2. **claim_verification.py** checks the cited action, object and conditions.
   The pinned excerpt is the NLI premise. The whole suggestion is the default
   hypothesis. For a single recognised question about a daily schedule and
   time management, the verifier checks the statement inside the invitation.
   It retains words such as “might” and records `hypothesis_format` as
   `embedded_proposition`. Any extra claim prevents this transformation.
   A contradiction probability of at least 0.80 blocks the suggestion. Entailment
   of at least 0.90 can support an eligible paraphrase. Explicit rule conflicts,
   unsupported outcomes and incorrect citations take priority. A neutral
   probability of 0.90 or more requires a different reviewer even on a wording
   match. A closed grammar for standalone statements of voluntary disclosure
   records `verified_choice` separately. Additional assertions do not qualify.
   The bounded alternate wording
   path covers voluntary disclosure and reducing device use before bed.
   **reply_scorecard.py** also screens the opening and follow-up questions for
   unsupported assertions. AI05 records the affected field and a reason code.
   These rules cover known patterns and cannot establish the truth of arbitrary
   prose. Factual accuracy and empathy still require a professional.
3. **agents/wording.py** sends a screened candidate and cited evidence for a
   separate structured decision. Only isolated uncertain cases can be resolved
   by a distinct reviewer. The binding covers the writer, reviewer, evidence,
   candidate and model manifest. No LLM supplies numeric points.
4. **reply_cycle.py** records the affected parameter, shortfall, failure type,
   citation and corrective action. For a single failed suggestion the agent
   retrieves the evidence again, patches that suggestion and repeats all checks.
   For an unsupported opening or question it merges just the flagged fields
   from the rewrite and checks the entire reply again. Rejected wording stays
   out of the history. **tests/test_verification_priority.py** exercises high
   averages with a critical gap, valid questions and template attribution.
   Five repairs is the upper bound. The configured stall limit can stop it earlier.
   Review history and numeric signals travel inside the SQLite run report.

The provisional cutoffs are engineering settings, separate from the weighted
rubric in **config/audit_parameters.json**. The synthetic cases in
**evaluation/claim_examples.json** test behaviour and provide no clinical
calibration. Run **python -m evaluation.verify_claims --local-models required**
and **python -m pytest -q tests/test_hybrid_evidence.py** after a model change.
Set **SOP_TEST_LOCAL_MODELS=1** to include the real CPU inference test.
For calibration, collect independent labels on a broader held-out set and
inspect false approvals by source and failure type before changing cutoffs.

Groq is the only live provider. `providers/hosted.py` defines the model allowlist,
structured prompts, output budgets and error types. `providers/groq.py` uses the
Groq SDK and per-model quota windows. Keep the frontend model picker in sync with
`GROQ_MODELS`. Exercise the integration without network requests using
`python -m pytest -q tests/test_groq_clinical.py tests/test_quota.py tests/test_dashboard.py`.

All new consultations and standalone comparisons use automatic self-correction.
The API takes no mode setting. Archived reports keep their original audit metadata.
The comparison CLI's `Question` and `Comparison` inputs feed the same assessment, evidence
retrieval and `Wording` schema. Add a compatible provider through `evaluate(..., writers=...)`
or import standard JSON from an external writer. Keep the writer label out of scoring.

`reply_scorecard.py` computes 15 reply criteria. `reply_cycle.py` ranks candidates,
tracks weak criteria, limits retries and separates a diagnostic best score from an
eligible retained score. In a clinical run, `agents/wording.py` also requires the
independent wording check and the full clinical audit. A separate `reply:` prefix
distinguishes scorecard feedback from legacy technical checks with similar IDs.
Checkpoint identity includes the repair policy, evidence brief, scoring rules, schemas and
writer settings. Rejected prose stays out of the repair history.

The clinical writer runs local schema, safety, context and scorecard checks before
calling the model reviewer. Two guards that require a reviewer are unscored during
screening. A single isolated grounding failure can trigger a one-suggestion request.
Only its allowed evidence and fixed labels go to the writer. The merged reply goes
through the full checks again. A previously rejected identical answer cannot earn
approval by repeating the reviewer call. The final clinical audit remains mandatory.

`evidence_cache.py` keeps a 24-hour receipt for an exact, fully supported batch in
the output archive's SQLite database. The receipt stores a digest, row count and
timestamp. The digest includes source and policy inputs, task labels, the selected
provider and model, instructions, schema and audit configuration. The clinical
reviewer repeats local citation checks and bypasses the cache on explicit repairs.
Generated replies are outside this cache. Run `python -m pytest -q tests/test_llm_scoring.py`
to exercise the cache, repair path and usage totals.

Run `python -m pytest -q tests/test_reply_cycle.py tests/test_reply_scorecard.py`
after changes. Recheck the synthetic label file against the original answers whenever
the rubric or evidence changes. A matching fingerprint binds a comparison to those
inputs. The fingerprint and reference labels bind to `initial_results`. The best
attempt appears in `results`. Neither carries professional approval.

### Editing audit parameters

Edit [config/audit_parameters.json](../config/audit_parameters.json) for both Mock and Groq.
Search for a check ID such as `E18` to find its pass condition, owner and corrective action.

| JSON key | What it controls |
| --- | --- |
| `scorecard.response_parameters` | 15 reply criteria with per-criterion scoring instructions, critical flags and corrective actions |
| `scorecard.core_parameters` | 42 groups of underlying SOP checks, six per weighted category |
| `scorecard.extended_parameters` | 15 diagnostic groups, each with distinct technical observations |
| `scoring` | Category and diagnostic weights, publication threshold, case and profile targets, response points |
| `self_correction` | Repair goal, budgets, priorities, approved cross-references, retry hints and wording limits |
| `core_parameters` | 84 official checks and their chapter scopes across seven categories |
| `extended_parameters` | 66 more checks, including the checks that withhold wording when they fail |
| `response_parameters` | 20 response checks, professional decisions and selected wording repair hints |

`audit_rules.py` validates this file once at startup. Each weight table must total 100.
Duplicate IDs, missing checks, unknown repair references and changes that automate professional
decisions fail validation. The pass condition explains the Python test. Changing this text
alone cannot implement a new test. Keep the logic, description and fault-injection tests in
sync. The separate `config/rubric.json` controls the initial evidence review.

The versioned comparison rubric and existing guard register have separate hashes. The
scorecard maps every document check exactly once. New drafts bind both hashes to the
review and wording checkpoint. Earlier reports retain their original guard IDs. Bump
`scorecard.version` when changing how the Python evaluator interprets a criterion.

`reply_scorecard.py` scores the normalised reply, task and pinned evidence.
`semantic.py` checks the action, object, direction and conditions for supported
propositions. If a new topic is added, include a faithful paraphrase, a reversed
action and a wrong-source example in the tests. The optional Groq reviewer receives
the same evidence brief as the writer, without a model label or any reference scores.
Its verdict cannot add points. `scorecard.py` builds the separate SOP and diagnostic
groups using existing observations. A critical reply failure produces a namespaced
repair code such as `reply:AI05` and blocks publication regardless of the average.

Run `python -m pytest -q tests/test_reply_scorecard.py` and the
[labelled comparison](operator_manual.md#compare-model-replies) after changes.
If the batch, rubric or evidence changes, recheck the expected labels against the
new inputs before updating the reference fingerprint. Never convert system scores
into human labels or reuse a previous review for a changed candidate.

Each underlying technical parameter declares its `score.method`, `score.max` and `score.expected`. Automated core checks
use proportional points from 0 to 4. Partial passes earn 1 to 3 points. Professional
core findings record decisions only. Each applicable extended check earns 0 or 4.
Response checks use the status table in `scoring.response_points` on a ten-point scale.
AI05 measures coverage of sleep, daytime concentration and work when applicable.
AI06 checks required citations, their order and follow-up. AI19 checks for an opening,
questions or an urgent response, and placeholders. When measured conditions are missing,
the check earns the rounded fraction met times 10, bounded from 1 to 9. It still fails.
The other automated response checks use the configured binary outcomes.
Each critical or binary check requires full points. Core professional decisions have
no numeric target. Unreviewed response checks contribute no points to the average.
Validation rejects scale changes incompatible with the existing evaluation logic.

`parameter_scores.py` groups the diagnostic observations by check and chapter.
It reads the core rows once because they already appear in the diagnostic details.
The per-ID means help locate weak chapters. The existing category weights and
critical failures still determine the overall audit and publication decision.
Each candidate that reaches the independent response audit also records its
20 points under `wording_review.attempts[].parameter_scores`. Earlier refusals or
provider interruptions have issue codes instead. The final audit rechecks the
retained reply and never uses previous scores to award points.

The repair planner measures each applicable chapter against its own target.
`action_review.rounds[].parameter_changes` records differences from the preceding
draft, including discarded attempts. Inspect `retained` before interpreting a gain.
The wording agent receives missing conditions and the remaining gap through
`parameter_feedback` on a retry. It must pass the independent checks again.
Check the repair behaviour with `python -m pytest -q tests/test_context_audit.py -k incomplete_work`.

The `review_only` list reserves E18 and I09 for manual investigation. The planner uses the
failed section names to assign each task to its configured owner. It preserves the search
and reviewer records and never sends them to the generator for correction.

Run `python -m pytest -q tests/test_audit_parameters.py` and `python -m sop_pipeline preflight`.
Restart the local server and prepare a fresh draft. Use `Get-FileHash config/audit_parameters.json`
in PowerShell to compare the exact file bytes with `audit_parameters_file_sha256`.
The separate `audit_parameters_sha256` covers the normalised, validated register
excluding the scorecard, which has its own `scorecard_sha256`. A rule change
invalidates the prior review. Whitespace or line endings can change the raw file
checksum alone. The independent export leaves the file hash null for older runs.

### Improvement loop

`agents/actions.py` plans and applies targeted changes. `agents/verification.py` checks
the new evidence and the boundaries of each change, then builds progress snapshots.
`clinical_audit.py` recomputes the official audit, response checks and diagnostic results
for every candidate and the final wording. `extended_audit.py` reuses the 84 original observations
and evaluates the 66 additional checks. Keep the category counts and weights
consistent with the [diagnostic register](clinical_workflow.md#diagnostic-audit).

Inspect `audit.extended.catalog` for names, pass conditions and owners, `audit.extended.details` for
chapter findings and `audit.verification` for the final technical gate. A snapshot includes
approved evidence text and static task labels. Keep raw intake and rejected wording out
of these events. The React views are in `frontend/src/Improvement.tsx`.
Run `python -m pytest -q tests/test_improvement.py tests/test_clinical_actions.py tests/test_groq_clinical.py`
to exercise rollback, abstention, bounded retries, approval gates and provider errors offline.

### Groq consultation path

`agents/clinical_review.py` groups evidence checks, validates unique section and citation
pairs, and isolates incomplete rows. `agents/wording.py` creates a brief from approved
passages and a fixed vocabulary of context labels. New response topics need both evidence
mapping and a matching content check. Extend `tests/test_groq_clinical.py` for each change.
The response trace binds the approved brief and candidate to the saved draft. Re-auditing
recomputes this binding locally. It is a consistency check, not a provider signature.
Run `python -m pytest -q tests/test_groq_clinical.py tests/test_providers.py` without credentials.

## Modules

`cli.py` selects Mock or Groq and prepares a consultation for the 12-chapter manual. `workflow.py` validates records and coordinates the three agents. `models.py` and `validation.py` define the data checks. `export.py` renders reports and publishes them in one run directory.

`retrieval.py` resolves explicit IDs and statutory provisions, then uses `vector_store.py` for natural-language queries. Each review scope gets an in-memory SQLite `vec0` table. Its TF-IDF vocabulary comes from passage excerpts and locators. The clinical index also includes verified action text. The query uses the same vocabulary and alias map. A nearest-neighbour search returns up to three positive cosine matches by default. Passage IDs break ties, including ties across the result limit. Empty and unknown queries return no candidates.

`retrieve_evidence` in `workflow.py` applies identical filters to new runs and checkpoint replay. Clinical runs withhold neighbours outside the approved section and retry a miss by exact ID. The vector index is rebuilt for each scope and stays separate from the saved reports in `runs.sqlite3`.

Both providers implement `decide(role, context, schema)`. The Evidence Agent chooses a search query. The Writer selects one retrieved passage and assembles its procedure. The Reviewer sees the proposed citation and excerpt for the current question. The controller publishes a step only when the passage is retrieved, has a curated procedure, matches the approved citation for that section, and passes review. A rejection returns the reason and search history to the Evidence Agent. If the agent repeats a query, the workflow can add useful words from the scenario question. Empty retrieval results skip the Writer and Reviewer. The configured budget is one retry per section.

## Web workspace

Run the [React dashboard](../README.md#react-dashboard) from the checkout. The frontend
uses React, TypeScript, Vite, Tailwind CSS and shadcn/ui. The Vite development server
proxies `/api` to the loopback Python service. The built app loads assets locally.

The clinical Groq path uses `POST /api/jobs`, `GET /api/jobs/{id}?after={cursor}` and
`POST /api/jobs/{id}/resume`. A background worker in `browser_jobs.py` owns the checkpoint.
The browser polls for new events, so a long cooldown never needs an open HTTP request.
The worker pool allows four simultaneous consultations per Python process. A restart
requires explicit resume. The server checks the checkpoint checksum and request identity.
The job status endpoint never returns the private draft or the original case text.

`providers/quota.py` serialises calls per model inside this process, estimates the request size
including schema and completion allowance, and interprets the Groq remaining and reset headers.
When remaining-token data is missing, it uses measured usage from the last minute and the
last observed token limit, initially 8,000. The actual allowance can vary. A 429 uses
`Retry-After`, falling back to a reset header or a minute. Other processes can consume the same
account quota. The SDK's internal retries are disabled to avoid multiplying retries.
Test with `python -m pytest -q tests/test_quota.py tests/test_dashboard.py tests/test_groq_clinical.py`.

`sop_pipeline/web.py` also exposes the local streaming API. POST /api/runs streams newline-delimited
JSON from request-local progress callbacks while the pipeline runs in a worker thread.
The final event identifies the verified report bundle. Navigation and filters never start
a provider call. GET /api/runs lists archived results. The detail endpoint verifies the
bundle and compares clinical sources with the current register. A review POST validates
the audit fingerprint and creates a new bundle through the shared professional review workflow.
The service is for a single local user and has no identity provider or network access controls.
Keep API keys in the Python environment only. Use fictional data.

## Extend the project

Checkpointed CLI jobs persist section results with an integrity digest and use a SQLite lock to allow one writer per job. A section fingerprint includes the scenario, review configuration, provider model, prompts, and approved evidence. Resume also reruns the saved search queries locally to detect changes in candidate content or order. A new review increments the section revision, which is recorded in the exported summary.

The evidence filter withholds passages from sources marked `superseded` in the catalog, passages with recognised instruction-override wording, and actions with unresolved placeholders. The evidence report records each withheld passage ID and reason. The timeout test uses a simulated HTTP transport to exercise Groq's request retry limit without credentials or live network calls.

`sop_pipeline/run_store.py` uses Python’s built-in SQLite driver. The `runs` table holds the run ID, timestamp, case, provider and outcome. The `reports` table stores the four original files as bytes under the composite key `(run_id, name)`. Export inserts the bundle in one transaction and publishes the report directory before committing. Opening Saved runs imports verified folders missing from the database, including a folder published just before an interrupted commit. For a directory named `outputs`, the archive lives in its parent. Other custom output directories contain their own archive.

To add a synthetic clinical preset, give it a unique ID in `config/clinical_cases.json`.
Include a name, fictional description, relevant chapter numbers and urgency flag.
Keep the default `stress` preset. The dashboard and CLI read the same file.

For section changes, edit `config/clinical_manual.json`. Keep CH-01 through CH-12 in order,
give each section a distinct title and question, and verify its evidence against the
source catalog and `config/clinical_service.json`. An institutional section stays open
until its policy is supplied through the selected service profile. The offline provider
builds its decisions from the current section plan.

Run `python -m sop_pipeline preflight` for every preset and all three bundled profiles.
Run `python -m evaluation.consultations` to evaluate fictional prompts for both roles
and `python -m pytest -q` for provider, safety, checkpoint and report regressions.

For a package installation, run `python -m pip install -e ".[test]"` and verify the installed `sop-pipeline preflight` command. Provider credentials belong in the environment or the ignored `.env` file.

## Clinical policy integration

See [service profiles](service_policies.md) for the source schema, approvals, test commands
and technical boundaries. The default clinical workflow remains international.
