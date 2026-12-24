import { useState } from 'react'
import { Activity, ArrowRight, ShieldCheck, ShieldAlert } from 'lucide-react'
import { type Action, type Diagnostic, type Snapshot, type CaseAudit, type ProfileScore, points, title } from './api'
import { Picker } from './shared'

export function Difference({
  change,
}: {
  change: Pick<Action, 'before_text' | 'after_text' | 'evidence'>
}) {
  const citation = change.evidence
  if (!change.after_text) return null
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg bg-slate-50 p-3">
          <small>Before</small>
          <p>{change.before_text}</p>
        </div>
        <div className="rounded-lg bg-teal-50 p-3">
          <small>After verification</small>
          <p>{change.after_text}</p>
        </div>
      </div>
      {citation && (
        <p className="hint">
          <b>{citation.kind === 'linked' ? 'Existing source linked' : 'Evidence retrieved'}</b>
          {' · '}
          {citation.id} · {citation.source} · {citation.locator}
        </p>
      )}
    </>
  )
}

type Progress = Pick<
  Snapshot,
  | 'initial'
  | 'profile_score'
  | 'context'
  | 'context_goal'
  | 'context_met'
  | 'response'
  | 'international'
  | 'current'
  | 'goal'
  | 'iteration'
  | 'limit'
  | 'chapters'
  | 'verification'
  | 'remaining'
  | 'stop'
>

export function CasePlan({ audit, showActions = true }: { audit: CaseAudit; showActions?: boolean }) {
  if (audit.score == null) return <p className="hint">Case SOP · {audit.stop}</p>
  return (
    <section className="rounded-xl border border-slate-200 p-4 space-y-3">
      <div className="split">
        <h3>Case SOP · {audit.chapters.join(' · ')}</h3>
        <b className={audit.target_met ? 'text-teal-700' : 'text-amber-800'}>
          {audit.covered} of {audit.required} steps linked
        </b>
      </div>
      <p className="hint">
        Selected chapters {points(audit.chapter_score ?? undefined, 2)}/100 × {audit.covered}/{audit.required} verified
        steps = {audit.score}/100. {audit.stop}
      </p>
      {audit.rounds.length > 0 && (
        <p className="hint">
          The reply cited {audit.steps.filter((step) => step.origin === 'response').length} of {audit.required} required steps.
          The case plan adds verified procedures from the manual. The reply and service policies stay unchanged.
        </p>
      )}
      {audit.rounds.map((round, i) => (
        <div key={i} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
          <b>Case repair {i + 1} · {round.before} → {round.after}</b>
          <p>Linked from the manual · {round.added.map((id) =>
            audit.steps.find((step) => step.citation === id)?.label ?? id).join(' · ')}</p>
        </div>
      ))}
      {!!audit.missing.length && <p className="hint">Evidence needed · {audit.missing.join(', ')}</p>}
      {!!audit.limitations.length && <p className="hint">Open checks · {audit.limitations.join(' · ')}</p>}
      {showActions && audit.steps.length > 0 && (
        <details>
          <summary>Review case steps and sources</summary>
          {audit.steps.map((step) => (
            <div key={step.citation} className="border-t border-slate-100 py-3">
              <b>{step.chapter} · {step.label}</b>
              <p>{step.action}</p>
              <small className="text-teal-700">{step.citation} · {step.origin === 'manual' ? 'Linked from manual' : 'In response'}</small>
              {step.question && <p className="hint mt-1">Discussion prompt · {step.question}</p>}
            </div>
          ))}
        </details>
      )}
    </section>
  )
}

export function PolicyResult({ profile }: { profile?: ProfileScore }) {
  if (profile?.score == null) return <small>12 chapters</small>
  const above = profile.score > profile.goal_above
  return (
    <small>
      {profile.matched}/{profile.total} {profile.profile === 'international' ? 'procedures' : 'policies'} matched
      <span className={profile.target_met ? 'block text-teal-700' : 'block text-amber-800'}>
        {above ? 'Above ' + profile.goal_above : 'Target > ' + profile.goal_above}
        {' · '}{profile.target_met ? 'Checks passed' : above ? 'Verification held' : 'Below target'}
      </span>
    </small>
  )
}

