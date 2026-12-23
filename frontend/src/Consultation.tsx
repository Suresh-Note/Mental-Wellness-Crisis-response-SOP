import { useEffect, useState } from 'react'
import { LiveAudit } from './Improvement'
import {
  ArrowRight,
  ClipboardPenLine,
  SlidersHorizontal,
  ShieldCheck,
  Cloud,
  Cpu,
  LoaderCircle,
  BookOpenCheck,
  ScanSearch,
  PencilLine,
  FileCheck2,
  ListChecks,
  Wrench,
  Check,
  FileDown,
  RotateCcw,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { Alert, Blank, Label, PageHead, Picker, options } from './shared'
import {
  api,
  title,
  type Config,
  type Event,
  type Navigate,
  type Role,
  type Submission,
  type ServiceProfile,
  type Provider,
} from './api'

export function Consultation({
  config,
  start,
  busy,
  role,
  legacy = false,
  initial,
}: {
  config: Config
  start: (job: Submission, safety: boolean) => void
  busy: boolean
  role: Role
  legacy?: boolean
  initial?: Submission
}) {
  const seed = initial && (initial.scope === 'clinical') !== legacy ? initial : undefined
  const [scope, scopeSet] = useState(seed?.scope ?? (legacy ? 'campus' : 'clinical'))
  const [example, select] = useState(seed?.case ?? (legacy ? 'privacy_request' : 'stress'))
  const [provider, setProvider] = useState<Provider>(seed?.provider ?? 'mock')
  // Historical international drafts omit the profile. Editing them must preserve that scope.
  const defaults = config.consultation_defaults
  const [profile, setProfile] = useState<ServiceProfile>(
    seed ? seed.service_profile ?? 'international' : defaults?.profile ?? 'international',
  )
  const [profession, setRole] = useState(seed?.role ?? role)
  const [text, write] = useState(
    seed?.text ?? (legacy ? config.campus.privacy_request?.text || '' : config.cases.stress.description),
  )
  const [urgent, flag] = useState(seed?.urgent ?? false)
  const [policy, setPolicy] = useState(seed?.training_policy ?? false)
  const [check, screen] = useState({ urgent: false, invalid: false })
  const [error, setError] = useState('')
  const campus = scope === 'campus'
  const examExercise =
    campus && example === 'exam_interview' && text.trim() === config.campus[example]?.text
  const kind = campus ? config.campus[example]?.kind : ''
  const showText = campus || !legacy
  const max = campus ? 1000 : 1200
  const immediate =
    urgent ||
    check.urgent ||
    (!legacy && config.cases[example]?.urgent) ||
    (campus &&
      [
        'friend_report',
        'direct_disclosure',
        'online_post',
        'unreachable_student',
        'missing_contacts',
      ].includes(kind))
  const change = (id: string) => {
    select(id)
    write(legacy ? config.campus[id].text : (config.cases[id]?.description ?? ''))
    flag(false)
    setPolicy(false)
  }
  useEffect(() => {
    const ctrl = new AbortController()
    if (showText) {
      const timer = setTimeout(
        () =>
          api<typeof check>('safety', { text }, ctrl.signal)
            .then((v) => {
              screen(v)
              setError('')
            })
            .catch(() => {
              if (!ctrl.signal.aborted) setError('Safety check unavailable. Check the local server.')
            }),
        150,
      )
      return () => {
        ctrl.abort()
        clearTimeout(timer)
      }
    }
  }, [text, showText])
  return (
    <>
      <PageHead
        title={legacy ? 'Training exercises' : 'New consultation'}
        sub={
          legacy
            ? 'Run a synthetic campus or healthcare handoff exercise.'
            : 'Prepare a session plan and a 12-chapter SOP using a fictional case.'
        }
      />
      {immediate && showText && <Alert tone="red">{config.emergency}</Alert>}
      <form
        className="case-form"
        onSubmit={(e) => {
          e.preventDefault()
          start(
            {
              case: example,
              text: showText ? text.trim() : '',
              role: profession,
              provider,
              scope,
              service_profile: legacy ? 'international' : profile,
              urgent,
              training_policy: examExercise && policy,
            },
            !!(showText && immediate),
          )
        }}
      >
        <div className="panel form-card">
          <h2>
            <span className="tile mint">
              <ClipboardPenLine />
            </span>
            Case details
          </h2>
          {legacy && (
            <div>
              <Label>Exercise</Label>
              <Picker
                label="Exercise"
                options={[['campus', 'Campus scenario'], ...options(config.handoffs)]}
                value={scope}
                onChange={(s) => {
                  scopeSet(s)
                  setPolicy(false)
                }}
              />
            </div>
          )}
          {campus && (
            <div>
              <Label>Scenario type</Label>
              <Picker
                label="Scenario type"
                options={options([...new Set(Object.values(config.campus).map((c) => c.kind))])}
                value={kind}
                onChange={change}
              />
            </div>
          )}
          {showText && (
            <>
              <div>
                <Label>Starting point</Label>
                <Picker
                  label="Starting point"
                  value={example}
                  options={
                    campus
                      ? Object.entries(config.campus)
                          .filter(([, c]) => c.kind === kind)
                          .map(([id]) => [
                            id,
                            id === 'exam_interview' ? 'Exam policy comparison' : title(id),
                          ])
                      : [
                          ...Object.entries(config.cases).map(
                            ([id, c]) => [id, c.name] as [string, string],
                          ),
                          ['custom', 'Write my own case'],
                        ]
                  }
                  onChange={change}
                />
              </div>
              <div>
                <Label>
                  <label htmlFor="description">Case description</label>
                  <small>
                    {text.length} / {max}
                  </small>
                </Label>
                <Textarea
                  id="description"
                  value={text}
                  onChange={(e) => write(e.target.value)}
                  maxLength={max}
                  placeholder="Describe the concerns and what the person wants help with."
                />
                <p className="hint mt-2">
                  Use fictional details only. Leave out names, contact details and identifiers.
                </p>
              </div>
              {error || check.invalid ? (
                <Alert tone="red">
                  {error || 'Remove identifying details and embedded instructions.'}
                </Alert>
              ) : null}
            </>
          )}
          {!legacy ? (
            <label className="switch-row">
              <Switch checked={urgent} onCheckedChange={flag} />I have an immediate safety concern
            </label>
          ) : (
            examExercise && (
              <label className="switch-row">
                <Switch checked={policy} onCheckedChange={setPolicy} />
                Include fictional exam policy for training
              </label>
            )
          )}
        </div>
        <div className="panel form-card">
          <h2>
            <span className="tile mint">
              <SlidersHorizontal />
            </span>
            Review settings
          </h2>
          {!legacy && (
            <div>
              <Label>Professional role</Label>
              <Picker
                label="Professional role"
                options={options(['Psychologist', 'Psychiatrist'])}
                value={profession}
                onChange={(v) => setRole(v as Role)}
              />
            </div>
          )}
          <div>
            <Label>Provider</Label>
            <div className="grid grid-cols-2 gap-3">
              {(['mock', 'groq'] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  className="provider"
                  aria-pressed={key === provider}
                  onClick={() => setProvider(key)}
                >
                  {key === 'mock' ? <Cpu /> : <Cloud />}
                  <strong>{key === 'mock' ? 'Mock' : 'Groq'}</strong>
                  <small>{key === 'mock' ? 'Offline' : 'Live LLM'}</small>
                </button>
              ))}
            </div>
          </div>
          {!legacy && (
            <div className="space-y-2">
              <Label>Service policies</Label>
              <Picker label="Service policies" value={profile}
                onChange={(v) => setProfile(v as ServiceProfile)}
                options={[
                  ['international', 'International guidance only'],
                  ['training', 'Training clinic · fictional policies'],
                  ['sample', 'Sample organisation · fictional policies'],
                  ['organisation', 'Organisation · local register'],
                ]} />
              {profile === 'training' ? (
                <p className="hint">Practise the repair loop with 15 fictional policies. Publication stays blocked.</p>
              ) : profile === 'sample' ? (
                <p className="hint">
                  {defaults?.profile === 'sample' && <b>{defaults.issuer} · </b>}
                  The audit checks 15 fictional policies. Publication stays blocked.
                </p>
              ) : profile === 'organisation' ? (
                config.organisation_register?.state === 'loaded' ? (
                  <div className="space-y-1 rounded-lg bg-slate-50 p-3 text-sm">
                    <strong>{config.organisation_register.verified} of {config.organisation_register.total} policies verified</strong>
                    <p className="hint">
                      {config.organisation_register.drafts > 0
                        ? `${config.organisation_register.drafts} awaiting local approval. Review the drafts in the SOP viewer. Drafts earn no audit points.`
                        : 'Each clause is checked against the local approval register. Policy text stays local.'}
                    </p>
                  </div>
                ) : config.organisation_register?.state === 'invalid' ? (
                  <Alert>Check the local files with <code>python -m sop_pipeline policy-check</code> and refresh.</Alert>
                ) : (
                  <Alert>Run <code>python -m sop_pipeline policy-init</code> in the project folder and refresh.</Alert>
                )
              ) : (
                <p className="hint">Uses international guidance only. All 15 local policy decisions stay open.</p>
              )}
            </div>
          )}
          <div className="privacy">
            <ShieldCheck size={18} />
            <span>
              {provider === 'mock'
                ? 'Runs locally without an API key.'
                : legacy
                  ? 'Groq receives exercise details. Use synthetic inputs only.'
                  : 'Groq receives your role, topic labels, context cues and evidence. The original case text stays local.'}{' '}
              Reports are saved locally.
            </span>
          </div>
          <Button
            className="w-full mt-auto"
            size="lg"
            disabled={busy || (showText && (!text.trim() || check.invalid || !!error))
              || (!legacy && profile === 'organisation' && !config.organisation_configured)}
          >
            {busy ? 'Review in progress' : legacy ? 'Run exercise' : 'Prepare draft'}
            <ArrowRight />
          </Button>
        </div>
      </form>
    </>
  )
}

