# Operator manual

## Local evidence verification

The main requirements include the libraries for MiniLM embeddings and DeBERTa evidence checks.
Run these commands in your activated environment. If you already installed the current
requirements, skip the first command. The second downloads the public weights once per
user account. The last two commands work offline.

~~~powershell
python -m pip install -r requirements.txt
python -m sop_pipeline.model_check --download
python -m sop_pipeline.model_check
python -m evaluation.verify_claims --local-models required
~~~

Both model names should say **ready**. If either is missing, finish the download
before requesting a strict run. An interrupted download can be resumed with the
same command. Keep the model cache outside Git. The installer sends no case data.

In the project .env file, use one of these settings and restart the local server.

| Setting | Effect on hosted consultations |
|---|---|
| SOP_LOCAL_MODELS=auto | Default. Use each available local model. Show missing components in Quality audit. |
| SOP_LOCAL_MODELS=required | Require both models for regular hosted consultations. Fail if either is missing. |
| SOP_LOCAL_MODELS=off | Use lexical vector search and rule checks. Keep the hosted wording review. |

Mock, urgent and protected clinical prompts retain their controlled path.
Selecting a Groq writer fixes the model that writes and repairs the reply.
If the local evidence check is uncertain, a different configured Groq model
can review it. With the example settings, a 120B writer uses Qwen for that
check and can use 20B if Qwen reaches its quota. A reviewer cannot override
a contradiction, a missing condition or a safety failure.

To designate a specific reviewer, set **GROQ_REVIEW_MODEL=openai/gpt-oss-120b**
when writing with 20B. Use a model your account can access. Review
uses your Groq quota. Ambiguous wording requires a distinct
reviewer. When no different reviewer is configured or available in the existing
model chain, the writer must clarify the wording before it can pass.

Open **Quality audit → Evidence checks by suggestion**. A high similarity value
can also occur for opposite claims. Check the decision, supporting passage and
conditions. **Repair history → Reply quality** lists the failed suggestion,
rechecked citation and reviewer. The original unverified draft stays hidden.
To compare saved synthetic answers with the same local models, run

~~~powershell
python -m evaluation.compare_replies evaluation/reply_examples.json --local-models required --output comparison.json
~~~

Inspect **initial_results** for each original model's grade. Later repairs to
imported replies use local templates. Generate a new worksheet when the model
revisions or thresholds change. Never transfer a prior approval to a new result.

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

