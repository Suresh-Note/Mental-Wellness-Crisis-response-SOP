export type Provider = 'mock' | 'groq'
export const providerNames = { mock: 'Mock', groq: 'Groq' }
export type Role = 'Psychologist' | 'Psychiatrist'
export type ServiceProfile = 'international' | 'training' | 'sample' | 'organisation'
export const simulated = (profile?: ServiceProfile) => profile === 'training' || profile === 'sample'
export type ProfileScore = {
  profile: ServiceProfile
  issuer?: string
  label: string
  simulated: boolean
  target_met: boolean
} & ({ score: number; matched: number; total: number; goal_above: number } | { score: null })
export type Config = {
  consultation_defaults?: { profile: 'international' } | { profile: 'sample'; issuer: string }
  organisation_configured?: boolean
  organisation_register?:
    | { state: 'missing' | 'invalid' }
    | { state: 'loaded'; total: number; drafts: number; verified: number }
  cases: Record<string, { name: string; description: string; urgent: boolean }>
  emergency: string
}
export type Submission = {
  llm_guides?: boolean
  model?: string
  service_profile?: ServiceProfile
  scope: 'clinical'
  provider: Provider
  case: string
  role: Role
  text: string
  urgent: boolean
}
export type ResponseTarget = {
  score: number | null
  goal_above: number
  target_met: boolean
  scored: number
  pending: number
  failed: string[]
}
export type Run = {
  reply_quality?: { score: number | null; disposition: string; checks: string[] }
  service_profile?: ServiceProfile
  response_target?: ResponseTarget
  run_id: string
  created_at: string
  case: string
  provider: Provider
  status: string
  invalid?: boolean
  topic?: string
  role?: Role
  score?: number
  international_score?: number
  context_score?: number
  response?: number
  approval?: string
  checks?: string[]
  parent?: string
}
export type Event = {
  model?: string
  reason?: string
  until?: number
  tokens?: number | null
  tokens_remaining?: number | null
  estimated_tokens?: number
  snapshot?: Snapshot
  stage: string
  section?: string
  position?: number
  total?: number
  id?: string
  message?: string
}
export type Passage = {
  id: string
  locator: string
  excerpt: string
  procedure: { role: string; action: string }
}
export type Source = {
  id: string
  authority: string
  title: string
  date: string
  jurisdiction: string
  url: string
}
export type Attempt = {
  accepted: boolean
  query: string
  citation: string | null
  reason: string
  matches: Passage[]
  review: { reason: string }
  procedure?: Passage['procedure']
}
export type Section = {
  question: string
  status: string
  passage: Passage | null
  source: Source | null
  attempts: Attempt[]
  staff_response?: string
  follow_up?: string[]
  failure_code?: string
}
export type Chapter = {
  chapter_id: string
  review_prompt?: { owner: string; question: string }
  chapter: { title: string }
  scenario: { description: string }
  sections: Record<string, Section>
}
export type Finding = {
  chapter: string
  id: string
  name: string
  points: number | null
  reason: string
  owner: string
  action: string
  category: string
  critical: boolean
}
export type ResponseCheck = {
  id: string
  name: string
  pass_condition?: string
  owner?: string
  status: string
  points?: number | null
  action: string
  critical: boolean
}
export type Action = {
  chapter: string
  section: string
  action: string
  reason: string
  outcome?: string
  checks: string[]
  causes?: Record<string, string>
  owner?: string
  priority?: string
  before_text?: string
  after_text?: string
  evidence?: { id: string; locator: string; source: string; kind: string }
}
export type Verification = {
  goal_above: number
  target_met: boolean
  mandatory_passed: boolean
  integrity_failures: string[]
  failed_parameters: number
  response_failures: string[]
  status: string
}
export type Diagnostic = {
  version: string
  score: number
  applicable: number
  maximum: number
  chapter_scores: Record<string, number>
  catalog: Record<string, { group: string; name: string; owner: string; action: string; pass_condition?: string }>
  groups: {
    id: string
    name: string
    size: number
    weight: number
    earned: number
    passed: number
    failed: number
    pending: number
  }[]
  details: Pick<Finding, 'id' | 'chapter' | 'reason' | 'critical' | 'points'>[]
}
export type Snapshot = {
  profile_score?: ProfileScore
  initial: number
  international?: number
  context?: number | null
  context_goal?: number
  context_met?: boolean
  response?: number | null
  current: number
  goal: number
  iteration: number
  limit: number
  diagnostic: number
  chapters: Record<string, number>
  stop?: string
  issues: number
  mandatory: number
  remaining: number
  verification: Verification
  failures: Pick<Finding, 'chapter' | 'id' | 'name' | 'reason' | 'action'>[]
  requests: Pick<Action, 'chapter' | 'section' | 'reason' | 'action'>[]
  fixes: Pick<Action, 'chapter' | 'section' | 'before_text' | 'after_text' | 'evidence'>[]
}
export type PolicyDraft = {
  id: string
  title: string
  owner: string
  proposal: string
  evidence: string
  test: string
  checks: string[]
}
export type ChapterResponse =
  | { status: 'withheld' }
  | {
      status: 'ready'
      paragraphs: Record<'purpose' | 'case' | 'example' | 'review', string>
      case_lead?: string | null
      points?: Record<'purpose' | 'case' | 'example' | 'review', string[]>
      origin?: 'local' | 'llm' | 'fallback'
      writer?: string
      reviewer?: string
      fallback_reason?: string
      word_count: number
      citations: string[]
    }
