# Professional consultation workflow

The professional view is the default. Use a fictional account without names, dates of birth,
addresses, contact details or patient numbers. Identifier screening catches some patterns only.
The entire fictional account is saved in the local report summary and SQLite. No organisation
access controls or medical record integration are provided.

## Prepare a draft

Choose **New consultation**. Select a preset or **Write my own case**. Editing the description
creates a custom consultation. Choose a role, provider and **Prepare draft**. Inspect **Agent tracker**
during execution and use **Saved reports** to reopen a draft. Under **Professional review**,
enter a non-identifying reviewer code, record decisions for the findings, and explain your choice.
Approval requires confirming every finding and passing the critical response checks. A revision
request or rejection can leave other findings pending. The original report remains available.
Older reports with outdated audit fingerprints need a fresh run before review.
A clinician can flag an
immediate concern directly. Safety notices run locally before the provider call and remain
available if generation fails. English keyword matches can miss emergencies or misunderstand
negation. Do not use this software to triage an individual or delay a response.

The consultation view separates the original account, detected topics, open questions and
suggested wording. Use professional judgement to decide whether anything applies. There is no
automatic delivery. Unknown topics leave the response on hold. A medication question is directed
to the prescriber. The software never selects a drug or calculates a dose.

The role changes the consultation focus. The chapter plan is common to both professions.
The seven presets are in [clinical_cases.json](../config/clinical_cases.json). The chapter plan
is in [clinical_manual.json](../config/clinical_manual.json). In the bundled offline run, 20
sections have evidence and 15 service-specific sections remain open. The incomplete manual
cannot be published. Training and country-specific sources belong to separate legacy exercises.

## Chapter selection and reading guides

Open the **Start with** link in the draft or choose **SOP viewer**. The first chapter
reflects the selected topic. **Related to case** filters the list without changing the
manual or the score. Use **Next chapter** to continue reading.

The local intake check runs first. The [router](../sop_pipeline/agents/routing.py) keeps
urgent, medication, diagnostic and privacy questions on fixed routes. It also handles
presets and single-chapter choices locally. In Groq mode a custom case with multiple
eligible chapters can use one extra model decision. The router sends only the role,
fixed context labels, eligible topics and chapter IDs and titles. It leaves the account
text on the device. A malformed, out-of-scope or unavailable decision falls back to
the first eligible local choice. When no topic matches, ask for clarification.

Each verified chapter opens with **For this question**. The first action uses locally
detected topics, the intended recipient, setting and cues. It can distinguish a personal
exam question from a psychologist asking how to support a group of students. The viewer
shows the original question locally. Ambiguous wording can still be misclassified.
The other bullet lists explain the purpose, give a fictional example and flag local checks.

The desktop app and audited CLI consultations request drafts for all eligible chapters
in LLM mode. The writer receives fixed context labels, the chapter task, [local notes](../config/chapter_responses.json)
and verified chapter material. It receives neither the original text nor a rejected reply.
Guides and consultation replies are assessed independently. A separate review call compares
the rewrite with the task, intended audience, notes and evidence. This can use the same model.
The review is automated and cannot establish clinical accuracy or authorise care.

Each hosted guide needs 251–380 words of bullet text. A failed check, unavailable provider
or protected request uses the local guide when evidence permits. Mock uses local guides.
The opening action, titles and citations are excluded from the word count. The text and
length earn no audit points. Only the listed procedures have evidence verdicts.
Low-level Python and HTTP callers can opt into the extra requests with `llm_guides=True`
or JSON `"llm_guides": true`. Re-auditing saved decisions makes no hosted requests.

The hosted contract requests 22 named points. Writers initially receive up to
two chapters. A failed chapter can receive up to two individual rewrites with
the failed checks, word count and positions of similar points. The system
checks both repeated wording and, when MiniLM is available, meaning across
points and chapter examples. It keeps accepted chapters separate from failed
retries. The verifier also checks the task, recipient, placeholders and safety
patterns. These checks can miss paraphrases or flag legitimate similarities.
It withholds a guide if its chapter lacks verified international evidence. The guides
are included in Markdown, PDF and `audit.international.chapter_responses` in the saved JSON.
The audit fingerprint covers their content. Run a fresh review for older reports that
predate chapter guides. Generation-only runs need the audit step to verify the chapters.

## How the question changes the draft

The [intake rules](../sop_pipeline/agents/intent.py) look for the task, the person who
will act, who needs support, individual or group scope, and the setting. The role at
the top of the workspace identifies the reviewer. Selecting Psychologist does not
turn every question into a request for professional guidance.