function ProgressPanel({ state, agent }: {
  state: Progress
  agent: string
}) {
  const gain = Number((state.current - state.initial).toFixed(2))
  const profile = state.profile_score
  const international = profile ? profile.profile === 'international' : state.international != null
  const score = profile ? profile.score : international ? state.international : state.current
  return (
    <>
      <div className="split">
        <h2>
          <Activity size={19} /> Live audit and improvement
        </h2>
        <span className="tag">
          Service round {state.iteration} of {state.limit}
        </span>
      </div>
      {agent && (
        <div role="status" className="text-teal-800 font-medium">
          {agent}
        </div>
      )}
      <div className="quality-metrics bg-slate-50 rounded-xl p-4">
        {state.context_goal != null && (
          <div>
            Response quality
            <strong>{points(state.response ?? undefined, 2)} <small>/ 100</small></strong>
            <small>Checks on the reply</small>
          </div>
        )}
        {state.context_goal != null && (
          <div>
            Case SOP
            <strong>{points(state.context ?? undefined, 2)} <small>/ 100</small></strong>
            <small className={state.context_met ? 'text-teal-700' : 'text-amber-800'}>
              Target &gt; {state.context_goal} · {state.context_met ? 'Met' : 'Held'}
            </small>
          </div>
        )}
        <div>
          {profile?.label ?? (international ? 'International SOP' : 'Complete service audit')}
          <strong>{points(score ?? undefined, 2)} <small>/ 100</small></strong>
          <PolicyResult profile={profile} />
        </div>
      </div>
      {!international && (
        <p className="hint">
          {profile?.simulated ? 'Simulated service repair' : 'Service repair'} · Initial score {state.initial} · Change {gain > 0 ? '+' : ''}{gain} · Repair goal &gt; {state.goal}
        </p>
      )}
      <ServiceVerification state={state} international={international} />
    </>
  )
}

export function ServiceVerification({ state, international }: {
  state: Pick<Progress, 'profile_score' | 'verification' | 'stop' | 'remaining' | 'chapters'>
  international: boolean
}) {
  const profile = state.profile_score
  return (
    <>
      <div className="flex items-start gap-3 text-sm">
        {state.verification.target_met ? (
          <ShieldCheck className="shrink-0 text-teal-700" />
        ) : (
          <ShieldAlert className="shrink-0 text-amber-700" />
        )}
        <div>
          <b>
            {state.stop ? 'Service verification' : 'Service check'} · {title(state.verification.status)}
          </b>
          <p>
            {state.stop && state.stop + '. '}
            {state.remaining} open actions. Mandatory checks{' '}
            {state.verification.mandatory_passed ? 'passed' : 'still have gaps'}.
          </p>
          {!!state.verification.response_failures.length && (
            <p>Response checks needing attention · {state.verification.response_failures.join(', ')}</p>
          )}
          {!!state.verification.integrity_failures?.length && (
            <p>
              Wording withheld for integrity checks · {state.verification.integrity_failures.join(', ')}
            </p>
          )}
          <small>{international ? 'International guidance cannot verify local policies. Publication requires service verification and professional approval.' : profile?.simulated
            ? 'Fictional policies are for testing only. Publication stays blocked.'
            : 'Only the service audit counts for publication. Professional approval is also required.'}</small>
        </div>
      </div>
      <details>
        <summary>{profile?.label ?? (international ? 'International SOP' : 'Service audit')} · Scores by chapter</summary>
        <div className="bars">
          {Object.entries(state.chapters).map(([name, score]) => (
            <div key={name}>
              <div className="split">
                <span>{name}</span>
                <b>{score} / 100</b>
              </div>
              <progress value={score} max={100} aria-label={name} />
            </div>
          ))}
        </div>
      </details>
    </>
  )
}