export type CaseAudit = {
  chapters: string[]
  score: number | null
  initial_score: number | null
  chapter_score: number | null
  goal_above: number
  target_met: boolean
  covered: number
  required: number
  missing: string[]
  limitations: string[]
  steps: { chapter: string; section: string; label: string; citation: string; origin: 'response' | 'manual'; action: string; question: string | null }[]
  rounds: { before: number; after: number; added: string[] }[]
  checks: Audit['checks']
  stop: string
}
export type ParameterScore = {
  name: string
  status: string
  expected_score: number | null
  actual_score: number | null
  max_score: number | null
  initial_score: number | null
  gap: number | null
  reason: string
  initial_reason?: string
  corrective_action: string | null
  chapter_gaps?: Record<string, number>
}
export type ParameterScores = {
  response_source: 'llm' | 'controlled' | 'unavailable' | 'unverified'
  core_parameters: Record<string, ParameterScore>
  extended_parameters: Record<string, ParameterScore>
  response_parameters: Record<string, ParameterScore>
}
export type PolicyWorkflow = {
  when: string
  steps: string[]
  exception: string
  record: string
  complete_when: string
}

export type PolicyMatch = {
  id: string
  topic: string
  reason: string
} & ({ scope: 'unavailable' } | {
  scope: ServiceProfile
  version?: string
  citation: string
  locator: string
  role: string
  action: string
})

export type ReplyGrade = {
  name: string
  score: number | null
  max_score: number
  status: string
  critical: boolean
  criterion: string
  scoring: string
  measures: Record<string, boolean>
  action: string | null
  reason: string
}

export type GroupGrade = Pick<ReplyGrade, 'name' | 'score' | 'max_score' | 'status'> & {
  conditions: Record<string, string>
  gaps: string[]
  pending: string[]
}

export type EvidenceCheck = {
  suggestion: number
  citation: string | null
  decision: string
  supported: boolean
  similarity?: number
  nli?: { entailment: number; contradiction: number; neutral: number }
}

export type Scorecard = {
  version: string
  response: {
    writer: string | null
    evidence_checks?: EvidenceCheck[]
    source: string
    score: number | null
    scored: number
    pending: number
    critical_failures: string[]
    goal_above?: number
    target_met?: boolean
    parameters: Record<string, ReplyGrade>
  }
  service: { parameters: Record<string, GroupGrade> }
  diagnostics: { parameters: Record<string, GroupGrade> }
}

