import { useState, type ReactNode } from 'react'
import {
  ArrowRight,
  ChevronRight,
  Search,
  ClipboardList,
  Moon,
  Users,
  ArrowLeftRight,
  FileLock2,
  HeartPulse,
  NotebookPen,
  Stethoscope,
  Plus,
  CircleAlert,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from '@/components/ui/select'
import { nameOf, points, providerNames, title, when, type Config, type Run, type Choice, type Navigate } from './api'

export const options = (names: string[]): Choice[] => names.map((n) => [n, title(n)])
export function Picker({
  label,
  value,
  options,
  onChange,
  className = '',
}: {
  label: string
  value: string
  options: Choice[]
  onChange: (v: string) => void
  className?: string
}) {
  return (
    <Select value={value} onValueChange={(v) => v && onChange(v)}>
      <SelectTrigger aria-label={label} className={'picker ' + className}>
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent position="popper" className="max-h-80">
        {options.map(([key, text]) => (
          <SelectItem key={key} value={key}>
            {text}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
export function PageHead({
  title,
  sub,
  children,
}: {
  title: string
  sub: string
  children?: ReactNode
}) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
      {children}
    </div>
  )
}
export function Alert({
  children,
  tone = 'amber',
}: {
  children: ReactNode
  tone?: 'amber' | 'red' | 'teal' | 'blue'
}) {
  return (
    <div className={'alert ' + tone} role={tone === 'red' ? 'alert' : 'status'}>
      <CircleAlert size={17} />
      <div>{children}</div>
    </div>
  )
}
export function Label({ children }: { children: ReactNode }) {
  return <div className="field-label">{children}</div>
}
export const stageName: Record<string, string> = {
  pending: 'Pending review',
  attested: 'Approved',
  rejected: 'Rejected',
  changes_requested: 'Revision requested',
  stale: 'Outdated',
  partially_supported: 'Partial support',
  pass: 'Passed',
  fail: 'Failed',
  revise: 'Revise',
}
export function Pill({ state }: { state: string }) {
  const tone = ['pass', 'confirmed', 'attested', 'supported', 'eligible', 'verified'].includes(state)
    ? 'success'
    : ['rejected', 'fail', 'blocked', 'invalid', 'revise'].includes(state)
      ? 'danger'
      : ['pending', 'unresolved', 'partially_supported', 'changes_requested', 'stale'].includes(state)
        ? 'warning'
        : 'neutral'
  return <span className={'pill ' + tone}>{stageName[state] || title(state)}</span>
}
export function NewButton({ go }: { go: Navigate }) {
  return (
    <Button size="lg" onClick={() => go('consultations')}>
      <Plus />
      New consultation
    </Button>
  )
}
export function Blank({ children, go }: { children: ReactNode; go?: Navigate }) {
  return (
    <div className="blank">
      <ClipboardList size={30} />
      <p>{children}</p>
      {go && (
        <Button variant="outline" onClick={() => go('consultations')}>
          Start a consultation
          <ArrowRight />
        </Button>
      )}
    </div>
  )
}
export function Filter({
  value,
  set,
  placeholder,
}: {
  value: string
  set: (text: string) => void
  placeholder: string
}) {
  return (
    <div className="search">
      <Search size={16} />
      <Input
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        onChange={(e) => set(e.target.value)}
      />
    </div>
  )
}
export type ListProps = { runs: Run[]; config: Config; go: Navigate }
export function RunList({
  runs,
  config,
  go,
  mode = 'all',
}: ListProps & { mode?: 'all' | 'recent' | 'pending' }) {
  const [query, set] = useState('')
  const [filter, setFilter] = useState(mode === 'pending' ? 'pending' : 'all')
  const filtered = runs.filter(
    (r) =>
      (filter === 'all' ||
        r.approval === filter ||
        r.provider === filter ||
        r.case === filter ||
        (filter === 'legacy' && !r.approval)) &&
      [nameOf(r, config), r.role, r.run_id, r.provider]
        .join(' ')
        .toLowerCase()
        .includes(query.toLowerCase()),
  )
  const recent = mode === 'recent'
  return (
    <div className="panel archive">
      <div className="panel-head">
        {recent ? (
          <>
            <h2>Recent consultations</h2>
            <button className="link" onClick={() => go('reports')}>
              View all <ArrowRight size={15} />
            </button>
          </>
        ) : (
          <>
            <Filter value={query} set={set} placeholder="Search saved reviews…" />
            <Picker
              label="Filter runs"
              value={filter}
              onChange={setFilter}
              options={[
                ['all', 'All runs'],
                ['pending', 'Pending review'],
                ['attested', 'Approved'],
                ['changes_requested', 'Revision requested'],
                ['rejected', 'Rejected'],
                ['mock', 'Mock'],
                ['groq', 'Groq'],
                ...(mode === 'all' ? [['legacy', 'Archived exercises'] as Choice] : []),
              ]}
            />
          </>
        )}
      </div>
      {!filtered.length ? (
        <Blank>
          {!runs.length ? 'Your saved drafts will appear here.' : 'No reports match the filter.'}
        </Blank>
      ) : (
        <div className="table-scroll">
          <table className="run-table">
            <thead>
              <tr>
                <th>Consultation</th>
                <th>Date & time</th>
                <th>Provider</th>
                <th>Scores / 100</th>
                <th>Status</th>
                <th aria-label="Open" />
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => {
                const Icon =
                  (
                    {
                      stress: Moon,
                      privacy: FileLock2,
                      referral: Users,
                      intake: Stethoscope,
                      handover: ArrowLeftRight,
                      crisis: HeartPulse,
                    } as Record<string, typeof Moon>
                  )[r.topic || ''] || NotebookPen
                const open = () => go(mode === 'pending' ? 'reviews' : 'draft', r.run_id)
                return (
                  <tr key={r.run_id} onClick={open}>
                    <td>
                      <button
                        className="run-name"
                        onClick={(e) => {
                          e.stopPropagation()
                          open()
                        }}
                      >
                        <span className={'run-icon ' + r.topic}>
                          <Icon size={17} />
                        </span>
                        <span>
                          {nameOf(r, config)}
                          {r.role && <small>{r.role}</small>}
                        </span>
                      </button>
                    </td>
                    <td>{when(r.created_at)}</td>
                    <td>
                      <span className="provider-label">{providerNames[r.provider] ?? 'Archived provider'}</span>
                    </td>
                    <td>
                      {r.reply_quality && (
                        <b>Reply {r.reply_quality.disposition === 'held' ? 'held' : points(r.reply_quality.score ?? undefined, 2)}</b>
                      )}
                      {!r.reply_quality && r.response_target && (
                        <b>Guard score {r.response_target.target_met
                          ? points(r.response_target.score ?? undefined, 2) : 'held'}</b>
                      )}
                      {r.context_score != null && <small>Case SOP {points(r.context_score, 2)}</small>}
                      {r.international_score != null && (!r.service_profile || r.service_profile === 'international')
                        ? <small>International {points(r.international_score, 2)}</small>
                        : r.score != null && <small>{r.service_profile === 'training' ? 'Training' : r.service_profile === 'sample' ? 'Sample' : 'Service'} {points(r.score, 2)}</small>}
                      {!r.response_target && r.score == null && '—'}
                    </td>
                    <td>
                      <Pill state={r.invalid ? 'invalid' : r.approval || r.status} />
                    </td>
                    <td>
                      <ChevronRight size={17} />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
