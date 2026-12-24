import { useState, type ReactNode } from 'react'
import { ArrowRight, Check, ChevronRight, ClipboardList, MessageSquareText, ShieldCheck } from 'lucide-react'
import { points, selectedPolicy, title, type Audit, type CaseAudit, type Report } from './api'
import { Pill } from './shared'
import { EvidenceDecisions } from './Scorecard'
import './repair-history.css'

type HistoryProps = { data: Report; audit: Audit; review: NonNullable<Report['action_review']> }
type Score = number | null | undefined
type Stage = {
  name: string
  description: string
  score?: Score
  before?: Score
  outcome?: string
  kept?: boolean
}
type Track = {
  id: 'reply' | 'case' | 'service'
  name: string
  question: string
  before?: Score
  after?: Score
  met?: boolean
  goal?: number
  caption: string
  heading: string
  summary: string
  stages: Stage[]
  details: ReactNode
}
const icons = { reply: MessageSquareText, case: ClipboardList, service: ShieldCheck }
const number = (value: Score) => points(value ?? undefined, 2)
const count = (n: number, singular: string, plural = singular + 's') => n + ' ' + (n === 1 ? singular : plural)

function Change({ before, after }: { before: Score; after: Score }) {
  if (before == null || after == null) return null
  const delta = Number((after - before).toFixed(2))
  return (
    <span className={'rh-change ' + (delta > 0 ? 'up' : delta < 0 ? 'down' : '')}>
      {delta === 0 ? 'No change' : (delta > 0 ? '+' : '') + delta.toFixed(2) + ' pts'}
    </span>
  )
}

function ScoreButton({ track, active, select }: { track: Track; active: boolean; select: () => void }) {
  const Icon = icons[track.id]
  return (
    <button type="button" className="panel rh-card" onClick={select} aria-pressed={active} aria-controls="repair-stages">
      <span className="rh-name"><span><Icon size={18} /></span>{track.name}</span>
      <span className="rh-question">{track.question}</span>
      <span className="rh-values">
        {track.before != null && (
          <><span><small>Before</small>{number(track.before)}</span><ArrowRight size={17} /></>
        )}
        <strong>
          <small>{track.before == null ? 'Score' : 'After'}</small>{number(track.after)}
        </strong>
        <Change before={track.before} after={track.after} />
      </span>
      <span className="rh-caption">
        <span>{track.caption}</span>
        <b>{active ? <>Selected <Check size={14} /></> : <>View steps <ChevronRight size={14} /></>}</b>
      </span>
    </button>
  )
}