export type Audit = {
  local_models?: {
    revisions: Record<string, string>
    unavailable: Record<string, string>
  }
  scorecard?: Scorecard
  policy_guidance?: { matches: PolicyMatch[]; workflows: Record<string, PolicyWorkflow> }
  parameter_scores?: ParameterScores
  profile_score?: ProfileScore
  context?: CaseAudit
  response_search?: { query: string; required: string; matches: string[]; found: boolean }[]
  service?: {
    profile: ServiceProfile
    open: number
    verified: Record<string, { version: string; approval: string; approved_on: string }>
  }
  topic_repair?: { initial: ResponseTarget; matched: boolean; topics: string[] }
  response_target?: ResponseTarget
  policy_drafts?: Record<string, PolicyDraft>
  international?: {
    chapter_responses?: Record<string, ChapterResponse>
    guide_quality?: {
      total: number
      llm: number
      local: number
      fallback: number
      withheld: number
      retention_percent: number | null
      chapters: Record<string, {origin: string; words?: number; reason?: string}>
    }
    score: number
    checks: Audit['checks']
    details: Finding[]
    chapter_scores: Record<string, number>
    verified_topics: string[]
    missing: string[]
    local_questions: number
  }
  extended?: Diagnostic
  verification?: Verification
  mandatory_failures?: string[]
  fingerprint: string
  approval: string
  publication: string
  score: number
  threshold: number
  chapter_scores?: Record<string, number>
  critical_failures: string[]
  review_items: string[]
  details: Finding[]
  response_checks: ResponseCheck[]
  response_score?: { score: number; pending: number }
  checks: {
    id: string
    name: string
    earned: number
    weight: number
    pending: number
    failures: string[]
  }[]
  verified_steps?: Record<
    string,
    { origin: string; role: string; action: string; section: string; label: string; citation: string }
  >
}
export type Report = Run & {
  guide_history?: Record<string, {attempt: number; result: string; words: number; repeated?: string[]; review_issue?: string}[]>
  selected_model?: string
  model_route?: 'complex_task'
  api_usage?: {
    requests: number
    retries: number
    unmetered: number
    cached_evidence: number
    total_tokens: number | null
    estimated_usd: number | null
    elapsed_ms: number | null
    calls: {
      role: string
      model: string
      retry: boolean
      status: string
      input_tokens?: number | null
      output_tokens?: number | null
      total_tokens?: number | null
      estimated_usd?: number | null
      elapsed_ms: number
    }[]
  }
  replayed_from?: string
  international_guidance?: Record<string, Section>
  resume_job?: string
  title: string
  model?: string
  rate_limited_model?: string
  current: boolean
  visible: boolean
  chapters: Chapter[]
  audit?: Audit
  unresolved_claims: string[]
  retry_count: number
  source_matches?: Record<string, boolean>
  consultation?: {
    request_context?: {
      intent: string
      audience: string
      recipient: string
      scope: 'individual' | 'group'
      setting: string
    }
    service_profile?: ServiceProfile
    routing?: {
      method: 'local' | 'groq' | 'fallback' | 'clarify' | 'recovered'
      chapter: string | null
      topic: string | null
    }
    case_id: string
    role: Role
    text: string
    urgent: boolean
    concerns: string[]
    questions: string[]
    focus: string
    related: string[]
  }
  safety_notice?: string
  review_decision?: string
  training_policy?: boolean
  professional_review?: {
    decision: string
    role: string
    notes: string
    reviewed_on: string
    reviewer_reference: string
  }
  response?: { opening: string; suggestions: { citation: string; text: string }[]; questions?: string[] }
  reply_evidence_gap?: { citation: string; excerpt: string; locator: string; title: string; chapter: string }
  wording_review?: {
    status: string
    retry_after?: number
    cycle?: {
      mode: 'self-correction' | 'benchmark' // Older saved runs can contain a first-reply audit.
      goal_above: number
      stop: string
      repairs: number
      max_repairs: number
      initial_score: number | null
      best_score: number | null
      retained_score?: number | null
      initial_writer?: string
      best_writer?: string
      retained_attempt: number | null
      best_attempt: number | null
    }
    attempts: {
      number: number
      checked: boolean
      reviewer?: string
      repaired_suggestion?: number
      repaired_fields?: string[]
      uncited_claims?: Record<string, string>
      critical_failures?: string[]
      evidence_checks?: EvidenceCheck[]
      before_review?: EvidenceCheck[]
      rechecked_citation?: string
      review_unavailable?: string
      weak_suggestion?: number
      weak_citation?: string
      skipped_review?: 'local_checks' | 'duplicate_rejection'
      issues: string[]
      score?: number
      reply_score?: number | null
      writer?: string
      reply_parameters?: Record<string, number | null>
      reply_feedback?: Record<string, Pick<ParameterScore, 'expected_score' | 'actual_score' | 'gap' | 'reason' | 'corrective_action'>>
      feedback?: Record<string, Pick<ParameterScore, 'expected_score' | 'actual_score' | 'gap' | 'reason' | 'corrective_action'>>
    }[]
  }
  action_review?: {
    initial_score: number
    stop: string
    goal_above: number
    remaining: Action[]
    max_rounds?: number
    stalls?: number
    rounds: {
      before: number
      after: number
      actions: Action[]
      retained: boolean
      parameter_changes?: {
        id: string
        chapter: string
        expected_score: number
        before: number
        after: number
        reason: string
        corrective_action: string
      }[]
      resolved?: string[]
      new_critical?: string[]
      regressed?: string[]
      verified?: boolean
    }[]
  }
  sections?: Record<string, Section>
  chapter?: { title: string }
  scenario?: { description: string }
}
export const api = async <T>(url: string, data?: unknown, signal?: AbortSignal): Promise<T> => {
  const response = await fetch('/api/' + url, {
    signal,
    ...(data === undefined
      ? {}
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  })
  const json = await response.json().catch(() => null)
  if (!response.ok || !json)
    throw Error(json?.message || 'Cannot reach the local API. Check that the Python server is running.')
  return json
}

type BackgroundJob = {
  job: string
  urgent: boolean
  status: 'running' | 'paused' | 'interrupted' | 'done'
  events: Event[]
  cursor: number
  run_id?: string
  message?: string
}

export const activeJobKey = 'sop-active-consultation'

// Only the random job ID is kept in the browser. Polling never resubmits the case.
export async function followJob(
  source: Submission | string,
  resume: boolean,
  receive: (events: Event[], urgent: boolean) => void,
) {
  let job =
    typeof source === 'string'
      ? await api<BackgroundJob>('jobs/' + source + (resume ? '/resume' : ''), resume ? {} : undefined)
      : await api<BackgroundJob>('jobs', source)
  localStorage.setItem(activeJobKey, job.job)
  while (true) {
    receive(job.events, job.urgent)
    if (job.status !== 'running') break
    const path = 'jobs/' + job.job + '?after=' + job.cursor
    for (let retry = 0; ; retry++) {
      await new Promise((resolve) => setTimeout(resolve, Math.min(500 * 2 ** retry, 5000)))
      try {
        job = await api<BackgroundJob>(path)
        break
      } catch (error) {
        if (retry >= 4) throw error
      }
    }
  }
  if (!job.run_id) throw Error(job.message || 'The server restarted. Resume from the saved checkpoint.')
  if (localStorage.getItem(activeJobKey) === job.job) localStorage.removeItem(activeJobKey)
  receive([{ stage: 'done', id: job.run_id }], job.urgent)
  return job.run_id
}

export async function execute(request: Submission, onEvent: (event: Event) => void) {
  const res = await fetch('/api/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!res.ok || !res.body)
    throw Error((await res.json().catch(() => null))?.message || 'Could not start the review.')
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) throw Error('The connection ended. Check saved runs before retrying.')
    const lines = (pending + value).split('\n')
    pending = lines.pop()!
    for (const line of lines) {
      const event: Event = JSON.parse(line)
      if (event.stage === 'error') throw Error(event.message)
      onEvent(event)
      if (event.stage === 'done' && event.id) return event.id
    }
  }
}
export function title(text: string) {
  const name = text.replaceAll('_', ' ').replaceAll('-', ' ')
  return name.charAt(0).toUpperCase() + name.slice(1)
}
export function nameOf(row: Run, config: Config) {
  if (row.case === 'clinical-manual')
    return (
      config.cases[row.topic || '']?.name ||
      (row.topic === 'custom' ? 'Custom consultation' : 'Clinical consultation')
    )
  return title(row.case)
}
export const when = (date: string) =>
  new Date(date).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
// Older international drafts have no explicit profile. Never use the local service score for them.
export function selectedPolicy(audit?: Audit) {
  const active = audit?.profile_score
  const international = active ? active.profile === 'international' : !!audit?.international && !audit.service
  const scope = international ? audit?.international : audit
  const label = active?.label ?? (international ? 'International SOP'
    : audit?.service?.profile === 'training' ? 'Training clinic'
    : audit?.service?.profile === 'sample' ? 'Sample organisation'
    : audit?.service ? 'Organisation register' : 'Provisional SOP score')
  return { international, label, scope, score: active ? active.score : scope?.score }
}

export const points = (score?: number, digits = 1) =>
  score == null ? '—' : Number(score.toFixed(digits)).toString()
export type Page =
  | 'dashboard'
  | 'consultations'
  | 'tracker'
  | 'sop'
  | 'quality'
  | 'repairs'
  | 'evidence'
  | 'reviews'
  | 'reports'
  | 'draft'
export type Navigate = (page: Page, id?: string) => void
export type Choice = [string, string]
