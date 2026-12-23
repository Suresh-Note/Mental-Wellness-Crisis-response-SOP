# Mental health consultation and SOP review

A local drafting workspace for psychiatrists and psychologists. Use only fictional cases.
The CLI defaults to international WHO guidance. With the sample approvals installed, the web
form starts with a fictional sample organisation. Local law, contacts, service
procedures and clinical judgement remain open for professional review.

The application identifies topics in the supplied account, offers questions and suggested
wording, and builds a separate 12-chapter manual. It does not diagnose, recommend medication,
estimate an individual's risk, contact responders or send anything to a patient.
See the [clinical workflow guide](docs/clinical_workflow.md) for what the checks can and cannot verify.

After a review, open **SOP viewer**. The selected chapter opens first, and the full manual
remains available. Each verified chapter includes more than 250 words of plain English,
a fictional example, related sources and local review questions. For an ambiguous custom
case, Groq can choose a starting chapter from the eligible options. Mock chooses locally.
See [chapter selection and reading guides](docs/clinical_workflow.md#chapter-selection-and-reading-guides).

**This response** shows the current prompt's provisional score out of 100. It uses the
20 response checks, with professional decisions shown as pending. The target is strictly
above 95 with no failed checks. Open **Quality audit** to compare the international SOP
with the official service audit.

[Audit parameters](config/audit_parameters.json) contains the 84 SOP checks, 66 additional
diagnostics, 20 response checks, scoring weights and repair limits. In **Quality audit**,
look up a check by ID to see its pass condition. **Repair history** shows when the pipeline
kept the previous draft because a check lost points.

Look under `audit.parameter_scores` in a new clinical `review_summary.json` for earned
points by ID. To rescore an existing run offline, use
`python -m sop_pipeline scores RUN_DIRECTORY --output scores.json`. See the
[example score sheet](evaluation/llm_parameter_scores.json),
[simulated repair trace](evaluation/repair_example.json) and
[guide to scores](docs/operator_manual.md#reading-parameter-scores).

The [15 policy drafts](config/service_policy_drafts.json) are review proposals. Each lists
an owner, required evidence, verification exercise and related checks. See
[policy priorities](docs/clinical_workflow.md#service-policy-priorities) for where to start.

## Quick start on Windows

From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m sop_pipeline --all-chapters
```

The default provider is **mock**. After package installation, it runs offline without credentials. Open the printed output folder for the draft, references, evidence report, and review summary.

### Compare the three policy profiles

Open **Quality audit** or **Repair history** on a current consultation. The comparison uses
one draft with international guidance, a fictional training clinic and a fictional sample
organisation. To run the same comparison locally, use

```powershell
.\.venv\Scripts\python.exe -m sop_pipeline --provider mock --consultation stress --profile sample --compare-profiles
```

The comparison target is **above 91/100** with the required evidence and checks in place.
Select **Organisation · local register** for a separate audit of your actual register.
Neither simulation can authorise publication or fill a gap in that register.

### Try the repair loop

In **New consultation → Service policies**, select **Training clinic · fictional policies**.
Enter a fictional case, prepare the draft and open **Repair history**. The equivalent offline run is

```powershell
.\.venv\Scripts\python.exe -m sop_pipeline --profile training --provider mock --prompt "Some students are mentally strained because of college exams."
```

The [three scores](docs/clinical_workflow.md#three-scores-for-a-consultation) show reply quality,
case-specific SOP coverage and readiness of the full service separately. The case plan
targets above 91 and links missing procedures from the verified manual.
Each reply is checked against a strict target above 95. The workflow retries correctable
issues and holds unsupported replies. The training audit uses 15 fictional clauses and always
blocks publication. The default international profile keeps the service policy gaps open.
To review 15 editable draft policies, run `python -m sop_pipeline policy-init` from the
project folder and select **Organisation · local register** in a new consultation.
The command preserves existing files. Drafts remain unapproved until the service
supplies controlled documents. See [organisation setup and verification](docs/service_policies.md).

To choose a professional role and topic, run
`python -m sop_pipeline --role Psychiatrist --consultation privacy`.
Use `python -m sop_pipeline --help` to list the available cases.

## React dashboard

Use Python 3.11+ and Node.js 24 with npm. After installing the Python requirements, run
these commands from the project root in PowerShell.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m sop_pipeline.web
```

Open [Mentall wellness SOP](http://127.0.0.1:8000). The Python server hosts both the built frontend
and the local API. For later sessions just run the last command. Stop with Ctrl+C.
To edit the frontend, keep the API running and use `npm.cmd --prefix frontend run dev`
in another terminal. Open the Vite URL printed there.

Choose **New consultation**, a professional role and an example or fictional case.
**Prepare draft** opens the agent tracker. Inspect the draft, SOP, checks, repairs and
evidence. **Approvals** records a draft-only professional decision. **Saved reports**
includes exercises and archived revisions. Open any report to export PDF, Markdown or JSON.
The archive lives in `runs.sqlite3` in the project root. Individual original bundles
are in `outputs/`. The PDF is rendered from verified Markdown on demand.

## Project structure

```text
mental-wellness-sop/
|-- frontend/             React, TypeScript, Vite, Tailwind CSS and shadcn/ui
|-- sop_pipeline/web.py   Local API and built frontend server
|-- sop_pipeline/          CLI, agents, local search, providers, and export
|-- config/               Chapters, review rules, handoff cases and Mock responses
|-- data/                 Synthetic handoff input and the shared source library
|   |-- college_crisis/   Synthetic inputs for the optional campus exercises
|-- evaluation/           Expected results and evaluation command
|-- tests/                Automated checks
|-- docs/                 Operator manual, developer manual, and design choices
|-- ai_interaction_log/   AI disclosure and conversation transcripts
|-- outputs/              Generated report bundles
|-- requirements.txt      Python dependencies
|-- pyproject.toml        Packaging and CLI configuration
|-- .gitignore            Keeps credentials and generated files out of Git
```

## How agentic RAG works

1. The **Evidence Agent** searches a local SQLite vector database. Clinical searches start with the section title and question. The pipeline checks the three nearest matches against the section's approved citation before drafting.
2. The **Writer Agent** selects a retrieved passage and uses its curated role and action to create a cited step.
3. The **Reviewer Agent** evaluates the proposed citation in isolation. Python also checks that the retrieved citation is approved for that section before accepting it.
4. If review or citation validation fails, the Evidence Agent receives the reason and can refine the query. Empty searches skip drafting and model review. Questions still missing evidence after the retry appear as unresolved.

Mock uses prepared decisions. Clinical Groq runs batch the proposed actions for review, draft
wording from accepted citations and check it in a separate model request. Groq receives the
role, case type, topic labels, selected context cues, approved evidence and generated wording.
The original clinical narrative stays local. The separate campus runner sends its scenario
to Groq if selected.

To try the live workflow, run `python -m sop_pipeline --provider groq --consultation stress`
or select **Groq** and **Prepare draft** in the dashboard. Compare the suggestions with
their citations, then open **Repair history** for wording attempts and retry reasons.
Urgent cases and medication questions keep controlled wording. Unknown topics, failed checks
and incomplete evidence can result in withheld wording. The service repair goal requires a
score above 95 and no mandatory failures. The draft still needs professional review and local
policy verification.

## Verify the project end to end

Run the offline checks below. The seven consultation presets cover stress and sleep,
initial consultation, urgent safety, privacy, referral, shift handover and discharge.
The official audit keeps 84 SOP criteria and 20 separate response checks. The additional
[diagnostic audit](sop_pipeline/extended_audit.py) groups the 84 criteria and 66 new checks
into 12 categories. Scores apply to documents only.

Open **Agent tracker** during a consultation to see the live audit. **Repair history** shows
the score changes, affected text, source locations and open requests. In **Quality audit**,
choose **150 diagnostic parameters** to filter by chapter, category or finding.
The [workflow guide](docs/clinical_workflow.md#automatic-repairs) explains the five-round limit,
rollback and professional review gates.

The pinned requirements include `sqlite-vec`. Use a Python build with SQLite extension loading enabled.
Each review builds an in-memory `vec0` table from its available passages. Cosine similarity
ranks TF-IDF word vectors with a small synonym list, so “physician” can find “doctor”.
Explicit IDs and statutory references use exact lookup. The vector search works offline
without a model download. It can miss paraphrases with no shared terms or known synonyms.
The persistent `runs.sqlite3` archive stores saved reports separately.

**Exercises** offers individual campus scenarios and healthcare handoff cases.
Run `python -m sop_pipeline --handoff-manual` for the handoff manual.
The fictional exam policy and campus examples stay separate from clinical reviews.

```powershell
.\.venv\Scripts\python.exe -m sop_pipeline --case retry_recovery
.\.venv\Scripts\python.exe -m sop_pipeline --case missing_plan_contents
.\.venv\Scripts\python.exe -m sop_pipeline preflight
.\.venv\Scripts\python.exe -m evaluation.run
.\.venv\Scripts\python.exe -m evaluation.consultations
.\.venv\Scripts\python.exe -m sop_pipeline --provider mock --prompt "How can I find a therapist?"
.\.venv\Scripts\python.exe -m pytest -q
```

Create or edit `.env` in the project root and set `GROQ_API_KEY` locally. Choose **Groq · LLM** in the dashboard, or use `--provider groq --all-chapters` in the CLI. Keep `.env` out of Git and submission artifacts.

The CLI and dashboard use GPT-OSS 20B by default. To enable Qwen 3.8 27B as the backup for testing, use these settings in `.env`.

```dotenv
GROQ_MODEL=openai/gpt-oss-20b
GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b
GROQ_MAX_WAIT_SECONDS=1800
```

Omit `GROQ_FALLBACK_MODEL` to disable switching. If GPT-OSS-20B hits a rate limit or its
reported quota cannot cover the next step, the pipeline tries Qwen for that step.
If both models are limited, it checks the earlier reset against the remaining wait budget.
Both models are subject to account limits. Any configured model must support
[strict structured outputs](https://console.groq.com/docs/structured-outputs).

Groq consultations run in the background. Keep the local Python server running. **Agent tracker**
shows provider waits and reconnects after a refresh. The pipeline uses the available token
allowance and waits only when necessary. It retries the current request with the same inputs.
If a run pauses, open its draft and choose **Resume saved work**. See the
[operator guide](docs/operator_manual.md#groq-rate-limits) for limits and checkpoint storage.

### Compare Mock and Groq on legacy handoff cases

The [three-case comparison](evaluation/provider_comparison.md) records accepted citations, open items, workflow retries, elapsed seconds, and a link to each run’s evidence report. In the recorded retry case, both providers initially selected `MHCA-98-2`. The controller rejected that citation for the applicability question. Groq’s next search still mentioned section 98(2), but the search also returned `MHCA-98-3`, which Groq selected and the reviewer accepted.

To repeat the six runs with the configured Groq key and write a new comparison:

```powershell
.\.venv\Scripts\python.exe -m evaluation.compare_providers --report evaluation/comparison_new.md
```

- [Operator manual](docs/operator_manual.md)
- [Developer manual](docs/developer_manual.md)
- [Design decisions](docs/design_decisions.md)
- [AI disclosure and transcripts](ai_interaction_log/shareable_links.md)