const stages = [
  ['intake', 'Consultation', 'Check the case and safety context', ClipboardPenLine],
  ['compliance', 'Compliance', 'Validate approved sources and procedures', BookOpenCheck],
  ['routing', 'Chapter selection', 'Choose where to start in the manual', ScanSearch],
  ['evidence', 'Evidence agent', 'Retrieve passages for each section', ScanSearch],
  ['writer', 'Writer agent', 'Propose cited actions', PencilLine],
  ['reviewer', 'Reviewer agent', 'Check the evidence for each action', FileCheck2],
  ['audit', 'Quality audit', 'Evaluate chapters and response checks', ListChecks],
  ['consistency', 'Consistency check', 'Compare dependencies and repeated instructions', BookOpenCheck],
  ['safety', 'Safety check', 'Screen claims and consultation wording', ShieldCheck],
  ['diagnosis', 'Root cause analysis', 'Trace gaps to the failed parameters', ScanSearch],
  ['improvement', 'Repair planning', 'Prioritise verified corrections', ListChecks],
  ['repair', 'Repair agent', 'Apply eligible corrections and re-audit', Wrench],
  ['verification', 'Independent verification', 'Recheck evidence, safety and consistency', FileCheck2],
  ['wording', 'Consultation wording', 'Draft a response from the accepted sources', PencilLine],
  ['check_wording', 'Response review', 'Check the draft against each citation', FileCheck2],
  ['export', 'Report export', 'Save and verify the report bundle', FileDown],
] as const

