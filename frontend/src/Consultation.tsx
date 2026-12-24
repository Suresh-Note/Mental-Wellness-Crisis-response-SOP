import { useEffect, useState } from 'react'
import { LiveAudit } from './Improvement'
import {
  ArrowRight,
  ChevronDown,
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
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

const models = [
  { id: 'auto', name: 'Auto' },
  { id: 'openai/gpt-oss-20b', name: 'GPT-OSS 20B' },
  { id: 'openai/gpt-oss-120b', name: 'GPT-OSS 120B' },
  { id: 'qwen/qwen3.8-27b', name: 'Qwen 27B' },
] as const

function ProviderCards({ choice, choose }: {
  choice: string
  choose: (id: string) => void
}) {
  const selected = models.find((item) => item.id === choice)
  return (
    <div>
      <Label>Provider</Label>
      <div className="provider-choices" role="group" aria-label="Provider">
        <button type="button" className="provider" aria-pressed={!selected} onClick={() => choose('mock')}>
          <Cpu />
          <strong>Mock</strong>
          <small>Offline</small>
        </button>
        <DropdownMenu>
          <DropdownMenuTrigger className="provider" aria-pressed={!!selected}>
            <Cloud />
            <strong>LLM</strong>
            <small className="model-choice">{selected?.name ?? 'Choose model'} <ChevronDown /></small>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" sideOffset={6} collisionPadding={12} className="w-64">
            <DropdownMenuLabel>Choose a Groq model</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={choice} onValueChange={choose}>
              {models.map(({ id, name }) => (
                <DropdownMenuRadioItem key={id} value={id} className="cursor-pointer py-2.5">
                  {name}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  )
}

export function Consultation({
  config,
  start,
  busy,
  role,
  initial,
}: {
  config: Config
  start: (job: Submission, safety: boolean) => void
  busy: boolean
  role: Role
  initial?: Submission
}) {
  const seed = initial
  const [example, select] = useState(seed?.case ?? 'stress')
  const [choice, choose] = useState(() => {
    if (!seed) return 'auto'
    if (seed.provider !== 'groq') return 'mock'
    return models.find((item) => item.id === seed.model)?.id ?? 'auto'
  })
  const provider: Provider = choice === 'mock' ? 'mock' : 'groq'
  // Historical international drafts omit the profile. Editing them must preserve that scope.
  const defaults = config.consultation_defaults
  const [profile, setProfile] = useState<ServiceProfile>(
    seed ? seed.service_profile ?? 'international' : defaults?.profile ?? 'international',
  )
  const [profession, setRole] = useState(seed?.role ?? role)
  const [text, write] = useState(
    seed?.text ?? config.cases.stress.description,
  )
  const [urgent, flag] = useState(seed?.urgent ?? false)
  const [check, screen] = useState({ urgent: false, invalid: false })
  const [error, setError] = useState('')
  const max = 1200
  const immediate = urgent || check.urgent || !!config.cases[example]?.urgent
  const change = (id: string) => {
    select(id)
    write(config.cases[id]?.description ?? '')
    flag(false)
  }
  useEffect(() => {
    const ctrl = new AbortController()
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
  }, [text])
  return (
    <>
      <PageHead
        title="New consultation"
        sub="Prepare a session plan and a 12-chapter SOP using a fictional case."
      />
      {immediate && <Alert tone="red">{config.emergency}</Alert>}
      <form
        className="case-form"
        onSubmit={(e) => {
          e.preventDefault()
          start(
            {
              case: example,
              text: text.trim(),
              role: profession,
              provider,
              llm_guides: provider !== 'mock',
              model: provider === 'groq' && choice !== 'auto' ? choice : undefined,
              scope: 'clinical',
              service_profile: profile,
              urgent,
            },
            immediate,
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
          <div>
            <Label>Starting point</Label>
            <Picker
              label="Starting point"
              value={example}
              options={[
                ...Object.entries(config.cases).map(([id, item]) => [id, item.name] as [string, string]),
                ['custom', 'Write my own case'],
              ]}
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
          <label className="switch-row">
            <Switch checked={urgent} onCheckedChange={flag} />I have an immediate safety concern
          </label>
        </div>
        <div className="panel form-card">
          <h2>
            <span className="tile mint">
              <SlidersHorizontal />
            </span>
            Review settings
          </h2>
          <div>
            <Label>Professional role</Label>
            <Picker
              label="Professional role"
              options={options(['Psychologist', 'Psychiatrist'])}
              value={profession}
              onChange={(v) => setRole(v as Role)}
            />
          </div>
          <ProviderCards choice={choice} choose={choose} />
          <p className="hint">
            {provider === 'mock' && 'Mock checks fixed wording offline. No API calls are made.'}
            {choice === 'auto' && 'Groq chooses a model based on the task and available quota. '}
            {provider === 'groq' && choice !== 'auto' && 'Your chosen model writes the draft. Another configured Groq model can check uncertain claims. '}
            {provider !== 'mock' && 'Includes up to five reply repairs. Writing and checking 12 chapter guides uses extra API quota.'}
          </p>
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
          <div className="privacy">
            <ShieldCheck size={18} />
            <span>
              {provider === 'mock'
                ? 'Runs locally without an API key.'
                : 'Groq receives topic labels, context cues, evidence and draft wording. The original case text stays local.'}{' '}
              Reports are saved locally.
            </span>
          </div>
          <Button
            className="w-full mt-auto"
            size="lg"
            disabled={busy || !text.trim() || check.invalid || !!error
              || (profile === 'organisation' && !config.organisation_configured)}
          >
            {busy ? 'Review in progress' : 'Prepare draft'}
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
  ['chapter_guides', 'Chapter guides', 'Write and check the chapter bullet points', BookOpenCheck],
  ['export', 'Report export', 'Save and verify the report bundle', FileDown],
] as const

const operations: Record<string, string> = {
  route: 'Choosing the starting chapter',
  clinical_review: 'Reviewing the evidence',
  consultation: 'Preparing the response',
  check_wording: 'Verifying the response',
  chapter_guides: 'Writing chapter guides',
  check_guides: 'Checking chapter guides against their sources',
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
            Waiting for provider capacity. Completed steps are saved. This step will continue automatically.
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
  const writing = events.filter(e => e.stage === 'chapter_guides').at(-1)
  const writingNow = busy && writing && (last?.stage === 'chapter_guides' ||
    ['chapter_guides', 'check_guides'].includes(last?.section ?? ''))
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
                    {writingNow ? 'Guides · ' + writing.section : 'Chapter ' + chapter.position + ' of ' + chapter.total}
                  </small>
                )}
              </h2>
              {stages.map(([stage, name, desc, Icon]) => {
                const seen = events.filter((e) => e.stage === stage).length
                const active = busy && (last?.stage === stage || (stage === 'chapter_guides' && writingNow))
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
                          {seen > 1 && stage !== 'chapter_guides' ? seen : ''}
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
