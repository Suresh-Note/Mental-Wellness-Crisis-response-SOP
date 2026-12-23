import { useRef, useState } from 'react'
import { ParameterComparison } from './ParameterComparison'
import type { PolicyWorkflow } from './api'
import { CasePlan, DiagnosticAudit, Difference, ProgressPanel } from './Improvement'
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
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Alert, Blank, Label, Picker, Pill, Filter, options } from './shared'
import { points, simulated, title, type Audit, type Report, type Section, type Chapter, type Navigate, type PolicyDraft, type ChapterResponse } from './api'

function serviceName(audit?: Audit) {
  if (audit?.service?.profile === 'training') return 'Training audit'
  if (audit?.service?.profile === 'sample') return 'Sample organisation audit'
  if (audit?.international && !audit.service) return 'Service audit without local policies'
  return audit?.international ? 'Official service audit' : 'Provisional SOP score'
}

function ProfileComparison({ profiles, active }: {
  profiles: Report['profile_comparison']
  active: Audit['profile_score']
}) {
  if (!profiles?.length) return null
  return (
    <section className="panel form-card" aria-label="Profile comparison">
      <div>
        <h2>Profile comparison</h2>
        <p className="hint mt-1">Same draft and 12 chapters. Each profile uses its own evidence.</p>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {profiles.map((row) => (
          <div key={row.profile} className={`rounded-xl border p-4 ${row.profile === active?.profile
            ? 'border-teal-600 bg-teal-50' : 'border-slate-200 bg-slate-50'}`}>
            <div className="flex flex-wrap items-center justify-between gap-1 text-sm font-semibold">
              {row.label}
              {row.profile === active?.profile && <span className="text-xs text-teal-800">This run</span>}
            </div>
            <p className="hint mt-1">{row.simulated
              ? row.issuer ?? 'Fictional policies'
              : 'International guidance'}</p>
            {row.score === null ? (
              <p className="mt-3 text-sm text-amber-800">Unavailable · Check the sample files</p>
            ) : (
              <>
                <div className="my-2 flex flex-wrap items-baseline gap-2">
                  <strong className="text-3xl tabular-nums">{points(row.score, 2)}</strong>
                  <span className="text-sm text-slate-600">/ 100</span>
                </div>
                <div className={row.target_met ? 'text-sm text-teal-700' : 'text-sm text-amber-800'}>
                  Target &gt; {row.goal_above} · {row.target_met ? 'Met' : 'Held'}
                </div>
                <p className="hint mt-1">{row.matched}/{row.total} {row.simulated ? 'sample policies' : 'procedures'} matched</p>
              </>
            )}
          </div>
        ))}
      </div>
      <p className="hint">The two simulated audits use fictional policies. Only your local register and professional review can establish service readiness.</p>
    </section>
  )
}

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

function ResponseMetric({ audit }: { audit: Audit }) {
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
    return <div>Case SOP<strong>—</strong><small>Waiting for a verified reply</small></div>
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
  const chapters = data.chapters
  const first = chapters?.find((ch) => ch.chapter_id === c?.routing?.chapter)
  const wording = data.wording_review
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
          {data.rate_limited_model} reached its limit. Groq switched to {data.model} for this run.
        </Alert>
      )}
      {wording?.status === 'rate_limited' ? (
        <Alert>
          {data.rate_limited_model
            ? 'The backup also reached its limit.'
            : 'Groq reached its rate limit.'}{' '}
          Completed work is saved.{' '}
          {wording.retry_after
            ? 'Groq requested a wait of ' + wording.retry_after + ' seconds when this report was saved.'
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
          {audienceMismatch && <p className="hint">Retry uses Groq quota. The pipeline reuses verified evidence and checks the new reply before showing it.</p>}
          <Button className="self-start" disabled={!resume} onClick={() => resume?.(data.resume_job!)}>
            {audienceMismatch ? 'Retry wording with Groq' : 'Resume saved work'} <ArrowRight />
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
                <small>{routeNames[c.routing.method]} · {c.routing.topic}</small>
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
                        ? 'Groq draft · Automated checks complete'
                        : 'Controlled wording'}
                      {' · '}Professional review required
                    </p>
                  )}
                </div>
              ) : (
                <Alert>
                  {!data.current ? 'This archived draft needs a new review before its wording can be shown.' :
                  audienceMessage ? (data.resume_job ? 'No reply passed the audience check. Use Retry wording with Groq above.' : audienceMessage) :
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
                  <ResponseMetric audit={audit} />
                  <CaseMetric audit={audit} />
                </div>
                <p className="hint">
                  {audit.parameter_scores?.response_source !== 'unavailable' &&
                    <>{audit.response_target.scored} of 20 checks scored. This measures the draft only.</>}
                  {audit.approval !== 'attested' && ' Professional review is still required.'}
                </p>
                {audit.parameter_scores?.response_source === 'unavailable' ? (
                  <button className="link" onClick={() => go('repairs', data.run_id)}>View wording attempts <ArrowRight /></button>
                ) : !audit.response_target.target_met && (
                  <Alert>
                    {audit.response_checks.filter((c) => audit.response_target?.failed.includes(c.id))
                      .map((c) => c.name).join(' · ') || 'Review the evidence and verification findings.'}
                  </Alert>
                )}
              </div>
            )}
            <div className="panel form-card">
              <h2>{audit?.international ? '12-chapter manual' : 'Document quality'}</h2>
              {audit?.international && (
                <div className="split">
                  <span>International SOP</span>
                  <b>{points(audit.international.score, 2)} / 100</b>
                </div>
              )}
              <div className="split">
                <span>{serviceName(audit)}</span>
                <b>{points(audit?.score, 2)} / 100</b>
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

