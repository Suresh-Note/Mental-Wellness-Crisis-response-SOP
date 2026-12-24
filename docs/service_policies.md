# Service policies and self-correction

Use fictional consultation text throughout. A service profile changes the evidence available
to the manual. It cannot certify the service or a clinician.

| Profile | What gets checked | Publication |
| --- | --- | --- |
| `international` | International guidance with separate open service decisions | Blocked |
| `training` | The same guidance plus 15 fictional Willow Practice clauses | Always blocked |
| `sample` | The same guidance plus 15 fictional clauses, using Harbour Practice by default | Always blocked |
| `organisation` | International guidance plus locally registered clauses | Requires all local evidence, the publication threshold, mandatory checks and professional review |

## Find the procedure for a consultation

Start a fresh consultation and open **Draft → Procedures for the clinician**. The first
match is expanded. The remaining matches can be opened independently. The SOP viewer
shows each complete procedure. The manual and evidence report link matches to the
specific passages in the references.

| Fictional question | Expected matches |
| --- | --- |
| Work stress is affecting sleep and concentration. What should we explore? | POL-06 assessment and POL-13 follow-up |
| May a relative read my consultation notes? | POL-07 consent and POL-08 record access |
| The patient missed an agreed check-in. What happens next? | POL-02 missed contact and POL-13 follow-up |
| Who covers when the on-call clinician is unavailable? | POL-01 after-hours cover |
| Who accepts an emergency transfer? | POL-03 emergency route and POL-04 transfer |

The local router uses recognised concerns and phrases to select up to three tasks.
An urgent flag takes precedence over routine topics. The full manual still checks all
15 service decisions. A match is a navigation aid for a professional. It does not
grant permission, confirm that a procedure has been performed or change the score.
The wording agent receives only fixed discussion labels alongside its international
evidence. It never receives the register, local clauses or original intake text.

For each selected task the audit checks the exact chapter, question and current
source. If local evidence is missing, the draft can display the separately verified
international procedure with a reminder to confirm local rules. If both sources are
missing, it refers the task to the policy owner. No other profile supplies a replacement.
A verified procedure can still be read when the model's suggested wording is withheld.
Stale consultations require a new run to use the revised procedures.

## Maintaining the fictional procedures

The sample and training editions use version 2.0. Each has a responsible role,
a trigger, three to six ordered steps, an exception path, a record and a completion
check. These are fictional operational examples. The international passages retain
their original wording and locators.

The sample checklist is stored in `config/service_policy_samples.json`.
The training checklist lives under `passage.workflow` in `data/sources/policy_training.json`.
Each workflow compiles into one paragraph, in the field order above. That same text
is the excerpt and the action checked against the profile's fixed checksum.
Changing a step invalidates the match until the revised fictional fixture is reviewed
and its pin updated. The runtime never creates approvals. Changes to the sample policy
should also be reflected in the corresponding draft proposal. Run
`python -m pytest -q tests/test_policy_guidance.py tests/test_service_policies.py` to check both.

## Compare the same draft

Run `python -m sop_pipeline --consultation stress --profile sample --compare-profiles`.
The dashboard shows the selected profile only. The command compares all three profiles
using the same consultation, wording, international passages and chapter
structure. Only the institutional sections are replaced for each simulation. The replay runs
the citation, source, consistency and scoring checks locally without another model request.
It does not save an alternative report or transfer professional approval. To inspect the
source trail and repair rounds for an individual simulation, select it when creating a draft.

The comparison target is strictly above 91 out of 100. All 15 applicable evidence matches
and the required checks must also pass. The international grade uses the international
version of the 12 chapters. Local contact, after-hours and authorisation checks still lose
points there. They remain mandatory for service readiness. The two fictional profiles use
the complete service rubric with their respective policy sets. A missing or edited clause
can hold a profile even if its numeric score is high. The repair goal above 95 and the
publication threshold of 95 with professional review remain separate.

The Harbour simulation reads [sample clauses](../config/service_policy_samples.json)
and [policy owners](../config/service_policy_drafts.json). It checks the complete source,
locator, role, action and exercise metadata against [fixed fixture checksums](../config/sample_organisation_approvals.json).
These checksums describe fictional exercise records only. They never update
`policies/approvals.json`. Changes to the examples leave existing local drafts untouched.
The real organisation audit reads only the two local register files. It does not fall
back to fictional evidence if a document is missing.