Try these two fictional cases in **New consultation** with the Mock provider.

| Question | Expected draft | Expected evidence |
| --- | --- | --- |
| I feel stressed because of my upcoming exams. How can I manage it? | A direct reply about planning a study day and choosing a first task. | WHO-STRESS-ROUTINE |
| Some students are mentally strained because of college exams. How can a psychologist support them? | A plan for the psychologist covering voluntary participation, private questions and an optional study schedule. | WHO-PFA-14, WHO-PFA-PRIVACY, WHO-STRESS-ROUTINE |

**Evidence → Evidence for this response** shows the search for each required action.
Select the citation to inspect the source. The local vector search uses fixed context
labels and the action to rank accepted passages. The required passage must appear in
the first three results. A similar passage cannot replace a missing source. The saved
JSON includes the query and ranked IDs under **audit.response_search**.

Groq receives the labels and approved evidence. The original case stays local.
The writer and reviewer both receive the same description of the task. Relevance
check AI05 also checks the audience and the requested action locally. A reply that
asks the psychologist to plan their own study day fails even with valid citations.
Open **Repair history** to see which attempt failed and why. Automatic
self-correction allows an initial answer plus up to five repairs. A draft
that still fails stays withheld for review.

These rules can miss unfamiliar wording or mixed requests. Check the displayed
audience before using a draft and clarify an ambiguous case. For a report saved
before this change, start a fresh consultation. The archive retains its original
scores. Two different replies can both pass all automated checks. The two manual
scores evaluate the underlying procedures and policies separately.

## When a prompt needs repair

The first pass uses a local vocabulary. When relevance or completeness fails for an
unmatched case, the pipeline checks a second list of phrases and repeats the audit.
For example, “mentally strained” can be matched to stress. The word “exam” by itself
does not identify a mental health concern. If the second pass fails, edit the case
to clarify the concern. Immediate safety handling takes priority over topic recovery.
The live writer can also retry a draft that does not address the selected topic.

**Repair history** shows the prompt result separately from the manual. The SOP repair
planner looks for missing procedures and links. In training or organisation mode it
can retrieve eligible local clauses and recheck the result. See the
[service profile guide](service_policies.md) for evidence requirements.

## Response quality for each consultation

