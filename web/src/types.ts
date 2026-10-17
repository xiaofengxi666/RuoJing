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
    max_stream_retries: number
    role_models: { producer: string; engineer: string; qa: string; summary: string }
    task_models: { routing: string; focused: string; complex: string }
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

export type EnginePathKey = Exclude<keyof Settings['engines'], 'godot_source' | 'cocos_source'>
export type EnginePaths = Record<EnginePathKey, string | null>

type DeepPartial<T> = T extends readonly unknown[] ? T : T extends object ? { [K in keyof T]?: DeepPartial<T[K]> } : T
export type SettingsPatch = DeepPartial<Settings>
export type MemoryItem = { id: string; text: string; enabled: boolean }
// always：每次任务整段注入；on_demand：列入目录，由专家按需加载。内置固定常驻，插件固定按需。
export type SkillActivation = 'always' | 'on_demand'
export type SkillFields = { name: string; description: string; instructions: string; roles: string[]; engines: string[]; enabled: boolean; activation: SkillActivation }
// pack：随安装包内置的第三方技能包（默认不启用、固定按需加载）；references 为可用 use_skill 读取的资料路径。
export type SkillPack = { id: string; name: string; label: string; license: string; homepage: string }
export type Skill = SkillFields & { id: string; builtin: boolean; version: number; updated_at?: string; plugin_id?: string; plugin_name?: string; source_run_id?: string
  pack?: SkillPack; category?: string; category_label?: string; upstream?: string; references?: string[] }
export type WorkspaceSkillFields = SkillFields & { source_run_id?: string }
export type SkillDraft = { draft: Omit<SkillFields, 'engines' | 'enabled'> & Partial<SkillFields> | null; reason: string; source_run_id: string }
// cached_tokens：服务商报告的提示词缓存命中输入 Token，已含在 prompt_tokens 内
export type UsageBucket = { calls: number; failed: number; prompt_tokens: number; completion_tokens: number; cached_tokens: number; unknown_calls: number; elapsed_ms: number }
export type WorkspaceUsage = { totals: UsageBucket; models: Record<string, UsageBucket>; run_count: number; legacy_runs: number
  runs: (UsageBucket & { run_id: string; prompt: string; status: string; channel: string; created_at: string; strategy: string | null; models: Record<string, UsageBucket>; tasks: (UsageBucket & { session: string; label: string })[]; legacy_usage: { prompt_tokens: number; completion_tokens: number } | null })[]
  extra: { purpose: string; model: string; status: string; at: string; run_id?: string; prompt_tokens: number | null; completion_tokens: number | null }[] }
