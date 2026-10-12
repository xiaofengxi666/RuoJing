// Types mirroring docs/api.md

export type Role = {
  id: string
  name: string
  title: string
  description: string
  lane: string
  tools: string[]
  color: string
  engines?: string[]
}

export type EngineId = 'godot' | 'web' | 'cocos' | 'unity' | 'unreal'
export type Dimension = '2d' | '3d'
export type GameQuality = 'high' | 'medium' | 'low'

export type Engine = {
  id: EngineId
  name: string
  dimensions: Dimension[]
  available: boolean
  detail: string
}

export type ProviderInfo = { id: string; name: string; configured: boolean; modes?: string[] }
export type Providers = { image: ProviderInfo[]; model3d: ProviderInfo[] }

export type Settings = {
  llm: {
    base_url: string
    api_key: string
    model: string
    vision_model: string
    temperature: number
    max_tokens: number
    max_retries: number
    role_models: { producer: string; engineer: string; qa: string; summary: string }
  }
  image: {
    default: 'dashscope' | 'openai' | 'comfyui'
    dashscope: { api_key: string; model: string; base_url: string }
    openai: { api_key: string; base_url: string; model: string }
    comfyui: { base_url: string; checkpoint: string; workflow_path: string }
  }
  model3d: {
    default: 'parametric' | 'tripo' | 'meshy' | 'hunyuan3d_local'
    tripo: { api_key: string }
    meshy: { api_key: string }
    hunyuan3d_local: { base_url: string }
  }
  engines: {
    godot_path: string
    blender_path: string
    cocos_creator_path: string
    unity_path: string
    unreal_path: string
    browser_path: string
    node_path: string
    godot_source: string
    cocos_source: string
  }
  concurrency: { tasks: number; llm: number; image: number; model3d: number; blender: number; engine: number }
  agent: { max_steps: number; max_fix_rounds: number; max_replans: number; context_budget: number; max_parallel_tools: number; llm_compaction: boolean; max_context_retries: number }
  creation: { engine: EngineId; dimension: Dimension; mode: RunMode; quality: GameQuality; project_directory: string }
  appearance: { theme: 'light' | 'dark' | 'system'; reduce_motion: boolean }
  memory: { enabled: boolean; items: MemoryItem[] }
}

type DeepPartial<T> = T extends readonly unknown[] ? T : T extends object ? { [K in keyof T]?: DeepPartial<T[K]> } : T
export type SettingsPatch = DeepPartial<Settings>
export type MemoryItem = { id: string; text: string; enabled: boolean }
export type SkillFields = { name: string; description: string; instructions: string; roles: string[]; engines: string[]; enabled: boolean }
export type Skill = SkillFields & { id: string; builtin: boolean; version: number; updated_at?: string; plugin_id?: string; plugin_name?: string }
export type TeamFields = { name: string; description: string; engine: EngineId; instructions: string; members: { role: string; instructions: string }[]; skill_ids: string[]; enabled: boolean }
export type TeamProfile = TeamFields & { id: string; version: number; updated_at: string }
export type MCPFields = { name: string; description: string; enabled: boolean; transport: 'http' | 'stdio'; url: string; command: string; args: string[]; env: Record<string, string>; headers: Record<string, string>; roles: string[] }
export type MCPServer = MCPFields & { id: string; version: number; updated_at: string }
export type MCPDiscovery = { tools: { name: string; description?: string; inputSchema?: Record<string, unknown> }[]; truncated: boolean; protocol: string }
export type PluginManifest = { name: string; description: string; version: string; skills: SkillFields[] }
export type Plugin = Omit<PluginManifest, 'version'> & { id: string; version: number; manifest_version: string; enabled: boolean }
export type KnowledgeStatus = 'draft' | 'published' | 'archived'
export type KnowledgeFields = { title: string; content: string; source: string; tags: string[]; project_id: string | null; status: KnowledgeStatus }
export type KnowledgeVersion = KnowledgeFields & { id: string; version: number; created_at: string; updated_at: string }
export type Knowledge = KnowledgeVersion & { history: KnowledgeVersion[] }
export type RunContext = { captured_at: string; skills: Skill[]; memories: MemoryItem[]; project_memories?: ProjectMemory[]; knowledge: (KnowledgeVersion & { truncated?: boolean })[]; omitted_knowledge: number; omitted_skills: number; team?: TeamProfile }

