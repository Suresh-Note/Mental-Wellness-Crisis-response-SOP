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
remains available. Each verified chapter opens with **For this question** and includes
more than 250 words in bullet points, a fictional example, related sources and local checks.
LLM mode writes and reviews the guides in pairs using extra provider quota. The viewer
identifies the writer or the checked local fallback for each chapter. For an ambiguous custom
case, the selected hosted model can choose a starting chapter from the eligible options. Mock chooses locally.
See [chapter selection and reading guides](docs/clinical_workflow.md#chapter-selection-and-reading-guides).

**Quality audit → Chapter writing** separates retained AI guides from local
fallbacks. To retry just the failed guides of a current hosted draft, run
`python -m sop_pipeline retry-guides RUN_DIRECTORY`. This uses provider quota,
preserves the original report and creates a new draft. See the [operator manual](docs/operator_manual.md).

For a second opinion, use **Export reports → Independent SOP audit → Audit JSON · No scores**.
Select all twelve chapters or one at a time. Share only authorised fictional material.

**Quality audit** shows 15 criteria for the reply, 42 for the service SOP and 15 pipeline
diagnostics. Open a row to see the scoring rule. Factual accuracy and empathy await
professional review. A critical gap can hold even a high-scoring reply.
The [audit configuration](config/audit_parameters.json) keeps each technical observation
in one group and retains separate release and repair controls.

**Self-correction runs automatically.** A live writer can revise a weak answer
up to five times. Open **Repair history** to compare the first answer's score
with the retained score. Mock uses fixed wording. The service audit and
professional review remain separate.

Compare fictional replies and their revisions offline without credentials. Run this command
from the project root.

```powershell
python -m evaluation.compare_replies evaluation/reply_examples.json --labels evaluation/reply_labels.json --output comparison.json --save-replies retained.json
```

Compare writers using `initial_score` and `initial_target_met` together. A score
above 95 still requires every critical check to pass. A local template repair
has its own `controlled_repair_score` and earns no credit for the original writer.
The [comparison guide](docs/operator_manual.md#compare-model-replies) explains the JSON
format, optional semantic review and synthetic labels. New clinical runs store the
scorecard in `review_summary.json` under `audit.scorecard`. Download **Scorecard · JSON**
for a compact copy. To rescore an existing run offline, use
`python -m sop_pipeline scores RUN_DIRECTORY --output scores.json`. See the
[example score sheet](evaluation/llm_parameter_scores.json),
[simulated repair trace](evaluation/repair_example.json) and
[guide to scores](docs/operator_manual.md#how-to-read-the-scores).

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

The CLI defaults to **mock** and runs offline without credentials after installation. New dashboard consultations default to **LLM → Auto** (Groq). Open the printed output folder for the draft, references, evidence report, and review summary.

### Compare the three policy profiles

**Quality audit** and **Repair history** show the policy profile chosen for the consultation.
Use the following command to compare the same draft against international guidance,
a fictional training clinic and a fictional sample organisation.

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
|-- config/               Clinical presets, chapter plan, audit rules and policy profiles
|-- data/sources/         Evidence catalog, excerpts and source locations
|-- evaluation/           Expected results and evaluation command
|-- tests/                Automated checks
|-- docs/                 Operator manual, developer manual, and design choices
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

Mock uses prepared decisions. Groq clinical runs batch the proposed actions for review, draft
wording from accepted citations and check it in a separate model request. The provider receives the
role, case type, topic labels, selected context cues, approved evidence and generated wording.
The original clinical narrative stays local.

To try the live workflow, run `python -m sop_pipeline --provider groq --consultation stress`
or click the **LLM** card, choose **Auto** and click **Prepare draft** in the dashboard. Compare the suggestions with
their citations, then open **Repair history** for wording attempts and retry reasons.
Urgent cases and medication questions keep controlled wording. Unknown topics, failed checks
and incomplete evidence can result in withheld wording. The service repair goal requires a
score above 95 and no mandatory failures. The draft still needs professional review and local
policy verification.

### Local evidence checks for LLM replies

Run these commands in the activated environment. Only the first two need internet access.

~~~powershell
python -m pip install -r requirements-semantic.txt
python -m sop_pipeline.model_check --download
python -m sop_pipeline.model_check
python -m evaluation.verify_claims --local-models required
~~~

New Groq consultations use available local verification models automatically.
[MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) helps rank passages.
[DeBERTa](https://huggingface.co/cross-encoder/nli-deberta-v3-base) checks each proposed suggestion
against the exact excerpt. Open **Quality audit → Evidence checks by suggestion** for the signals
and **Repair history** for rewrites. The Mock provider needs neither download.
See the [operator guide](docs/operator_manual.md#local-evidence-verification) for reviewer settings.

## Verify the project end to end

Run the offline checks below. The seven consultation presets cover stress and sleep,
initial consultation, urgent safety, privacy, referral, shift handover and discharge.
The service audit retains 84 underlying SOP checks and 20 response guards. The additional
[diagnostic audit](sop_pipeline/extended_audit.py) groups the 84 criteria and 66 new checks
into 12 categories. Scores apply to documents only.

Open **Agent tracker** during a consultation to see the live audit. **Repair history** shows
the score changes, affected text, source locations and open requests. In **Quality audit**,
open **Technical checks and repair details → All technical checks** to filter by chapter, category or finding.
The [workflow guide](docs/clinical_workflow.md#automatic-repairs) explains the five-round limit,
rollback and professional review gates.

The pinned requirements include `sqlite-vec`. Use a Python build with SQLite extension loading enabled.
Each review builds an in-memory `vec0` table from its available passages. Cosine similarity
ranks TF-IDF word vectors with a small synonym list, so “physician” can find “doctor”.
Explicit IDs and statutory references use exact lookup. The vector search works offline
without a model download. It can miss paraphrases with no shared terms or known synonyms.
The persistent `runs.sqlite3` archive stores saved reports separately.

```powershell
.\.venv\Scripts\python.exe -m sop_pipeline preflight
.\.venv\Scripts\python.exe -m evaluation.consultations
.\.venv\Scripts\python.exe -m sop_pipeline --provider mock --prompt "How can I find a therapist?"
.\.venv\Scripts\python.exe -m pytest -q
```

### Groq settings

Mock runs offline. For live consultations, set `GROQ_API_KEY` in the project
root's `.env`. Keep this file out of Git and submission artifacts.
Environment variables override the file.

```dotenv
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-20b
GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b
GROQ_SECOND_FALLBACK_MODEL=openai/gpt-oss-120b
GROQ_MAX_WAIT_SECONDS=1800
```

Under **Provider**, click the **LLM** card to open its model menu. Choose **Auto**
to use the configured quota fallbacks. With these settings,
GPT-OSS 20B runs first, then Qwen 27B and GPT-OSS 120B are available if needed.
Select a specific Groq model to keep the writer fixed. An uncertain claim can still
go to a different configured Groq model for independent review.
Each command below starts a separate live consultation.

```powershell
python -m sop_pipeline --provider groq --consultation stress
python -m sop_pipeline --provider groq --model openai/gpt-oss-120b --consultation stress
```

Hosted consultations run in the background. Keep the local Python server running. **Agent tracker**
shows provider waits and reconnects after a refresh. The pipeline uses the available token
allowance and waits only when necessary. It retries the current request with the same inputs.
If a run pauses, open its draft and choose **Resume saved work**. See the
[operator guide](docs/operator_manual.md#groq-rate-limits) for limits and checkpoint storage.

### Compare Mock and Groq on a clinical question

This comparison uses Groq quota for the selected live writer. For an offline check,
omit the second `--writer` option. Use a new output filename each time.

```powershell
python -m evaluation.compare_replies --prompt "I cannot sleep after scrolling on my phone." --writer mock --writer openai/gpt-oss-20b --output comparison.json
```

- [Operator manual](docs/operator_manual.md)
- [Developer manual](docs/developer_manual.md)
- [Design decisions](docs/design_decisions.md)

OpenAI Codex assisted with development. The AI interaction log and transcripts are maintained separately.
