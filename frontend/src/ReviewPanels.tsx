import { useRef, useState } from 'react'
import { ParameterComparison } from './ParameterComparison'
import type { PolicyWorkflow } from './api'
import { CasePlan, DiagnosticAudit, Difference, PolicyResult, ServiceVerification } from './Improvement'
import { RepairHistory } from './RepairHistory'
import {
  ArrowRight,
  ExternalLink,
  FileCheck,
  FileText,
  Download,
  FileJson,
  ChevronRight,
  CheckCircle2,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ScorecardPanel } from './Scorecard'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Alert, Blank, Label, Picker, Pill, Filter, options } from './shared'
import { points, providerNames, selectedPolicy, simulated, title, type Audit, type Report, type Section, type Chapter, type Navigate, type PolicyDraft, type ChapterResponse } from './api'

const routeNames = {
  recovered: 'Topic recovered on second pass',
  local: 'Local routing',
  groq: 'Groq routing',
  fallback: 'Local fallback',
  clarify: 'Clarification needed',
}

function PolicyDetails({ draft }: { draft: PolicyDraft }) {
  return (
    <details>
      <summary>{draft.id} · {draft.title} · Draft policy</summary>
      <div className="space-y-3 pt-2">
        <p className="font-medium text-amber-800">For review only · No local approval</p>
        <p>{draft.proposal}</p>
        <p><b>Proposed owner</b> · {draft.owner}</p>
        <p><b>Evidence needed</b> · {draft.evidence}</p>
        <p><b>Verification exercise</b> · {draft.test}</p>
        <small>Related checks · {draft.checks.join(' · ')}</small>
      </div>
    </details>
  )
}

function evidenceHold(wording: Report['wording_review']) {
  if (wording?.status !== 'withheld') return null
  const attempts = wording.attempts
  const last = attempts.at(-1)
  if (!last?.issues.includes('reply:AI05')) return null
  const fields = Object.keys(last.uncited_claims ?? {})
  if (fields.length) return 'Unverified statement in ' + fields.join(', ') + ' on the last attempt.'
  const index = last.weak_suggestion
  const repeated = attempts.length > 1 && attempts.every(a =>
    a.weak_suggestion === index && a.issues.includes('reply:AI05'))
  const subject = index == null ? 'The reply' : 'Suggestion ' + (index + 1)
  const source = last.weak_citation ? ' against ' + last.weak_citation : ''
  const when = repeated ? ' on all ' + attempts.length + ' attempts' : ' on the last attempt'
  const best = attempts.find(a => a.number === wording.cycle?.best_attempt)
  const missingReviewer = best?.review_unavailable === 'distinct_model_required'
    ? ' Attempt ' + best.number + ' needed a second model to check uncertain wording, but none was available for that attempt.'
    : ''
  return subject + ' failed the evidence check' + source + when + '.' + missingReviewer
}

function ResponseMetric({ audit, wording }: { audit: Audit; wording?: Report['wording_review'] }) {
  const reply = audit.scorecard?.response
  if (reply?.score == null && wording?.status === 'withheld' && audit.parameter_scores?.response_source === 'unavailable') {
    const best = wording.cycle?.best_score
    return (
      <div>
        Reply quality
        <strong>Withheld</strong>
        <small className="text-amber-800">
          {best != null ? 'Best rejected draft · ' + points(best, 2) + '/100' : 'No draft passed verification'}
        </small>
      </div>
    )
  }
  if (reply) return (
    <div>
      {reply.source === 'llm' ? 'LLM reply quality' : reply.source === 'controlled' ? 'Template reply quality' : 'Reply quality'}
      <strong>{reply.score == null ? '—' : <>{points(reply.score, 2)} <small>/ 100</small></>}</strong>
      <small className={reply.critical_failures.length || reply.target_met === false ? 'text-red-700' : ''}>
        {reply.score == null ? 'No verified reply to score' :
          (reply.critical_failures.length || reply.target_met === false ? 'Held · ' : 'Provisional · ') + reply.scored + ' of 15 scored · ' + reply.pending + ' pending'}
      </small>
    </div>
  )
  if (audit.parameter_scores?.response_source === 'unavailable')
    return <div>Response checks<strong>—</strong><small>No retained reply to score</small></div>
  const target = audit.response_target
  if (!target) return (
    <div>
      Response score
      <strong>{points(audit.response_score?.score, 2)} <small>/ 10</small></strong>
      <small>{audit.response_score?.pending} pending</small>
    </div>
  )
  return (
    <div>
      Response checks
      <strong>{points(target.score ?? undefined, 2)} <small>/ 100</small></strong>
      <small className={target.target_met ? 'text-teal-700' : 'text-amber-800'}>
        Target &gt; {target.goal_above} · {target.target_met ? 'Met' : 'Held'} · {target.pending} pending
      </small>
    </div>
  )
}

function CaseMetric({ audit }: { audit: Audit }) {
  const c = audit.context
  if (!c) return null
  if (c.score == null && audit.parameter_scores?.response_source === 'unavailable')
    return <div>Case SOP<strong>Unscored</strong><small>Requires a verified reply</small></div>
  return (
    <div>
      Case SOP
      <strong>{points(c.score ?? undefined, 2)} <small>/ 100</small></strong>
      <small className={c.target_met ? 'text-teal-700' : 'text-amber-800'}>
        Target &gt; {c.goal_above} · {c.target_met ? 'Met' : 'Held'} · {c.chapters.length} chapters
      </small>
    </div>
  )
}

