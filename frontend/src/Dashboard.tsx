import { useRef, useState, useEffect } from 'react'
import { ClipboardList, FileCheck2, Clock3, MessagesSquare, CalendarDays, Info } from 'lucide-react'
import { Tooltip, TooltipTrigger, TooltipContent } from '@/components/ui/tooltip'
import { points, simulated, when, type Run } from './api'
import { Blank, NewButton, PageHead, Picker, RunList, type ListProps } from './shared'

function Trend({ runs }: { runs: Run[] }) {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(500)
  const [hover, setHover] = useState<number>()
  useEffect(() => {
    const observer = new ResizeObserver(([box]) => setWidth(box.contentRect.width))
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])
  const data = runs
    .filter((r) => r.score != null)
    .slice(0, 10)
    .reverse()
  const x = (i: number) => (data.length === 1 ? width / 2 : 34 + ((width - 55) * i) / (data.length - 1))
  const y = (value: number) => 180 - 1.62 * value
  const time = (r: Run) =>
    new Date(r.created_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  const singleDay = data.every((r) => r.created_at.slice(0, 10) === data[0]?.created_at.slice(0, 10))
  const line = (key: 'score' | 'response', color: string) => {
    const coords = data.flatMap((r, i) =>
      r[key] == null ? [] : [{ x: x(i), y: y(r[key]! * (key === 'score' ? 1 : 10)) }],
    )
    if (!coords.length) return null
    const path = coords
      .map((p, i) => {
        const prev = coords[i - 1]
        if (!prev) return `M ${p.x} ${p.y}`
        const mid = (prev.x + p.x) / 2
        return `C${mid} ${prev.y} ${mid} ${p.y} ${p.x} ${p.y}`
      })
      .join(' ')
    return (
      <g>
        <defs>
          <linearGradient id={key} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor={color} stopOpacity=".14" />
            <stop offset="100%" stopColor={color} stopOpacity=".015" />
          </linearGradient>
        </defs>
        <path
          d={path + ` L${coords[coords.length - 1].x} 180 H${coords[0].x}Z`}
          fill={'url(#' + key + ')'}
        />
        <path d={path} fill="none" stroke={color} strokeWidth="2.6" strokeLinecap="round" />
        {coords.map((p, i) => (
          <circle key={i} cx={p.x} cy={p.y} r="4" fill="white" stroke={color} strokeWidth="2.2" />
        ))}
      </g>
    )
  }
  const active = hover == null ? null : data[hover]
  return (
    <section className="panel trend">
      <div className="panel-head">
        <h2>Evaluation scores</h2>
        <Tooltip>
          <TooltipTrigger aria-label="About evaluation scores">
            <Info size={16} />
          </TooltipTrigger>
          <TooltipContent>Up to 10 recent drafts. Response scores are scaled to 100.</TooltipContent>
        </Tooltip>
      </div>
      <div className="legend">
        <span>
          <i />
          Service audit
        </span>
        <span>
          <i />
          Response score
        </span>
      </div>
      <div className="plot" ref={ref}>
        {!data.length ? (
          <Blank>No scored drafts yet.</Blank>
        ) : (
          <svg
            viewBox={`0 0 ${width} 215`}
            role="img"
            aria-label="Service audit and response scores over time out of 100"
          >
            {[0, 25, 50, 75, 100].map((v) => (
              <g key={v}>
                <line
                  x1={34}
                  x2={width - 20}
                  y1={y(v)}
                  y2={y(v)}
                  stroke="#e1e8ef"
                  strokeDasharray="4 4"
                />
                <text x={24} y={y(v) + 4} textAnchor="end">
                  {v}
                </text>
              </g>
            ))}
            {line('response', '#8875e9')}
            {line('score', '#0d9488')}
            {data.map((r, i) => {
              const spacing = (width - 55) / Math.max(data.length - 1, 1)
              return (
                <g
                  key={r.run_id}
                  onMouseEnter={() => setHover(i)}
                  onMouseLeave={() => setHover(undefined)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(undefined)}
                  tabIndex={0}
                  aria-label={
                    when(r.created_at) + ' Service ' + r.score + ' Response ' + points(r.response, 2)
                  }
                >
                  {i % Math.max(1, Math.ceil(55 / spacing)) === 0 && (
                    <text y={205} x={x(i)} textAnchor="middle">
                      {singleDay
                        ? time(r)
                        : new Date(r.created_at).toLocaleDateString('en-GB', {
                            day: 'numeric',
                            month: 'short',
                          })}
                    </text>
                  )}
                  <rect x={x(i) - spacing / 2} y="0" width={spacing} height="190" fill="transparent" />
                </g>
              )
            })}
          </svg>
        )}
        {active && (
          <div
            className="chart-tip"
            style={{ left: Math.max(0, Math.min(width - 180, x(hover!) - 85)) }}
          >
            {when(active.created_at)}
            <br />
            Service {active.score}/100
            <br />
            Response {points(active.response, 2)}/10
          </div>
        )}
      </div>
    </section>
  )
}

function Distribution({ runs }: { runs: Run[] }) {
  const all = runs.flatMap((r) => r.reply_quality?.checks ?? [])
  const total = all.length
  const passed = all.filter((s) => ['pass', 'confirmed'].includes(s)).length
  const pending = all.filter((s) => s === 'pending').length
  const pct = (n: number) => (total ? (100 * n) / total : 0)
  const colors = ['#0d9488', '#f59e0b', '#ef6666']
  const fill = total
    ? `conic-gradient(${colors[0]} ${pct(passed)}%, ${colors[1]} 0 ${pct(passed + pending)}%, ${colors[2]} 0)`
    : '#e2e8f0'
  return (
    <section className="panel distribution">
      <div className="panel-head">
        <h2>Reply quality</h2>
        <Tooltip>
          <TooltipTrigger aria-label="About response checks">
            <Info size={16} />
          </TooltipTrigger>
          <TooltipContent>Applicable reply criteria in runs with the new scorecard. Older technical checks are excluded.</TooltipContent>
        </Tooltip>
      </div>
      <div className="donut-body">
        <div className="ring-chart" style={{ background: fill }}>
          <div>
            <strong>{total}</strong>
            <span>Total checks</span>
          </div>
        </div>
        <div className="key">
          {[passed, pending, total - passed - pending].map((n, i) => (
            <div key={i}>
              <i style={{ background: colors[i] }} />
              {['Passed', 'Pending', 'Needs work'][i]}
              <b>{n}</b>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

export function Dashboard({ runs, config, go }: ListProps) {
  const [period, setPeriod] = useState('all')
  const list =
    period === 'all'
      ? runs
      : runs.filter((r) => Date.now() - Date.parse(r.created_at) < Number(period) * 86400000)
  const count = list.length
  const nonSimulated = list.filter((r) => !simulated(r.service_profile))
  const mean = (field: 'score' | 'response') => {
    const values = nonSimulated
      .flatMap((r) => (r[field] != null ? [r[field]!] : []))
    return values.length ? points(values.reduce((a, b) => a + b, 0) / values.length) : '—'
  }
  const stats = [
    {
      name: 'Consultations',
      value: count,
      icon: MessagesSquare,
      style: 'mint',
      page: 'reports' as const,
    },
    {
      name: 'Avg. SOP score',
      value: mean('score'),
      out: 100,
      icon: ClipboardList,
      style: 'sky',
      page: 'quality' as const,
    },
    {
      name: 'Avg. response score',
      value: mean('response'),
      out: 10,
      icon: FileCheck2,
      style: 'lilac',
      page: 'quality' as const,
    },
    {
      name: 'Pending approvals',
      value: list.filter((r) => r.approval === 'pending').length,
      icon: Clock3,
      style: 'gold',
      page: 'reviews' as const,
    },
  ]
  return (
    <>
      <PageHead title="Dashboard" sub="An overview of your consultations and SOP quality.">
        <div className="flex gap-3 flex-wrap">
          <div className="date-filter">
            <CalendarDays size={16} />
            <Picker
              label="Date range"
              value={period}
              onChange={setPeriod}
              options={[
                ['all', 'All time'],
                ['7', 'Last 7 days'],
                ['30', 'Last 30 days'],
                ['90', 'Last 90 days'],
              ]}
            />
          </div>
          <NewButton go={go} />
        </div>
      </PageHead>
      <div className="stats">
        {stats.map((s) => (
          <button key={s.name} className="panel stat" onClick={() => go(s.page)}>
            <span className="stat-label">{s.name}</span>
            <div className={'tile ' + s.style}>
              <s.icon size={21} />
            </div>
            <div className="stat-value">
              {s.value}
              {s.out && <span> / {s.out}</span>}
            </div>
          </button>
        ))}
      </div>
      {nonSimulated.length < list.length && (
        <p className="hint">Averages and charts exclude training clinics and sample organisations.</p>
      )}
      <div className="charts">
        <Trend runs={nonSimulated} />
        <Distribution runs={nonSimulated} />
      </div>
      <RunList runs={list.slice(0, 5)} config={config} go={go} mode="recent" />
    </>
  )
}