function Timeline({ track, current }: { track: Track; current: boolean }) {
  return (
    <article className="panel rh-panel">
      <div className="split wrap">
        <h2>{track.heading}</h2>
        {!current ? <Pill state="stale" /> : track.after == null
          ? <span className="rh-status">No final score</span>
          : track.met != null && <span className={'rh-status' + (track.met ? ' passed' : '')}>
            {track.met ? 'Target met' : 'Review needed'}{track.goal != null && ' · Goal > ' + track.goal}
          </span>}
      </div>
      <p className="rh-summary">{track.summary}</p>
      <ol className="rh-timeline">
        {track.stages.map((step, i) => (
          <li key={i}>
            <span className={'rh-marker' + (step.kept && current ? ' passed' : '')}>
              {step.kept && current ? <Check size={17} /> : i + 1}
            </span>
            <div>
              <div className="split wrap">
                <h3>{step.name}</h3>
                <b>{step.score == null ? 'Unscored' : number(step.score) + ' / 100'}</b>
              </div>
              <p>{step.description}</p>
              <div className="rh-outcome">
                <Change before={step.before} after={step.score} />
                {step.outcome && <small>{step.outcome}</small>}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </article>
  )
}

function Explanation({ children }: { children: ReactNode }) {
  return <details><summary>How this score works</summary><p>{children}</p></details>
}

function replyTrack({ data, audit }: HistoryProps): Track {
  const reply = audit.scorecard?.response
  const attempts = data.wording_review?.attempts ?? []
  const cycle = data.wording_review?.cycle
  const template = reply?.source === 'controlled'
  // A rejected candidate can have a high score. Only compare the retained output.
  const accepted = data.current && data.visible && (template || (reply?.source === 'llm'
    && (!cycle || cycle.retained_attempt != null)))
  const after = accepted ? reply?.score : null
  const initial = !template && attempts.length > 1 ? attempts[0]?.reply_parameters : undefined
  const entries = Object.entries(reply?.parameters ?? {})
  const pending = entries.filter(([, p]) => p.status === 'pending').map(([, p]) => p.name)
  const changed = entries.filter(([id, p]) =>
    after != null && initial?.[id] != null && p.score != null && initial[id] !== p.score)
  const highlight = changed.length ? changed : entries.filter(([, p]) => p.score != null && p.score < p.max_score)
  const label = (id: string) => reply?.parameters[id.replace(/^reply:/, '')]?.name ?? title(id)
  const target = reply?.goal_above ?? cycle?.goal_above
  const stages: Stage[] = attempts.map((a, i) => {
    const kept = after != null && a.number === cycle?.retained_attempt && !template
    const action = a.repaired_fields?.length ? 'Revised only ' + a.repaired_fields.join(' and ') + '. '
      : a.repaired_suggestion != null ? 'The AI rewrote suggestion ' + a.repaired_suggestion + '. ' : ''
    const fields = Object.keys(a.uncited_claims ?? {})
    const held = target != null && a.reply_score != null && a.reply_score > target && a.critical_failures?.length
      ? 'Above target, but a critical check blocked this draft. ' : ''
    const issues = a.issues.map(label)
    const evidenceGap = issues.length === 1 && issues[0] === 'Evidence grounding'
    const explanation = fields.length ? 'Unverified statement in ' + fields.join(', ') + '.'
      : evidenceGap
      ? (i ? 'The rewrite still lacked support from the cited source.' : 'The cited source did not fully support the reply.')
      : issues.length ? 'Needs attention · ' + issues.join(', ') + '.'
      : kept ? 'The reply passed the automated checks.' : 'See the saved checks for this attempt.'
    return {
      name: i === 0 ? 'First draft' : 'Repair ' + i,
      score: a.reply_score, before: attempts[i - 1]?.reply_score, kept,
      description: action + held + explanation,
      outcome: kept ? 'Retained reply' : issues.length ? 'Not retained' : 'Draft only',
    }
  })
  if (template || (!stages.length && after != null)) {
    stages.push({ name: template ? 'Template reply' : 'Saved reply', score: after,
      description: template ? 'The system checked a prepared reply separately from any model attempts.' : 'Only the final score is available.',
      kept: after != null && reply?.target_met })
  }
  const repairs = cycle?.repairs ?? Math.max(0, attempts.length - 1)
  const stop = cycle?.stop ? title(cycle.stop) : title(data.wording_review?.status ?? 'review required')
  const summary = !data.current ? 'Archived run. The reply needs a fresh audit.'
    : after == null ? 'No verified reply was retained. ' + (cycle?.retained_attempt != null ? 'Check the verification findings.' : stop + '.')
    : template ? 'The template has its own score. No LLM improvement is credited.'
    : cycle ? (repairs ? 'The system kept attempt ' + cycle.retained_attempt + ' after ' + count(repairs, 'repair') + '.'
        : 'The first draft passed without a rewrite.') +
        (cycle.initial_writer && reply?.writer && reply.writer !== cycle.initial_writer ? ' The writer model changed.' : '')
    : 'This report contains the final reply quality score.'
  const row = ([id, p]: typeof entries[number]) => (
    <tr key={id}>
      <td>{p.name === 'Evidence grounding' ? 'Support from sources' : p.name}</td>{initial && <td>{number(initial[id])}</td>}
      <td>{after == null ? '—' : p.status === 'pending' ? 'Pending' : number(p.score)}</td>
    </tr>
  )
  return {
    id: 'reply', name: 'Reply quality', question: 'How well did the reply answer the question?',
    before: !template && attempts.length > 1 ? cycle?.initial_score ?? attempts[0].reply_score : null, after,
    goal: target, met: reply?.target_met,
    caption: after == null ? 'No verified reply' : (template ? 'Template' : count(repairs, 'repair')) +
      ' · ' + reply?.scored + '/' + entries.length + ' scored',
    heading: 'Reply history', summary, stages,
    details: <>
      {attempts.filter(a => a.evidence_checks?.length).map(a => (
        <details key={a.number}>
          <summary>Attempt {a.number} · Evidence for each suggestion</summary>
          {a.uncited_claims && <p className="text-amber-800">
            Review {Object.keys(a.uncited_claims).join(' and ')}. Evidence for a suggestion cannot verify a separate statement elsewhere in the reply.
          </p>}
          {!!a.repaired_fields?.length && <p>Rechecked the full reply after editing {a.repaired_fields.join(', ')}.</p>}
          {a.rechecked_citation && <p>Checked {a.rechecked_citation} again before rewriting suggestion {a.repaired_suggestion}.</p>}
          {a.review_unavailable && <p>Uncertain wording required a different reviewer model. No alternative was configured.</p>}
          {a.before_review && <p>The reviewer checked the wording against the original evidence.</p>}
          {a.reviewer && <p>Reviewer · {a.reviewer}</p>}
          <EvidenceDecisions checks={a.evidence_checks!} />
        </details>
      ))}
      <h2>{changed.length ? 'Which checks changed?' : 'Reply checks'}</h2>
      {after == null ? <p>Draft scores are provisional. Check the attempt details below before using a reply.</p> : (
        <>
          {highlight.length ? (
            <table>
              <thead><tr><th>Check / 10</th>{initial && <th>Before</th>}<th>{initial ? 'After' : 'Score'}</th></tr></thead>
              <tbody>{highlight.map(row)}</tbody>
            </table>
          ) : <p>All {reply?.scored} scored checks earned full points.</p>}
          <details>
            <summary>View all {entries.length} reply checks</summary>
            <table><thead><tr><th>Check / 10</th>{initial && <th>Before</th>}<th>{initial ? 'After' : 'Score'}</th></tr></thead>
              <tbody>{entries.map(row)}</tbody>
            </table>
          </details>
          {pending.length > 0 && <div className="rh-notice">
            <b>{count(pending.length, 'check')} pending</b>
            <p>Excluded from the score until a professional reviews them.</p>
            <p>{pending.join(' · ')}</p>
          </div>}
          <Explanation>The system averages {reply?.scored} scored checks and scales the result to 100.
            Pending checks stay outside the average. Safety checks can still hold a reply.</Explanation>
        </>
      )}
    </>,
  }
}

function caseTrack(plan: CaseAudit): Track {
  const added = plan.rounds.flatMap(round => round.added)
  const label = (id: string) => plan.steps.find(step => step.citation === id)?.label ?? id
  const initial = plan.steps.filter(step => step.origin === 'response').length
  const held = plan.score == null
  return {
    id: 'case', name: 'Case plan', question: 'Does the plan cover every required step?',
    before: plan.rounds.length ? plan.initial_score : null, after: plan.score,
    goal: plan.goal_above, met: plan.target_met,
    caption: held ? 'Awaiting verification' : count(plan.rounds.length, 'repair') + ' · ' + plan.covered + '/' + plan.required + ' steps linked',
    heading: 'Case plan history',
    summary: held ? plan.stop : added.length
      ? 'The system linked missing steps from the manual. The reply stayed the same.'
      : 'The system checked the reply against the steps needed for this case.',
    stages: held ? [] : [
      { name: 'Initial plan', score: plan.initial_score,
        description: 'The reply covered ' + initial + ' of ' + plan.required + ' required steps.' },
      ...plan.rounds.map((round, i) => ({
        name: 'Repair ' + (i + 1), before: round.before, score: round.after,
        description: 'Linked from the manual · ' + round.added.map(label).join(', '),
        kept: i === plan.rounds.length - 1 && plan.target_met,
      })),
    ],
    details: <>
      <h2>{added.length ? 'Which steps were added?' : 'Case coverage'}</h2>
      {added.length > 0 && <table>
        <thead><tr><th>Step</th><th>Before</th><th>After</th></tr></thead>
        <tbody>{added.map(id => <tr key={id}><td>{label(id)}</td><td>Missing</td><td>Linked</td></tr>)}</tbody>
      </table>}
      <p>Chapters used · {plan.chapters.join(', ') || 'None'}</p>
      {!!plan.missing.length && <p>Evidence needed · {plan.missing.join(', ')}</p>}
      {!!plan.limitations.length && <div className="rh-notice"><b>Open checks</b><p>{plan.limitations.join(', ')}</p></div>}
      {!held && <Explanation>The selected chapters scored {number(plan.chapter_score)}/100.
        Multiplying by the share of linked steps ({plan.covered}/{plan.required}) gives {number(plan.score)}/100.</Explanation>}
    </>,
  }
}

function policyTrack({ audit, review }: HistoryProps): Track {
  const profile = audit.profile_score
  const policy = selectedPolicy(audit)
  const coverage = profile?.score != null
    ? profile.matched + '/' + profile.total + (policy.international ? ' procedures' : ' policies') + ' matched'
    : 'No match count recorded'
  // Service repair rounds cannot supply an initial score for the international audit.
  const rounds = policy.international ? [] : review.rounds
  const kept = rounds.filter(round => round.retained).flatMap(round => round.actions)
  const retrieved = kept.filter(a => a.evidence?.kind === 'retrieved').length
  const linked = kept.filter(a => a.evidence?.kind === 'linked').length
  return {
    id: 'service', name: policy.international ? 'International guidance' : 'Service policies',
    question: policy.international ? 'How well does the manual follow the guidance?' : 'Does the manual match the selected policies?',
    before: rounds.length ? review.initial_score : null, after: policy.score,
    met: profile?.target_met, goal: profile?.score != null ? profile.goal_above : undefined,
    caption: coverage, heading: policy.label,
    summary: policy.international ? 'Only the final guidance score is recorded. Local service checks are separate.'
      : count(rounds.length, 'repair round') + ' · ' + review.stop + '.',
    stages: [
      { name: rounds.length ? 'Initial audit' : 'Manual audit', score: rounds.length ? review.initial_score : policy.score,
        description: rounds.length ? 'The system checked the manual against the selected policies.' : coverage + '.' },
      ...rounds.map((round, i) => ({
        name: 'Repair ' + (i + 1), score: round.after, before: round.retained ? round.before : undefined,
        description: round.retained ? 'The system checked ' + count(round.actions.length, 'action') + ' and kept the changes.'
          : 'This candidate was discarded. The previous score stayed at ' + number(round.before) + '.',
        kept: round.retained, outcome: round.retained ? 'Kept' : 'Discarded candidate',
      })),
    ],
    details: <>
      <h2>{policy.international ? 'Guidance coverage' : 'Policy coverage'}</h2>
      <p>{coverage}</p>
      {rounds.length > 0 && <>
        <table><tbody>
          <tr><td>Passages retrieved</td><td>{retrieved}</td></tr>
          <tr><td>Existing sources linked</td><td>{linked}</td></tr>
          <tr><td>Open actions</td><td>{review.remaining.length}</td></tr>
        </tbody></table>
        <p>Service repair goal &gt; {review.goal_above} · {rounds.length} of {review.max_rounds ?? 5} rounds used</p>
      </>}
      <div className="rh-notice">
        <b>{policy.international ? 'Local verification required' : profile?.simulated ? 'Fictional policies' : 'Service verification'}</b>
        <p>{policy.international ? 'International guidance cannot establish local service readiness.'
          : profile?.simulated ? 'This score is for the simulation only. Publication stays blocked.'
          : 'Publication requires a score of at least ' + audit.threshold + ', all mandatory checks and professional approval.'}</p>
      </div>
      <Explanation>The audit combines weighted checks across the manual. Evidence matches are one part of the score.
        The selected profile has its own target. Publication requires a separate service review.</Explanation>
    </>,
  }
}

export function RepairHistory(props: HistoryProps) {
  const { audit, data } = props
  const tracks: Track[] = []
  if (audit.scorecard || data.wording_review?.cycle) tracks.push(replyTrack(props))
  if (audit.context) tracks.push(caseTrack(audit.context))
  tracks.push(policyTrack(props))
  const [selected, select] = useState(tracks[0].id)
  const active = tracks.find(t => t.id === selected) ?? tracks[0]
  return (
    <section className="rh" aria-label="Self-correction scores">
      <div className="split wrap">
        <p>Scores are out of 100. Select a score to see what changed.</p>
        <span className="rh-review">
          {data.current && audit.approval === 'pending' ? <span className="rh-status">Professional review pending</span>
            : <>Professional review <Pill state={data.current ? audit.approval : 'stale'} /></>}
        </span>
      </div>
      <div className="rh-cards">
        {tracks.map(t => <ScoreButton key={t.id} track={t} active={t === active} select={() => select(t.id)} />)}
      </div>
      <div id="repair-stages" key={active.id} className="rh-body" aria-live="polite">
        <Timeline track={active} current={data.current} />
        <article className="panel rh-panel rh-details">{active.details}</article>
      </div>
    </section>
  )
}
