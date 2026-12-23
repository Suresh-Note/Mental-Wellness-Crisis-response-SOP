# Operator manual

The default workspace is for **psychiatrists and psychologists**. Start with the
[professional consultation guide](clinical_workflow.md) for case selection, evidence,
the official 84 SOP parameters, 20 response checks and the professional review form.
**Agent tracker** shows the current repair round and the reasons for lost points.
After the run, open **Repair history** for the retained changes and evidence requests.
In **Quality audit**, select **150 diagnostic parameters** to investigate a specific chapter.
Each check lists its pass condition. For example, a failed E18 means the reviewer record
needs verification. A failed I09 means a recorded search contains the full case text.
Find the affected section and owner under **Repair history**. Both findings require manual
investigation. The agent preserves the original trace. A discarded round lists any checks
that lost points, and the previous draft remains active.
The diagnostic score cannot substitute for the official score, professional review or service approval.
The optional campus scenarios and handoff cases are available under **Exercises**.

Choose **Service policies** in the consultation settings. With the bundled sample approvals,
the web form selects **Sample organisation**. The CLI defaults to international guidance.
Sample organisation and Training clinic demonstrate the repair loop with fictional policies. Organisation
uses a local register supplied by the service. Read the [setup guide](service_policies.md)
before selecting it. Open a new consultation to recheck an archived prompt with new evidence.

## Setup and use

