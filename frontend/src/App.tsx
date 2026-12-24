import { useEffect, useState, useRef } from 'react'
import {
  LayoutDashboard,
  MessagesSquare,
  Activity,
  BookOpen,
  ChartNoAxesCombined,
  ListRestart,
  LibraryBig,
  ClipboardCheck,
  Files,
  PanelLeft,
  ChevronDown,
  ChevronRight,
  ShieldCheck,
  Bell,
  HelpCircle,
  CircleUserRound,
  Check,
  Menu,
  X,
  ArrowLeft,
  LoaderCircle,
} from 'lucide-react'
import {
  Dialog,
  DialogTrigger,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
} from '@/components/ui/dropdown-menu'
import { TooltipProvider } from '@/components/ui/tooltip'
import {
  api,
  activeJobKey,
  followJob,
  execute,
  nameOf,
  providerNames,
  when,
  type Config,
  type Event,
  type Role,
  type Submission,
  type Run,
  type Report,
  type Page,
  type Navigate,
} from './api'
import { Alert, Blank, NewButton, PageHead, Picker, RunList } from './shared'
import { Consultation, Tracker } from './Consultation'
import { Dashboard } from './Dashboard'
import { Draft, Manual, Quality, Repairs, Evidence, Downloads } from './ReviewPanels'
import { Professional } from './Professional'

const pages = {
  dashboard: ['Dashboard', LayoutDashboard],
  consultations: ['Consultations', MessagesSquare],
  tracker: ['Agent tracker', Activity],
  sop: ['SOP viewer', BookOpen],
  quality: ['Quality audit', ChartNoAxesCombined],
  repairs: ['Repair history', ListRestart],
  evidence: ['Evidence', LibraryBig],
  reviews: ['Approvals', ClipboardCheck],
  reports: ['Saved reports', Files],
  draft: ['Consultation draft', MessagesSquare],
} as const
const groups: [string, Page[]][] = [
  ['Workspace', ['dashboard', 'consultations', 'tracker']],
  ['SOP review', ['sop', 'quality', 'repairs', 'evidence', 'reviews']],
  ['Library', ['reports']],
]
const tabs: Page[] = ['draft', 'sop', 'quality', 'repairs', 'evidence', 'reviews']
function route() {
  const [raw, id] = location.hash.slice(1).split('/')
  const legacy: Record<string, Page> = { saved: 'reports', workspace: 'consultations', review: 'consultations' }
  return {
    page: Object.hasOwn(pages, raw)
      ? (raw as Page)
      : legacy[new URLSearchParams(location.search).get('view') || ''] || 'dashboard',
    id: id && /^[a-zA-Z0-9_-]+$/.test(id) ? id : undefined,
  }
}

function Guide() {
  return (
    <Dialog>
      <DialogTrigger className="side-link">
        <HelpCircle />
        Workspace guide
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Using Mentall wellness SOP</DialogTitle>
          <DialogDescription>Local workspace for synthetic cases only</DialogDescription>
        </DialogHeader>
        <p>
          Start a consultation with a fictional description. Choose Mock for an offline review.
          Groq receives derived topics and approved passages for live consultations.
        </p>
        <p>
          Check the draft, chapter guidance, audit and sources. The scores measure document checks. They
          do not estimate a person’s risk or replace professional judgement.
        </p>
        <p>
          Approvals record a draft decision only. This tool sends no alerts. Reports stay in your
          project’s local archive.
        </p>
      </DialogContent>
    </Dialog>
  )
}