## Reading a repair run

1. The pipeline audits the 12 chapters and identifies missing evidence or inconsistent steps.
2. The repair planner selects actionable findings. An approved clause can be retrieved from
   a separate local index and matched to its exact section. Other repairs can restore an
   approved source or link a step already verified elsewhere in the manual.
3. The verifier reloads the register and checks the candidate. A lower score, a new critical
   failure or an unverified edit causes the previous draft to be retained. The repair budget
   allows up to five rounds, 40 section retries and two consecutive rounds without progress.
4. The service repair target is strictly above 95 with no mandatory failures. Publication
   requires at least 95 and a separate professional decision. A high training score never
   unlocks publication. The CLI checks eligibility only and does not deploy or publish.
5. Response quality is a separate target above 95. See [prompt repair](clinical_workflow.md#when-a-prompt-needs-repair).
   Each live wording attempt has to pass its own evidence and safety checks.
   Automatic self-correction allows up to five revisions. Missing evidence,
   exhaustion or an unsupported topic can leave a
   response on hold. Scores do not certify medical accuracy.

The live model receives approved international excerpts and context labels. The local
clauses use an isolated index and deterministic register checks. The local procedures,
metadata and excerpts appear in the report and local archive. Do not include secrets,
personal data or private contact information. Protect the output directory, checkpoints,
SQLite database and any files you share.

### Local sample checksums

An explicit `"profile": "sample"` in `policies/approvals.json` selects a fictional
issuer and its checksums for the sample profile. It also sets the default for new
dashboard consultations and web requests that omit the profile. Refresh the page
after editing the file. A manual selection takes priority. Editing a saved case
keeps its original profile. On an international report, **Open case with sample policies**
prefills a separate consultation for review before submission. Existing scores stay
unchanged. The CLI still uses international guidance unless given a profile.
The MindCare example uses India
as an exercise label. Run `python -m sop_pipeline --profile sample --provider mock`
to test it. The local register stays separate and the organisation profile receives
zero approvals from this file. `policy-check` prints both counts and returns the
status of the real register. To switch back to real approvals, replace the entire
sample file with a clean organisation register. Never reuse sample hashes as approvals.

## Prepare an organisation register

From the project folder, run the following command once per checkout.

```powershell
python -m sop_pipeline policy-init
```

This creates missing files in the local `policies/` folder. Repeating the command
preserves existing files, including any edits and approvals. Git ignores this folder.
The command uses the [sample clauses](../config/service_policy_samples.json) and
[review checklist](../config/service_policy_drafts.json) bundled with the project.

- `register.json` starts with 15 proposed clauses, POL-01 through POL-15. Each
  draft has a topic, ID, title, owner and proposed wording. Edit the title, owner
  or proposal as needed. Keep the topic and policy ID together and keep
  `"status": "draft"` until a controlled document is available.
- `approvals.json` starts with a null organisation and jurisdiction and an empty
  approval map. Enter the actual issuing service and jurisdiction before recording
  any approvals. Never enter a digest for a draft.

Refresh the dashboard and choose **New consultation → Service policies →
Organisation · local register**. Prepare a fictional case, then open **Repair
history → Open actions** or the **SOP viewer** to review the draft clauses.
The headings show which evidence, owner and verification exercise apply. A fresh
setup shows 15 drafts and zero verified policies. The manual and evidence reports
label the drafts separately. They cannot enter retrieval as evidence or earn points.
After local edits, run a fresh review to get a report with the revised wording.

## Register an approved document

Once the service owner confirms the authority and jurisdiction, the approval file
has the following structure. Replace the example labels with the actual values.

```json
{
  "organisation": "Issuing service",
  "jurisdiction": "Service jurisdiction",
  "approved": {}
}
```

For each approved decision replace the entire draft object for that topic in
`register.json` with a source-backed entry. Keep exactly one entry per topic.
Other topics can remain in draft. Use the fields below for a real register.
The fictional checklist format is compiled only for the simulations. A verified
organisation entry must supply the exact source excerpt and matching procedure action.
Training IDs, training URLs and the sample approvals are ineligible for organisation mode.

| Field | Required content |
| --- | --- |
| `topic` | Exact chapter/section key in the [policy checklist](../config/service_policy_drafts.json), once per decision |
| `version`, `approval`, `approved_on` | Controlled edition, approval record reference and approval date in YYYY-MM-DD |
| `directory_review` | Required only on CH-05/Emergency route for the organisation profile. Include the controlled directory `reference`, `checked_on`, `expires_on`, `primary_checked` and `backup_checked`. |
| `source.id` | Unique per clause, prefixed with `ORG-`, followed by 2–60 uppercase letters, digits or hyphens |
| `source.authority`, `source.jurisdiction` | Exact matches to the approval register |
| `source.title`, `source.url` | Full title including the version and a stable HTTPS document link with no credentials or query string |
| `source.date`, `source.valid_until` | Issue date and expiry or review date in YYYY-MM-DD |
| `source.status`, `source.conflicts_with` | Active or superseded status in lowercase and a list of conflicting source IDs. Defaults are `active` and `[]` |
| `passage.id`, `passage.source_id` | Source ID suffixed with `-CLAUSE`, and the original source ID |
| `passage.locator`, `passage.excerpt` | Exact section, clause, paragraph, annex or page and the approved wording |
| `passage.procedure` | Object with `role` and `action`. The action must reproduce the approved excerpt exactly |

Run these commands from the project folder with the virtual environment active.

```powershell
python -m sop_pipeline policy-check
python -m sop_pipeline --provider mock --profile organisation --all-chapters
```

The first command lists drafts without a digest. For each source-backed candidate
it prints the digest and current register match.
It does not edit files. A designated reviewer must compare each clause with the actual
controlled document, check applicable permissions, scope, current operational details,
dates, exceptions and conflicts, and verify approval independently. Only after that
review can the authorised maintainer enter the exact topic key and matching digest
in the `approved` object. Re-run the check after any changes. Exit 0 means all 15
entries match. Exit 2 means incomplete evidence and exit 1 means invalid input.

A digest detects changes relative to a trusted register. The application cannot establish
the identity of the person editing those files, authenticate signatories, check a live
emergency directory, or inspect source URLs for subsequent changes. Manage write access,
version control and approval records separately. A change to a clause invalidates its
match until reviewed again. Rerun the consultation to produce a new auditable report.
The older report remains a historical snapshot.

## Offline verification

```powershell
python -m pytest -q
python -m sop_pipeline preflight
python -m evaluation.consultations
python -m evaluation.consultations --profile training
python -m evaluation.consultations --profile sample
```

The evaluation covers 40 fictional prompts in two professional roles. Each simulation additionally
checks all 15 clauses, the service score and its mandatory checks. Passing these fixtures
does not guarantee a passing score for a new prompt.

### Current service check with clinical-1.3

Willow's fictional governance clause POL-15 v1.1 now requires a review date within 12 months
of approval. This example interval applies only to the training exercise. Removing the deadline
loses the CH-12 timeframe check (A04) even when the clause itself is verified.

The offline stress case started at 72.18. Both training and sample service audits reached
100/100 after one repair round with 15 fictional clauses. The organisation audit with 15
unapproved drafts reached 74.35. All three remained blocked for publication. The international
manual scored 94.27 against its own profile goal above 91. Changes to the service repair target
do not change the international profile goal.

### Earlier three-profile verification on 23 December 2026

The offline stress-and-sleep case scored 94.27 for the international manual, 99.87 for Willow
and 100 for Harbour. Both examples remained blocked for publication. The same case with
15 unapproved local drafts scored 74.35 on the real register. All three bundled profiles
passed 80 of 80 offline consultation checks each. These numbers describe the test fixtures
and the automated rubric. They do not establish clinical accuracy or local authorisation.

### Recorded verification on 23 December 2026

The Mock exam-stress case initially failed relevance and completeness at 89.41/100.
The second pass matched stress and the response scored 100/100 on 17 automated checks.
Three professional checks remained pending. The international manual scored 94.27/100.
The Willow training audit moved from 72.18 to 99.87 after one repair round. The remaining
deduction concerned the time frame for governance review in chapter 12. Publication
remained blocked. The international-only service audit scored 74.35 with 15 open policies.

All 320 automated tests passed. Each profile passed 80 offline consultation checks.
Browser verification covered desktop and mobile layouts, service profile selection,
the response repair history and PDF download. Provider checks used simulated requests
and replayed saved decisions without a new live Groq request.