export function LiveAudit({ state, agent }: { state: Snapshot; agent: string }) {
  return (
    <div className="panel form-card">
      <ProgressPanel state={state} agent={agent} />
      <details>
        <summary>Failed checks and causes ({state.issues})</summary>
        <div className="max-h-80 overflow-auto">
          {state.failures.map((f) => (
            <div className="step" key={f.chapter + f.id}>
              <b>
                {f.chapter} · {f.id} · {f.name}
              </b>
              <p>{f.reason}</p>
              {f.reason !== f.action && <small>{f.action}</small>}
            </div>
          ))}
        </div>
      </details>
      {!!state.fixes.length && (
        <details>
          <summary>Latest repair attempt ({state.fixes.length})</summary>
          {state.fixes.map((f) => (
            <div className="step" key={f.chapter + f.section}>
              <b>
                {f.chapter} · {f.section}
              </b>
              <Difference change={f} />
            </div>
          ))}
        </details>
      )}
      <details>
        <summary>Evidence and review requests ({state.requests.length})</summary>
        {state.requests.map((r) => (
          <div className="step" key={r.chapter + r.section}>
            <b>
              {r.chapter} · {r.section}
            </b>
            <p>{r.action}</p>
          </div>
        ))}
      </details>
    </div>
  )
}

export function DiagnosticAudit({ audit }: { audit: Diagnostic }) {
  const [group, setGroup] = useState('all')
  const [chapter, setChapter] = useState('all')
  const [filter, setFilter] = useState('failed')
  const filtered = audit.details.filter(
    (d) =>
      (group === 'all' || audit.catalog[d.id].group === group) &&
      (chapter === 'all' || chapter === d.chapter) &&
      (filter === 'all' ||
        (filter === 'pending'
          ? d.points == null
          : filter === 'passed'
            ? d.points === 4
            : d.points != null && d.points < 4 && (filter !== 'critical' || d.critical))),
  )
  return (
    <>
      <div className="form-card">
        <div className="split">
          <h2>Diagnostic audit</h2>
          <h2>{audit.score} / 100</h2>
        </div>
        <p className="hint">
          {audit.applicable.toLocaleString()} of {audit.maximum.toLocaleString()} possible chapter checks
          apply. These 12 categories combine the original 84 parameters with 66 additional checks. The
          official score stays separate. Pending judgements earn no score and are excluded from the
          calculation.
        </p>
        <div className="bars">
          {audit.groups.map((g) => (
            <div key={g.id}>
              <div className="split">
                <span>
                  {g.name} ({g.size})
                </span>
                <b>
                  {g.earned} / {g.weight}
                </b>
              </div>
              <progress value={g.earned} max={g.weight} aria-label={g.name} />
              <small>
                {g.passed} passed · {g.failed} need attention · {g.pending} pending
              </small>
            </div>
          ))}
        </div>
      </div>
      <div className="filters flex flex-wrap gap-2">
        <Picker
          label="Diagnostic category"
          value={group}
          onChange={setGroup}
          options={[
            ['all', 'All categories'],
            ...audit.groups.map((g) => [g.id, g.name] as [string, string]),
          ]}
        />
        <Picker
          label="Diagnostic chapter"
          value={chapter}
          onChange={setChapter}
          options={[
            ['all', 'All chapters'],
            ...Object.entries(audit.chapter_scores).map(
              ([k, score]) => [k, k + ' · ' + score + '/100'] as [string, string],
            ),
          ]}
        />
        <Picker
          label="Diagnostic result"
          value={filter}
          onChange={setFilter}
          options={[
            ['failed', 'Needs attention'],
            ['critical', 'Critical failures'],
            ['pending', 'Professional judgement'],
            ['passed', 'Full points'],
            ['all', 'All results'],
          ]}
        />
      </div>
      <p className="hint px-5 pb-4">
        {filtered.length
          ? filtered.length + ' matching checks'
          : 'No matching checks for these filters.'}
      </p>
      {!!filtered.length && (
        <div className="table-scroll tall">
          <table>
            <thead>
              <tr>
                <th>Chapter</th>
                <th>Parameter</th>
                <th>Points</th>
                <th>Finding</th>
                <th>Next step</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((d) => {
                const rule = audit.catalog[d.id]
                return (
                  <tr key={d.chapter + d.id}>
                    <td>{d.chapter}</td>
                    <td>
                      <b>
                        {d.id} · {rule.name}
                      </b>
                      <small>{rule.owner}</small>
                      {rule.pass_condition && <small>Pass condition · {rule.pass_condition}</small>}
                    </td>
                    <td>{d.points == null ? '—' : d.points + '/4'}</td>
                    <td>{d.reason}</td>
                    <td>
                      {d.points === 4 ? (
                        '—'
                      ) : (
                        <span>
                          <ArrowRight className="inline mr-1 text-teal-700" size={14} />
                          {rule.action}
                        </span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
