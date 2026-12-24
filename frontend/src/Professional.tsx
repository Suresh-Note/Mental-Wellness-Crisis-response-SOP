import { useState } from 'react'
import { api, type Report, type Navigate, type Role, title } from './api'
import { Alert, Label, Picker, Pill } from './shared'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'

export function Professional({
  data,
  go,
  refresh,
  role,
}: {
  data: Report
  go: Navigate
  refresh: () => void
  role: Role
}) {
  const [findings, mark] = useState<Record<string, string>>({})
  const [decision, choose] = useState('')
  const [position, setRole] = useState<string>(role)
  const [ref, setRef] = useState(''),
    [notes, write] = useState('')
  const [error, setError] = useState(''),
    [saving, save] = useState(false)
  const a = data.audit!
  const prior = data.professional_review
  if (prior)
    return (
      <section className="panel form-card">
        <h2>
          Recorded decision <Pill state={a.approval} />
        </h2>
        <div>
          {prior.role} · {prior.reviewer_reference} · {prior.reviewed_on}
        </div>
        <p>{prior.notes}</p>
        <Alert>Decisions apply to this draft only. They do not authorise clinical use.</Alert>
      </section>
    )
  if (!data.current)
    return (
      <Alert>
        This draft uses a previous audit or evidence version. Start a fresh consultation before recording
        a decision.
      </Alert>
    )
  const confirmed = a.review_items.filter((id) => findings[id] === 'confirmed').length
  const blocked =
    !!a.scorecard?.response.critical_failures.length ||
    !!a.verification?.integrity_failures?.length ||
    a.response_checks.some((c) => c.critical && ['fail', 'not_evaluated'].includes(c.status))
  async function submit() {
    save(true)
    setError('')
    try {
      const result = await api<{ id: string }>('runs/' + data.run_id + '/review', {
        fingerprint: a.fingerprint,
        role: position,
        reviewer_reference: ref.trim(),
        notes: notes.trim(),
        reviewed_on: new Date().toISOString().slice(0, 10),
        decision,
        findings,
      })
      refresh()
      go('reviews', result.id)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      save(false)
    }
  }
  return (
    <form
      className="panel form-card"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <h2>Professional review</h2>
      <Alert>
        For qualified reviewers only. Confirming a discussion draft records a local decision. Publication
        remains blocked. Use a non-identifying reviewer code.
      </Alert>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label>Reviewer role</Label>
          <Picker
            label="Reviewer role"
            options={[
              ['Psychologist', 'Psychologist'],
              ['Psychiatrist', 'Psychiatrist'],
            ]}
            value={position}
            onChange={setRole}
          />
        </div>
        <div>
          <Label>
            <label htmlFor="ref">Reviewer code</label>
          </Label>
          <Input
            id="ref"
            required
            minLength={3}
            maxLength={80}
            value={ref}
            onChange={(e) => setRef(e.target.value)}
          />
        </div>
      </div>
      <div className="flex flex-wrap gap-4">
        {(['draft', 'sop', 'quality', 'evidence'] as const).map((p) => (
          <a
            key={p}
            className="link"
            href={'#' + p + '/' + data.run_id}
            target="_blank"
            rel="noreferrer"
          >
            Open {title(p)} ↗
          </a>
        ))}
      </div>
      <details>
        <summary>
          Review findings · {confirmed} of {a.review_items.length} confirmed
        </summary>
        {a.review_items.map((id) => {
          const check =
            a.details.find((d) => d.chapter + '/' + d.id === id) ||
            a.response_checks.find((c) => c.id === id)
          return (
            <div key={id} className="finding">
              <div>
                <b>
                  {a.scorecard && id.startsWith('AI') ? 'Guard ' : ''}{id} · {check?.name}
                </b>
                <p>{check?.action}</p>
              </div>
              <Picker
                label={id}
                options={[
                  ['confirmed', 'Confirm'],
                  ['revise', 'Revise'],
                  ['pending', 'Pending'],
                ]}
                value={findings[id] || 'pending'}
                onChange={(v) => {
                  const next = { ...findings }
                  if (v === 'pending') delete next[id]
                  else next[id] = v
                  mark(next)
                }}
              />
            </div>
          )
        })}
      </details>
      <div>
        <Label>Decision</Label>
        <Picker
          label="Decision"
          options={[
            ['approve', 'Approve discussion draft'],
            ['revise', 'Request revision'],
            ['reject', 'Reject draft'],
          ]}
          value={decision}
          onChange={choose}
        />
      </div>
      {decision === 'approve' && (confirmed < a.review_items.length || blocked) && (
        <Alert>
          {blocked
            ? 'A critical response or integrity check failed.'
            : 'Review and confirm every finding before approving.'}
        </Alert>
      )}
      <div>
        <Label>
          <label htmlFor="notes">Review notes</label>
        </Label>
        <Textarea
          required
          id="notes"
          minLength={12}
          maxLength={1200}
          placeholder="Explain your decision in at least 12 characters."
          value={notes}
          onChange={(e) => write(e.target.value)}
        />
      </div>
      {error && <Alert tone="red">{error}</Alert>}
      <div>
        <Button
          type="submit"
          disabled={
            !decision ||
            saving ||
            !ref.trim() ||
            notes.trim().length < 12 ||
            (decision === 'approve' && (blocked || confirmed !== a.review_items.length))
          }
        >
          Record decision
        </Button>
      </div>
    </form>
  )
}