export type ProjectMemory = { id: string; project_id: string; kind: 'decision' | 'rejected' | 'failure' | 'correction'; text: string; enabled: boolean; created_at: string; run_id: string; task_id: string | null; source: string; run_status: string; version_id: string | null }

export type ProjectVersion = {
  id: string; project_id: string; created_at: string; kind: string; label: string
  run_id: string | null; run_status: string | null; parent_id: string | null
  revision: string; file_count: number; size: number; accepted: boolean; restored_from: string | null
}
export type VersionDetail = ProjectVersion & {
  changes: { path: string; status: 'added' | 'deleted' | 'modified'; before_size: number; after_size: number; diff: string; binary: boolean; truncated: boolean }[]
  evidence: { accepted: boolean; summary?: string; error?: string; acceptance?: AcceptanceContract | null; acceptance_history?: { contract: AcceptanceContract; steering_revision: number }[]; tasks: { id: string; title: string; qa?: QAReport; experience?: ExperienceReport; playtests?: PlaytestEvidence[] }[] }
}

export type Project = {
  directory?: string
  workspace_path?: string | null
  source?: 'created' | 'existing'
  history_error?: string
  quality?: GameQuality
  id: string
  name: string
  engine: string
  dimension: Dimension
  description: string
  created_at: string
  updated_at: string
  preview_url: string | null
}

export type FileSnapshot = { path: string; content: string; revision: string; truncated: boolean }

export type AssetKind = 'image' | 'model' | 'audio' | 'file'

export type Asset = {
  id: string
  kind: AssetKind
  name: string
  path: string
  url: string
  preview_url: string | null
  source: string
  prompt: string
  meta: Record<string, unknown>
  created_at: string
}

export type FileNode = {
  path: string
  name: string
  type: 'file' | 'dir'
  size?: number
  children?: FileNode[]
}

export type BuildAction = 'validate' | 'run' | 'export'

export type BuildResult = {
  ok: boolean
  action: string
  log: string
  artifacts: string[]
  url?: string | null
}

export type TaskStatus = 'pending' | 'running' | 'completed' | 'incomplete' | 'failed' | 'cancelled' | 'skipped'

export type EngineChecks = Record<string, BuildResult & { revision: string }>
export type AcceptanceCriterion = {
  id: string; description: string; procedure: string; required: boolean; regression: boolean
  method: 'engine_validate' | 'engine_run' | 'playtest' | 'source_review' | 'human_review'
}
export type AcceptanceContract = {
  goal: string; scope: 'game' | 'increment' | 'asset' | 'presentation'; criteria: AcceptanceCriterion[]
  web_coverage?: { devices: ('desktop' | 'mobile')[]; areas: string[] } | null
}
export type AcceptanceResult = AcceptanceCriterion & {
  status: 'passed' | 'failed' | 'unverified'; detail: string; evidence: string[]; revision: string
}
export type QAReport = {
  passed: boolean
  summary: string
  issues: { severity: 'blocker' | 'major' | 'minor'; owner: string; detail: string }[]
  checks?: EngineChecks
  contract_hash?: string
  acceptance_results?: AcceptanceResult[]
}

export type PlaytestEvidence = {
  id: string; name: string; device: 'desktop' | 'mobile'; ok: boolean; revision: string
  report_url: string; screenshots: { file: string; label: string; url: string }[]
  checks: { area: string; label: string; passed: boolean; actual: unknown }[]
  errors: string[]
  visual_review?: { observations: string; issues: string[]; limitations: string }
}
export type ExperienceReport = {
  passed: boolean; summary: string; revision: string; evidence: PlaytestEvidence[]
  issues: QAReport['issues']; suggestions: string[]; unverified: string[]
}

export type Task = {
  id: string
  role: string
  title: string
  instructions: string
  depends_on: string[]
  status: TaskStatus
  result: string
  error: string
  artifacts: string[]
  required_artifacts?: string[]
  termination_reason?: string
  steps?: number
  diagnostics?: { context_compactions: number; model_retries: number; peak_request_chars: number; context_overflow_retries?: number; summary_calls?: number; summary_fallbacks?: number }
  engine_checks?: EngineChecks
  qa?: QAReport
  experience?: ExperienceReport
  playtests?: PlaytestEvidence[]
  /** 已被制作人的补救计划替代，不再计入交付 */
  superseded?: boolean
  started_at: string | null
  finished_at: string | null
}

export type TeamNote = { task_id: string; role: string; kind: 'decision' | 'interface' | 'issue' | 'handoff' | 'rejected'; text: string; ts: string }