const operations: Record<string, string> = {
  route: 'Choosing the starting chapter',
  clinical_review: 'Reviewing the evidence',
  consultation: 'Preparing the response',
  check_wording: 'Verifying the response',
}

function ProviderProgress({ event, events }: { event: Event; events: Event[] }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!event.until) return
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 500)
    return () => window.clearInterval(timer)
  }, [event.until])
  const remaining = Math.max(0, Math.ceil((event.until || 0) - now / 1000))
  const wait = event.stage === 'quota_wait'
  const operation = operations[event.section || ''] || 'Preparing the draft'
  const usage = events.filter((e) => e.stage === 'quota_usage' && e.tokens != null)
  return (
    <div className="panel form-card">
      <div className="split wrap">
        <h2>
          <Cloud size={20} />
          {operation}
        </h2>
        {wait && (
          <span className="tag tabular-nums" role="timer">
            {remaining
              ? 'Resuming in ' +
                Math.floor(remaining / 60) +
                ':' +
                String(remaining % 60).padStart(2, '0')
              : 'Checking capacity…'}
          </span>
        )}
      </div>
      {wait ? (
        <div>
          <p>
            Waiting for Groq capacity. Completed steps are saved. This step will continue automatically.
          </p>
          {event.section === 'check_wording' && (
            <p>The draft is saved privately until its citations and wording pass review.</p>
          )}
        </div>
      ) : (
        <p>
          Your consultation is running in the background. You can return to Agent tracker while the local
          server is running.
        </p>
      )}
      <small>
        {event.model}
        {usage.length > 0 &&
          ' · ' +
            usage.reduce((sum, e) => sum + (e.tokens || 0), 0).toLocaleString() +
            ' tokens reported for this run'}
      </small>
    </div>
  )
}

