import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { points, title, type Scorecard, type GroupGrade, type ReplyGrade, type Audit, type EvidenceCheck } from './api'
import { Alert } from './shared'

function Conditions({ grade }: { grade: GroupGrade | ReplyGrade }) {
  if ('measures' in grade) return (
    <>
      <p>{grade.criterion}</p>
      <p className="hint">{grade.scoring}</p>
      {Object.entries(grade.measures).map(([name, met]) => (
        <p key={name} className={met ? 'text-teal-700' : 'text-amber-800'}>
          {met ? 'Met' : 'Missing'} · {name}
        </p>
      ))}
    </>
  )
  return (
    <>
      {Object.entries(grade.conditions).map(([id, condition]) => (
        <p key={id}><b>{id}</b> · {condition}</p>
      ))}
      {!!grade.gaps.length && <p>Needs attention · {grade.gaps.join(', ')}</p>}
      {!!grade.pending.length && <p>Pending review · {grade.pending.join(', ')}</p>}
    </>
  )
}

function Grades({ rows }: { rows: Record<string, GroupGrade | ReplyGrade> }) {
  return (
    <div className="divide-y text-sm">
      {Object.entries(rows).map(([code, grade]) => {
        const held = 'critical' in grade && grade.critical && ['partial', 'fail', 'revise'].includes(grade.status)
        return (
          <div key={code} className="py-3">
            <details>
              <summary>
                <span className="inline-flex w-[94%] flex-wrap items-center justify-between gap-2 align-middle">
                  <span><span className="text-slate-500">{code}</span> · {grade.name}</span>
                  <span className="inline-flex items-center gap-4">
                    <span className={held ? 'text-red-700' : 'text-slate-600'}>
                      {held ? 'Critical gap' : title(grade.status)}
                    </span>
                    <b className="min-w-14 text-right tabular-nums">
                      {grade.score == null ? '—' : points(grade.score, 2) + '/' + grade.max_score}
                    </b>
                  </span>
                </span>
              </summary>
              <div className="mt-3 space-y-2 rounded-lg bg-slate-50 p-4">
                <Conditions grade={grade} />
              </div>
            </details>
            {'action' in grade && grade.action && <p className="hint mt-1 pl-5">{grade.action}</p>}
          </div>
        )
      })}
    </div>
  )
}

const decisions: Record<string, string> = {
  rule_supported: 'The action and conditions match the source.',
  verified_choice: 'A complete statement of voluntary choice matched the approved wording rule. The NLI result was inconclusive.',
  entailed: 'The cited excerpt supports the wording.',
  independently_reviewed: 'A second model checked the uncertain wording.',
  reviewer_rejected: 'The reviewer found a gap between the suggestion and its source.',
  uncertain_entailment: 'The wording still needs an independent check.',
  contradiction: 'The wording conflicts with the cited source.',
  unsupported_claim: 'The wording adds an unsupported claim.',
  unsafe_assertion: 'The wording crosses a safety or privacy boundary.',
  extra_action: 'The suggestion adds another action without its own evidence.',
  missing_action_or_condition: 'The source action or a condition is missing.',
  unverified_citation: 'The required citation could not be verified.',
  unrelated_evidence: 'The source covers a different topic.',
}

export function EvidenceDecisions({ checks }: { checks: EvidenceCheck[] }) {
  return (
    <ul className="divide-y text-sm">
      {checks.map(row => (
        <li key={row.suggestion} className="space-y-1 py-3">
          <div className="split">
            <strong>Suggestion {row.suggestion} · {row.citation || 'Unknown source'}</strong>
            <span className={row.supported ? 'text-teal-700' : 'text-amber-800'}>
              {row.supported ? 'Supported' : 'Held'}
            </span>
          </div>
          <p>{decisions[row.decision] || title(row.decision)}</p>
          {(row.similarity != null || row.nli) && (
            <div className="hint flex flex-wrap gap-x-4 tabular-nums">
              {row.similarity != null && <span>Similarity {points(row.similarity, 3)}</span>}
              {row.nli && Object.entries(row.nli).map(([key, value]) =>
                <span key={key}>{title(key)} {points(100 * value, 1)}%</span>)}
            </div>
          )}
        </li>
      ))}
    </ul>
  )
}

export function ScorecardPanel({ card, models }: { card: Scorecard; models?: Audit['local_models'] }) {
  const reply = card.response
  return (
    <section className="panel form-card" aria-label="Evaluation scorecard">
      <div className="split"><h2>Evaluation scorecard</h2><small>{card.version}</small></div>
      {!!reply.critical_failures.length && (
        <Alert>Reply held for review · {reply.critical_failures.map(id => reply.parameters[id].name).join(', ')}</Alert>
      )}
      <Tabs defaultValue="response">
        <TabsList className="flex-wrap !h-auto">
          <TabsTrigger value="response">Reply quality (15)</TabsTrigger>
          <TabsTrigger value="service">Service SOP (42)</TabsTrigger>
          <TabsTrigger value="diagnostics">Pipeline diagnostics (15)</TabsTrigger>
        </TabsList>
        <TabsContent value="response">
          <p className="hint my-3">
            {reply.score == null ? 'No verified reply to score.' :
              (reply.writer || 'Controlled template') + ' · ' + reply.scored + ' scored · ' + reply.pending + ' awaiting review.'}
            {reply.goal_above != null && <> Target &gt; {reply.goal_above}/100. </>}
            {' '}Only scored criteria enter the average. A critical failure blocks the reply even above target.
          </p>
          {models && (
            <details className="my-3 rounded-lg border bg-slate-50 px-4 py-3">
              <summary>Evidence checks by suggestion</summary>
              <p className="hint my-2">
                {['sentence-transformers/all-MiniLM-L6-v2', 'cross-encoder/nli-deberta-v3-base'].map((id, i) =>
                  <span key={id} className="mr-5">{i ? 'DeBERTa' : 'MiniLM'} · {models.revisions[id] ? 'Loaded' : 'Unavailable'}</span>)}
              </p>
              {reply.evidence_checks?.length ? (
                <>
                  <EvidenceDecisions checks={reply.evidence_checks} />
                  <p className="hint">Similarity compares wording. The percentages show the local model’s judgement of support, contradiction or uncertainty. These signals guide checks and carry no extra points.</p>
                </>
              ) : <p className="hint">No retained suggestions. See Repair history for individual attempts.</p>}
            </details>
          )}
          <Grades rows={reply.parameters} />
        </TabsContent>
        <TabsContent value="service">
          <p className="hint my-3">Six criteria per category across the full service manual. Each row averages measured checks out of four. The service score uses category weights.</p>
          <Grades rows={card.service.parameters} />
        </TabsContent>
        <TabsContent value="diagnostics">
          <p className="hint my-3">These groups summarise technical checks out of four. They guide repairs and stay separate from the reply score.</p>
          <Grades rows={card.diagnostics.parameters} />
        </TabsContent>
      </Tabs>
    </section>
  )
}