export type RunStatus = 'queued' | 'planning' | 'awaiting_approval' | 'running' | 'completed' | 'incomplete' | 'failed' | 'cancelled' | 'interrupted'
export type RunMode = 'team' | 'expert'
export type CallResolution = { session_id: string; key: string; decision: 'retry' | 'skip' }

export type PlanQuestion = { id: string; question: string; options: string[]; recommended: number; reason?: string }

/** A producer plan waiting for the creator's approval (runs started with review_plan). */
export type PlanProposal = {
  round: number
  max_rounds: number
  summary: string
  tasks: { id: string; role: string; title: string; instructions: string; depends_on: string[] }[]
  acceptance: AcceptanceContract | null
  questions: PlanQuestion[]
  history: { round: number; feedback: string; summary: string }[]
}

export type SteeringInput = { id: string; seq: number; text: string; created_at: string; status: 'queued' | 'scheduled'; tasks: string[] }

export type Run = {
  acceptance?: AcceptanceContract | null
  acceptance_history?: { contract: AcceptanceContract; steering_revision: number }[]
  steering?: SteeringInput[]
  review_plan?: boolean
  plan_proposal?: PlanProposal | null
  runtime_version?: number
  resume_count?: number
  recovery_error?: string
  pending_calls?: { session_id: string; key: string; tool: string; arguments: string }[]
  runtime_settings?: Settings['agent']
  quality?: GameQuality
  production?: { id: GameQuality; version: number; label: string; target: string; polish: boolean; max_steps: number; max_fix_rounds: number }
  id: string
  project_id: string
  prompt: string
  mode: RunMode
  role: string | null
  skill_ids?: string[] | null
  team_id?: string | null
  status: RunStatus
  plan_summary: string
  tasks: Task[]
  summary: string
  error: string
  created_at: string
  finished_at: string | null
  usage: { prompt_tokens: number; completion_tokens: number }
  events?: RuoEvent[]
  context?: RunContext
  final_qa_id?: string
  notes?: TeamNote[]
  replans?: { round: number; summary: string; replaced: string[]; tasks: string[] }[]
}

// Named RuoEvent to avoid clashing with the DOM Event type.
export type RuoEvent = {
  seq: number
  ts: string
  project_id: string
  run_id: string | null
  task_id: string | null
  agent: string | null
  type: string
  data: Record<string, any>
}

export const ACTIVE_RUN_STATUSES: RunStatus[] = ['queued', 'planning', 'awaiting_approval', 'running']
// Suspended runs also stop streams and refresh their saved detail.
export const TERMINAL_RUN_STATUSES: RunStatus[] = ['completed', 'incomplete', 'failed', 'cancelled', 'interrupted']
export const TERMINAL_TASK_STATUSES: TaskStatus[] = ['completed', 'incomplete', 'failed', 'cancelled', 'skipped']

// Storage types
export type StorageInfo = {
  total_bytes: number
  used_bytes: number
  project_bytes: number
  asset_bytes: number
  cache_bytes: number
  available_bytes: number
  other_bytes: number
  data_path: string
  skipped_entries: number
  usage_by_project: { project_id: string; name: string; bytes: number }[]
}

// Built-in example games (core/ruojing/examples)
export type ExampleGame = {
  id: string
  name: string
  summary: string
  description: string
  tags: string[]
  accent: string
  icon: string
  price_cents: number
}

// Community types: local posts plus live project and store status
export type CommunityPost = {
  id: string
  author: string
  author_avatar?: string
  title: string
  description: string
  project_id: string
  preview_url: string | null
  tags: string[]
  likes: number
  liked: boolean
  views: number
  comments: number
  created_at: string
  updated_at: string
  project_available: boolean
  engine: string | null
  playable: boolean
  price_cents: number | null
  store_ready: boolean
}

export type Comment = {
  id: string
  post_id: string
  author: string
  author_avatar?: string
  content: string
  created_at: string
}

declare global {
  interface Window {
    ruojing?: {
      coreUrl?: string
      authToken?: string
      platform?: string
      openPath?: (p: string) => Promise<string> | void
      selectDirectory?: (defaultPath?: string) => Promise<string | null>
    }
  }
}
export type CommerceProduct = { id: string; title: string; description: string; price_cents: number; support: string }
export type CommerceState = { product: CommerceProduct | null; default_title: string; issues: string[]; trial: boolean }
