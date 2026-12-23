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

### Editing audit parameters

Edit [config/audit_parameters.json](../config/audit_parameters.json) for both Mock and Groq.
Search for a check ID such as `E18` to find its pass condition, owner and corrective action.

| JSON key | What it controls |
| --- | --- |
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

Each parameter declares its `score.method`, `score.max` and `score.expected`. Automated core checks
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
Restart the local server and prepare a fresh draft. New summaries store a SHA-256 digest of
the validated register in `audit_parameters_sha256`. A changed register invalidates the prior
review for a versioned draft. Older archives without this field retain their original format.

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

`cli.py` selects Mock or Groq and chooses a case or the full manual. `workflow.py` validates records and coordinates the three agents. `models.py` and `validation.py` define the data checks. `export.py` renders reports and publishes them in one run directory.

`retrieval.py` resolves explicit IDs and statutory provisions, then uses `vector_store.py` for natural-language queries. Each review scope gets an in-memory SQLite `vec0` table. Its TF-IDF vocabulary comes from passage excerpts and locators. The clinical index also includes verified action text. The query uses the same vocabulary and alias map. A nearest-neighbour search returns up to three positive cosine matches by default. Passage IDs break ties, including ties across the result limit. Empty and unknown queries return no candidates.

`retrieve_evidence` in `workflow.py` applies identical filters to new runs and checkpoint replay. Clinical runs withhold neighbours outside the approved section and retry a miss by exact ID. The vector index is rebuilt for each scope and stays separate from the saved reports in `runs.sqlite3`.

Both providers implement `decide(role, context, schema)`. The Evidence Agent chooses a search query. The Writer selects one retrieved passage and assembles its procedure. The Reviewer sees the proposed citation and excerpt for the current question. The controller publishes a step only when the passage is retrieved, has a curated procedure, is listed in `section_citations`, and passes review. A rejection returns the reason and search history to the Evidence Agent. If the agent repeats a query, the workflow can add useful words from the scenario question. Empty retrieval results skip the Writer and Reviewer. The configured budget is one retry per section.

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

The college drill is available from the checkout through `sop_pipeline.college_crisis`. Each input supplies an explicit `kind`. `config/college_review_cases.json` maps scenario types to questions and approved passage IDs. The college drill and handoff CLI share the source library in `data/sources/`, the section reviewer, and the report exporter. Missing campus policies, unsupported legal claims, and requests outside the staff role are recorded as open items or explicit review decisions. Source-backed sections can run in Mock or Groq mode.

The campus view groups the 72 bank examples by type and includes the preset from each matching `test_cases` file. It opens on the privacy preset. **Run review** invokes the selected provider and verifies the exported bundle before opening the saved draft. Open **Saved reports** to revisit runs and **Exercises** for legacy workflows. Dashboard tests exercise scenario selection, provider routing, saved runs, and report checksums.

1. Add source metadata to `data/sources/catalog.json` and the exact excerpt and locator to `data/sources/passages.jsonl`. Add a `procedure` with `role` and `action` when the passage supports an operational step. A passage without a procedure may provide context for the search.
2. Add the chapter and its required sections to `config/chapters.json`. Use `passage_ids` to define the search corpus and `section_citations` to name the passages approved for each section. Set `manual_case` to a demo that runs the entire chapter with its full corpus.
3. Add synthetic handoff questions to `data/scenarios.json` and add a case entry to `config/handoff_cases.json`. Register the case in `DEMO_CASES` in `sop_pipeline/workflow.py`, and add exactly one expected outcome to `evaluation/cases.json`.
4. Add deterministic mock queries, expected citation IDs, and review reasons in `config/mock_responses.json`.

Run `python -m pytest -q` and `python -m evaluation.run`. The dashboard API tests cover progress events, provider selection, professional decisions and verified report downloads. The fixture evaluation checks expected verdicts, citations, and retries. The retry-recovery case also checks retrieval order on each attempt.

For a package installation, run `python -m pip install -e ".[test]"` and verify the installed `sop-pipeline preflight` command. Provider credentials belong in the environment or the ignored `.env` file.

## Clinical policy integration

See [service profiles](service_policies.md) for the source schema, approvals, test commands
and technical boundaries. The default clinical workflow remains international.