The **Reply quality** score measures the current answer against 15 criteria. Each
criterion earns up to 10 points based on the conditions it satisfies. The score
is the average of measured criteria multiplied by 10. Factual accuracy and empathy
await professional review. The [comparison guide](operator_manual.md#compare-model-replies)
explains how to evaluate another writer's JSON on the same task.

The **technical response guards** report 20 separate checks. Seventeen run
automatically. The remaining checks cover accuracy, empathy and bias. A completed
check can earn up to 10 points, with partial credit where individual conditions
are measured. One critical failure can hold a reply even with a high average.

To clear the provisional target, the response must score strictly above 95, include all
required checks and have no failed checks or integrity blockers. An unsupported topic,
rejected source or unsuccessful model review can leave wording withheld, even if the
average is high. The provider cannot decide its own score. Both writers use the same
context and citation requirements. The live writer has up to
five revisions for missing citations, irrelevant wording or an under-specified response.
Two consecutive attempts without an improvement end the loop early.
Only issue codes, per-criterion scores and fixed repair instructions return to the writer. No private case
text or rejected wording is sent back for revision.

Run `python -m evaluation.consultations` to test 40 fictional English prompts in both
professional roles without credentials. The cases check expected evidence and routing,
including urgent and medication questions. Keyword matching has limited coverage.
These fixtures cannot establish performance on arbitrary inputs or clinical accuracy.

## Three scores for a consultation

Open **Repair history** for the three scores, then **Quality audit** to inspect the
underlying checks. These are document checks. They do not measure a person's health.

| Score | What it measures | Target |
| --- | --- | --- |
| Reply quality | The answer, its citations, relevance and safety checks | Above 95 with all automated gates met |
| Case plan | Verified procedures for the current question and the applicable checks in those chapters | Above 91 with all required steps linked and no verification hold |
| Service policies or international guidance | The profile selected for the 12-chapter manual | Profile target above 91. Service repair target above 95. Publication needs a service score of at least 95, mandatory checks and professional approval |

The [case audit](../sop_pipeline/context_audit.py) uses the locally inferred concerns,
audience, setting, safety route and required citations. The initial plan contains
the verified procedures cited by the answer. The planner looks for missing actions
in the checked international manual. It links the primary procedures first, then
follow-up steps. A handover also needs an information-sharing check. A professional
group request adds role boundaries and privacy. An urgent route prioritises immediate
safety and excludes routine coaching.

The case score is the selected chapters' weighted rubric score multiplied by the
fraction of required steps linked. The calculation uses all applicable checks from
the original 84-parameter rubric with the same seven weights. Missing evidence
stays in the denominator. Only exact verified procedures can be linked. Discussion
prompts are editorial aids and earn no points. The planner stops when complete,
when no verified improvement is available or after three passes. It never edits the
clinician's reply, the source documents or the local approval register.

For the bundled work, sleep and concentration case, the reply initially cites three
of five actions. The assessment and follow-up links bring coverage to five of five.
The selected chapters CH-03, CH-04 and CH-10 score 96.25, so the plan moves from
57.75 to 77 to 96.25. The full manual retains its own score. Different cases can
share a score when their chapter checks and coverage match.

Unrelated questions remain unscored. Missing evidence or an integrity failure can
hold a case below target. Use **Review case steps and sources** for the procedure
and citation at each step. The local dashboard recalculates this view for current
archived reports without updating the original files or calling Groq.

## Full manual and publication

The **International SOP** evaluates 20 provider-reviewed sections plus 15 international
procedures. Each new procedure answers a general question paired with a separate local
decision. For example, a team can plan a backup communication route without knowing the
current on-call rota. The 15 additions use deterministic citation checks in both provider
modes. They do not receive a Groq verdict or cost additional tokens. They never enter the
consultation wording prompt.

The **Official service audit** still evaluates the original local questions and controls
publication. Both views apply the same 84 parameters and category weights. The international
view cannot credit a verified local emergency contact (S06), an active duty rota (S11) or
institutional approval (P11). Pending professional judgements earn no score. The response
checks are separate. These are automated document checks, not assessments of patient safety.

**Quality audit** shows the service policy profile chosen for the consultation.
When a case score is available, use **Inspect scores and checks** to switch between
the selected profile and **Case SOP**. Professional review and publication findings stay visible.
The repair agent works on the service audit. A high international score cannot complete
the repair goal or authorise publication. Older saved reports retain their original scores.

## Service policy priorities

Open **SOP viewer** or **Repair history → Open actions** to inspect the
[drafts](../config/service_policy_drafts.json). Each has a proposed owner and a verification
exercise. Review in safety order, starting with after-hours cover and emergency coordination.

| Chapters | Policies | Evidence to collect |
| --- | --- | --- |
| 07 and 05 | POL-01 to POL-04 | Signed rota, backup and outreach routes, verified directory and transfer agreement |
| 03 | POL-05 and POL-06 | Medical assessment and escalation pathway, assessment record and supervision criteria |
| 08 and 09 | POL-07 and POL-08 | Consent and exceptions, authorised recipients, secure access, retention and disposal rules |
| 01, 02 and 06 | POL-09 to POL-11 | Service charter, accountability matrix and specialist referral agreement |
| 10 | POL-12 and POL-13 | Discharge checklist, signed follow-up responsibilities and missed-contact pathway |
| 11 and 12 | POL-14 and POL-15 | Competency records, versioned approval and review schedule |

For each document, obtain the issuing authority, jurisdiction, approval record, version,
effective and review dates, exact clause or page and controlled link. Keep personal details
out of the project. The current international profile deliberately rejects institutional
sources. Applying approved policies to an official score would require a separate
service-specific profile, a trusted source register and validation against the approved text.
Editing a draft or recording a professional decision cannot establish that authority.

The [international catalog](../data/sources/international_catalog.json) supplements the
existing source catalog. The [procedure register](../data/sources/international_procedures.json)
contains question mappings, short excerpts, precise locations and proposed adaptations.
The hospital checklist informs contingency planning and the laboratory handbook supplies
only a document-control method. Neither establishes a mental health service's local rules.
The [pins](../config/international_pins.json) bind each entry and source identity. Changing
either requires source review before updating its pin. Run preflight and the evidence-drift
tests after a change.

## Reproduce and inspect a run

Use a new checkpoint path for each new job. These commands use the activated environment.

```powershell
python -m sop_pipeline preflight
python -m sop_pipeline --consultation stress --role Psychologist --checkpoint .checkpoints/stress
python -m sop_pipeline resume .checkpoints/stress
python -m sop_pipeline repair .checkpoints/stress --section "CH-03/Sleep and stress"
python -m sop_pipeline --all-chapters --generate-only
```

Use the printed run directory in place of RUN. Generation-only omits the whole-manual audit
and withholds the response from the Markdown draft. The JSON log contains the unevaluated
candidate. Audit prints fresh results without editing the original reports. Exit 2 indicates
blocked publication. The same applies to a publication request. A normal draft returns 0.

```powershell
python -m sop_pipeline verify RUN
python -m sop_pipeline audit RUN
python -m sop_pipeline review-form RUN clinical-review.json
python -m sop_pipeline record-review RUN clinical-review.json
```

Between the last two commands a qualified reviewer completes the local form. Use an opaque
reviewer reference, role, review date, notes, and a decision of `revise`, `reject` or `approve` on the
discussion draft. Mark every listed finding `confirmed` or `revise`. Only confirm a finding
after examining it. An approval requires all findings confirmed and no failed critical response
check. Approval records a local attestation only. It never authorises service use, releases a
document or verifies credentials. A change request withholds the draft wording. Review generates
a new report and preserves the original. Changes to the evaluated content invalidate the form.
Local checksums detect mismatches but cannot authenticate the operator.

## How the checks work

1. Consultation analysis extracts topic matches locally. Groq receives the role, case type,
   topic names, context labels such as phone use or family, and reviewed evidence. It reviews
   its generated candidate in a separate request. The raw clinical account stays local.
2. The section title and question form the query. For Groq, six questions include extra terms
   from the approved vocabulary. The system checks up to three vector matches and keeps only
   the approved citation for the section. A miss triggers a lookup of the approved locator.
   The local writer copies its action. The model checks the proposed actions against the
   excerpts in one batch. Each verdict must match a unique section and citation. Missing or
   ambiguous entries get a targeted retry. A substantive negative evidence verdict stands.
3. Each Groq chapter has a review question and proposed reviewer role in
   [clinical_review.json](../config/clinical_review.json). These are discussion prompts.
   They do not establish local service responsibilities. Missing policy remains unresolved.
4. Mock, immediate safety and medication cases use controlled wording. For an eligible Groq
   case the writer proposes an opening, one suggestion per selected citation and two questions.
   Local checks reject unknown or reordered citations, unsafe language, unsupported time
   intervals, staff imperatives and weak structure. A separate model request checks coverage,
   factual support, tone and assumptions. Both requests use the same provider and can share
   errors. Professional judgement remains mandatory for accuracy, empathy and bias.
   Only issue codes, rubric feedback and fixed repair hints return for revisions.
   The JSON log stores the attempt outcomes and retained draft. The web view and Markdown
   withhold wording if a critical response check fails.
   The 1–10 response scale maps a pass or confirmation to 10 and a failure or revision to 1.
   Only completed checks enter the average. A pass and a failure average 5.5/10.
   Pending checks have no score. The response score is
   separate from the 100-point SOP score and cannot override mandatory review.
5. The [register](../config/audit_parameters.json) maps 84 criteria to applicable chapters.
   A chapter scope of `"all"` covers every chapter. A list restricts the check to those chapter numbers.
   The bundled plan has 551 applicable combinations. Professional judgements remain separate
   from numeric scoring. An automated check earns 0 for no conditions met, 4 for all, and
   1–3 for partial fulfilment based on the rounded fraction times four. Category credit equals
   its weight times the mean scored fraction. Chapter scores normalise over scored categories.
   Both Mock and Groq use the same 95/100 target. The dashboard shows the remaining point
   gap. A score above the target cannot remove critical findings or local approval requirements.
   This is an engineering rubric, without clinical validation or international certification.

## Diagnostic audit

The [diagnostic evaluator](../sop_pipeline/extended_audit.py) carries each of the official
84 parameters forward once and adds 66 checks. A parameter may apply to several chapters.
For example, U06 checks the saved notice for an urgent case only, and H15 checks a linked
step only when one is present. Each global intake comparison applies once. There are at most
1,800 combinations. The applicable count depends on the input and available evidence.

Open **Quality audit** to see the pass condition for each check. For example, E18 checks
the reviewer against the assigned section, citation and registered policy decision. I09
looks for the full case text in recorded searches across all chapters, ignoring case,
spacing and punctuation. The default minimum is five words. This check cannot detect
every partial quotation or paraphrase. A failure on either check holds the response for review.

| Diagnostic category | Parameters | Weight |
| --- | ---: | ---: |
| Clinical safety | 20 | 18 |
| Evidence and citation accuracy | 20 | 15 |
| Hallucination detection | 15 | 12 |
| Privacy and confidentiality | 15 | 10 |
| Chapter completeness | 15 | 10 |
| Cross-chapter consistency | 12 | 8 |
| Actionability | 12 | 7 |
| Professional responsibilities | 10 | 6 |
| Input relevance | 10 | 5 |
| Language and readability | 8 | 3 |
| Emergency escalation | 8 | 4 |
| Bias and ethical considerations | 5 | 2 |
| **Total** | **150** | **100** |

Each new automated test gives four points for a pass or zero for a failure. The original
criteria keep their partial scores. Each group earns its weight times the average scored
fraction. Pending decisions and inapplicable tests are excluded. The overall score normalises
by the weights of groups with scored results. This diagnostic score never replaces the
official score. Passing text and trace checks cannot establish clinical accuracy.

## Automatic repairs

After the initial audit, the [action agent](../sop_pipeline/agents/actions.py) reads the failed
checks and their instructions. Its goal is **above 95/100 on the official rubric with no
mandatory failures**. A score of exactly 95
still permits repairs. The 95-point publication threshold and independent approval gates
remain in force. Generation-only runs skip this loop.

* The agent can add a reviewed read-back instruction to the responsibilities and training
  chapters, or a reviewed records-access safeguard to the confidentiality chapter. Each
  cross-reference must match its original approved source, section and procedure on re-audit.
  It supplies no additional citation credit and cannot close a local policy question.
* Technical problems such as malformed decisions can trigger one fresh provider attempt
  per affected section per round. A refusal or missing policy goes to a reviewer.
* The planner prioritises emergency steps and critical failures. It can restore the approved
  step order or recover an altered citation when the exact original review remains intact.
  It leaves a failed or incomplete evidence decision for review.
* The pipeline rebuilds the consultation and audits the whole manual after each round.
  Independent verification checks the register again and protects unrelated sections.
  The pipeline restores the prior draft if a comparable check loses points, even when the
  total improves. The round lists the affected IDs in `regressed`. Failed verification,
  new critical failures, a lower official score or more failures at the same score also
  trigger rollback.
* The loop stops at five rounds, 40 targeted section retries, a provider interruption,
  exhaustion of eligible repairs or two consecutive rounds without progress. Progress
  means a higher official score or fewer failed chapter checks at the same score.
  Groq batch and wording requests have their own limits. The retained wording receives
  a final audit. Missing evidence and service approval stay visible to the reviewer.

Open **Agent tracker** for the live scores, failed checks, causes and evidence requests.
Open **Repair history** for the before and after scores, evidence locations,
changed text and remaining work. The evidence report and the `action_review` field of
`review_summary.json` preserve this history. The international profile leaves the 15
service-specific questions open even if every provider decision succeeds.
In the bundled stress case with international guidance only, the Mock service audit starts
at 72.18 and reaches 74.35 after three verified cross-references. The separate diagnostic
score is 85.48. Publication stays blocked.

## Sources and maintenance

The approved mappings in [clinical_service.json](../config/clinical_service.json) use the
source catalog and passage library. The service profile allows international WHO guidance only.
For example, sleep and daily routine discussion prompts draw on the [WHO stress Q&A](https://www.who.int/news-room/questions-and-answers/item/stress).
Emergency and support guidance includes the [WHO suicide Q&A](https://www.who.int/news-room/questions-and-answers/item/suicide).
The manual also covers [role boundaries](https://iris.who.int/bitstream/handle/10665/44615/9789241548205_eng.pdf#page=19),
[shift handovers](https://cdn.who.int/media/docs/default-source/patient-safety/patient-safety-solutions/ps-solution3-communication-during-patient-handovers.pdf#page=3),
[record access and confidentiality](https://iris.who.int/bitstream/handle/10665/373126/9789240080737-eng.pdf#page=63),
[accessibility and corrections](https://www.who.int/publications/i/item/9789240093249)
and [learning from incidents](https://www.who.int/news-room/fact-sheets/detail/patient-safety).
For the handover and mental health guidance, the catalog uses the WHO launch dates of
[2 May 2007](https://www.who.int/news/item/02-05-2007-who-launches-nine-patient-safety-solutions)
and [9 October 2023](https://www.who.int/news/item/09-10-2023-who-ohchr-launch-new-guidance-to-improve-laws-addressing-human-rights-abuses-in-mental-health-care).
The original excerpt and exact locator appear in the evidence report and references.

After independent source and procedure review, pin the new mapping with
`checkpoint.digest([source.model_dump(mode="json", exclude_defaults=True), passage.id, passage.locator, passage.excerpt, role, action])`.
A matching hash establishes consistency with the local snapshot only. No automatic check
establishes that a website is current. Review dates and recheck sources with the service owner.
Run preflight and the test suite after changes. Do not add fictional policies to close local gaps.