export type TeamFields = { name: string; description: string; engine: EngineId; instructions: string; members: { role: string; instructions: string }[]; skill_ids: string[]; enabled: boolean }
export type TeamProfile = TeamFields & { id: string; version: number; updated_at: string }
export type MCPFields = { name: string; description: string; enabled: boolean; transport: 'http' | 'stdio'; url: string; command: string; args: string[]; env: Record<string, string>; headers: Record<string, string>; roles: string[] }
export type MCPServer = MCPFields & { id: string; version: number; updated_at: string }
export type MCPDiscovery = { tools: { name: string; description?: string; inputSchema?: Record<string, unknown> }[]; truncated: boolean; protocol: string }
export type PluginManifest = { name: string; description: string; version: string; skills: Omit<SkillFields, 'activation'>[] }
export type Plugin = Omit<PluginManifest, 'version'> & { id: string; version: number; manifest_version: string; enabled: boolean }
export type KnowledgeStatus = 'draft' | 'published' | 'archived'
// roles / engines 为空表示适用于所有专家与引擎。
export type KnowledgeFields = { title: string; content: string; source: string; tags: string[]; roles: string[]; engines: string[]; project_id: string | null; status: KnowledgeStatus }
export type KnowledgeOrigin = { source_id: string; path: string; sha256: string; collected_at: string; part: number; total_parts: number }
export type KnowledgeCitation = { knowledge_id: string; version: number; valid: boolean; issues: { kind: string; message: string }[]; references: { label: string; target: string; state: string; message: string; targets: string[]; checked_at?: string }[] }
export type KnowledgeSpace = { revision: string; generated_at: string; record_count: number; merged_count: number; nodes: { id: string; title: string; version: number; status: KnowledgeStatus; topics: string[]; keywords: string[]; content_key: string; members: string[]; source: string }[]; edges: { source: string; target: string; kind: string; label: string; score?: number }[]; topics: { id: string; name: string; documents: string[] }[]; citations: KnowledgeCitation[] }
export type KnowledgeVersion = KnowledgeFields & { id: string; version: number; created_at: string; updated_at: string; origin?: KnowledgeOrigin }
export type Knowledge = KnowledgeVersion & { history: KnowledgeVersion[] }
export type KnowledgeIndexEntry = Omit<KnowledgeVersion, 'content'> & { content_hash: string; chars: number; digest: string }
export type KnowledgeProvider = 'local' | 'github' | 'juejin' | 'atomgit' | 'feishu'
export type KnowledgeSourceFields = { name: string; provider: KnowledgeProvider; root_dir: string; url: string; ref: string; subdir: string; article_urls: string[]; author_url: string; max_articles: number; app_id: string; app_secret?: string; token?: string; interval_seconds: number; project_id: string | null; roles: string[]; engines: string[]; tags: string[]; auto_publish: boolean; use_enabled: boolean }
export type KnowledgeSourceIssue = { path: string; kind: 'conflict' | 'missing' | 'error'; message: string }
export type KnowledgeSource = Omit<KnowledgeSourceFields, 'token' | 'app_secret'> & { id: string; version: number; created_at: string; running: boolean; has_token: boolean; has_app_secret: boolean; next_sync_at: string | null; last_status: 'idle' | 'completed' | 'cancelled' | 'failed'; last_attempt_at?: string; detached_paths: string[]; last_error: string; file_count: number; document_count: number; last_result: { at: string; trigger?: 'manual' | 'scheduled'; created: number; updated: number; unchanged: number; detached: number; retained?: number; issues: KnowledgeSourceIssue[] } | null }
// skills 为预先选定、整段注入的 Skill；skill_catalog 为自动模式下冻结、由专家按需加载的目录。
// knowledge 为整段注入的本项目知识（旧版运行为按需求截取的片段）；knowledge_catalog 为冻结、由专家按需读取的知识目录。
export type RunContext = { captured_at: string; workspace?: Pick<WorkspaceContext, 'project_id' | 'version' | 'policy' | 'legacy'>; knowledge_enabled?: boolean; skills: Skill[]; skill_catalog?: Skill[]; memories: MemoryItem[]; project_memories?: ProjectMemory[]; knowledge: (KnowledgeVersion & { truncated?: boolean })[]; knowledge_catalog?: (KnowledgeVersion & { digest: string })[]; knowledge_index?: KnowledgeIndexEntry[]; omitted_knowledge: number; omitted_skills: number; team?: TeamProfile }
export type SkillLoad = { skill_id: string; name: string; version: number; role: string; task_id: string | null; session_id: string; ts: string }
export type KnowledgeRead = { knowledge_id: string; title: string; version: number; role: string; task_id: string | null; session_id: string; ranges: [number, number][]; chars: number; ts: string }

export type MemoryState = 'active' | 'resolved' | 'superseded' | 'merged'
export type MemoryRevision = { revision: number; text: string; enabled: boolean; state?: MemoryState; updated_at?: string }
export type ProjectMemory = { id: string; project_id: string; kind: 'decision' | 'rejected' | 'failure' | 'correction'; text: string; enabled: boolean; state?: MemoryState; merged_into?: string; dream_id?: string; state_updated_at?: string; created_at: string; run_id: string; task_id: string | null; source: string; run_status: string; version_id: string | null; confirmed_versions?: string[]; resolved_version?: string; stale?: boolean; may_recur?: boolean; revision?: number; history?: MemoryRevision[]; used_by?: { run_id: string; revision: number; captured_at: string }[] }

export type WorkspacePolicy = { shared_skills: boolean; shared_memory: boolean; shared_knowledge: boolean; shared_mcps: boolean }
export type MemoryDream = { id: string; trigger: 'manual' | 'idle'; at: string; scanned: number; changes: { memory_id: string; merged_into: string; revision: number; text: string; kept_text: string }[]; undone_at: string | null; restored: string[]; skipped: string[] }
export type WorkspaceReport = { name: string; schedule_id: string; schedule_name: string; run_id: string; status: string; occurrence: number; created_at: string; size: number }
export type WorkspaceContext = { project_id: string; version: number; legacy: boolean; auto_dream?: boolean; policy: WorkspacePolicy; skills: Skill[]; scheduler?: { running: boolean; error: string } }
export type WorkspaceSchedule = { id: string; name: string; project_id: string; version: number; enabled: boolean; task: { prompt: string; mode: string; review_plan: boolean }; next_run_at: string; interval_seconds: number; max_runs: number; run_count: number; active_run_id: string | null; last_run_id: string | null; last_status: string; last_error: string; pending: unknown; last_report?: string; history: { run_id: string; status: string; at: string; report?: string | null }[] }
export type ScheduleFields = { name: string; task: { prompt: string; mode: 'auto'; review_plan: boolean }; start_at: string; interval_seconds: number; max_runs: number }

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
export type RunMode = 'auto' | 'team' | 'expert'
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

