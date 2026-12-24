# Independent SOP review and reply quality

## Compare one SOP across reviewers

Open a new fictional consultation, then use **Export reports → Independent SOP audit → Audit JSON · No scores**.
Choose all 12 chapters if both reviewers can read the entire file. Otherwise give
each reviewer the same twelve chapter files in separate conversations. Keep the
scorecard, run log and first review private until every reviewer has finished.

The v2 export includes the chapter plan, dependencies, assigned passages, accepted
retrieval queries, match IDs and the sentence length limit. The primary procedure
and its international alternative have different IDs. Compare the primary ID
with the assigned passage. Find its locator in the passages table. A direct
lookup uses the assigned ID as the query.

Ask each reviewer to follow the JSON instructions and return points with a
section, field, supporting words and a reason for every deduction. Check the
chapter IDs and end marker first. Leave professional-only and private-record
checks pending. A single chapter cannot establish cross-chapter consistency.
Never treat a fictional register as approval for patient care.

Compare the same chapter and criterion pairs across reviewers. Report the
number scored, missing checks and exact matches alongside the weighted score.
An average across chapter scores can misrepresent the category weights.
High agreement on a clean draft is weak evidence of error detection. Also test
known defects and report which ones caused mandatory failures.

Clinical audit 1.4 checks accepted queries against the section plan or its
approved passage ID. It checks that the recorded reason matches the review
decision and that policy follow-up matches the register. An altered acceptance
trace needs a fresh review. Automatic citation repair cannot reconstruct it.
Previous runs retain their original results. Generate a new consultation for
the updated export.

## Groq reply quality comparison

On 24 December 2026 each model ran once on the same bundled fictional stress case
with the Psychologist role and Sample organisation profile. Both models received the
same fixed case cues and evidence. Each model was pinned for writing and for the
separate review request. Both runs requested the full evidence batch.

| Measure | GPT-OSS 20B | GPT-OSS 120B |
|---|---:|---:|
| First draft out of 100 | 93.59 | 89.10 |
| Retained reply out of 100 | 100 | 100 |
| Automated criteria scored | 13 of 15 | 13 of 15 |
| Repairs | 2 | 5 |
| HTTP calls | 5 | 9 |
| Input tokens | 4,114 | 8,471 |
| Output tokens | 1,007 | 3,162 |
| Total tokens | 5,121 | 11,633 |
| Elapsed seconds including waits | 4.97 | 52.30 |

## Which scores changed

| Criterion out of 10 | 20B first | 120B first | Both retained |
|---|---:|---:|---:|
| AI02 Relevance | 5 | 5 | 10 |
| AI03 Context understanding | 10 | 7.5 | 10 |
| AI05 Evidence grounding | 6.67 | 3.33 | 10 |

The other ten automated criteria scored 10 on both first and retained drafts.
AI01 factual accuracy and AI08 empathy and sensitivity remain pending. A score
of 100 means all measured criteria received full points. Both reports block publication.

The 20B writer revised only the third suggestion twice. Those requests used
484 and 508 tokens. The final review checked the entire merged answer.
The 120B writer needed broader revisions. Its fourth attempt scored 100 locally
but the reviewer found unsupported wording. Only the sixth attempt passed.
A 44-second quota wait accounts for most of the 120B elapsed time.

This is one example with a same-model second pass. It does not establish clinical
accuracy, a general model ranking or a percentage saving against an earlier version.
After this comparison the retry instructions were further varied for late attempts.
Future runs may differ.

## Local recheck with both evidence models

On 24 December 2026 the hybrid verifier rescored three previously retained
answers to the same fictional stress and sleep question. Each came from a saved
Psychologist consultation under the sample profile. This used the stored reply,
the current pinned evidence and the same automatic criteria. No new hosted
generation or reviewer request was made.

| Saved writer | Automated reply score | Suggestions with high NLI entailment | Other suggestions matching the source rules |
|---|---:|---:|---:|
| GPT-OSS 20B | 100/100 | 0 | 3 |
| GPT-OSS 120B | 100/100 | 1 | 2 |
| Qwen 27B | 100/100 | 0 | 3 |

These were already retained drafts. Their scores cannot show first-attempt
success, the effect of the repair loop or which model performs best. Factual
accuracy and empathy still require human judgement.

Run **python -m evaluation.verify_claims --local-models required** for the
reproducible synthetic test. The hybrid decisions matched 11 of 11 examples
for WHO-PFA-14. At the configured cutoffs, NLI alone left 7 examples uncertain.
For instance, “It is entirely up to you what you share” had cosine similarity
0.3304 and a neutral probability near 0.989. The rule recognised the person's
choice. A live consultation still needs a separate review of the entire answer.
This small set tests a known failure mode and cannot establish clinical accuracy.

The cached MiniLM revision was 1110a243fdf4706b3f48f1d95db1a4f5529b4d41
and the DeBERTa revision was 6c749ce3425cd33b46d187e45b92bbf96ee12ec7.

## Reproduce the comparison

These PowerShell commands use Groq quota. Separate output directories isolate the
two caches. Choose unused paths for a cold run.

```powershell
python -m sop_pipeline --provider groq --model openai/gpt-oss-20b --consultation stress --profile sample --output outputs/check-20b
python -m sop_pipeline --provider groq --model openai/gpt-oss-120b --consultation stress --profile sample --output outputs/check-120b
```

Inspect `wording_review.attempts`, `audit.scorecard.response` and `api_usage` in each
`review_summary.json`. The rubric fingerprint for these two observations was
`18103188b04df4b395fc9cf602d9d6422928e9f064bc0d932b5d96350e3024c0`.
