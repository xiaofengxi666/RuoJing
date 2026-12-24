import type { components } from './generated/creator-api'
import type { Asset, ExecutionPlan, GameWikiSearch, KnowledgeRead, Project, Run, RunStatus, SkillLoad, SteeringInput,
  Subagent, Task, TaskStatus, TeamNote, TokenBudget } from './types'

type TaskUpdate = Partial<Pick<Run, 'pending_calls' | 'cost_summary' | 'tuning_checks'>> & Partial<Pick<Task, 'result' | 'error' | 'artifacts' | 'waiting_calls' | 'changes'
  | 'termination_reason' | 'steps' | 'diagnostics' | 'model_switches' | 'engine_checks' | 'qa'
  | 'peer_review_report' | 'review_results' | 'experience' | 'strategy_comparisons' | 'playtests'>> & {
  status: TaskStatus
  canvas_node_ids?: string[]
}
type RunUpdate = Partial<Pick<Run, 'phase' | 'error' | 'pause_reason'>> & { status: RunStatus }
type Plan = Pick<Run, 'final_qa_id' | 'team_fusion' | 'fusion_escalations' | 'acceptance' | 'tuning_contract' | 'tuning_gate_id'> & {
  tasks?: Task[]
  summary?: string
}

export type PlaytestReceipt = {
  id: string; revision: string; device: 'desktop' | 'mobile'; ok: boolean
  report_sha?: string; contract_hash?: string | null; evidence_scope?: string
}

type Payloads = {
  'connection.restored': { reason?: string }
  'agent.budget': { message?: string }
  'agent.compacting': object
  'agent.compacted': { before_chars: number; after_chars: number; summary_mode?: string; summary_error?: string }
  'agent.delta': { text?: string }
  'agent.message': { text?: string }
  'agent.model_call': { model?: string; purpose?: string; status?: string; elapsed_ms?: number }
  'agent.note_delivered': { count?: number; seqs?: number[]; reader?: string }
  'agent.recovery': { message?: string }
  'agent.resumed': { step: number }
  'agent.retry': { kind?: string; attempt: number; max_retries: number; reset?: boolean; delay_seconds?: number }
  'agent.steered': { revision: number; ids?: string[]; reader?: string }
  'agent.waiting': object
  'acceptance.updated': Pick<Run, 'acceptance' | 'acceptance_history'>
  'asset.created': { asset: Asset }
  'decisions.recalled': { project_memories?: NonNullable<Run['context']>['project_memories'] }
  'file.changed': { path?: string; deleted?: boolean }
  'file.updated': { path?: string }
  'harness.hook': { action?: string; message?: string }
  'job.background': object
  'job.delivered': { ok?: boolean }
  'knowledge.read': KnowledgeRead
  log: { level?: string; message?: string }
  'mcp.app': NonNullable<Run['mcp_apps']>[number]
  'permission.live': { cards: NonNullable<Run['live_permissions']> }
  'peer_review.report': { passed?: boolean; summary?: string }
  'plan.created': Plan
  'plan.decided': { action?: 'approve' | 'revise'; feedback?: string }
  'plan.proposed': NonNullable<Run['plan_proposal']>
  'producer.handoff_review': NonNullable<Run['handoff_reviews']>[number]
  'project.baselines': object
  'project.restored': object
  'project.updated': { project: Project }
  'project.version': { kind?: string; run_status?: RunStatus; purpose?: Run['purpose'] }
  'wechat.preview.updated': object
  'run.budget': TokenBudget & { action?: string; stage_id?: string; message?: string; usage?: Run['usage'] }
  'run.cost': Pick<Run, 'cost_summary'>
  'run.phase': Pick<Run, 'phase'>
  'run.routing': { routing: NonNullable<Run['routing']> }
  'run.status': RunUpdate
  'run.steering': { items?: SteeringInput[] }
  'skill.loaded': SkillLoad
  'subagent.status': Subagent
  'task.execution_plan': { plan: ExecutionPlan; project_revision: string | null }
  'task.status': TaskUpdate
  'team.note': TeamNote
  'tool.completed': { call_id?: string; tool?: string; ok?: boolean; output?: string; artifacts?: string[];
    output_chars?: number; output_truncated?: boolean
    receipt?: { game_wiki_search?: GameWikiSearch; playtest?: PlaytestReceipt } }
  'tool.progress': { call_id?: string; message?: string; percent?: number }
  'tool.started': { call_id?: string; tool?: string; arguments?: string }
}

type Envelope = Omit<components['schemas']['EventFrame'], 'type' | 'data'>
type AgentContext = { subagent_id?: string }
type KnownEvent = { [Type in keyof Payloads]: Envelope & { type: Type; data: Payloads[Type] & AgentContext } }[keyof Payloads]
export type RuoEvent = KnownEvent | (Envelope & { type: 'unknown'; original_type: string; data: Record<string, unknown> & AgentContext })

export function eventFrame(event: RuoEvent): components['schemas']['EventFrame'] {
  if (event.type !== 'unknown') return event
  const { original_type: type, ...frame } = event
  return { ...frame, type }
}

const eventTypes = {
  'connection.restored': true, 'agent.budget': true, 'agent.compacting': true, 'agent.compacted': true,
  'agent.delta': true, 'agent.message': true, 'agent.model_call': true, 'agent.note_delivered': true,
  'agent.recovery': true, 'agent.resumed': true, 'agent.retry': true, 'agent.steered': true, 'agent.waiting': true,
  'acceptance.updated': true, 'asset.created': true, 'decisions.recalled': true, 'file.changed': true, 'file.updated': true,
  'harness.hook': true, 'job.background': true, 'job.delivered': true, 'knowledge.read': true, log: true,
  'permission.live': true, 'mcp.app': true, 'peer_review.report': true, 'plan.created': true, 'plan.decided': true, 'plan.proposed': true,
  'producer.handoff_review': true, 'project.baselines': true, 'project.restored': true, 'project.updated': true,
  'project.version': true, 'run.budget': true, 'run.cost': true, 'run.phase': true, 'run.routing': true,
  'run.status': true, 'run.steering': true, 'skill.loaded': true, 'subagent.status': true, 'task.execution_plan': true, 'task.status': true,
  'team.note': true, 'tool.completed': true, 'tool.progress': true, 'tool.started': true, 'wechat.preview.updated': true,
} satisfies Record<keyof Payloads, true>

export function decodeRuoEvent(raw: unknown): RuoEvent | null {
  if (!raw || typeof raw !== 'object') return null
  const { type, data, seq, ts, project_id, run_id, task_id, agent } = raw as Record<string, unknown>
  if (typeof seq !== 'number' || !Number.isSafeInteger(seq) || typeof type !== 'string' || !type
    || typeof ts !== 'string' || typeof project_id !== 'string'
    || !data || typeof data !== 'object' || Array.isArray(data)
    || (run_id != null && typeof run_id !== 'string') || (task_id != null && typeof task_id !== 'string')
    || (agent != null && typeof agent !== 'string')) return null
  const envelope = { seq, ts, project_id, run_id: run_id || null, task_id: task_id || null, agent: agent || null }
  if (!Object.hasOwn(eventTypes, type)) return { ...envelope, type: 'unknown', original_type: type, data: data as Record<string, unknown> }
  // Known live payloads are emitted by the core; replay sanitizes imported fields before rendering.
  return { ...envelope, type, data } as KnownEvent
}

export function decodeRuoEvents(items: unknown[]): RuoEvent[] {
  return items.map(decodeRuoEvent).filter((event): event is RuoEvent => event !== null)
}