export default function App() {
  const [{ page, id }, setRoute] = useState(route)
  const [config, setup] = useState<Config>(),
    [runs, update] = useState<Run[]>([]),
    [data, open] = useState<Report>()
  const [error, fail] = useState(''),
    [busy, setBusy] = useState(false),
    [events, append] = useState<Event[]>([])
  const [closed, collapse] = useState(false),
    [mobile, drawer] = useState(false)
  const [role, assign] = useState<Role>(
    localStorage.getItem('role') === 'Psychiatrist' ? 'Psychiatrist' : 'Psychologist',
  )
  const [selected, select] = useState('')
  const [initial, setInitial] = useState<Submission>()
  const [notice, setNotice] = useState(false)
  const [recovery, setRecovery] = useState('')
  const previous = useRef<Page>('consultations')
  const clinical = runs.filter((r) => r.case === 'clinical-manual' && !r.invalid)
  const replaced = new Set(clinical.map((r) => r.parent))
  const active = clinical.filter((r) => !replaced.has(r.run_id))
  const pending = active.filter((r) => r.approval === 'pending').length
  const go: Navigate = (next, run) => {
    if (next === 'consultations') setInitial(undefined)
    drawer(false)
    location.hash = next + (run ? '/' + run : '')
  }
  function refresh() {
    api<Run[]>('runs')
      .then(update)
      .catch((err) => fail(err.message))
  }
  useEffect(() => {
    const handle = () => {
      setRoute(route())
      drawer(false)
      fail('')
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', handle)
    const job = localStorage.getItem(activeJobKey)
    if (job && /^[a-f0-9]{32}$/.test(job)) void submit(job, false)
    api<Config>('config')
      .then(setup)
      .catch((err) => fail(err.message))
    refresh()
    return () => window.removeEventListener('hashchange', handle)
  }, [])
  const reportPage = tabs.includes(page) && !(page === 'reviews' && !id)
  const current = reportPage ? id || selected || active[0]?.run_id : undefined
  useEffect(() => {
    if (!current) return
    const abort = new AbortController()
    api<Report>('runs/' + current + '?profiles=selected', undefined, abort.signal)
      .then((r) => {
        open(r)
        if (r.case === 'clinical-manual') select(r.run_id)
      })
      .catch((e) => {
        if (!abort.signal.aborted) fail(e.message)
      })
    return () => abort.abort()
  }, [current])
  function edit(input: Submission) {
    setInitial(input)
    location.hash = 'consultations'
  }
  async function start(input: Submission, safety: boolean) {
    if (busy) return
    setNotice(safety)
    setInitial(input)
    previous.current = page
    await submit(input, true)
  }
  async function submit(input: Submission | string, navigate: boolean) {
    if (busy) return
    setBusy(true)
    setRecovery('')
    const background =
      typeof input === 'string' || input.provider !== 'mock'
    append(background ? [] : [{ stage: 'started' }])
    fail('')
    if (navigate) go('tracker')
    try {
      const run = background
        ? await followJob(input, typeof input === 'string' && navigate, (batch, urgent) => {
            setNotice(urgent)
            if (batch.length) append((old) => [...old, ...batch])
          })
        : await execute(input, (event) => append((old) => [...old, event]))
      refresh()
      if (route().page === 'tracker') go('draft', run)
    } catch (e) {
      const message = (e as Error).message
      if (background) setRecovery(localStorage.getItem(activeJobKey) || '')
      append((old) => [...old, { stage: 'error', message }])
      fail(message)
    } finally {
      setBusy(false)
    }
  }
  function report() {
    if (!current)
      return (
        <div className="panel">
          <Blank go={go}>Prepare a clinical draft to open this view.</Blank>
        </div>
      )
    if (!data || data.run_id !== current) return error ? null : <Loading />
    const clinicalRun = data.case === 'clinical-manual'
    const row = runs.find((r) => r.run_id === current) ?? data
    const audit = data.audit
    const consultation = data.consultation
    const editCase = consultation && ((profile = consultation.service_profile ?? 'international') =>
      edit({
        case: consultation.case_id,
        text: consultation.text,
        role: consultation.role,
        urgent: consultation.urgent,
        scope: 'clinical',
        service_profile: profile,
        provider: data.provider,
        model: data.selected_model,
      }))
    const available = tabs.filter(
      (t) =>
        t === 'draft' ||
        t === 'evidence' ||
        (t === 'sop' && data.chapters) ||
        (t === 'quality' && audit) ||
        (['repairs', 'reviews'].includes(t) && clinicalRun && audit),
    )
    return (
      <>
        <div className="split wrap">
          <button className="link" onClick={() => go(page === 'reviews' ? 'reviews' : 'reports')}>
            <ArrowLeft size={16} />
            {page === 'reviews' ? 'Approvals' : 'Saved reports'}
          </button>
          {clinicalRun && (
            <Picker
              label="Select a consultation"
              value={current}
              options={clinical.map((r) => [r.run_id, nameOf(r, config!) + ' · ' + when(r.created_at)])}
              onChange={(v) => go(page, v)}
            />
          )}
        </div>
        <PageHead
          title={page === 'draft' ? nameOf(row, config!) : page === 'repairs' ? 'Self-correction history' : pages[page][0]}
          sub={[consultation?.role, providerNames[data.provider] ?? 'Archived provider', data.model, audit?.profile_score?.label, data.replayed_from && 'Offline re-audit', when(data.created_at)]
            .filter(Boolean)
            .join(' · ')}
        >
          <NewButton go={go} />
        </PageHead>
        <nav className="tabs" aria-label="Report views">
          {available.map((p) => (
            <button key={p} aria-current={page === p} onClick={() => go(p, current)}>
              {p === 'draft' ? 'Draft' : p === 'reviews' ? 'Professional review' : pages[p][0]}
            </button>
          ))}
        </nav>
        {page !== 'quality' && data.consultation?.service_profile === 'training' && (
          <Alert>Training clinic · Fictional policy evidence. This score cannot authorise patient care or publication.</Alert>
        )}
        {page !== 'quality' && data.consultation?.service_profile === 'sample' && (
          <Alert>{audit?.profile_score?.issuer ?? 'Sample organisation'} · Fictional policies. This exercise cannot authorise patient care or publication.</Alert>
        )}
        {clinicalRun && !data.current && page !== 'reviews' && (
          <Alert>
            This archived draft predates the current evidence or checks. Generate a new draft for
            approval.
          </Alert>
        )}
        {page === 'draft' && (
          <Draft data={data} go={go} resume={busy ? undefined : (key) => submit(key, true)} />
        )}
        {editCase && (page === 'draft' || page === 'reviews') && (
          <div>
            <button className="link" onClick={() => editCase()}>
              Edit case and prepare a new draft <ChevronRight size={16} />
            </button>
          </div>
        )}
        {page === 'sop' && <Manual key={current} data={data} />}
        {page === 'quality' && audit && (
          <Quality key={current} audit={audit} visible={data.visible} wording={data.current ? data.wording_review : undefined}
            trySample={editCase && !audit.service && config?.consultation_defaults?.profile === 'sample'
              ? () => editCase('sample') : undefined} />
        )}
        {page === 'repairs' && <Repairs key={current} data={data} />}
        {page === 'evidence' && <Evidence key={current} data={data} />}
        {page === 'reviews' && audit && clinicalRun && (
          <Professional key={current} data={data} role={role} go={go} refresh={refresh} />
        )}
        {!available.includes(page) && <Blank>This report does not include this view.</Blank>}
        <Downloads id={current} chapterCount={clinicalRun ? data.chapters?.length : undefined}
          scorecard={!!audit?.scorecard && data.current !== false} />
      </>
    )
  }
  return (
    <TooltipProvider>
      <div className={'layout ' + (closed ? 'collapsed ' : '') + (mobile ? 'drawer' : '')}>
        {mobile && (
          <button className="scrim" aria-label="Close navigation" onClick={() => drawer(false)} />
        )}
        <aside>
          <div className="brand">
            <img src="/mark.svg" alt="" />
            <span>Mentall wellness SOP</span>
            <button aria-label="Close sidebar" onClick={() => drawer(false)}>
              <X />
            </button>
          </div>
          <nav aria-label="Workspace">
            {groups.map(([name, items]) => (
              <div className="nav-group" key={name}>
                <div className="nav-label">{name}</div>
                {items.map((p) => {
                  const [label, Icon] = pages[p]
                  return (
                    <button
                      key={p}
                      className="side-link"
                      aria-current={page === p || (p === 'consultations' && page === 'draft')}
                      onClick={() => go(p)}
                    >
                      <Icon />
                      {label}
                      {p === 'reviews' && pending > 0 && <span className="counter">{pending}</span>}
                      {p === 'tracker' && busy && <LoaderCircle className="animate-spin ml-auto" />}
                    </button>
                  )
                })}
              </div>
            ))}
          </nav>
          <div className="sidebar-end">
            <Guide />
            <div className="safety-note">
              <ShieldCheck />
              <div>
                <b>Synthetic cases only</b>
                <small>Keep personal data out</small>
              </div>
            </div>
          </div>
        </aside>
        <div className="workspace">
          <header className="bar">
            <div className="row">
              <button
                aria-label="Toggle sidebar"
                className="toggle"
                onClick={() =>
                  window.matchMedia('(max-width: 900px)').matches ? drawer(!mobile) : collapse(!closed)
                }
              >
                <PanelLeft className="desktop" />
                <Menu className="mobile" />
              </button>
              <span className="divider" />
              <span className="crumb">Workspace</span>
              <ChevronRight size={15} className="crumb" />
              <b>{pages[page][0]}</b>
            </div>
            <div className="row">
              <span className="connection">
                <i />
                {config ? 'Local workspace' : 'Connecting'}
              </span>
              <button
                className="bell"
                aria-label={pending + ' pending approvals'}
                onClick={() => go('reviews')}
              >
                <Bell size={20} />
                {pending > 0 && <i />}
              </button>
              <span className="divider" />
              <DropdownMenu>
                <DropdownMenuTrigger className="profile">
                  <span>
                    <CircleUserRound size={20} />
                  </span>
                  <b>{role}</b>
                  <ChevronDown size={15} />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuLabel>Default clinical role</DropdownMenuLabel>
                  {(['Psychologist', 'Psychiatrist'] as const).map((r) => (
                    <DropdownMenuItem
                      key={r}
                      onClick={() => {
                        assign(r)
                        localStorage.setItem('role', r)
                      }}
                    >
                      {r}
                      {role === r && <Check className="ml-auto" />}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </header>
          <main>
            {error && <Alert tone="red">{error}</Alert>}
            {!config && !error && <Loading />}
            {config && (
              <>
                {page === 'dashboard' && <Dashboard runs={active} config={config} go={go} />}
                {page === 'consultations' && (
                  <Consultation
                    key={page + role}
                    config={config}
                    busy={busy}
                    role={role}
                    initial={initial}
                    start={start}
                  />
                )}
                {page === 'tracker' && notice && <Alert tone="red">{config.emergency}</Alert>}
                {page === 'tracker' && (
                  <Tracker
                    events={events}
                    busy={busy}
                    go={go}
                    resume={recovery ? () => submit(recovery, true) : undefined}
                    retry={() => (initial ? edit(initial) : go(previous.current))}
                  />
                )}
                {(page === 'reports' || (page === 'reviews' && !id)) && (
                  <>
                    <PageHead
                      title={pages[page][0]}
                      sub={
                        page === 'reports'
                          ? 'Reopen saved drafts, review decisions and download verified reports.'
                          : 'Select a consultation to review the draft and record your decision.'
                      }
                    >
                      <NewButton go={go} />
                    </PageHead>
                    <RunList
                      key={page}
                      runs={page === 'reports' ? runs : active}
                      config={config}
                      go={go}
                      mode={page === 'reports' ? 'all' : 'pending'}
                    />
                  </>
                )}
                {reportPage && report()}
              </>
            )}
          </main>
        </div>
      </div>
    </TooltipProvider>
  )
}

function Loading() {
  return (
    <div className="blank">
      <LoaderCircle className="animate-spin" />
      Loading workspace…
    </div>
  )
}