export type SteeringInput = {
  id: string
  seq: number
  text: string
  created_at: string
  updated_at?: string
  status: 'queued' | 'scheduled' | 'withdrawn'
  received?: boolean
  tasks: string[]
}

/** 运行引用的用户附件：资产库条目或工程文件，创建运行时冻结名称与类型。 */
export type AttachmentRef = { kind: 'asset' | 'file'; ref: string }
export type RunAttachment = AttachmentRef & { name: string; asset_kind?: AssetKind; source?: string }

export type Run = {
  requested_mode?: RunMode
  routing?: { version: number; strategy: 'pending' | 'focused' | 'team'; reason: string; escalated?: boolean;
    history: { strategy: string; reason: string; at: string }[] }
  session_model_calls?: Record<string, { model: string; purpose: string; role: string; tier: string | null;
    status: string; prompt_tokens: number | null; completion_tokens: number | null; cached_tokens?: number; retries: number; elapsed_ms: number }[]>
  acceptance?: AcceptanceContract | null
  acceptance_history?: { contract: AcceptanceContract; steering_revision: number }[]
  steering?: SteeringInput[]
  review_plan?: boolean
  goal_mode?: boolean
  knowledge_enabled?: boolean
  attachments?: RunAttachment[]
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
  skill_loads?: SkillLoad[]
  knowledge_reads?: KnowledgeRead[]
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

// Game rule canvas (core/ruojing/canvas_api.py): one game as a workflow of rule / value nodes
export type CanvasNodeType = 'game' | 'params' | 'entity' | 'level' | 'rule' | 'note'
export type CanvasItemKind = 'number' | 'boolean' | 'text'
/** Where a value lives in the game source: `anchor` is a unique snippet whose last literal is the value. */
export type CanvasBinding = { file: string; anchor: string }
export type CanvasItem = {
  id: string
  key: string
  label: string
  kind: CanvasItemKind
  value: number | boolean | string
  unit?: string
  min?: number | null
  max?: number | null
  step?: number | null
  binding?: CanvasBinding | null
  hint?: string
}
export type CanvasNodeData = {
  game: { summary: string; goal: string }
  params: { items: CanvasItem[] }
  entity: { description: string; items: CanvasItem[] }
  level: { description: string; items: CanvasItem[] }
  rule: { when: string; then: string; enabled: boolean }
  note: { text: string }
}
type CanvasNodeOf<T extends CanvasNodeType> = {
  id: string
  type: T
  name: string
  x: number
  y: number
  collapsed?: boolean
  data: CanvasNodeData[T]
  /** Data as of the last sync with the game; null/absent = a new node the game does not have yet. */
  synced?: CanvasNodeData[T] | null
}
export type CanvasNode = { [T in CanvasNodeType]: CanvasNodeOf<T> }[CanvasNodeType]
export type CanvasEdge = { id: string; from: string; to: string }
export type CanvasViewport = { x: number; y: number; zoom: number }
export type CanvasRemoved = { type: CanvasNodeType; name: string; summary: string }
export type CanvasDoc = {
  version: 1
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  viewport?: CanvasViewport | null
  /** Synced nodes the user deleted; the next sync asks the expert to remove them from the game. */
  removed: CanvasRemoved[]
}
/** A node proposed by the model, before it gets an id and a position. */
export type CanvasDraftNode = { type: CanvasNodeType; name: string; data: CanvasNodeData[CanvasNodeType] }
export type CanvasExtract = { nodes: CanvasDraftNode[]; edges: [number, number][]; source: 'ai' | 'scan'; warning: string }
export type CanvasApplyResult = { results: { id: string; ok: boolean; anchor?: string; error?: string }[]; files: string[]; version_id: string | null }
export type CanvasProposal = { summary: string; changes: { id: string; name: string; data: CanvasNodeData[CanvasNodeType] }[]; new_nodes: CanvasDraftNode[] }