Follow the [README quick start](../README.md#quick-start-on-windows). Run `python -m sop_pipeline --all-chapters` with the project environment active. Each execution creates a unique subfolder in `outputs/`. Use `--output PATH` to choose a different parent folder.

For a live run, set `GROQ_API_KEY` in the project root’s `.env` file, creating the file if needed. Then run `python -m sop_pipeline --provider groq --all-chapters`. The model defaults to `openai/gpt-oss-20b`. You can override `GROQ_MODEL` with a model available to your account that supports strict structured outputs. Mock mode uses local files and can run offline after installation.

### Groq rate limits

A clinical run with generated wording normally uses three model requests covering
the evidence batch, the draft and its wording check. Ambiguous custom cases may add
one chapter selection request. The 12 reading guides are assembled locally.
The draft identifies local routing, Groq routing or local fallback. Up to two more wording
attempts are available when a response fails validation. Protected cases skip free-form writing.
Use **Repair history** or `wording_review.attempts` to inspect issues for each attempt.

The browser starts each Groq consultation as a background job. Keep the Python service running.
You can refresh or navigate away. **Agent tracker** shows the current stage, reported token use
and time left on any cooldown. A new request starts as soon as the scheduler admits it.
The timer refers to the next attempt. It cannot predict when the draft will pass verification.

The default cumulative wait budget is 1,800 seconds per execution. Set `GROQ_MAX_WAIT_SECONDS`
in the root `.env` to change it. Zero disables automatic waiting. A single decision can retry
up to eight times after rate limits. Repeated failures or a delay beyond the remaining budget
pause the consultation. Select **Resume saved work** in the draft after capacity returns.
After restarting the server, the tracker can also offer recovery for an interrupted job.
Older browser reports created without a checkpoint need a new run.

Browser checkpoints under `.checkpoints/web/` contain the fictional case, verified sections
and possibly a locally screened draft awaiting verification, stored as plain JSON. Keep this
folder private and out of submissions. Only the job ID is kept in browser storage for recovery.
The draft stays out of the report and UI until verification passes. CLI users can specify
`--checkpoint .checkpoints/my-job` and then run `python -m sop_pipeline resume .checkpoints/my-job`.
The pipeline checks evidence, prompts, model configuration and case context before reusing work.

Set `GROQ_MODEL=openai/gpt-oss-20b` and `GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b` in the
root `.env` for two-model routing. Each new run starts with GPT-OSS-20B. The server remembers
quota headers for each model while it is running. When a request cannot fit the remaining
token or request allowance, or a model returns HTTP 429, the scheduler checks the other model.
It continues on the available model and can switch back if that model runs out of quota.
If both models are limited, it waits for the earlier reset within the remaining budget or
pauses the job. An authentication error or invalid response does not trigger a switch.

In `review_summary.json`, check each attempt's `models` and the `writer` and `reviewer`
fields under `wording_review.attempts` to see which models handled each step.
If the rate limit persists, follow the displayed retry time when available or
check [Groq rate limits](https://console.groq.com/docs/rate-limits) before retrying.

## Read the four outputs

| File | What to look for |
| --- | --- |
| `sop_manual.md` | Draft steps with responsible roles, source links, and unresolved sections. |
| `references.md` | Issuing authority, title, date, jurisdiction, exact locator, and source URL for each accepted citation. |
| `evidence_report.md` | Search queries, retrieved passages, proposed actions, decisions, and reasons per attempt. |
| `review_summary.json` | Provider and model, per-section verdicts, retry counts, unresolved questions, and report checksums. |

Review the draft and the cited provisions in the context of the intended service before any operational use. For an unresolved section, record the gap and refer it to the service owner for an authoritative source and review. Keep examples synthetic.

## Use the dashboard

Follow the [dashboard setup](../README.md#react-dashboard). Open **New consultation**
and choose the role, input and provider. Use **Agent tracker** to see the most recent
activity in this session. The dashboard summarises clinical drafts, counting the latest
review instead of its original draft. Scores concern the document only.

Open **Saved reports** to revisit a verified bundle. With the export directory present,
the server compares all four files to the local SQLite archive before displaying the run.
A mismatch blocks downloads. **Export reports** offers the original Markdown documents and
JSON run log plus a PDF copy of the SOP. The JSON log includes the synthetic input and
internal decisions, including candidates that may be withheld from the draft.

Under **Exercises**, choose a campus scenario or handoff test. Use synthetic text only.
The fictional exam policy switch is available only for the unchanged exam interview preset.
**Evidence** shows sources and attempts, including a filter for rejected citations.
For the CLI equivalent, run
`python -m sop_pipeline.college_crisis --scenario data/college_crisis/test_cases/unsupported_claim.json --provider mock`.

## Reproduce an outcome

Open **Exercises** and then **Scenario type** to choose among 12 procedure and review types. For more examples, `data/college_crisis/scenario_bank.json` contains six different inputs per type. Run one with `python -m sop_pipeline.college_crisis --example friend_report-2 --provider mock`. Each entry supplies the scenario type explicitly. An optional `reported_gap` identifies a detail that the draft should ask campus staff to confirm.

| Case | Expected result |
| --- | --- |
| `supported` | Discharge-planning applicability is supported on the first search. |
| `missing_evidence` | A related passage is rejected and applicability stays unresolved. |
| `retry_recovery` | A refined query finds the passage that the first search missed. |
| `full_handoff` | Both discharge-planning sections have citations. |
| `missing_plan_contents` | Applicability is supported and plan contents are unresolved. |
| `confidentiality_supported` | The confidentiality step has a citation. |
| `confidentiality_missing_evidence` | The confidentiality question remains unresolved. |

Run a case with `python -m sop_pipeline --case NAME`. An unresolved verdict can be an expected test result. Provider errors stop the run before export with a nonzero exit code.

## Resume and repair a review

Start a review with a new checkpoint directory. If the run is interrupted, resume using the same directory. To review a specific section again, pass its chapter ID and exact section title.

```powershell
python -m sop_pipeline --provider mock --all-chapters --checkpoint .checkpoints/manual
python -m sop_pipeline resume .checkpoints/manual
python -m sop_pipeline repair .checkpoints/manual --section "CH-04/Immediate danger"
```

The campus CLI also accepts `--checkpoint`. For example, run `python -m sop_pipeline.college_crisis --scenario data/college_crisis/test_cases/privacy_request.json --checkpoint .checkpoints/privacy`. Use `python -m sop_pipeline resume .checkpoints/privacy` or target `college_crisis/Explain privacy` with the repair command.

Resume skips completed sections whose inputs and evidence still match. Changed evidence triggers fresh review of affected sections. A section interrupted during a provider call starts again from its first attempt. Resume with unchanged results returns the same export, and repair writes a new report bundle while retaining the earlier one. Keep the checkpoint directory with the corresponding project files.

Run `python -m sop_pipeline preflight` to exercise the offline cases and full manual. To verify saved reports, use the folder path printed by a generation command such as `python -m sop_pipeline --all-chapters`. Pass that path to `python -m sop_pipeline verify RUN_DIRECTORY` to compare the three Markdown files with their stored checksums. Retain a separate copy of the review summary if you use it to verify a backup.

## Clinical SOP generation and audit

Run `python -m sop_pipeline --all-chapters` for the 12-chapter clinical manual.
The chapter order and section questions are in `config/clinical_manual.json`.
See the [clinical workflow guide](clinical_workflow.md) for scoring and review requirements.

To defer the full audit, run `python -m sop_pipeline --all-chapters --generate-only`.
Each section still undergoes evidence review. Run `python -m sop_pipeline audit RUN_DIRECTORY`
on the printed directory for a read-only audit. The command leaves the saved draft intact.

The `--publish` flag checks eligibility and preserves the draft. It never releases a document.
A blocked audit or publication request returns exit code 2. Invalid arguments also return 2.
A processing error returns 1. Successful commands return 0.

## Reading parameter scores

### When the audience check withholds a reply

An audience mismatch means the wording did not address the intended reader.
For example, a personal question needs a reply to the person asking for support.
The professional role selected in the form identifies the reviewer.

If all attempts failed only the audience, role or intent checks, the saved Groq
draft offers **Retry wording with Groq**. This uses API quota. It checks the saved
evidence again locally and reuses eligible decisions. Each new attempt must pass
the wording and evidence checks. The original report stays in Saved reports.
A switch to the backup model is separate from this decision. The response
and case scores stay blank until the pipeline retains a verified reply.

### How to read the scores

New clinical runs save scores in `review_summary.json` under `audit.parameter_scores`.
To evaluate a saved clinical run with the current rules, replace `RUN_DIRECTORY`
with its output folder and choose a new filename.

```powershell
python -m sop_pipeline scores RUN_DIRECTORY --output scores.json
```

The command verifies the three report checksums and recalculates the checks locally.
It leaves the saved run intact and uses no API requests. Omit `--output` to print
the JSON. A successful export can still show blocked publication. If
`same_parameters` is false, the run has a different or missing register fingerprint.
Generate a fresh draft before seeking approval.

| Field | Interpretation |
| --- | --- |
| `response_parameters` | 20 reply and workflow checks. A pass or confirmation earns 10. AI05, AI06 and AI19 can earn partial points for measured conditions. A failed binary check or revision earns 1. Pending decisions remain `null`. |
| `core_parameters` | 84 SOP checks. Each numeric score averages applicable chapter scores out of 4. Professional decisions have no numeric score. |
| `extended_parameters` | 66 further checks. Each applicable chapter earns 0 or 4. The average can be fractional. |
| `by_chapter` | Points for each applicable chapter. An empty mapping means the check did not apply. |

In **Quality audit → Score comparison**, choose **Below target** to see what still
needs work or **Improved** to see gains. The table compares the response and the
service document. Service points depend on the selected policy profile. **Repair
history** shows the reason for each retry and whether the system kept a change.

The JSON field `gap` is the shortfall between `expected_score` and `actual_score`,
with a minimum of zero. An unscored check has a null gap. For repeated checks,
compare `initial_score` and `initial_gap` with `re_evaluated_score` and `gap`.
Check `chapter_gaps` for the specific chapters that missed the target.

In the [offline repair example](../evaluation/repair_example.json), a simulated
reply mentions sleep and work but omits daytime concentration. AI05 earns 7/10.
The writer receives the missing topic and the three-point gap. Its revised wording
passes all three conditions. The initial overall score exceeded 95, but the failed
relevance check still required a retry.

`llm_score_out_of_10` averages completed response checks only when the stored model
reply passes the wording verification. Mock and controlled wording get separate check
results. A missing or withheld reply has no model grade. Check the number pending
before interpreting a high score. A score alone cannot establish clinical accuracy.

## Campus exercises

Each campus exercise produces an individual scenario review. Its questions and approved
citation IDs are in `config/college_review_cases.json`. The optional exam clauses in
`config/synthetic_college_policy.json` apply only to the fictional exam exercise.
Groq receives the campus scenario and retrieved passages when selected. Use only fictional details.
Existing archived reports retain their original files and checksums.