Choose **Service policies** in the consultation settings. With the bundled sample approvals,
the web form selects **Sample organisation**. The CLI defaults to international guidance.
Sample organisation and Training clinic demonstrate the repair loop with fictional policies. Organisation
uses a local register supplied by the service. Read the [setup guide](service_policies.md)
before selecting it. The dashboard shows the policy score for the selected profile alongside
reply quality and the case SOP. For a [comparison of policy profiles](service_policies.md#compare-the-same-draft),
use the CLI. Open a new consultation to recheck an archived prompt with new evidence.

## Setup and use

Follow the [README quick start](../README.md#quick-start-on-windows). Run `python -m sop_pipeline --all-chapters` with the project environment active. Each execution creates a unique subfolder in `outputs/`. Use `--output PATH` to choose a different parent folder.

For a live run, set `GROQ_API_KEY` in the project root’s `.env` file, creating the file if needed. Then run `python -m sop_pipeline --provider groq --all-chapters`. The model defaults to `openai/gpt-oss-20b`. You can override `GROQ_MODEL` with a model available to your account that supports strict structured outputs. Mock mode uses local files and can run offline after installation.

### Groq rate limits

A first-pass clinical run uses three model requests covering the evidence batch,
the draft and its wording check. When all evidence decisions can be reused, the
same path uses two requests. Ambiguous custom cases may add
one chapter selection request. These counts cover the reply only.
In the desktop app and audited CLI consultations, LLM mode also drafts guides for the
12 verified chapters in six pairs. Each pair can use a writing call, one targeted rewrite
for a missed local check, and a separate review call. Provider retries can add requests.
Mock stays offline. **SOP viewer** shows the source of each guide and the number of
model drafts and local fallbacks in the full manual.
The draft identifies local routing, hosted routing or local fallback. Up to five more wording
attempts are available when a response fails validation. Protected cases skip free-form writing.
Use **Repair history** or `wording_review.attempts` to inspect issues for each attempt.

If **Reply quality** says **Withheld**, the best rejected draft score describes an
attempt only. **Case SOP** stays unscored because it requires a verified reply.
For an isolated evidence failure, the draft displays the suggestion number and
the matching source passage when the reference is still current. Compare the
action and its conditions with that passage. A run that stops with `no_progress`
has finished its repair attempts. It will not continue by waiting on the page.
The separate manual score can exceed its target while verification remains held.
Matching all fictional policies never authorises publication.

Open **Repair history** and select **Reply quality**, **Case plan** or the selected
service profile. Each card opens the recorded stages and explains how the score works.
The reply timeline includes unsuccessful attempts. Expand **View all 15 reply checks**
to see which criteria improved and which remain unscored. The first draft is a diagnostic
measurement. A retained reply has passed local checks and a model review. Factual
accuracy and empathy require human assessment. The service profile scores cover
the manual and cannot raise the reply score.

Expand **Model usage** to see calls, model, reported input and output tokens, elapsed
request time and estimated cost. A retry repeats an HTTP request after a provider
failure. A repair creates a new candidate in response to a quality finding. A received
response still needs JSON validation and review. Missing counts are shown as dashes.
Cost estimates use the reported cost when available or the configured
rates from [Groq](https://console.groq.com/docs/models).
Free allowances and account-specific billing may change what you actually pay.

The default Groq chain can use a configured GPT-OSS 120B for group support,
professional guidance or repeated revisions when capacity is available. Choosing a
specific Groq model disables automatic writer switching. An independent reviewer
may use a different configured Groq model. In **Quality audit**, the independent
evidence check names the writer, reviewer and the suggestions the reviewer verified.
See the [two-model results](llm_comparison.md).

The browser starts each hosted consultation as a background job. Keep the Python service running.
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

Set `GROQ_MODEL=openai/gpt-oss-20b`, `GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b` and
`GROQ_SECOND_FALLBACK_MODEL=openai/gpt-oss-120b` in the root `.env` for automatic routing.
Click the **LLM** card and choose **GPT-OSS 120B**, or use `--provider groq --model openai/gpt-oss-120b` to run
only that model. In Auto, each new run starts with the configured primary. The server remembers
quota headers for each model while it is running. When a request cannot fit the remaining
token or request allowance, or a model returns HTTP 429, the scheduler checks the other models in order.
It continues on the available model and can switch back if that model runs out of quota.
If all models are limited, it waits for the earliest reset within the remaining budget or
pauses the job. An authentication error or invalid response does not trigger a switch.

In `review_summary.json`, check each attempt's `models` and the `writer` and `reviewer`
fields under `wording_review.attempts` to see which models handled each step.
If the rate limit persists, follow the displayed retry time when available or
check [Groq rate limits](https://console.groq.com/docs/rate-limits) before retrying.

Resume a paused Groq job from its saved draft. The job keeps any pinned model.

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
A mismatch blocks downloads. Choose **SOP · PDF** under **Export reports** for a readable copy of the manual.

### Independent review of the manual

For a current 12-chapter run, choose **Export reports → Audit JSON · 12 chapters · No scores**.
One file contains all 12 chapters. It
contains the visible guide points, purposes, section questions, procedures,
source metadata and a single SOP rubric. It omits writer identities, original
intake, scores, review decisions and internal requests. Policies and excerpts
remain visible. Only share fictional material you are permitted to disclose.

Ask each reviewer to list the chapter IDs and confirm the end marker first.
If a reviewer sees fewer chapters, mark the review incomplete. Keep one
result per chapter and check. Compare only reviews of the
same scope and fingerprint. A partial review cannot establish the total.
The file includes 84 underlying SOP checks grouped into seven weighted categories.
The 15 reply criteria and 20 internal guards evaluate a different part of the
system. Professional-only decisions stay pending. A provider cannot approve publication.

Use the same prompt with each external reviewer and attach the same file.

> Review the attached synthetic SOP using only its rubric and evidence. Return
> the expected and received chapter IDs and copy the end marker. Stop if the
> input is incomplete. For each applicable check, report the chapter ID,
> criterion ID, points, cited evidence, reason and proposed correction. Leave
> professional decisions pending. Identify missing evidence and repeated text.
> Report any omitted findings explicitly. Only calculate a manual total when
> all twelve chapters have been assessed.

Before comparing totals, check the returned chapter IDs, end marker and
criterion coverage. A reviewer can reproduce the marker while still omitting
findings. Save incomplete responses separately and recheck the missing chapters.

### Reading a chapter repair

Expand **Quality audit → Chapter writing** and then **SOP viewer → Writing attempts**.
Word counts cover the bullet text. An accepted guide passed the local checks
and reviewer. A checked local fallback is displayed separately. The service
score measures verified procedures and policy evidence. It gives no indication
of how many chapters the model wrote.

`python -m sop_pipeline retry-guides RUN_DIRECTORY` makes new requests for the
fallback chapters in a current hosted draft with a checked reply. Run this from
the project root, replacing RUN_DIRECTORY with the path of the saved report.
The command checks the SQLite copy against the files and rechecks the draft.
It retains approved wording and accepted guides, records the parent run and
the new requests under `guide_repair`, then saves a separate draft. If the
evidence, local model configuration or audit rules changed, start a fresh run.
Reviewed drafts cannot use this command.

### Internal reports

- The API report `sop_manual.json` includes scores. Its `chapters` array preserves
  the full viewer order even when **Related to case** is on. Each chapter groups its
  reading guide, scores, review question, procedures, policy details and citations.
  Read `reading_guide.case_lead` for the opening action and `reading_guide.points`
  for the four bullet lists in the order case, purpose, example and review.
  The guide includes its origin and, if relevant, a fallback reason or the writer
  and reviewer model IDs. The joined text remains in `reading_guide.paragraphs`. Withheld guides
  contain only their status. Archived runs marked `current: false` need a fresh review.
- The original `review_summary.json` includes the synthetic
  input and internal decisions, including candidates that may be withheld from the draft.

## Reproduce an outcome

Select the same clinical preset, role and service profile with **Mock** for repeatable results.
Use the **Evidence** tab to inspect accepted and rejected attempts.

```powershell
python -m sop_pipeline --provider mock --consultation stress --profile international
python -m sop_pipeline --provider mock --consultation stress --profile sample
```

The first run leaves local service decisions open. The second uses fictional policy clauses.
Both runs produce 12 chapters and require professional review.

## Resume and repair a review

Start a review with a new checkpoint directory. If the run is interrupted, resume using the same directory. To review a specific section again, pass its chapter ID and exact section title.

```powershell
python -m sop_pipeline --provider mock --all-chapters --checkpoint .checkpoints/manual
python -m sop_pipeline resume .checkpoints/manual
python -m sop_pipeline repair .checkpoints/manual --section "CH-04/Immediate danger"
```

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

### Compare model replies

**New consultation** starts with **LLM → Auto** (Groq). Open the **LLM** menu to choose a specific model or select **Mock** for an offline run. The model is called only when you select **Prepare draft**. Self-correction runs automatically.
Open **Repair history** to see the first score, the corrective actions and
the result of each revision on a live run. Mock uses fixed wording.
The 12-chapter audit and its policy repair history run separately.

```powershell
python -m sop_pipeline --provider mock --consultation stress
```

#### Evaluate existing answers

Use fictional cases only. Give each writer the same prompt and the same approved
excerpts. Each writer should return an opening, a list of suggestions with a passage
ID for each, and a list of questions. Remove provider wrappers, token counts and
self-assigned grades before comparison. For example, one reply has this format.

```json
{
  "opening": "You mentioned trouble sleeping after scrolling.",
  "suggestions": [
    {"text": "Could you put your phone away before bed?", "citation": "WHO-STRESS-SLEEP"}
  ],
  "questions": ["What is your usual evening like?"]
}
```

Save one such object as `reply.json` and run the following from the project root.

```powershell
python -m evaluation.compare_replies reply.json --prompt "I cannot sleep after scrolling on my phone." --model writer-a --output single.json
```

For a batch, copy [reply_examples.json](../evaluation/reply_examples.json). Put a
unique model label and the writer's response in each entry of `replies`. The batch
has one `prompt`, an optional reviewer `role` and optional boolean `immediate_concern`.
Run one batch per prompt. An exported twelve-chapter `sop_manual.json` describes
a different artifact and cannot be scored as a consultation reply.

```powershell
python -m evaluation.compare_replies evaluation/reply_examples.json --labels evaluation/reply_labels.json --output comparison.json --save-replies retained.json
python -m evaluation.compare_replies evaluation/reply_examples.json --worksheet blank-review.json --output scores.json
```

The first command checks selected ratings against **synthetic regression labels**.
They show what the tests expect. They provide no evidence of clinical validation.
For a human comparison, give a reviewer the original fictional inputs, cited passages,
scoring rules and a blank worksheet. Keep the automatic scores hidden until the
reviewer has returned their independent ratings. Save a filled copy as `reviewed.json`,
leave unassessed cells null, and use `--labels reviewed.json` on the same batch.
The file fingerprint binds the inputs, rubric and evidence. It cannot verify the
reviewer's identity. Labels measure agreement only and cannot approve a draft.
The result reports exact matches, mean absolute error out of ten, unscored pairs
and full-credit automated scores that exceed a reference rating.

Each run records the original scores in `initial_results` before revising weak
answers. The worksheet and reference labels apply to those original answers.
The tool repairs imported answers locally with retrieved evidence and labels these
revisions `controlled_repair` because the original writer did not generate them.
The optional `--save-replies` file includes the fictional prompt and only replies
that cleared the automated checks. Keep it private. Use a fresh worksheet if the
answers change.

#### Generate answers for comparison

Use `--writer mock` alone for an offline run. To compare the configured Groq models
on the same evidence, the following example also requests two live writers. It
requires a Groq API key and uses quota. There is no fallback between writers.

```powershell
python -m evaluation.compare_replies --prompt "I cannot sleep after scrolling on my phone." --writer mock --writer openai/gpt-oss-20b --writer qwen/qwen3.8-27b --output comparison.json
```

To include GPT-OSS 120B in the comparison, add `--writer openai/gpt-oss-120b`.
Use `--review-with-groq` to send eligible replies and supporting evidence
to a Groq reviewer. This includes replies from other writers and uses additional quota.

Self-correction can use additional API quota. Each writer receives the same initial
brief. A failed writer does not stop the others. A repair sends the best previous
attempt's issue codes and scoring feedback to that writer. The loop stops when the
score exceeds 95/100 with all required gates clear, after two attempts without
progress, after five revisions, or when a blocking condition prevents continuation.
Factual accuracy and empathy remain pending for a professional.

Compare `comparison[].initial_score` with `initial_target_met` for the first
answer. The same rule applies to every model. A score above 95 is necessary,
but a critical failure still blocks the draft. For example, a made-up referral
in the opening can block a reply even when all three suggestions have support.
In **Repair history**, open **Reply quality** to see the affected field and
the results after revision.

`retained_score` shows a model reply that cleared the automated checks.
If a local template fixed the answer, `retained_score` stays null and
`controlled_repair_score` shows the template result. Saved replies carry
`origin` set to `controlled_repair` for those revisions. Preserve that field
when importing them again. Inspect `cycles[model].attempts` for individual scores, weak
parameters and actions. `results[model]` explains the best attempt, which may still
be held. Imported answers to protected requests can receive diagnostic scores but
stay on hold for review. An unverified link or missing citation can also block
retention. Open `cycles[model].attempts[].issues` to see which guard intervened.
A comparison report always leaves publication blocked.

#### Interpret semantic checks

By default the evaluator runs locally. It checks the requested audience, context and
action, including its direction, object and conditions, against a limited set of
known propositions. It can miss nuanced contradictions or flag a valid paraphrase.
AI05 asks whether the cited passage supports the action. AI06 checks the identity
and locator of the citation. A real citation attached to the wrong claim can pass
AI06 and still cause a critical AI05 failure.

For a second opinion, adding `--review-with-groq` uses API quota and sends eligible
fictional **reply text**, fixed task labels and approved evidence to the configured
model. Use only material cleared for that purpose. This option omits the original
prompt and writer label, disables model fallback and reports issues separately.
A failed or incomplete review holds the result. An independent reviewer can resolve
eligible uncertain wording. Publication remains blocked. Use only fictional cases.

### How to read the scores

In a fresh run open **Quality audit → Evaluation scorecard** or inspect
`audit.scorecard` in `review_summary.json`. Each of the following views has
a separate purpose.

| View | Interpretation |
| --- | --- |
| Reply quality | 15 criteria scored from 0 to 10. Multiply the mean of measured scores by 10. Pending, inapplicable and unavailable rows are excluded. AI01 and AI08 require a professional decision. Check the number scored and any critical gaps alongside the average. |
| Service SOP | 42 groups across seven categories. Each group averages its measured checks across applicable chapters out of four. The service total retains the original category weights and uses each underlying observation once. A pending finding can coexist with a measured group average. |
| Pipeline diagnostics | 15 groups of operational checks. Expand a group for its conditions and the affected chapter IDs. They do not contribute points to reply quality. |

The response source identifies the retained model writer or a controlled template.
An unavailable reply gets no grade. A score is provisional and never authorises
publication. **Repair history** separates the grade on a candidate reply from the
technical guard score used during retries. Both must exceed 95, with no failed
technical checks or critical reply gaps. The service publication threshold and
professional review are separate requirements. Simulated policies cannot authorise publication.

#### Technical checks and archived runs

The detailed guard scores remain under `audit.parameter_scores`. The original guard
IDs have different meanings. For example, guard AI05 means relevance, while
`scorecard.response.parameters.AI05` means grounding. The repair code `reply:AI05`
identifies the latter. Older runs retain their original labels and fingerprints.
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

In **Quality audit → Technical checks and repair details → Score comparison**, choose **Below target** to see what still
needs work or **Improved** to see gains. The table compares the response and the
service document. Service points depend on the selected policy profile. **Repair
history** shows the reason for each retry and whether the system kept a change.

The JSON field `gap` is the shortfall between `expected_score` and `actual_score`,
with a minimum of zero. An unscored check has a null gap. For repeated checks,
compare `initial_score` and `initial_gap` with `re_evaluated_score` and `gap`.
Check `chapter_gaps` for the specific chapters that missed the target.

In the [offline repair example](../evaluation/repair_example.json) using the legacy 20 checks, a simulated
reply mentions sleep and work but omits daytime concentration. AI05 earns 7/10.
The writer receives the missing topic and the three-point gap. Its revised wording
passes all three conditions. The initial overall score exceeded 95, but the failed
relevance check still required a retry. In the 15-parameter reply scorecard,
AI02 measures relevance and AI05 measures evidence grounding.

`llm_score_out_of_10` averages completed response checks only when the stored model
reply passes the wording verification. Mock and controlled wording get separate check
results. A missing or withheld reply has no model grade. Check the number pending
before interpreting a high score. A score alone cannot establish clinical accuracy.

## Archived reports

Older exercise reports remain available under **Saved reports**. The clinical workflow
cannot resume their checkpoints. Start a new consultation to generate a clinical SOP.