export function Tracker({
  events,
  busy,
  go,
  retry,
  resume,
}: {
  events: Event[]
  busy: boolean
  go: Navigate
  retry: () => void
  resume?: () => void
}) {
  const last = events.at(-1)
  const snapshot = events.filter((e) => e.snapshot).at(-1)?.snapshot
  const providerStep = last && ['quota_wait', 'provider_call', 'model_switch'].includes(last.stage)
  const activeAgent = providerStep
    ? operations[last.section || '']
    : last?.stage === 'improvement'
      ? last.section
      : stages.find(([stage]) => stage === last?.stage)?.[1] ||
        (last?.id ? 'Reports saved' : 'Checking draft')
  const chapter = events.filter((e) => e.stage === 'chapter').at(-1)
  return (
    <>
      <PageHead title="Agent tracker" sub="Live activity for the latest run in this browser session.">
        {last?.id && (
          <Button onClick={() => go('draft', last.id)}>
            Open draft
            <ArrowRight />
          </Button>
        )}
        {!busy && resume && (
          <Button onClick={resume}>
            <RotateCcw /> Resume saved work
          </Button>
        )}
        {!busy && !resume && !last?.id && events.length > 0 && (
          <Button onClick={retry}>
            <RotateCcw />
            Edit inputs
          </Button>
        )}
      </PageHead>
      {!events.length ? (
        <div className="panel">
          <Blank go={go}>
            {busy ? 'Connecting to the background job…' : 'Start a consultation to follow the agents.'}
          </Blank>
        </div>
      ) : (
        <>
          {busy && providerStep && <ProviderProgress event={last} events={events} />}
          {snapshot && <LiveAudit state={snapshot} agent={activeAgent || 'Audit'} />}
          <div className="case-form">
            <div className="panel form-card">
              <h2>
                {busy ? 'In progress' : last?.id ? 'Reports saved' : 'Run interrupted'}
                {chapter && (
                  <small className="ml-auto">
                    Chapter {chapter.position} of {chapter.total}
                  </small>
                )}
              </h2>
              {stages.map(([stage, name, desc, Icon]) => {
                const seen = events.filter((e) => e.stage === stage).length
                const active = busy && last?.stage === stage
                return (
                  <div className="tracker-row" key={stage}>
                    <span className={'tile ' + (seen ? 'mint' : '')}>
                      <Icon />
                    </span>
                    <div>
                      <strong>{name}</strong>
                      <p className="hint">{desc}</p>
                    </div>
                    <span className="ml-auto text-teal-700">
                      {active ? (
                        <LoaderCircle className="animate-spin" />
                      ) : seen ? (
                        <span className="row">
                          {seen > 1 ? seen : ''}
                          <Check size={18} />
                        </span>
                      ) : (
                        <small>{busy ? 'Waiting' : 'Skipped'}</small>
                      )}
                    </span>
                  </div>
                )
              })}
            </div>
            <div className="panel form-card">
              <h2>Activity log</h2>
              <div className="log">
                {[...events].reverse().map((e, i) => (
                  <div key={i}>
                    <b>{stages.find(([id]) => id === e.stage)?.[1] || title(e.stage)}</b>
                    <p>{operations[e.section || ''] || e.section || e.message || ''}</p>
                    {e.model && (
                      <small>
                        {e.model}
                        {e.tokens != null && ' · ' + e.tokens.toLocaleString() + ' tokens'}
                        {e.tokens_remaining != null &&
                          ' · ' + e.tokens_remaining.toLocaleString() + ' remaining'}
                      </small>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </>
  )
}