function ProcedureSteps({ workflow }: { workflow: PolicyWorkflow }) {
  return (
    <div className="space-y-3">
      <p>{workflow.when}</p>
      <ol className="list-decimal space-y-2 pl-5 marker:font-semibold marker:text-teal-700">
        {workflow.steps.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <div className="rounded-lg bg-slate-50 p-3 space-y-2 text-sm">
        <p><b>If the plan changes</b> · {workflow.exception}</p>
        <p><b>Record</b> · {workflow.record}</p>
        <p><b>Completion check</b> · {workflow.complete_when}</p>
      </div>
    </div>
  )
}

function ClinicianProcedures({ data }: { data: Report }) {
  const guidance = data.audit?.policy_guidance
  if (!data.current || !guidance?.matches.length) return null
  return (
    <section className="space-y-3 border-t pt-5">
      <h3>Procedures for the clinician</h3>
      <p className="hint">Matched to this question for professional review. These instructions are separate from the suggested reply.</p>
      {guidance.matches.map((item, index) => {
        const flow = guidance.workflows[item.topic]
        if (item.scope === 'unavailable') {
          return <Alert key={item.id}>{item.reason} · No verified procedure. Refer to the policy owner.</Alert>
        }
        const scope = item.scope === 'international' ? 'International guidance only'
          : simulated(item.scope) ? 'Fictional exercise' : 'Verified local clause'
        return (
          <details key={item.id} open={index === 0} className="rounded-xl border p-4">
            <summary className="cursor-pointer text-teal-800">
              <b>{item.reason}</b>
              <span className="mt-1 block text-sm font-normal">{item.topic.replace('/', ' · ')} · {scope}</span>
            </summary>
            <div className="mt-3 space-y-3 text-sm">
              {item.scope === 'international' && <p className="hint">Confirm the local procedure with the service owner.</p>}
              <b className="block">{item.role}</b>
              {flow ? <ProcedureSteps workflow={flow} /> : <p>{item.action}</p>}
              <small className="block break-words">{item.citation} · {item.locator}{item.version && ' · v' + item.version}</small>
            </div>
          </details>
        )
      })}
    </section>
  )
}

function SectionCard({ heading, row, guidance, policy, workflow }: {
  heading: string
  row: Section
  guidance?: Section
  policy?: PolicyDraft
  workflow?: PolicyWorkflow
}) {
  const p = row.passage
  return (
    <article className="step">
      <div className="split">
        <h3>{heading}</h3>
        <Pill state={guidance && !p ? 'pending' : row.status} />
      </div>
      {guidance?.passage && (
        <>
          <div className="rounded-xl bg-teal-50 p-4 space-y-2">
            <b className="text-teal-800">International guidance</b>
            <p>{guidance.question}</p>
            <p>
              <b>{guidance.passage.procedure.role}. </b>
              {guidance.passage.procedure.action}
            </p>
            <details>
              <summary>{guidance.passage.id} · {guidance.passage.locator}</summary>
              <blockquote>{guidance.passage.excerpt}</blockquote>
              <small>Checked against the source register. Requires professional review.</small>
            </details>
          </div>
          <h4>{p ? (/^(SIM|SAMPLE)-/.test(p.id) ? 'Fictional exercise policy' : 'Local policy') : 'Local policy required'}</h4>
        </>
      )}
      <p>{row.question}</p>
      {row.staff_response && <blockquote>{row.staff_response}</blockquote>}
      {p ? (
        <>
          <b>{p.procedure.role}</b>
          {workflow ? <ProcedureSteps workflow={workflow} /> : <p>{p.procedure.action}</p>}
          <details>
            <summary>
              {p.id} · {p.locator}
            </summary>
            <blockquote>{p.excerpt}</blockquote>
          </details>
        </>
      ) : (
        <Alert>
          {row.follow_up?.join(' ') ||
            'A reviewer needs to confirm this item against an approved source.'}
        </Alert>
      )}
      {policy && <PolicyDetails draft={policy} />}
    </article>
  )
}

export function Draft({
  data,
  go,
  resume,
}: {
  data: Report
  go: Navigate
  resume?: (id: string) => void
}) {
  const c = data.consultation
  const context = c?.request_context
  const gaps = data.unresolved_claims
  const audit = data.audit
  const policy = selectedPolicy(audit)
  const chapters = data.chapters
  const first = chapters?.find((ch) => ch.chapter_id === c?.routing?.chapter)
  const wording = data.wording_review
  const gap = data.current ? data.reply_evidence_gap : undefined
  const hold = data.current ? evidenceHold(wording) : null
  const provider = providerNames[data.provider] ?? 'Archived provider'
  const audienceMismatch = wording?.status === 'withheld' && wording.attempts.length > 0 &&
    wording.attempts.every((attempt) => attempt.issues.length > 0 &&
      attempt.issues.every((code) => ['wrong_audience', 'wrong_role', 'wrong_intent'].includes(code)))
  const audienceMessage = audienceMismatch && wording
    ? `The audience check rejected ${wording.attempts.length} draft${wording.attempts.length === 1 ? '' : 's'}. ` +
      (context?.intent === 'personal support'
        ? 'The reply needs to speak directly to the person asking for support.'
        : 'The reply needs to address the intended reader and their role.')
    : null
  const limited = chapters?.some((ch) =>
    Object.values(ch.sections).some((s) =>
      ['provider_timeout', 'provider_unavailable', 'rate_limited'].includes(s.failure_code || ''),
    ),
  )
  return (
    <>
      {data.safety_notice && <Alert tone="red">{data.safety_notice}</Alert>}
      {data.rate_limited_model && data.model && (
        <Alert tone="blue">
          {data.rate_limited_model} had limited capacity. {provider} switched to {data.model} for this run.
        </Alert>
      )}
      {wording?.status === 'rate_limited' ? (
        <Alert>
          {data.rate_limited_model
            ? 'The backup also reached its limit.'
            : provider + ' reached its rate limit.'}{' '}
          Completed work is saved.{' '}
          {wording.retry_after
            ? provider + ' requested a wait of ' + wording.retry_after + ' seconds when this report was saved.'
            : 'Try again later.'}
        </Alert>
      ) : (
        (limited || wording?.status === 'provider_unavailable') && (
          <Alert>
            The provider could not complete all requests. Check the open sections before using this
            draft.
          </Alert>
        )
      )}
      {data.resume_job && (
        <div className="panel form-card">
          <h2>{audienceMismatch ? 'Retry the wording' : 'Continue this consultation'}</h2>
          <p>{audienceMessage ?? 'The pipeline will recheck the saved work and continue from the interrupted step.'}</p>
          {audienceMismatch && <p className="hint">Retry uses {provider} quota. The pipeline reuses verified evidence and checks the new reply before showing it.</p>}
          <Button className="self-start" disabled={!resume} onClick={() => resume?.(data.resume_job!)}>
            {audienceMismatch ? 'Retry wording with ' + provider : 'Resume saved work'} <ArrowRight />
          </Button>
        </div>
      )}
      {data.review_decision && <Alert>{data.review_decision}</Alert>}
      {data.training_policy && <Alert>This exercise includes fictional training policies.</Alert>}
      {c ? (
        <div className="case-form">
          <div className="panel form-card">
            <h2>
              Consultation draft <Pill state={audit?.approval || 'draft'} />
            </h2>
            <div>
              <Label>Case description</Label>
              <p>{c.text}</p>
            </div>
            {c.concerns.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {c.concerns.map((n) => (
                  <span key={n} className="tag">
                    {n}
                  </span>
                ))}
              </div>
            )}
            {data.current && c.routing && first && (
              <div className="flex flex-col items-start gap-1">
                <small>{routeNames[c.routing.method] ?? 'Archived routing'} · {c.routing.topic}</small>
                <button className="link" onClick={() => go('sop', data.run_id)}>
                  Start with {first.chapter_id} · {first.chapter.title} <ArrowRight />
                </button>
              </div>
            )}
            {context && data.current && (
              <div className="rounded-xl bg-slate-50 px-4 py-3 text-sm">
                <b>{title(context.intent)}</b>
                <p className="hint">
                  For {context.audience === 'individual' ? 'the person asking' : 'the ' + context.audience}
                  {context.audience === 'group'
                    ? context.recipient !== 'group' && ' · ' + title(context.recipient)
                    : context.recipient !== 'self' && ' · Supporting ' + context.recipient +
                      (context.scope === 'group' ? ' as a group' : '')}
                  {context.setting !== 'general' && ' · ' + title(context.setting)}
                </p>
              </div>
            )}
            <div>
              <h3 className="mb-2">{context?.intent === 'professional guidance' || context?.intent === 'group support'
                ? 'Suggested approach' : 'Suggested wording'}</h3>
              {data.visible && data.response ? (
                <div className="space-y-3">
                  <blockquote>{data.response.opening}</blockquote>
                  {data.response.suggestions.map((s) => (
                    <div key={s.citation}>
                      <p>{s.text}</p>
                      <small className="font-medium text-teal-700">{s.citation}</small>
                    </div>
                  ))}
                  {wording && (
                    <p className="hint">
                      {wording.status === 'checked'
                        ? provider + ' draft · Automated checks complete'
                        : 'Controlled wording'}
                      {' · '}Professional review required
                    </p>
                  )}
                </div>
              ) : gap && hold ? (
                <div className="rounded-xl border border-slate-200 p-4 space-y-2">
                  <b>Source to check · {gap.chapter} · {gap.citation}</b>
                  <p className="text-sm">The reply was withheld. Check the action and its limits against this passage.</p>
                  <blockquote>“{gap.excerpt}”</blockquote>
                  <small>{gap.title} · {gap.locator}</small>
                </div>
              ) : (
                <Alert>
                  {!data.current ? 'This archived draft needs a new review before its wording can be shown.' :
                  audienceMessage ? (data.resume_job ? 'No reply passed the audience check. Use Retry wording above.' : audienceMessage) :
                  limited ||
                  wording?.status === 'rate_limited' ||
                  wording?.status === 'provider_unavailable'
                    ? 'The provider interrupted the review. Suggested wording stays private until verification finishes.'
                    : c.routing?.method === 'clarify' && audit?.policy_guidance?.matches.length
                      ? 'A staff procedure matched this question. See Procedures for the clinician below. No patient reply was verified.'
                    : c.routing?.method === 'clarify'
                      ? 'No supported topic matched after two passes. Edit the case and describe the specific concern or support requested.'
                      : 'Wording withheld. Clarify the concern or review failed checks before suggesting a next step.'}
                </Alert>
              )}
            </div>
            {data.current && !c.urgent && (c.routing?.method !== 'clarify' || !audit?.policy_guidance?.matches.length) && (
              <div>
                <h3>{context?.intent === 'professional guidance' ? 'Questions for the professional' : 'Questions to explore'}</h3>
                <ol>
                  {(data.response?.questions ?? c.questions).map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ol>
                <p className="hint">{c.focus}</p>
              </div>
            )}
            <ClinicianProcedures data={data} />
            <button className="link" onClick={() => go('evidence', data.run_id)}>
              Review sources <ArrowRight />
            </button>
          </div>
          <div className="stack">
            {audit?.response_target && (
              <div className="panel form-card">
                <h2>This response</h2>
                <div className="quality-metrics !grid-cols-1">
                  <ResponseMetric audit={audit} wording={data.current ? wording : undefined} />
                  <CaseMetric audit={audit} />
                </div>
                {hold && <Alert>{hold}</Alert>}
                <p className="hint">
                  {!audit.scorecard && audit.parameter_scores?.response_source !== 'unavailable' &&
                    <>{audit.response_target.scored} of 20 checks scored. This measures the draft only.</>}
                  {audit.approval !== 'attested' && ' Professional review is still required.'}
                </p>
                {audit.parameter_scores?.response_source === 'unavailable' ? (
                  <button className="link" onClick={() => go('repairs', data.run_id)}>View wording attempts <ArrowRight /></button>
                ) : !audit.response_target.target_met && (
                  <Alert>
                    {audit.scorecard?.response.critical_failures.map(id => audit.scorecard!.response.parameters[id].name).join(' · ') ||
                      audit.response_checks.filter((c) => audit.response_target?.failed.includes(c.id))
                      .map((c) => c.name).join(' · ') || 'Review the evidence and verification findings.'}
                  </Alert>
                )}
              </div>
            )}
            <div className="panel form-card">
              <h2>{audit?.international ? '12-chapter manual' : 'Document quality'}</h2>
              <div className="split">
                <span>{policy.label}</span>
                <b>{points(policy.score ?? undefined, 2)} / 100</b>
              </div>
              {!audit?.response_target && <div className="split">
                <span>Response checks</span>
                <b>{points(audit?.response_score?.score, 2)} / 10</b>
              </div>}
              <div className="split">
                <span>Open sections</span>
                <b>{gaps.length}</b>
              </div>
              <Button onClick={() => go('quality', data.run_id)}>
                View quality audit
                <ArrowRight />
              </Button>
              {data.action_review && (
                <button className="link" onClick={() => go('repairs', data.run_id)}>
                  See repairs and open actions <ArrowRight />
                </button>
              )}
            </div>
            <div className="panel form-card">
              <h2>Local policy review</h2>
              {audit?.service && (
                <p>{Object.keys(audit.service.verified).length} of 15 clauses matched the {simulated(audit.service.profile) ? 'fictional ' : ''}register. {audit.service.open} open.</p>
              )}
              {data.chapters
                .filter((ch) => (audit?.context?.chapters ?? c.related).includes(ch.chapter_id))
                .flatMap((ch) =>
                  Object.values(ch.sections).filter((s) => !s.passage).flatMap(
                    (s) =>
                      s.follow_up?.map((t) => (
                        <div key={t}>
                          <small>{ch.chapter_id}</small>
                          <p>{t}</p>
                        </div>
                      )) || [],
                  ),
                )}
              <button className="link" onClick={() => go('sop', data.run_id)}>
                Read 12 chapters <ArrowRight />
              </button>
            </div>
          </div>
        </div>
      ) : (
        <section className="panel form-card">
          <div className="split">
            <h2>{data.chapter?.title || data.title || title(data.case)}</h2>
            <Pill state={data.status} />
          </div>
          <p>
            {gaps.length} open {gaps.length === 1 ? 'item' : 'items'} · {data.retry_count}{' '}
            {data.retry_count === 1 ? 'retry' : 'retries'}
          </p>
          {Object.entries(data.sections || {}).map(([key, s]) => (
            <SectionCard key={key} heading={key} row={s} />
          ))}
          <div className="row">
            {chapters && <Button onClick={() => go('sop', data.run_id)}>View manual</Button>}
            <Button variant="outline" onClick={() => go('evidence', data.run_id)}>
              Inspect evidence
            </Button>
          </div>
        </section>
      )}
    </>
  )
}

const guideFallback: Record<string, string> = {
  protected: 'This question uses fixed guidance.',
  provider_unavailable: 'The model was unavailable.',
  rate_limit: 'The provider reached its rate limit.',
  invalid_draft: 'The draft did not pass format, length or safety checks.',
  missing_fields: 'The writer omitted a required section.',
  point_count: 'A section needs three to six points.',
  point_length: 'A point fell outside the four to thirty-eight word range.',
  point_format: 'One of the points contained formatting or restricted characters.',
  word_count: 'The draft was outside the 251–380 word range.',
  duplicate_points: 'Several points repeated the same idea.',
  unsafe_or_assumed: 'The draft contained a safety concern or an unverified assumption.',
  accepted: 'Retained after review.',
  off_topic: 'The draft missed the focus of the question.',
  review_failed: 'The reviewer could not confirm this chapter.',
  invalid_review: 'The saved draft did not pass the current checks.',
  reply_unavailable: 'The consultation could not be verified.',
}

function ReadingGuide({ guide, question }: { guide: ChapterResponse; question?: string }) {
  if (guide.status === 'withheld') {
    return <Alert>Guide withheld. Verify this chapter and its evidence first.</Alert>
  }
  const sections = [
    ['case', 'For this question'],
    ['purpose', 'Why this matters'],
    ['example', 'Fictional example'],
    ['review', 'What to check locally'],
  ] as const
  return (
    <article className="reading-guide" aria-label="Plain-language guide">
      <div className="split wrap">
        <h3>Plain-language guide</h3>
        <small>{guide.origin === 'llm' ? 'AI draft · ' + guide.writer
          : guide.origin === 'fallback' ? 'Local fallback' : 'Local guide'} · {guide.word_count} words</small>
      </div>
      {question && <div className="guide-question"><strong>Original question</strong><p>{question}</p></div>}
      {guide.origin === 'fallback' && <p className="hint">
        {guideFallback[guide.fallback_reason ?? ''] ?? 'The draft could not be verified.'} Showing the checked local guide.
      </p>}
      {sections.map(([key, heading]) => (
        <section key={key} className={key === 'example' ? 'example' : undefined}>
          <h4>{heading}</h4>
          {key === 'case' && guide.case_lead && <p className="guide-lead">{guide.case_lead}</p>}
          <ul>
            {(guide.points?.[key] ?? [guide.paragraphs[key]]).map((point, i) =>
              <li key={i}>{point}</li>)}
          </ul>
        </section>
      ))}
      {guide.origin === 'llm' && <small>Automated review by {guide.reviewer} · Professional review required</small>}
      <small>Related procedures below · {guide.citations.join(' · ')}</small>
    </article>
  )
}

export function Manual({ data }: { data: Report }) {
  const policyChapters = data.current
    ? data.audit?.policy_guidance?.matches.map((item) => item.topic.split('/')[0]) ?? []
    : []
  const [selected, select] = useState(data.current ? data.consultation?.routing?.chapter ?? policyChapters[0] : null)
  const [related, toggle] = useState(false)
  const reader = useRef<HTMLDivElement>(null)
  const chapters = data.chapters || []
  const caseChapters = data.audit?.context?.chapters.length ? data.audit.context.chapters : data.consultation?.related
  const rows = chapters.filter((ch) => !related || caseChapters?.includes(ch.chapter_id) || policyChapters.includes(ch.chapter_id))
  const ch = rows.find((item) => item.chapter_id === selected) || rows[0]
  if (!ch) return <Blank>This run has no manual.</Blank>
  const pos = rows.indexOf(ch)
  function openChapter(id: string) {
    select(id)
    reader.current?.scrollIntoView({ block: 'start' })
  }
  const link = data.audit?.verified_steps?.[ch.chapter_id]
  const guide = data.audit?.international?.chapter_responses?.[ch.chapter_id]
  const guides = Object.values(data.audit?.international?.chapter_responses ?? {})
  const written = guides.filter(g => g.status === 'ready' && g.origin === 'llm').length
  const fallback = guides.filter(g => g.status === 'ready' && g.origin === 'fallback').length
  const withheld = guides.filter(g => g.status === 'withheld').length
  const policy = selectedPolicy(data.audit)
  return (
    <>
      {data.safety_notice && <Alert tone="red">{data.safety_notice}</Alert>}
      {data.training_policy && <Alert>Fictional policy included for training only.</Alert>}
      <div className="manual">
        <div className="panel list-nav">
          <h3>Chapters ({rows.length})</h3>
          {data.current && (written + fallback > 0) && (
            <p className="hint mb-3">
              Full manual · {written} AI {written === 1 ? 'draft' : 'drafts'} · {fallback} local
              {withheld > 0 && ' · ' + withheld + ' withheld'}
            </p>
          )}
          {data.consultation && data.audit?.context?.score !== null && (
            <label className="switch-row">
              <Switch
                checked={related}
                onCheckedChange={toggle}
              />
              Related to case
            </label>
          )}
          {rows.map((item) => (
            <button key={item.chapter_id} aria-current={item === ch} onClick={() => openChapter(item.chapter_id)}>
              <small>{item.chapter_id.slice(-2)}</small>
              {item.chapter.title}
            </button>
          ))}
        </div>
        <div ref={reader} className="panel form-card scroll-mt-4">
          <div className="split">
            <span className="tag">{ch.chapter_id}</span>
            {policy.scope?.chapter_scores && (
              <b className="text-sm">{policy.label} · {points(policy.scope.chapter_scores[ch.chapter_id], 2)} / 100</b>
            )}
          </div>
          <h2>{ch.chapter.title}</h2>
          <p>{ch.scenario.description}</p>
          {data.current && guide && <ReadingGuide guide={guide} question={data.consultation?.text} />}
          {data.current && !!data.guide_history?.[ch.chapter_id]?.length && (
            <details className="rounded-xl border p-4 text-sm">
              <summary>Writing attempts · {data.guide_history[ch.chapter_id].length}</summary>
              {data.guide_history[ch.chapter_id].map(item => (
                <p key={item.attempt} className="mt-2">
                  <b>Attempt {item.attempt}</b> · {item.words} words · {guideFallback[item.result] ?? title(item.result)}
                  {item.repeated && ' Similar points · ' + item.repeated.join(' and ')}
                  {item.review_issue && item.review_issue !== 'none' && ' · ' + title(item.review_issue)}
                </p>
              ))}
            </details>
          )}
          {ch.review_prompt && (
            <Alert tone="blue">
              <b>Review question · {ch.review_prompt.owner}</b>
              <p>{ch.review_prompt.question}</p>
            </Alert>
          )}
          {link && (
            <Alert tone="teal">
              <b>
                {link.label} · {link.origin}
              </b>
              <p>{link.action}</p>
              {link.citation}
            </Alert>
          )}
          {Object.entries(ch.sections).map(([key, s]) => {
            const topic = ch.chapter_id + '/' + key
            const step = data.current && data.audit?.international?.verified_topics.includes(topic)
              ? data.international_guidance?.[topic] : undefined
            return <SectionCard key={key} heading={key} row={s} guidance={step}
              workflow={data.current ? data.audit?.policy_guidance?.workflows[topic] : undefined}
              policy={data.audit?.policy_drafts?.[topic]} />
          })}
          <div className="split">
            <Button variant="outline" disabled={!pos} onClick={() => openChapter(rows[pos - 1].chapter_id)}>
              Previous
            </Button>
            <Button disabled={pos >= rows.length - 1} onClick={() => openChapter(rows[pos + 1].chapter_id)}>
              Next chapter <ChevronRight />
            </Button>
          </div>
        </div>
      </div>
    </>
  )
}

export function Quality({ audit: a, visible, wording, trySample }: {
  audit: Audit
  visible?: boolean
  wording?: Report['wording_review']
  trySample?: () => void
}) {
  const policy = selectedPolicy(a)
  const comparisons = a.parameter_scores?.response_parameters.AI01?.expected_score != null
    ? a.parameter_scores : undefined
  const active = a.profile_score
  const quality = a.international?.guide_quality
  const hold = evidenceHold(wording)
  const retained = wording?.attempts.find(attempt => attempt.number === wording.cycle?.retained_attempt)
  const reviewed = a.scorecard?.response.evidence_checks?.filter(check =>
    check.supported && check.decision === 'independently_reviewed')
  const [filter, set] = useState('all'),
    [query, search] = useState(''),
    [cat, category] = useState('all')
  const canInspectCase = a.context?.score != null && !!a.international
  const [scope, setScope] = useState('profile')
  const caseView = scope === 'case' && canInspectCase
  const view = caseView && a.international ? a.international : policy.scope ?? a
  const viewTitle = caseView ? 'Case SOP' : policy.label
  const details = (view.details || []).filter((row) => !caseView || a.context?.chapters.includes(row.chapter))
  const checks = caseView && a.context ? a.context.checks : view.checks
  const total = new Set(details.map((d) => d.id)).size
  const rows = details.filter(
    (d) =>
      (cat === 'all' || cat === d.category) &&
      (filter === 'all' ||
        (filter === 'pending'
          ? d.points === null
          : filter === 'passed'
            ? d.points === 4
            : d.points !== null && d.points < 4)) &&
      [d.id, d.name, d.chapter, d.action, d.owner, a.extended?.catalog[d.id]?.pass_condition]
        .join(' ').toLowerCase().includes(query.toLowerCase()),
  )
  return (
    <>
      <Alert>
        {simulated(a.service?.profile) && <>{active?.issuer ?? policy.label} · Fictional policies. </>}
        Publication {a.publication}. Scores evaluate the draft only. They do not measure a person’s
        mental health or risk.
      </Alert>
      <div className="panel form-card">
        <div className={a.international ? 'quality-metrics dual-scores' : 'quality-metrics'}>
          {a.response_checks && <ResponseMetric audit={a} wording={wording} />}
          {a.context && <CaseMetric audit={a} />}
          <div>
            {policy.label}
            <strong>{points(policy.score ?? undefined, 2)} <small>/ 100</small></strong>
            <PolicyResult profile={active} />
          </div>
          {a.response_checks && (
            <div>
              Professional review
              <div className="mt-3">
                <Pill state={a.approval} />
              </div>
            </div>
          )}
        </div>
        {visible && retained?.reviewer && retained.writer && retained.writer !== retained.reviewer && !!reviewed?.length && (
          <p className="hint">
            <b>Independent evidence check</b> · {retained.writer} wrote the reply. {retained.reviewer} verified{' '}
            {reviewed.map(check => 'suggestion ' + check.suggestion + (check.citation ? ' (' + check.citation + ')' : '')).join(', ')}.
          </p>
        )}
        {quality && (
          <details className="rounded-xl border bg-slate-50 p-4 text-sm">
            <summary className="font-semibold">
              Chapter writing · {quality.local === quality.total
                ? quality.total + ' local guides'
                : `${quality.llm} of ${quality.total} AI drafts retained · ${quality.fallback} fallbacks · ${quality.local} local · ${quality.withheld} withheld`}
            </summary>
            <p className="hint my-3">The service score measures procedures and policies. A fallback earns no credit for the writer. Open a chapter in the SOP viewer to inspect its attempts.</p>
            <table className="w-full text-left">
              <thead><tr><th>Chapter</th><th>Text shown</th><th>Words</th><th>Review finding</th></tr></thead>
              <tbody>{Object.entries(quality.chapters).map(([id, g]) => (
                <tr key={id} className="border-t">
                  <td className="py-2">{id}</td><td>{g.origin === 'llm' ? 'AI draft' : title(g.origin)}</td>
                  <td>{g.words ?? '—'}</td><td>{g.reason ? guideFallback[g.reason] ?? title(g.reason) : '—'}</td>
                </tr>
              ))}</tbody>
            </table>
          </details>
        )}
        {a.international && !a.service && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-4 text-sm">
            <div className="min-w-48 flex-1">
              <b>Local policies still need verification</b>
              <p className="hint mt-1">
                This run used international guidance only. All {a.international.local_questions} local policy
                decisions remain open. Publication requires {a.threshold}/100 and professional approval.
              </p>
            </div>
            {trySample && <Button variant="outline" onClick={trySample}>Open case with sample policies</Button>}
          </div>
        )}
        {hold && a.context?.score == null ? (
          <Alert>
            <b>Why verification stopped</b>
            <p>{hold} The manual score measures policy coverage.
              The case plan needs a reply that passes the evidence checks.</p>
          </Alert>
        ) : a.context && <CasePlan audit={a.context} showActions={!!visible} />}
        {canInspectCase && (
          <div className="split">
            <Label>Inspect scores and checks</Label>
            <Picker label="Inspect scores and checks" value={scope} onChange={value => {
              setScope(value)
              category('all')
            }}
              options={[['case', 'Case SOP'], ['profile', policy.label]]} />
          </div>
        )}
        <details open>
          <summary>Scoring categories{a.international && ' · ' + viewTitle}</summary>
          <div className="bars">
            {checks.map((c) => (
              <div key={c.name}>
                <div className="split">
                  <span>{c.name}</span>
                  <b>
                    {c.earned} / {c.weight}
                  </b>
                </div>
                <progress value={c.earned} max={c.weight} />
                {!!c.pending && <small>{c.pending} pending</small>}
              </div>
            ))}
          </div>
        </details>
        <details>
          <summary>Publication findings · Service audit</summary>
          <ul>
            {(a.critical_failures || a.checks.flatMap((r) => r.failures)).map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </details>
      </div>
      {a.scorecard && <ScorecardPanel card={a.scorecard} models={a.local_models} />}
      {!!total && (
        <details className="panel" open={!a.scorecard}>
          <summary>Technical checks and repair details</summary>
          {a.scorecard && <p className="hint my-3">The original guard IDs below control repairs and publication. They use a separate numbering system from reply quality.</p>}
        <Tabs defaultValue={comparisons ? 'compare' : 'sop'} className="panel overflow-hidden py-5">
          <TabsList className="mx-5 max-w-[calc(100%-2.5rem)] flex-wrap !h-auto">
            {comparisons && <TabsTrigger value="compare">Score comparison</TabsTrigger>}
            <TabsTrigger value="sop">{total} SOP parameters</TabsTrigger>
            <TabsTrigger value="response">{a.response_checks.length} response guards</TabsTrigger>
            {a.extended && <TabsTrigger value="diagnostic">All technical checks</TabsTrigger>}
          </TabsList>
          {comparisons && (
            <TabsContent value="compare"><ParameterComparison scores={comparisons} /></TabsContent>
          )}
          {a.extended && (
            <TabsContent value="diagnostic">
              <DiagnosticAudit audit={a.extended} />
            </TabsContent>
          )}
          <TabsContent value="sop">
            <div className="filters">
              <Filter value={query} set={search} placeholder="Search checks or chapters" />
              <Picker
                label="Category"
                value={cat}
                onChange={category}
                options={[
                  ['all', 'All categories'],
                  ...Array.from(new Set(details.map((d) => d.category))).map(
                    (c) => [c, a.checks.find((g) => g.id === c)?.name || title(c)] as [string, string],
                  ),
                ]}
              />
              <Picker
                label="Result"
                value={filter}
                onChange={set}
                options={[
                  ['all', 'All results'],
                  ['failed', 'Needs attention'],
                  ['pending', 'Professional judgement'],
                  ['passed', 'Full points'],
                ]}
              />
            </div>
            <p className="hint px-5 pb-4">
              {a.international && viewTitle + ' · '}
              {rows.length} applicable chapter checks · An automated check earns 0–4 points.
            </p>
            <div className="table-scroll tall">
              <table>
                <thead>
                  <tr>
                    <th>Chapter</th>
                    <th>Parameter</th>
                    <th>Score</th>
                    <th>Reason</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.chapter + d.id}>
                      <td>{d.chapter}</td>
                      <td>
                        <b>
                          {d.id} · {d.name}
                        </b>
                        <small>{d.owner}</small>
                        {a.extended?.catalog[d.id]?.pass_condition && (
                          <small>Pass condition · {a.extended.catalog[d.id].pass_condition}</small>
                        )}
                      </td>
                      <td>{d.points == null ? '—' : d.points + '/4'}</td>
                      <td>{d.reason}</td>
                      <td>{d.points === 4 ? '—' : d.action}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </TabsContent>
          <TabsContent value="response">
            <p className="hint p-5">{a.parameter_scores?.response_source === 'unavailable'
              ? 'No reply was retained. These checks have no response score.'
              : 'A dash means the check awaits professional review.'}</p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Check</th>
                    <th>Result</th>
                    <th>Review task</th>
                  </tr>
                </thead>
                <tbody>
                  {a.response_checks.map((c) => (
                    <tr key={c.id}>
                      <td>{c.id}</td>
                      <td>
                        <b>{c.name}</b>
                        {c.pass_condition && <small>Pass condition · {c.pass_condition}</small>}
                      </td>
                      <td>
                        {c.status === 'pending' || a.parameter_scores?.response_source === 'unavailable'
                          ? '—'
                          : (c.points ?? (['pass', 'confirmed'].includes(c.status) ? 10 : 1)) + '/10'}
                      </td>
                      <td>
                        {['pass', 'confirmed', 'not_evaluated'].includes(c.status) ? '—' : (
                          <>{c.action}{c.owner && <small>{c.owner}</small>}</>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </TabsContent>
        </Tabs>
        </details>
      )}
    </>
  )
}

function ModelUsage({ usage }: { usage: NonNullable<Report['api_usage']> }) {
  const dollars = (value?: number | null) => value == null ? '—' : '$' + value.toFixed(6)
  return (
    <details>
      <summary>Model usage · {usage.requests} calls · {usage.retries} retries
        {usage.total_tokens != null && ' · ' + usage.total_tokens.toLocaleString() + ' reported tokens'}
      </summary>
      <div className="overflow-x-auto mt-3">
        <table className="w-full text-left text-sm whitespace-nowrap">
          <thead><tr>{['Step', 'Model', 'Input', 'Output', 'Total', 'Est. USD', 'Duration', 'Status'].map(label =>
            <th key={label} className="p-2">{label}</th>)}</tr></thead>
          <tbody>{usage.calls.map((call, index) =>
            <tr key={index} className="border-t">
              <td className="p-2">{title(call.role)}{call.retry && ' · Retry'}</td>
              <td className="p-2">{call.model}</td>
              <td className="p-2">{call.input_tokens ?? '—'}</td>
              <td className="p-2">{call.output_tokens ?? '—'}</td>
              <td className="p-2">{call.total_tokens ?? '—'}</td>
              <td className="p-2">{dollars(call.estimated_usd)}</td>
              <td className="p-2">{(call.elapsed_ms / 1000).toFixed(2)}s</td>
              <td className="p-2">{title(call.status)}</td>
            </tr>
          )}</tbody>
        </table>
      </div>
      <p className="hint mt-2">Estimated cost {dollars(usage.estimated_usd)} · {usage.unmetered} calls without token counts · {usage.cached_evidence} evidence decisions reused. Estimates exclude missing usage and may differ from your bill. Durations exclude quota waits.</p>
    </details>
  )
}

export function Repairs({ data }: { data: Report }) {
  const review = data.action_review
  const audit = data.audit
  if (!review || !audit)
    return (
      <div className="panel">
        <Blank>This report has no repair history. Generate a new consultation to see repair rounds.</Blank>
      </div>
    )
  const policy = selectedPolicy(audit)
  return (
    <>
      <RepairHistory data={data} audit={audit} review={review} />
      <div className="panel form-card">
        {audit.verification ? (
          <ServiceVerification international={policy.international} state={{
            profile_score: audit.profile_score,
            verification: audit.verification,
            chapters: policy.scope?.chapter_scores ?? {},
            remaining: review.remaining.length,
            stop: review.stop,
          }} />
        ) : (
          <Alert tone="blue">{review.stop}. Publication requires a separate review.</Alert>
        )}
        {audit.context && (
          <details>
            <summary>Case steps and sources</summary>
            <CasePlan audit={audit.context} showActions={data.visible} />
          </details>
        )}
        {(audit.response_target || data.wording_review) && (
          <details>
            <summary>Reply attempts and technical checks</summary>
            {data.model_route === 'complex_task' && (
              <p className="hint">The writer switched models for a complex task or repeated repair.</p>
            )}
            {data.audit?.response_target && (
              <div className="space-y-2">
                <h3>Technical response guards · Target &gt; {data.audit.response_target.goal_above}</h3>
                {data.audit.topic_repair && (
                  <p>
                    Initial wording {data.audit.topic_repair.initial.score}/100 ·{' '}
                    {data.audit.topic_repair.matched
                      ? 'Second pass matched ' + data.audit.topic_repair.topics.join(', ')
                      : 'No topic matched. Clarification required.'}
                  </p>
                )}
                {data.audit.parameter_scores?.response_source === 'unavailable'
                  ? <b>No retained reply to score</b>
                  : <b>Final checks {data.audit.response_target.score}/100 · {data.audit.response_target.target_met ? 'Target met' : 'Held for review'}</b>}
              </div>
            )}
            {data.wording_review && data.wording_review.attempts.length > 0 && (
              <div className="space-y-2">
                <h3>Consultation wording</h3>
                {data.wording_review.attempts.map((a) => (
                  <div key={a.number}>
                    <div className="split">
                      <span>Attempt {a.number}{a.writer && ' · ' + a.writer}{a.reply_score != null && ' · Reply quality ' + points(a.reply_score, 2) + '/100'}
                        {a.score != null && (a.checked ? ' · Guard score ' : ' · Local screening ') + points(a.score, 2) + '/100'}</span>
                      <span>
                        {a.issues.length ? a.issues.map(title).join(' · ') : 'Passed automated checks'}
                      </span>
                    </div>
                    {a.repaired_suggestion != null && <p className="hint">Rewrote suggestion {a.repaired_suggestion} and rechecked the complete reply.</p>}
                    {!!a.repaired_fields?.length && <p className="hint">Revised {a.repaired_fields.join(', ')} and rechecked the complete reply.</p>}
                    {a.skipped_review && <p className="hint">{a.skipped_review === 'local_checks'
                      ? 'Local checks blocked this draft before the model review.'
                      : 'The reviewer already rejected this exact wording.'}</p>}
                    {a.reviewer && <p className="hint">Reviewed by {a.reviewer}</p>}
                    {Object.entries({ ...a.reply_feedback, ...a.feedback }).map(([id, issue]) => (
                      <div className="step" key={id}>
                        <b>{id} · {issue.actual_score}/10 · Expected {issue.expected_score}/10 · Gap {issue.gap}</b>
                        <p>{issue.reason}</p><p>{issue.corrective_action}</p>
                      </div>
                    ))}
                    {a.reply_parameters && (
                      <details className="mt-2">
                        <summary>View individual reply scores</summary>
                        {Object.entries(a.reply_parameters).map(([id, score]) => (
                          <div className="split py-1 text-sm" key={id}>
                            <span>{id} · {data.audit?.scorecard?.response.parameters[id]?.name}</span>
                            <b>{score == null ? '—' : points(score, 2) + '/10'}</b>
                          </div>
                        ))}
                      </details>
                    )}
                  </div>
                ))}
              </div>
            )}
          </details>
        )}
        {data.api_usage && <ModelUsage usage={data.api_usage} />}
        {review.rounds.map((r, i) => (
          <details key={i}>
            <summary>
              Service repair {i + 1} · {r.retained ? 'Kept' : 'Discarded'}
            </summary>
            {!policy.international && <p>Service score · {r.before} → {r.after}</p>}
            {!!r.resolved?.length && r.retained && (
              <details>
                <summary>{r.resolved.length} checks restored to full points</summary>
                <p className="hint">{r.resolved.join(', ')}</p>
              </details>
            )}
            {r.verified === false && <Alert>Independent verification rejected this candidate.</Alert>}
            {!!r.parameter_changes?.length && (
              <details>
                <summary>{r.parameter_changes.length} chapter scores changed · {r.retained ? 'Kept' : 'Discarded'}</summary>
                {r.parameter_changes.map((change) => (
                  <div className="step" key={change.chapter + change.id}>
                    <b>{change.chapter} / {change.id} · {change.before} → {change.after} · Expected {change.expected_score}</b>
                    <p>{change.reason} {change.corrective_action}</p>
                  </div>
                ))}
              </details>
            )}
            {!!r.regressed?.length && (
              <Alert>Previous draft kept. Checks that lost points · {r.regressed.join(', ')}</Alert>
            )}
            {r.new_critical?.map((s) => (
              <Alert key={s}>{s}</Alert>
            ))}
            {r.actions.map((t, j) => (
              <div className="step" key={j}>
                <b>
                  {t.chapter} / {t.section} · {t.outcome}
                </b>
                <p>{t.action}</p>
                <Difference change={t} />
                {t.causes ? (
                  <details>
                    <summary>Root causes · {t.checks.join(' · ')}</summary>
                    {Object.entries(t.causes).map(([id, reason]) => (
                      <p key={id}>
                        {id} · {reason}
                      </p>
                    ))}
                  </details>
                ) : (
                  <small>{t.checks.join(' · ')}</small>
                )}
              </div>
            ))}
          </details>
        ))}
        <details>
          <summary>Open actions ({review.remaining.length})</summary>
          {data.audit?.policy_drafts && (
            <p className="hint mt-3">
              Each policy is a proposal. Collect an approved version with its issuer, dates, exact
              clause and document link before relying on it. Drafts earn no points.
            </p>
          )}
          {review.remaining.map((t, i) => (
            <div key={i} className="step">
              <b>
                {t.chapter} / {t.section}
              </b>
              <small>
                {t.owner} · {title(t.reason || 'Review needed')}
              </small>
              <p>{t.action}</p>
              {data.audit?.policy_drafts?.[t.chapter + '/' + t.section] && (
                <PolicyDetails draft={data.audit.policy_drafts[t.chapter + '/' + t.section]} />
              )}
            </div>
          ))}
        </details>
      </div>
    </>
  )
}

export function Evidence({ data }: { data: Report }) {
  const [query, set] = useState(''),
    [verdict, choose] = useState('all')
  const chapters: Chapter[] = data.chapters || [data as unknown as Chapter]
  const all = chapters.flatMap((ch) =>
    Object.entries(ch.sections || {}).map(([name, s]) => ({ name, s, id: ch.chapter_id })),
  )
  for (const topic of data.audit?.international?.verified_topics ?? []) {
    const s = data.international_guidance?.[topic]
    const [id, section] = topic.split('/')
    if (s) all.push({ id, name: section + ' · International register', s })
  }
  const refs = Array.from(
    new Map(
      all.filter(({ s }) => s.passage && s.source).map((item) => [item.s.passage!.id, item]),
    ).values(),
  )
  const matches = refs.filter(({ s }) =>
    [s.passage?.id, s.passage?.excerpt, s.source?.title, s.source?.authority]
      .join(' ')
      .toLowerCase()
      .includes(query.toLowerCase()),
  )
  const attempts = all
    .flatMap(({ s, name, id }) => s.attempts.map((a, i) => ({ a, name, id, i })))
    .filter(({ a }) => verdict === 'all' || (verdict === 'accepted') === a.accepted)
  return (
    <Tabs defaultValue="sources" className="panel form-card">
      <TabsList>
        <TabsTrigger value="sources">Sources ({refs.length})</TabsTrigger>
        <TabsTrigger value="attempts">Search attempts</TabsTrigger>
      </TabsList>
      <TabsContent value="sources">
        {!!data.audit?.response_search?.length && (
          <div className="mb-5 rounded-xl bg-slate-50 p-4 space-y-3">
            <h3>Evidence for this response</h3>
            {data.audit.response_search.map((item) => (
              <div key={item.required} className="space-y-1">
                <button className="link" onClick={() => set(item.required)}>{item.required}</button>
                <p className="hint">{item.found ? 'Matched' : 'Missing'} · {item.query}</p>
              </div>
            ))}
          </div>
        )}
        <Filter value={query} set={set} placeholder="Search citations, titles or excerpts" />
        {data.source_matches && (
          <p className="hint mt-3">
            Verification compares the saved excerpt, locator and source with the current local register.
            Check the publisher for later changes.
          </p>
        )}
        {!matches.length && <Blank>No matching sources.</Blank>}
        {matches.map(({ s, id, name }) => {
          const approval = data.audit?.service?.verified[id + '/' + name]
          const p = s.passage!,
            src = s.source!
          return (
            <article key={p.id} className="step">
              <div className="split">
                <strong>{p.id}</strong>
                {data.source_matches && (
                  <Pill state={data.source_matches[p.id] ? 'verified' : 'stale'} />
                )}
              </div>
              <h3>{src.title}</h3>
              <p>
                {src.authority} · {src.date}
              </p>
              <small>
                {src.jurisdiction} · {p.locator}
              </small>
              <blockquote>{p.excerpt}</blockquote>
              {approval && <p className="hint">Version {approval.version} · {approval.approval} · {approval.approved_on}</p>}
              {src.id !== 'DEC-DRILL' && !src.id.startsWith('SIM-') && /^https?:\/\//.test(src.url) ? (
                <a className="link" href={src.url} target="_blank" rel="noreferrer">
                  Open original source <ExternalLink size={14} />
                </a>
              ) : (
                <small>Fictional training policy</small>
              )}
            </article>
          )
        })}
      </TabsContent>
      <TabsContent value="attempts">
        <Picker
          label="Verdict"
          value={verdict}
          onChange={choose}
          options={options(['all', 'accepted', 'rejected'])}
        />
        {!attempts.length && <Blank>No matching attempts.</Blank>}
        {attempts.map(({ name, id, a, i }, j) => (
          <details key={j}>
            <summary>
              {id} · {name} · Attempt {i + 1} · {a.accepted ? 'Accepted' : 'Rejected'}
            </summary>
            <p>Query · {a.query || 'No query returned'}</p>
            {a.matches.map((p) => (
              <blockquote key={p.id}>
                <b>{p.id}</b> · {p.locator}
                <br />
                {p.excerpt}
              </blockquote>
            ))}
            <p>Proposed citation · {a.citation || 'None'}</p>
            <p>{a.procedure?.action}</p>
            <p>Decision · {a.reason}</p>
            {a.review?.reason !== a.reason && <p>{a.review?.reason}</p>}
          </details>
        ))}
      </TabsContent>
    </Tabs>
  )
}

export function Downloads({ id, chapterCount, scorecard }: { id: string; chapterCount?: number; scorecard?: boolean }) {
  const [scope, selectScope] = useState('')
  const reports = [
    { name: 'sop_manual.pdf', label: 'SOP · PDF', icon: FileCheck },
    { name: 'sop_manual.md', label: 'SOP · Markdown', icon: FileText },
    ...(chapterCount ? [{
      name: 'sop_manual.json',
      label: `SOP · JSON (${chapterCount} chapters)`,
      icon: FileJson,
    }] : []),
    { name: 'evidence_report.md', label: 'Evidence · Markdown', icon: CheckCircle2 },
    { name: 'references.md', label: 'References · Markdown', icon: FileText },
    ...(scorecard ? [{ name: 'scorecard.json', label: 'Scorecard · JSON', icon: FileJson }] : []),
    { name: 'review_summary.json', label: 'Run log · JSON', icon: FileJson },
  ]
  return (
    <details className="panel downloads">
      <summary>
        <Download size={16} />
        Export reports
      </summary>
      <div className="flex flex-wrap gap-2 pt-4">
        {reports.map(({ name, label, icon: Icon }) => (
          <Button key={name} variant="outline" asChild>
            <a href={'/api/runs/' + id + '/reports/' + name} download={name}>
              <Icon />
              {label}
            </a>
          </Button>
        ))}
      </div>
      {scorecard && chapterCount === 12 && (
        <div className="mt-5 flex flex-wrap items-center gap-3 border-t pt-4">
          <div className="min-w-64 flex-1">
            <h3>Independent SOP audit</h3>
            <p className="hint">Includes chapter text, sources and scoring rules. Hides scores, writer names and the original question. Only share fictional material approved for external review.</p>
          </div>
          <select className="rounded-lg border bg-white p-2 text-sm" aria-label="Independent audit scope"
            value={scope} onChange={e => selectScope(e.target.value)}>
            <option value="">All 12 chapters</option>
            {Array.from({ length: 12 }, (_, i) => {
              const key = 'CH-' + String(i + 1).padStart(2, '0')
              return <option key={key} value={key}>{key} only</option>
            })}
          </select>
          <Button asChild>
            <a href={'/api/runs/' + id + '/reports/independent_audit.json' + (scope ? '?chapter=' + scope : '')}
              download={'independent_audit' + (scope ? '_' + scope : '') + '.json'}>
              <FileJson /> Audit JSON · No scores
            </a>
          </Button>
        </div>
      )}
    </details>
  )
}