function ReadingGuide({ guide }: { guide: ChapterResponse }) {
  if (guide.status === 'withheld') {
    return <Alert>Guide withheld. Verify this chapter and its evidence first.</Alert>
  }
  const sections = [
    ['purpose', 'Why this matters'],
    ['case', 'Applying the guidance'],
    ['example', 'Fictional example'],
    ['review', 'What to check locally'],
  ] as const
  return (
    <article className="reading-guide" aria-label="Plain-language guide">
      <div className="split">
        <h3>Plain-language guide</h3>
        <small>{guide.word_count} words</small>
      </div>
      {sections.map(([key, heading]) => (
        <section key={key} className={key === 'example' ? 'example' : undefined}>
          <h4>{heading}</h4>
          <p>{guide.paragraphs[key]}</p>
        </section>
      ))}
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
  return (
    <>
      {data.safety_notice && <Alert tone="red">{data.safety_notice}</Alert>}
      {data.training_policy && <Alert>Fictional policy included for training only.</Alert>}
      <div className="manual">
        <div className="panel list-nav">
          <h3>Chapters ({rows.length})</h3>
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
            {data.audit?.chapter_scores && (
              <div className="flex flex-wrap gap-3 text-sm">
                {data.audit.international && (
                  <b>International {data.audit.international.chapter_scores[ch.chapter_id]} / 100</b>
                )}
                <span>Service {data.audit.chapter_scores[ch.chapter_id]} / 100</span>
              </div>
            )}
          </div>
          <h2>{ch.chapter.title}</h2>
          <p>{ch.scenario.description}</p>
          {data.current && guide && <ReadingGuide guide={guide} />}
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

export function Quality({ audit: a, visible, profiles, trySample }: {
  audit: Audit
  visible?: boolean
  profiles?: Report['profile_comparison']
  trySample?: () => void
}) {
  const serviceLabel = serviceName(a)
  const comparisons = a.parameter_scores?.response_parameters.AI01?.expected_score != null
    ? a.parameter_scores : undefined
  const active = a.profile_score
  const [filter, set] = useState('all'),
    [query, search] = useState(''),
    [cat, category] = useState('all')
  const canInspectCase = a.context?.score != null && !!a.international
  const [scope, setScope] = useState(canInspectCase ? 'case' : a.service ? 'service' : 'international')
  const caseView = scope === 'case' && canInspectCase
  const view = (scope === 'international' || caseView) && a.international ? a.international : a
  const viewTitle = caseView ? 'Case SOP' : view === a ? 'Service audit' : 'International SOP'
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
        {simulated(a.service?.profile) && <>{serviceLabel} · Fictional policies. </>}
        Publication {a.publication}. Scores evaluate the draft only. They do not measure a person’s
        mental health or risk.
      </Alert>
      <ProfileComparison profiles={profiles} active={active} />
      <div className="panel form-card">
        <div className={a.international ? 'quality-metrics dual-scores' : 'quality-metrics'}>
          {a.response_checks && <ResponseMetric audit={a} />}
          {a.context ? <CaseMetric audit={a} /> : a.international && active?.profile !== 'international' && (
            <div>
              International SOP
              <strong>{points(a.international.score, 2)} <small>/ 100</small></strong>
              <small>{a.international.missing.length} missing procedures</small>
            </div>
          )}
          <div>
            {active?.profile === 'international' ? active.label : serviceLabel}
            <strong>
              {points(active?.score ?? a.score, 2)} <small>/ 100</small>
            </strong>
            {active?.profile === 'international' ? (
              <small>International guidance only</small>
            ) : simulated(a.service?.profile) ? (
              <small>{active?.issuer ?? 'Fictional policies'} · Simulation only</small>
            ) : (
              <small>Publication threshold {a.threshold}/100</small>
            )}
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
        {a.international && !a.service && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-4 text-sm">
            <div className="min-w-48 flex-1">
              <b>Service audit without local policies · {points(a.score, 2)}/100</b>
              <p className="hint mt-1">
                This run used international guidance only. All {a.international.local_questions} local policy
                decisions remain open. Publication requires {a.threshold}/100 and professional approval.
              </p>
            </div>
            {trySample && <Button variant="outline" onClick={trySample}>Open case with sample policies</Button>}
          </div>
        )}
        {a.context && <CasePlan audit={a.context} showActions={!!visible} />}
        {a.international && (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-slate-50 p-4">
            <div className="flex-1 min-w-48 text-sm">
              <b>{a.service ? `Full international SOP · ${points(a.international.score, 2)}/100` : 'Evidence coverage'}</b>
              <p className="hint mt-1">
                The international SOP includes {a.international.verified_topics.length} source-checked
                procedures. {a.service &&
                  `${Object.keys(a.service.verified).length} of 15 local clauses matched the ${simulated(a.service.profile) ? 'fictional ' : ''}register. ${a.service.open} open.`}
              </p>
            </div>
            <Picker label="Inspect scores and checks" value={scope} onChange={setScope}
              options={canInspectCase
                ? [['case', 'Case SOP'], ['international', 'International SOP'], ['service', serviceLabel]]
                : [['international', 'International SOP'], ['service', serviceLabel]]} />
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
      {!!total && (
        <Tabs defaultValue={comparisons ? 'compare' : 'sop'} className="panel overflow-hidden py-5">
          <TabsList className="mx-5 max-w-[calc(100%-2.5rem)] flex-wrap !h-auto">
            {comparisons && <TabsTrigger value="compare">Score comparison</TabsTrigger>}
            <TabsTrigger value="sop">{total} SOP parameters</TabsTrigger>
            <TabsTrigger value="response">{a.response_checks.length} response checks</TabsTrigger>
            {a.extended && <TabsTrigger value="diagnostic">150 diagnostic parameters</TabsTrigger>}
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
      )}
    </>
  )
}

export function Repairs({ data }: { data: Report }) {
  const review = data.action_review
  if (!review)
    return (
      <div className="panel">
        <Blank>
          This archived draft has no repair history. Generate a new consultation to see repair rounds.
        </Blank>
      </div>
    )
  return (
    <div className="panel form-card">
      <ProfileComparison profiles={data.profile_comparison} active={data.audit?.profile_score} />
      {data.audit?.verification ? (
        <ProgressPanel
          training={simulated(data.audit.service?.profile)}
          state={{
            profile_score: data.audit.profile_score,
            initial: review.initial_score,
            current: data.audit.score,
            response: data.audit.response_target?.score,
            context: data.audit.context?.score,
            context_met: data.audit.context?.target_met,
            context_goal: data.audit.context?.goal_above,
            international: data.audit.international?.score,
            goal: review.goal_above,
            iteration: review.rounds.length,
            limit: review.max_rounds || 5,
            verification: data.audit.verification,
            chapters: data.audit.chapter_scores || {},
            remaining: review.remaining.length,
            stop: review.stop,
          }}
        />
      ) : (
        <h2>Score comparison</h2>
      )}
      {data.audit?.context && <CasePlan audit={data.audit.context} showActions={data.visible} />}
      {data.audit?.response_target && (
        <div className="space-y-2">
          <h3>Response repair · Target &gt; {data.audit.response_target.goal_above}</h3>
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
              <span>Attempt {a.number}{a.score != null && ' · ' + points(a.score, 2) + '/100'}</span>
              <span>
                {a.issues.length ? a.issues.map(title).join(' · ') : 'Passed automated checks'}
              </span>
              </div>
              {Object.entries(a.feedback ?? {}).map(([id, issue]) => (
                <div className="step" key={id}>
                  <b>{id} · {issue.actual_score}/10 · Expected {issue.expected_score}/10 · Gap {issue.gap}</b>
                  <p>{issue.reason}</p><p>{issue.corrective_action}</p>
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
      {!data.audit?.verification && (
        <>
          <div className="quality-metrics">
            <div>
              Before<strong>{review.initial_score}</strong>
            </div>
            <div>
              After<strong>{data.audit?.score}</strong>
            </div>
            <div>
              Repair rounds<strong>{review.rounds.length}</strong>
            </div>
          </div>
          <Alert tone="blue">
            {review.stop}. The repair goal is above {review.goal_above}/100. Publication requires a
            separate review.
          </Alert>
        </>
      )}
      {review.rounds.map((r, i) => (
        <details key={i} open>
          <summary>
            Round {i + 1} · {r.before} → {r.after} · {r.retained ? 'Kept' : 'Discarded'}
          </summary>
          {r.resolved && r.retained && (
            <p className="hint">Checks restored to full points · {r.resolved.join(', ') || 'None'}</p>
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
      <details open={!review.rounds.length}>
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

export function Downloads({ id }: { id: string }) {
  return (
    <details className="panel downloads">
      <summary>
        <Download size={16} />
        Export reports
      </summary>
      <div className="flex flex-wrap gap-2 pt-4">
        {[
          'sop_manual.pdf',
          'sop_manual.md',
          'evidence_report.md',
          'references.md',
          'review_summary.json',
        ].map((name, i) => {
          const Icon = [FileCheck, FileText, CheckCircle2, FileText, FileJson][i]
          return (
            <Button key={name} variant="outline" asChild>
              <a href={'/api/runs/' + id + '/reports/' + name} download={name}>
                <Icon />
                {
                  [
                    'SOP · PDF',
                    'SOP · Markdown',
                    'Evidence · Markdown',
                    'References · Markdown',
                    'Run log · JSON',
                  ][i]
                }
              </a>
            </Button>
          )
        })}
      </div>
    </details>
  )
}
