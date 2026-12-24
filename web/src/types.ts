// Types mirroring docs/api.md
import type { components, paths } from './generated/creator-api'
import type { RuoEvent } from './ruo-events'

type Schemas = components['schemas']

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

export type EngineId = NonNullable<Schemas['ProjectIn']['engine']>
export type ToolchainEnvironment = {
  platform: string
  execution_host: 'backend'
  components: Record<string, { name: string; configured: boolean; path: string | null; help: string; download_url: string }>
  ready: Record<string, boolean>
  notes: string[]
}
export type OperationObservation = {
  operation: string
  target: string | null
  project_id: string | null
  status: 'succeeded' | 'failed' | 'cancelled'
  error_code: string | null
  error_category: string | null
  uncertain: boolean
  dispatched: boolean
  artifacts: string[]
  usage: Record<string, number>
  elapsed_ms: number
  finished_at: string
}
export type BuiltinCapabilityId = 'image' | 'model3d' | 'blender' | 'sfx' | 'music' | 'tts' | 'video'
export type ExternalCapabilityId = BuiltinCapabilityId | `mcp:${string}`
export type CapabilityCatalogItem = {
  id: ExternalCapabilityId
  label: string
  description: string
  configured: boolean
  provider: string | null
  tools: string[]
  roles: string[]
  settings_section: string
  fallback: string
  source?: 'builtin' | 'mcp'
  server_id?: string
  trusted?: boolean
}
export type SkillCapability = { id: ExternalCapabilityId; required: boolean; fallback?: string }
export type CapabilityCheck = Schemas['CapabilityCheck']
export type CapabilitySettings = CapabilityCheck['settings_section']
export type CreationCapabilityInput = Schemas['CreationCapabilityInput']
export type CapabilityStatus = {
  id: string
  name: string
  kind: 'llm' | 'image' | 'model3d' | 'blender' | 'engine' | 'tts' | 'game_audio' | 'video' | 'mcp'
  configured: boolean
  connection: 'unknown' | 'reachable' | 'unreachable' | 'not_required'
  connection_checked_at: string | null
  operations: Record<string, boolean | null>
  last_execution: OperationObservation | null
  executions: OperationObservation[]
  targets?: Record<string, EngineTargetStatus>
}
export type CapabilityInventory = {
  capabilities: CapabilityStatus[]
  summary?: CapabilityCatalogItem[]
  connection_ttl_seconds: number
  execution_scope: 'current_process'
  checked_without_generation: boolean
}
export type Dimension = NonNullable<Schemas['ProjectIn']['dimension']>
export type DoctorTask = 'auto' | 'playtest' | 'blender' | 'engine'
export type DoctorScope = 'expert' | 'canvas' | 'team' | 'agent'
export type DoctorSettings = 'llm' | 'engines' | 'extensions'
export type ProjectDoctorReport = {
  project_id: string
  task: Exclude<DoctorTask, 'auto'>
  scope: DoctorScope
  role?: string | null
  team_id?: string | null
  models: { role: string; model: string; source: string; node_ids: string[] }[]
  status: 'ok' | 'warn' | 'fail'
  checks: { id: string; name: string; status: 'ok' | 'warn' | 'fail'; detail: string; settings: DoctorSettings }[]
}
export type GameQuality = NonNullable<Schemas['ProjectIn']['quality']>

export type EngineTargetStatus = {
  supported: boolean
  configured: boolean
  connection: 'not_required'
  available: boolean
  detail: string
  actions: Partial<Record<BuildAction, boolean>>
}

export type Engine = {
  id: EngineId
  name: string
  dimensions: Dimension[]
  available: boolean
  detail: string
  targets?: Record<string, EngineTargetStatus>
}

export type ProviderInfo = { id: string; name: string; configured: boolean; modes?: string[] }
export type Providers = { image: ProviderInfo[]; video: ProviderInfo[]; model3d: ProviderInfo[]; tts: ProviderInfo[] }

export type TeamFusionSettings = { enabled: boolean; lead_model: string; executor_model: string }

export type ModelProtocol = 'openai' | 'openai_responses' | 'anthropic' | 'google'
export type SpeechProvider = 'fishaudio' | 'minimax' | 'volcengine' | 'qwentts'
type SpeechConnection = { base_url: string; api_key: string; voice: string }
export type ExpertConnection = { role: string; model: string; base_url: string; api_key: string; protocol?: ModelProtocol }
export type Settings = {
  llm: {
    protocol: ModelProtocol
    base_url: string
    api_key: string
    model: string
    vision_model: string
    temperature: number
    max_tokens: number
    max_retries: number
    max_stream_retries: number
  max_rate_limit_retries: number
  /** 工具回合后等待首个有效模型事件的秒数；0 按近期延迟分布自动标定 */
  post_tool_first_event_timeout?: number
    truncation_max_tokens: number
    use_environment_proxy?: boolean
    /** 白名单模型的显式提示词缓存断点（默认关闭，与隐式缓存互斥） */
    explicit_cache: boolean
    reasoning_effort: 'auto' | 'off' | 'low' | 'medium' | 'high' | 'max' | 'ultra' | 'persistent'
    role_models: { producer: string; engineer: string; qa: string; summary: string; canvas: string }
    expert_connections?: ExpertConnection[]
    task_models: { routing: string; focused: string; complex: string }
    team_fusion: TeamFusionSettings
    /** 用户维护的模型能力表；pattern 按模型名包含匹配，先匹配先生效 */
    model_limits: ModelLimit[]
    model_prices: ModelPrice[]
  }
  image: {
    default: 'dashscope' | 'openai' | 'comfyui' | 'kling' | 'qwen_maas'
    qwen_maas: { model: string; edit_model: string }
    dashscope: { api_key: string; model: string; base_url: string }
    openai: { api_key: string; base_url: string; model: string }
    kling: { api_key: string; base_url: string; model: string }
    comfyui: { base_url: string; checkpoint: string; workflow_path: string }
  }
  video: {
    default: 'openai' | 'kling' | 'vidu' | 'pixverse'
    vidu: { model: string }
    pixverse: { model: string }
    openai: { api_key: string; base_url: string; model: string }
    kling: { api_key: string; base_url: string; model: string }
  }
  tts: {
    default: SpeechProvider
    fishaudio: SpeechConnection & { model: string }
    minimax: SpeechConnection & { model: string }
    volcengine: SpeechConnection & { app_id: string; resource_id: string }
    qwentts: SpeechConnection & { model: string }
  }
  game_audio: Record<'music' | 'sfx', { provider: 'custom' | 'elevenlabs'; api_key: string; base_url: string; model: string }>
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
    ffmpeg_path: string
    ffprobe_path: string
    wechat_cli_path: string
    wechat_automator_path: string
    android_sdk_path: string
    android_java_path: string
    android_gradle_path: string
    android_studio_path: string
    android_serial: string
    android_avd: string
    godot_source: string
    cocos_source: string
  }
  concurrency: { tasks: number; subagents: number; llm: number; image: number; model3d: number; blender: number; engine: number
    video: number; tts: number; image_dashscope: number; image_openai: number; image_comfyui: number; image_kling: number
    model3d_tripo: number; model3d_meshy: number; model3d_hunyuan3d_local: number }
  agent: { web_art_direction: boolean; web_game_mind: boolean; web_game_mind_draft: boolean; web_game_mind_handoff: boolean; web_game_mind_motion: boolean; web_player_observer: boolean; web_game_mind_art_guidance: boolean; web_game_mind_preview_guidance: boolean; web_free_creation: boolean; web_playtest_polish: boolean; web_delivery_polish: boolean; web_decision_probe: boolean; web_level_transfer: boolean; web_decision_recheck: boolean; execution_plan: boolean; agent_goal_loop: boolean; max_steps: number; max_fix_rounds: number; max_replans: number; context_budget: number; auto_compact_token_limit: number; max_parallel_tools: number; llm_compaction: boolean; max_context_retries: number; max_continuations: number; max_task_output_tokens: number; max_task_seconds: number; max_run_tokens: number; max_session_resumes: number; session_resume_escalate_model: boolean; directed_team_notes: boolean; staged_run_workspace: boolean; auto_direct_web: boolean; producer_handoff_review: boolean; auto_permission_reviewer: boolean; on_demand_tools: boolean; deferred_mcp_tools: boolean; quality_report_preview: boolean; tool_output_synopsis: boolean; task_continuity: boolean; inspect_run_status: boolean; memory_hybrid: boolean; memory_shadow: boolean; status_line: boolean; native_image_input: boolean; window_scaled_limits: boolean; claude_code_command: string; jiuwenswarm_acp_command: string; jiuwenswarm_gateway_url: string; deepseek_harness_provider: string; deepseek_harness_model: string; deepseek_harness_profile: string; deepseek_harness_reasoning_effort: string; deepseek_harness_base_url: string; deepseek_harness_api_key: string; deepseek_harness_dsh_home: string; max_subagents: number; max_subagent_steps: number; max_subagent_output_tokens: number; max_subagent_seconds: number }
  creation: { engine: EngineId; dimension: Dimension; mode: RunMode; quality: GameQuality; project_directory: string }
  appearance: { theme: 'light' | 'dark' | 'system'; reduce_motion: boolean }
  memory: { enabled: boolean; items: MemoryItem[] }
  skill_market: { base_url: string; api_key: string; oauth_provider: 'gitcode' | 'github' | 'agentos' }
}

export type EnginePathKey = 'godot_path' | 'blender_path' | 'cocos_creator_path' | 'unity_path' | 'unreal_path' | 'browser_path' | 'node_path' | 'ffmpeg_path' | 'ffprobe_path'
export type EnginePaths = Record<EnginePathKey, string | null>

type DeepPartial<T> = T extends readonly unknown[] ? T : T extends object ? { [K in keyof T]?: DeepPartial<T[K]> } : T
export type SettingsPatch = DeepPartial<Settings>
export type MemoryItem = { id: string; text: string; enabled: boolean }
// always：每次任务整段注入；on_demand：列入目录，由专家按需加载。内置固定常驻，插件固定按需。
export type SkillActivation = 'always' | 'on_demand'
export type SkillParameter = { key: string; label: string; options?: string[] }
export type SkillInputValues = { skill_id: string; version: number; values: Record<string, string> }
export type SkillFields = { name: string; description: string; instructions: string; roles: string[]; engines: string[]; enabled: boolean; activation: SkillActivation; parameters?: SkillParameter[]; capabilities?: SkillCapability[] }
// pack：随安装包内置的技能包（默认不启用、固定按需加载），original 为 true 时是若境原创、没有第三方上游；references 为可用 use_skill 读取的资料路径。
export type SkillPack = { id: string; name: string; label: string; license: string; homepage: string; original?: boolean }
export type MarketSource = { market_url: string; asset_id: string; version: string; sha256: string; installed_at: string; locally_modified: boolean; skill_path?: string; suggested_dimension?: Dimension }
export type CatalogSkill = { key: string; name: string; description: string; prompts: string[]; roles?: string[]; engines?: string[]; suggested_dimension?: Dimension }
export type CatalogPlugin = {
  id: string; name: string; author: string; version: string; description: string; category: string; icon: string | null
  license: string; prompts: string[]; notes: string[]; skills: CatalogSkill[]
  servers: { key: string; transport: 'http' | 'stdio'; url?: string; command?: string; args?: string[] }[]
  sha256: string | null
}
export type Skill = SkillFields & { id: string; builtin: boolean; version: number; updated_at?: string; plugin_id?: string; plugin_name?: string; source_run_id?: string; project_presets?: string[]; team_presets?: string[]
  pack?: SkillPack; category?: string; category_label?: string; upstream?: string; references?: string[]
  marketplace?: MarketSource }
export type WorkspaceSkillFields = SkillFields & { source_run_id?: string }
export type FailureEvidence = { run_id: string; task_id: string | null; source: string; run_status: string; task_status: string | null; detail: string; termination_reason: string; harness_sha: string | null; at: string }
export type DeliveryArm = { delivered: boolean | null; passed_checks: number; checks: number; failed_checks: string[]; requests: number | null; total_tokens: number | null }
export type DeliveryPair = { case: string; repetition: number; verdict: string; baseline: DeliveryArm; candidate: DeliveryArm; gained_checks: string[] | null; regressed_checks: string[] | null }
type DeliveryTotals = { deliveries: number | null; recorded_deliveries?: number; requests: number | null; total_tokens: number | null }
export type DeliveryEffect = { verdict: string; planned_pairs: number; comparable_pairs: number; baseline: DeliveryTotals; candidate: DeliveryTotals }
type EvaluationDelivery = { delivery_effect?: DeliveryEffect; delivery_pairs?: DeliveryPair[] }
export type SkillEvaluationReport = { id: string; mode?: string; engine?: string; baseline_hash?: string; candidate_hash?: string; gate?: EvaluationDelivery; derived_delivery?: EvaluationDelivery }
export type FailureComparison = { candidate_id: string; candidate_name: string; evaluation_id: string; finished_at: string; verdict: string | null }
export type FailurePattern = { id: string; digest: string; project_id: string; engine: string; role: string; category: string; title: string; occurrences: number; run_count: number; latest_at: string; evidence: FailureEvidence[]; evidence_omitted: number; draft: SkillFields | null; comparisons?: FailureComparison[] }
export type FailurePatternsReport = { project_id: string; scanned_runs: number; omitted_runs: number; omitted_patterns: number; patterns: FailurePattern[] }
export type SkillCandidate = { id: string; version: number; status: 'draft' | 'evaluating' | 'interrupted' | 'failed' | 'evaluated' | 'published'; can_resume?: boolean; skill: WorkspaceSkillFields; target_id: string | null; baseline: Skill | null; source_evidence?: Omit<FailurePattern, 'draft'>; evaluation_scope?: { development: string[]; holdout: string[] }; gate?: { eligible: boolean; reasons: string[]; delivery_effect?: DeliveryEffect; metrics?: Record<string, { attempts: number; successes: number; model_requests: number | null; total_tokens: number | null }> }; evaluations: { id: string }[] }
export type TokenBudget = { limit: number; used: number; reserved: number; remaining: number; exhausted: boolean; blocked: boolean; required: number; estimated_tokens: number; unknown_requests: number; global_blocked?: boolean; stages?: Record<string, TokenBudget> }
export type SkillDraft = { draft: Omit<SkillFields, 'engines' | 'enabled'> & Partial<SkillFields> | null; reason: string; source_run_id: string }
// cached_tokens：服务商报告的提示词缓存命中输入 Token；cache_creation_tokens：显式缓存新写入的输入 Token。两者都已含在 prompt_tokens 内
export type UsageBucket = { costs?: CostEstimate; calls: number; failed: number; prompt_tokens: number; completion_tokens: number; cached_tokens: number; cache_creation_tokens?: number; cache_covered_prompt_tokens?: number; cache_reported_calls?: number; network_attempts?: number; unknown_attempt_calls?: number; unknown_calls: number; elapsed_ms: number }
export type WorkspaceUsage = { totals: UsageBucket; models: Record<string, UsageBucket>; run_count: number; legacy_runs: number
  runs: (UsageBucket & { run_id: string; prompt: string; status: string; channel: string; created_at: string; strategy: string | null; models: Record<string, UsageBucket>; tasks: (UsageBucket & { session: string; label: string })[]; legacy_usage: { prompt_tokens: number; completion_tokens: number } | null })[]
  extra: { purpose: string; model: string; status: string; at: string; run_id?: string; prompt_tokens: number | null; completion_tokens: number | null }[] }
export type TeamFields = { name: string; description: string; engine: EngineId; instructions: string; members: { role: string; instructions: string }[]; skill_ids: string[]; skill_presets?: string[]; capabilities?: ExternalCapabilityId[]; enabled: boolean }
export type TeamProfile = TeamFields & { id: string; version: number; updated_at: string; marketplace?: MarketSource }
export type ModelLimit = { pattern: string; context_window: number; max_output: number; tool_output_tokens?: number | null; vision?: boolean | null; tools?: boolean | null; reasoning?: boolean | null }
export type ModelPrice = { model: string; base_url: string; currency: string; input: number | null; output: number | null; cache_read: number | null; cache_write: number | null; source: string }
export type CostEstimate = { currencies: Record<string, { amount: number; calls: number }>; unpriced_calls: number; reasons: Record<string, number> }
export type TaskDiff = { index: number; path: string; status: 'added' | 'deleted' | 'modified'; before_size: number; after_size: number;
  before_revision: string | null; after_revision: string | null; diff: string; binary: boolean; truncated: boolean; reason: string | null; tool: string; at: string }
export type TaskNetChange = { path: string; status: 'added' | 'deleted' | 'modified' | 'restored' | 'temporary' | 'needs_review'; operations: number }
export type TaskDiffs = { run_id: string; task_id: string; changes: TaskDiff[]; net_changes: TaskNetChange[]; incomplete: boolean; limited: boolean }
export type MCPFields = { name: string; description: string; enabled: boolean; trusted: boolean; transport: 'http' | 'stdio'; url: string; command: string; args: string[]; env: Record<string, string>; headers: Record<string, string>; roles: string[] }
export type MCPServer = MCPFields & { id: string; version: number; updated_at: string; plugin_id?: string; catalog_connection?: { plugin: string; key: string } }
export type MCPDiscovery = { tools: { name: string; description?: string; inputSchema?: Record<string, unknown> }[]; truncated: boolean; protocol: string }
export type PluginCanvasPreset = { name: string; description: string; kind: 'rule' | 'params' | 'entity' | 'level';
  role?: string | null; skill_names?: string[]; skill_ids?: string[]; tools?: string[]; model?: string | null; group?: string | null; data: Record<string, unknown> }
export type PluginPanel = { key: string; name: string; html: string }
export type PluginProjectType = { id: string; name: string; plugin_name: string; engine: EngineId; dimension: Dimension }
export type PluginManifest = { name: string; description: string; version: string; host_api_version?: number; skills: Omit<SkillFields, 'activation'>[]; canvas?: PluginCanvasPreset[];
  panels?: PluginPanel[]; project_types?: { key: string; name: string; engine: string; dimension?: Dimension; files: Record<string, string> }[];
  mcp_servers?: (Pick<MCPFields, 'name' | 'description'> & Partial<MCPFields>)[] }
export type Plugin = Omit<PluginManifest, 'version' | 'mcp_servers'> & { id: string; version: number; manifest_version: string; enabled: boolean; mcp_server_ids?: string[]; marketplace?: MarketSource }
// Blender 实时通道（dsh-blender-plugin）：启用后 3D 建模师才获得 blender_rt_* 工具。
export type BlenderRTExtension = { enabled: boolean; version: number; updated_at: string | null; backend_url: string }
export type BlenderRTStatus = { summary: string; protocol: string | null; ping_ms: number | null }
export type BlenderRTLaunch = BlenderRTStatus & { launched: boolean; pid: number | null }
export type KnowledgeStatus = 'draft' | 'published' | 'archived'
// roles / engines 为空表示适用于所有专家与引擎。
export type KnowledgeFields = { title: string; content: string; source: string; tags: string[]; roles: string[]; engines: string[]; project_id: string | null; status: KnowledgeStatus }
export type KnowledgeOrigin = { source_id: string; path: string; sha256: string; collected_at: string; part: number; total_parts: number }
export type KnowledgeCitation = { knowledge_id: string; version: number; valid: boolean; issues: { kind: string; message: string }[]; references: { label: string; target: string; state: string; message: string; targets: string[]; checked_at?: string }[] }
export type KnowledgeSpace = { revision: string; generated_at: string; record_count: number; merged_count: number; nodes: { id: string; title: string; version: number; status: KnowledgeStatus; topics: string[]; keywords: string[]; content_key: string; members: string[]; source: string }[]; edges: { source: string; target: string; kind: string; label: string; score?: number }[]; topics: { id: string; name: string; documents: string[] }[]; citations: KnowledgeCitation[] }
export type KnowledgeVersion = KnowledgeFields & { id: string; version: number; created_at: string; updated_at: string; origin?: KnowledgeOrigin; source_revision?: string }
export type Knowledge = KnowledgeVersion & { history: KnowledgeVersion[] }
export type KnowledgeIndexEntry = Omit<KnowledgeVersion, 'content'> & { content_hash: string; chars: number; digest: string }
export type TaskRuleScope = {
  knowledge: KnowledgeVersion[]; knowledge_catalog: KnowledgeVersion[]; knowledge_index: KnowledgeIndexEntry[]
}
export type KnowledgeProvider = 'local' | 'github' | 'juejin' | 'atomgit' | 'feishu'
export type KnowledgeSourceFields = { name: string; provider: KnowledgeProvider; root_dir: string; url: string; ref: string; subdir: string; article_urls: string[]; author_url: string; max_articles: number; app_id: string; app_secret?: string; token?: string; interval_seconds: number; project_id: string | null; roles: string[]; engines: string[]; tags: string[]; auto_publish: boolean; use_enabled: boolean }
export type KnowledgeSourceIssue = { path: string; kind: 'conflict' | 'missing' | 'error'; message: string }
export type KnowledgeSource = Omit<KnowledgeSourceFields, 'token' | 'app_secret'> & { id: string; version: number; created_at: string; running: boolean; has_token: boolean; has_app_secret: boolean; next_sync_at: string | null; last_status: 'idle' | 'completed' | 'cancelled' | 'failed'; last_attempt_at?: string; detached_paths: string[]; last_error: string; file_count: number; document_count: number; last_result: { at: string; trigger?: 'manual' | 'scheduled'; created: number; updated: number; unchanged: number; detached: number; retained?: number; issues: KnowledgeSourceIssue[] } | null }
// skills 为预先选定、整段注入的 Skill；skill_catalog 为自动模式下冻结、由专家按需加载的目录。
// knowledge 为整段注入的本项目知识（旧版运行为按需求截取的片段）；knowledge_catalog 为冻结、由专家按需读取的知识目录。
export type ConversationContext = {
  version: 1; conversation_id: string; title: string; captured_at: string; inherited_from: string | null
  source_run_ids: string[]; total_turns: number; omitted_turns: number; truncated: boolean; text: string
}
export type ProjectConversation = {
  id: string; title: string; created_at: string; updated_at: string; run_count: number
  last_run_id: string | null; status: RunStatus | null; inherited_from: string | null
}
export type ConversationList = { items: ProjectConversation[]; active_id: string; default_id: string }
export type ProjectChatSelection = Pick<ConversationList, 'active_id' | 'default_id'> & { project_id: string }
export type RunContext = { captured_at: string; task_rules?: Record<string, TaskRuleScope>; conversation?: ConversationContext; workspace?: Pick<WorkspaceContext, 'project_id' | 'version' | 'policy' | 'legacy' | 'skill_presets'>; knowledge_enabled?: boolean; game_wiki_enabled?: boolean; game_wiki_revision?: string | null; game_wiki_error?: string; skills: (Skill & { input_values?: Record<string, string> })[]; skill_catalog?: Skill[]; memories: MemoryItem[]; project_memories?: ProjectMemory[]; knowledge: (KnowledgeVersion & { truncated?: boolean })[]; knowledge_catalog?: (KnowledgeVersion & { digest: string })[]; knowledge_index?: KnowledgeIndexEntry[]; omitted_knowledge: number; omitted_skills: number; team?: TeamProfile
  canvas_graph?: { revision: string; nodes: (Pick<CanvasNode, 'id' | 'name'> & {
    data?: { items?: Pick<CanvasItem, 'id' | 'label'>[]; actions?: Pick<CanvasInputAction, 'id' | 'label'>[] }
  })[] }
}
export type CanvasInput = {
  revision: string; task_id: string | null; mode: 'assigned' | 'matched' | 'overview'
  node_ids: string[]; related_ids: string[]; chars: number
  impact?: {
    links: { source: string; target: string; reason: string }[]
    checks: { target: string; check: string; criterion_id?: string }[]
    truncated: boolean
  }
}
export type SkillLoad = { skill_id: string; name: string; version: number; role: string; task_id: string | null; session_id: string; ts: string }
export type KnowledgeRead = { knowledge_id: string; title: string; version: number; role: string; task_id: string | null; session_id: string; ranges: [number, number][]; chars: number; ts: string }
export type GameWikiSearch = {
  id: string; query: string; platform: string; version: string; revision: string
  task_id: string | null; session_id: string; role: string; ts: string
  sources: { title: string; url: string; index_url: string }[]
}

export type MemoryState = 'active' | 'resolved' | 'superseded' | 'merged'
export type MemoryRuleChange = { id: string; rule_id: string; rule_revision: number; run_id: string; source: string; source_quote: string | null; created_at: string }
export type MemoryRulePatch = { rule_key: string } | { rule_change: Schemas['RuleChangeIn'] }
type MemoryRule = { rule_key?: string; rule_origin?: { proposal_id: string; run_id: string; source: string; action: 'replace' | 'withdraw'; effective_at: string } }
export type MemoryRevision = MemoryRule & { revision: number; text: string; enabled: boolean; state?: MemoryState; updated_at?: string }
export type DecisionLink = {
  relation: 'source' | 'adopted'
  merged_from?: string
  run_id: string
  task_id: string | null
  title: string
  role: string | null
  reason: string
  decision_text?: string
  decision_revision: number
  version_id: string | null
  contract_hash: string | null
  files: { path: string; revision: string }[]
  criteria: { id: string; description: string; method: string
    scenarios: { id: string; name: string; device: string; revision: string; report_url?: string }[] }[]
}
export type ProjectMemory = MemoryRule & { decision_links?: DecisionLink[]; link_count?: number; matches_request?: boolean; id: string; project_id: string; kind: 'decision' | 'rejected' | 'failure' | 'correction'; text: string; enabled: boolean; state?: MemoryState; merged_into?: string; dream_id?: string; state_updated_at?: string; created_at: string; run_id: string; task_id: string | null; source: string; run_status: string; version_id: string | null; confirmed_versions?: string[]; resolved_version?: string; stale?: boolean; may_recur?: boolean; revision?: number; history?: MemoryRevision[]; used_by?: { run_id: string; revision: number; captured_at: string }[] }

export type WorkspacePolicy = { shared_skills: boolean; shared_memory: boolean; shared_knowledge: boolean; shared_mcps: boolean }
export type MemoryDream = { id: string; trigger: 'manual' | 'idle'; at: string; scanned: number; changes: { memory_id: string; merged_into: string; revision: number; text: string; kept_text: string }[]; undone_at: string | null; restored: string[]; skipped: string[] }
export type WorkspaceReport = { name: string; schedule_id: string; schedule_name: string; run_id: string; status: string; occurrence: number; created_at: string; size: number }
export type SkillPreset = { id: string; title: string; group: string; available: boolean; skills: Pick<Skill, 'id' | 'name' | 'roles'>[] }
export type WorkspaceContext = { project_id: string; version: number; legacy: boolean; auto_dream?: boolean; skill_presets?: string[]; skill_preset_options?: SkillPreset[]; skill_catalog_limit?: number; policy: WorkspacePolicy; skills: Skill[]; scheduler?: { running: boolean; error: string } }
export type WorkspaceSchedule = { id: string; name: string; project_id: string; version: number; enabled: boolean; task: { prompt: string; mode: string; review_plan: boolean }; next_run_at: string; interval_seconds: number; max_runs: number; run_count: number; active_run_id: string | null; last_run_id: string | null; last_status: string; last_error: string; pending: unknown; last_report?: string; history: { run_id: string; status: string; at: string; report?: string | null }[] }
export type ScheduleFields = { name: string; task: { prompt: string; mode: 'auto'; review_plan: boolean }; start_at: string; interval_seconds: number; max_runs: number }

export type ProjectVersion = {
  id: string; project_id: string; created_at: string; kind: string; label: string
  run_id: string | null; run_status: string | null; parent_id: string | null
  revision: string; evidence_revision?: string; file_count: number; size: number; accepted: boolean; restored_from: string | null
}
export type VersionDetail = ProjectVersion & {
  changes: { path: string; status: 'added' | 'deleted' | 'modified'; before_size: number; after_size: number; diff: string; binary: boolean; truncated: boolean }[]
  evidence: { accepted: boolean; summary?: string; error?: string; project_baselines?: ProjectBaseline[]; baseline_results?: Record<string, BaselineResult>; creation_stage?: CreationStage | null; validation_brief?: ValidationBrief | null; feedback_id?: string | null; acceptance?: AcceptanceContract | null; acceptance_history?: { contract: AcceptanceContract; steering_revision: number }[]; steering?: SteeringInput[]; tasks: { id: string; title: string; qa?: QAReport; experience?: ExperienceReport; playtests?: PlaytestEvidence[]; strategy_comparisons?: StrategyComparison[] }[] }
}

export type DiscussionRequest = Schemas['DiscussionRequest']
export type DiscussionTurn = Schemas['DiscussionTurn']
export type CreationStage = NonNullable<Schemas['ProjectIn']['creation_stage']>
export type ValidationBrief = Required<Schemas['ValidationBrief']>
export type ExperienceProgress = Schemas['ExperienceProgress']
export type FeedbackTarget = { id: string; token: string; question: string }
export type IterationFeedbackInput = {
  experience_goal_token?: string
  request_id: string; expected_revision: string; reviewer: string; player: 'self' | 'other'
  understanding: 'yes' | 'with_help' | 'no' | 'unknown'; replay: 'yes' | 'no' | 'unknown'
  observations: string; highlights: string; decision: 'keep' | 'adjust' | 'stop'; reason: string; next_change: string; confirmed: true
}
export type IterationFeedback = Omit<IterationFeedbackInput, 'expected_revision'> & {
  experience_goal_id?: string; experience_goal_question?: string
  memory_warning?: string
  id: string; project_id: string; revision: string; version_id: string | null; run_id: string | null; created_at: string
  creation_stage?: CreationStage | null; validation_brief?: ValidationBrief | null; stale?: boolean
}
export type IterationDraft = { text: string } & (
  | { feedback_id: string; tuning_review?: never }
  | { feedback_id?: never; tuning_review: TuningReview }
)
export type Project = Schemas['ProjectRecord'] & {
  example_id?: string
  template_source?: { id: string }
  creation_mode?: RunMode
  expert_roles?: string[] | null
  generation_options?: GenerationOptions | null
  validation_brief?: ValidationBrief | null
  production_route?: ProductionRoute
  history_source?: { project_id: string; project_name: string; version_id: string; label: string; revision: string }
  history_error?: string
  game_components?: InstalledGameComponent[]
}

export type GameComponentFile = { path: string; content: string }
export type GameComponent = {
  id: string
  name: string
  version: string
  engines: string[]
  category: 'ui' | 'gameplay' | 'combat' | 'progression' | 'effects' | 'system'
  license: string
  description: string
  tags: string[]
  features: string[]
  dependencies: string[]
  interfaces: string[]
  canvas_summary: string
  agent_instructions: string
  /** How the component mounts on its own; UI components only. */
  preview?: ComponentPreview | null
  files: GameComponentFile[]
}
export type ComponentParam = Schemas['ComponentParam']
export type ComponentPreview = Schemas['ComponentPreview']
export type ComponentParamValues = Record<string, unknown>
export type InstalledGameComponent = Omit<GameComponent, 'files'> & {
  files: { path: string; size: number }[]
  manifest_path: string
  effect_asset_ids: string[]
  installed_at: string
}

export type FileSnapshot = Schemas['FileSnapshot']
export type ExampleTuning = { current_revision: string; speed: number; min: number; max: number; undo_speed: number | null }
export type ExampleTuningPreview = { url: string; speed: number; base_revision: string }
export type GameTuningParameter = { id: string; name: string; unit: string; value: number; min: number; max: number; step: number }
export type TuningGuide = {
  axes: string[]
  presets: { name: string; values: Record<string, number> }[]
  choices: number[]
  routes: string[][]
  weak_wins?: number[]
}
export type GameTuning = { current_revision: string; parameters: GameTuningParameter[]; can_undo: boolean; guide?: TuningGuide | null }
export type NativePlayStatus = { available: boolean; reason: string }

export type AssetKind = 'image' | 'model' | 'video' | 'audio' | 'file'
export type MediaKind = Exclude<AssetKind, 'file'>
export type ProjectAssetMatch = {
  id: string
  kind: MediaKind
  name: string
  source: string
  project_id: string
  project_name: string
  sha256: string
  audio_kind: 'music' | 'sfx' | null
  license: string | null
}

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

export type WorkspaceAsset = Asset & {
  project_id: string
  project_name: string
  project_engine?: EngineId
}

export type VrmMotionReport = { format: 'vrma'; spec_version: '1.0'; humanoid_bones: number; rest_hips_height: number
  clips: { index: number; name: string; duration: number; tracks: number; animated_parts: string[] }[]
  expressions: string[]; limitations?: string[]; omitted_animated_nodes?: string[]; look_at?: boolean
  unexported_expressions?: { name: string; reason: string }[] }

export type FileNode = {
  path: string
  name: string
  type: 'file' | 'dir'
  size?: number
  children?: FileNode[]
}

export type BuildAction = 'detect' | 'open' | 'validate' | 'run' | 'export'

export type BuildDiagnostic = {
  code: string
  severity: 'error' | 'warning'
  message: string
  hint?: string
  file?: string
  line?: number
  col?: number
}

export type BuildResult = {
  ok: boolean
  action: string
  log: string
  artifacts: string[]
  url?: string | null
  target?: string | null
  error_code?: string | null
  diagnostics?: BuildDiagnostic[]
  usage?: { elapsed_ms?: number; processes?: number }
  details?: { verification?: string; environment?: ToolchainEnvironment; device?: string; page?: string
    asset_import?: { required: number; performed: boolean; complete: boolean; report?: string } }
}

export type TaskStatus = 'pending' | 'running' | 'waiting_for_user' | 'completed' | 'incomplete' | 'failed' | 'cancelled' | 'skipped'

export type EngineChecks = Record<string, BuildResult & { revision: string }>
export type AcceptanceCriterion = {
  id: string; description: string; procedure: string; required: boolean; regression: boolean
  method: Schemas['Criterion']['method']
  path?: string; keys?: string[]; field?: string; expect?: RecordedBaselineExpect
}
export type AcceptanceContract = {
  goal: string; scope: 'game' | 'increment' | 'asset' | 'presentation'; criteria: AcceptanceCriterion[]
  web_coverage?: { devices: ('desktop' | 'mobile')[]; areas: string[] } | null
  visual_targets?: { criterion_id: string; reference_asset_id: string; reference_path: string; purpose: string; must_match: string[]; allowed_differences: string[]; frame_labels: string[]; reference_sha256: string }[]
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

export type ImageRegion = { x: number; y: number; width: number; height: number }
export type VisualFrame = { file: string; label?: string; url: string; sha256?: string; width?: number; height?: number; elapsed_ms?: number; step_index?: number | null }
export type VisualIssue = {
  id: string; severity: 'blocker' | 'major' | 'minor'; owner: string; detail: string; expected?: string; fix?: string
  frame?: string; region?: ImageRegion | null; criterion_id?: string; kind?: 'defect' | 'suggestion'; status?: 'open' | 'dismissed' | 'fixed'
  resolution?: { reason: string; review_id: string }
  /** Temporal review only: the time range on the recording, in ms. */
  start_ms?: number | null; end_ms?: number | null
}
export type RecheckVerdict = {
  issue_id: string
  observed: 'still_there' | 'gone' | 'not_exercised'
  attempted: boolean | null
  verdict: 'fixed' | 'failed' | 'not_attempted' | 'fixed_incidentally' | 'unobserved'
  frame: string
  reason: string
}
export type StaticAssetAudit = { total: number; referenced: number; unreferenced: string[]; unreferenced_count: number }
export type StaticFacts = {
  engine: string; source_files: number; total_lines: number
  images: StaticAssetAudit; audio: StaticAssetAudit; models: StaticAssetAudit
  drawing: { primitive_calls: number; authored_calls: number; authored_ratio: number | null }
  enums: Record<string, number>
}
export type ArtAspect = 'composition' | 'materials' | 'lighting' | 'depth' | 'finish'
export type VisualReview = {
  id?: string; observations: string; issues: (VisualIssue | string)[]; limitations: string; revision?: string
  art_rubric?: Record<ArtAspect, { score: number; frame: string; reason: string; region?: ImageRegion | null }>
  art_reference?: { titles: string[]; sha256: string; snapshot?: VisualFrame }
  art_gap?: { aspect: ArtAspect; frame: string; contrast: string; fix: string }
  frames?: VisualFrame[]
  references?: (VisualFrame & { criterion_id: string; purpose: string; must_match: string[]; allowed_differences: string[] })[]
  assessments?: { criterion_id: string; status: 'passed' | 'failed' | 'unverified'; detail: string }[]
  pixel_comparisons?: PixelComparison[]
  recheck_verdicts?: RecheckVerdict[]
  static_facts?: StaticFacts
  temporal?: { review_id: string; frames: string[]; facts: TemporalFactsSummary }
}
export type TemporalRange = { start_ms: number; end_ms: number; step_index?: number | null; mad?: number }
export type TemporalFactsSummary = {
  frames: number; duration_ms: number; truncated: boolean
  unchanged_inputs: { step_index: number; label: string; expected_unchanged: boolean }[]
  flicker: TemporalRange[]; jumps: TemporalRange[]
  raf: { sample_count?: number; p95_frame_ms?: number; max_frame_ms?: number; long_frame_count?: number }
}
export type RecordingFrame = { file: string; url: string; label: string; elapsed_ms: number; step_index: number; sha256: string }
export type PlaytestRecording = {
  fps: number; max_seconds: number; truncated: boolean; duration_ms: number; error?: string
  frames: RecordingFrame[]
  steps: { index: number; label: string; action: string; input: boolean; start_ms: number; end_ms?: number }[]
  facts?: { unchanged_inputs: (TemporalRange & { label: string; frames: string[] })[]; flicker: (TemporalRange & { frames: string[] })[]; jumps: (TemporalRange & { frames: string[] })[]; limitation: string }
}
export type LpipsResult = { available: boolean; reason?: string; distance?: number; net?: string; device?: string; input_size?: number[]; version?: string }
export type PixelComparison = {
  frame: string; before_evidence_id: string; before_revision: string; before_frame: string; available: boolean; reason?: string
  threshold?: number; before_sha256?: string; current_sha256?: string; changed_ratio?: number
  changed_pixels?: number; total_pixels?: number; mean_absolute_error?: number; ssim_luma?: number; lpips?: LpipsResult; heatmap?: VisualFrame; limitation?: string
}
export type VisualSetup = { scene: string; state: string; camera: string; time_ms: number }
type RecordedStep = Pick<Schemas['PlayStep'], 'selector' | 'selector_index' | 'button' | 'key' | 'hold' | 'allow_blocked' | 'end_x' | 'end_y'> & {
  action: string; label: string; expect?: { source?: string; path: string; operator: string; value: unknown; tolerance?: number; win_guard?: Record<string, string> | null } | null
}
export type RecordedScenario = { name: string; device: string; entry?: string; steps: RecordedStep[]; seed?: number | null; width?: number | null; height?: number | null; visual_setup?: VisualSetup | null }
export type ProjectBaseline = { id: string; revision: number; version_id: string; evidence_id: string | null; source_revision: string; scenario: RecordedScenario; source?: 'template' | 'example' | 'recorded' }
export type RecordedPlayEvent = { kind: 'key' | 'click' | 'touch' | 'wait'; t: number; code: string; duration_ms: number; x: number; y: number; selector: string; state?: Record<string, unknown> | null }
export type RecordedBaselineExpect = { area: 'start' | 'controls' | 'progress' | 'ending' | 'restart' | 'layout' | 'feedback'; source: 'state' | 'text' | 'event'; path: string; operator: 'equals' | 'not_equals' | 'greater_than' | 'less_than' | 'contains' | 'changed' | 'unchanged'; value: string | number | boolean | null; tolerance?: number }
export type RecordedBaselinePayload = {
  name: string; expected_revision: string; device: 'desktop' | 'mobile'
  width?: number; height?: number; seed?: number; events: RecordedPlayEvent[]
  initial_state?: Record<string, unknown> | null; final_state?: Record<string, unknown> | null
  expect?: RecordedBaselineExpect | null
  replace_id?: string | null; replace_expected_revision?: number | null
}
export type BranchRequest = Pick<RecordedBaselinePayload, 'expected_revision' | 'device' | 'width' | 'height' | 'events'> & {
  fork_index: number; replacement: RecordedPlayEvent; seed: number
}
export type BranchSample = { fields: Record<string, string | number | boolean>; text: string; frame_url: string | null }
export type BranchTrace = { before: BranchSample; steps: BranchSample[]; report_url: string }
export type BranchComparison = {
  revision: string; seed: number; status: 'changed' | 'matched' | 'unverified'; detail: string
  first_difference: number | null; original: BranchTrace; alternate: BranchTrace
}
export type RecordedBaselineResponse = { item: ProjectBaseline; verification: BaselineResult; scenario: RecordedScenario }
export type BaselineResult = { run_id: string; revision: string; baseline_revision: number; status: 'passed' | 'failed' | 'unverified'; detail: string; report_url?: string }
export type PlaytestRegression = {
  current_revision: string
  items: (Pick<ProjectBaseline, 'id' | 'revision' | 'scenario'> & { source?: 'example' | 'template' | 'recorded' })[]
  report: {
    id: string; revision: string; completed_at: string
    results: {
      baseline_id: string; baseline_revision: number; name: string; device: 'desktop' | 'mobile'
      status: BaselineResult['status']; detail: string; evidence: PlaytestEvidence | null
    }[]
  } | null
}
export type CanvasPlaytestInput = { expected_revision: string; game_revision: string; action: 'replay' | 'rules' }
export type CanvasPlaytestState = {
  current_revision: string
  items: PlaytestRegression['items']
  report: (NonNullable<PlaytestRegression['report']> & { game_node_id: string; baseline_id: string | null }) | null
  rules_report: { ok: boolean; revision: string; routes: { name: string; passed: boolean; error?: string; checks?: { path: string; expected: unknown; actual?: unknown; passed: boolean }[] }[]; game_node_id?: string } | null
  replay_supported: boolean
  rules_supported: boolean
  experience_supported: boolean
}
export type MotionSampling = {
  coverage: 'sampled' | 'estimated' | 'missed'; source: 'animation' | 'wait' | 'immediate'
  step_index: number; samples_ms: number[]; targets_ms: number[]
}
export type PlaytestEvidence = {
  performance?: { environment?: { browser?: string } }
  motion_sampling?: MotionSampling
  report_sha?: string
  id: string; name: string; device: 'desktop' | 'mobile'; ok: boolean; revision: string
  report_url: string; screenshots: (VisualFrame & {
    label: string
    before?: VisualFrame
    component_names?: string[]
    framing?: {
      width: number; height: number
      targets: { id: string; status: 'safe' | 'edge' | 'clipped' | 'outside' | 'unknown'; reason?: string
        points?: number; depth?: [number, number]; bounds_px?: [number, number, number, number] }[]
    }
  })[]
  checks: {
    area: string; label: string; passed: boolean; actual: unknown; step?: number
    input_bindings?: {
      event: string; key: string
      registration: { path: string; line: number; column: number; symbol?: string; definition_line?: number }
      callers: { path: string; line: number; column: number; symbol?: string; definition_line?: number }[]
    }[]
  }[]
  errors: string[]
  visual_review?: VisualReview
  visual_review_history?: VisualReview[]
  scenario?: RecordedScenario
  input_actions?: string[]
  capture_environment?: { width?: number; height?: number; device_scale_factor?: number; seed?: number | null; visual_setup?: VisualSetup }
  recording?: PlaytestRecording
}
export type ExperienceReport = {
  passed: boolean; summary: string; revision: string; evidence: PlaytestEvidence[]
  issues: QAReport['issues']; suggestions: string[]; unverified: string[]
  regression_receipts?: Record<string, { source: 'previous_task' | 'current_task' | 'fresh'; reason: string }>
}
export type StrategyComparison = {
  id: string; name: string; revision: string; device: 'desktop' | 'mobile'; seed: number; comparable: boolean; report_url: string
  goal: { path: string; value: unknown }; tutorial: { path: string; value: unknown }
  routes: { policy: 'first_screen' | 'goal_route'; status: string; detail: string; report_url: string; screenshots: VisualFrame[]
    trace: { step: number; action: { action?: string; label?: string; key?: string; selector?: string; x?: number; y?: number }; goal: unknown; tutorial: unknown; frame?: string }[] }[]
}

export type TaskChange = { path: string; deleted: boolean; size: number; edits: number }
export type ReviewEvidenceRef = { id: string; kind: string; source: string; run_id: string; task_id: string; session_id: string;
  revision?: string; path?: string; line?: number; evidence_id?: string; detail?: string }
export type ReviewFinding = { id: string; severity: string; status: string; owner?: string; path?: string; line?: number;
  detail: string; evidence_ref_ids: string[] }
export type ReviewResult = { id: string; run_id: string; task_id: string; session_id: string; source: 'qa' | 'experience' | 'peer_review';
  reviewer_role: string; decision: 'passed' | 'failed' | 'unverified' | 'not_applicable'; summary: string;
  findings: ReviewFinding[]; evidence_refs: ReviewEvidenceRef[] }

export type ReceiptVerdict = {
  source: 'receipt_citations'; requirement: 'cited_ids_in_execution_record'
  citation_resolved: boolean; receipt_count: number; cited: string[]; resolved: string[]
  failed: { id: string; reason: string }[]; unknown: string[]
}

export type Subagent = {
  id: string; parent_task_id: string; session_id: string; title: string; instructions: string; role: string
  status: TaskStatus; result: string; termination_reason: string; steps: number
  context_mode?: 'isolated' | 'snapshot'; snapshot_info?: { message_count: number; truncated: boolean }
  receipt_verdict?: ReceiptVerdict
  usage: { prompt_tokens?: number; completion_tokens?: number }; started_at: string | null; finished_at: string | null
}

export type ExecutionStep = {
  id: string
  title: string
  status: 'pending' | 'in_progress' | 'completed' | 'blocked'
  evidence: { ref: string; revision: string; label: string; report_url?: string }[]
}

export type ExecutionPlan = { version: number; reason: string; steps: ExecutionStep[] }

export type PlayerPrediction = {
  key?: string
  point?: [number, number]
  cue: string
  effect: string
  number?: { field: string; before: number; after: number }
}

export type PlayerObservation = {
  evidence_id: string
  action: 'key' | 'touch' | 'click'
  key?: string
  point?: [number, number]
  prediction?: number
  status: 'match' | 'different' | 'baseline_mismatch' | 'unverified' | 'qualitative' | 'ambiguous' | 'unplayed'
  reason?: 'unsettled' | 'frame_baseline' | 'state_error' | 'missing_value'
  field?: string
  before?: number
  after?: number
}

export type PlayerObserver = {
  version: 1
  channel: 'pixels'
  revision?: string
  status: 'skipped' | 'abstained' | 'unverified' | 'compared'
  reason?: string
  source?: {
    evidence_id: string; device: 'desktop' | 'mobile'; seed: number | null; step: number
    frame: string; sha256: string; input_sha256: string; report_sha: string
  }
  models?: { maker: string; observer: string; maker_family: string | null; observer_family: string | null
    relation: 'same' | 'different_names' | 'unknown' }
  usage?: { prompt_tokens?: number; completion_tokens?: number }
  predicted_at?: string
  predictions?: PlayerPrediction[]
  compared_at?: string
  observations?: PlayerObservation[]
}

export type Task = {
  id: string
  execution_plan?: ExecutionPlan
  skill_ids?: string[]
  decision_ids?: string[]
  canvas_node_ids?: string[]
  subagents?: Subagent[]
  waiting_calls?: PendingCall[]
  max_stage_tokens?: number
  role: string
  title: string
  instructions: string
  depends_on: string[]
  status: TaskStatus
  result: string
  error: string
  artifacts: string[]
  changes?: TaskChange[]
  required_artifacts?: string[]
  owned_files?: string[]
  peer_review_budget_stage?: string
  optional?: boolean
  requires_capabilities?: ('image' | 'model3d' | 'blender')[]
  fallback?: string
  termination_reason?: string
  steps?: number
  diagnostics?: { context_compactions: number; model_retries: number; peak_request_chars: number; context_overflow_retries?: number; summary_calls?: number; summary_fallbacks?: number; session_model_switches?: number
    mind_draft?: { status: string; reason?: string; first_edit_step?: number; handoff_step?: number
      previews?: { id: string; device: string; revision: string; ok: boolean; motion_sampling?: MotionSampling }[] }
    visual_polish?: { status?: string; reason?: string; pages_needed?: number; pages_available?: number }
    player_observer?: PlayerObserver
    review_forecasts?: ReviewForecast[]
    goal_review?: { status?: string; stop_reason?: string; repairs?: number }
  }
  model_switches?: { round: number; from_model: string; to_model: string; mode: string; reason: string; at: string }[]
  engine_checks?: EngineChecks
  qa?: QAReport
  peer_review_report?: { not_applicable?: boolean; reason?: string; passed?: boolean; summary?: string; focus?: string
    author_task_id?: string; reviewer_role?: string; files?: Record<string, string>; limitations?: string[]
    issues?: { severity: 'minor' | 'major' | 'blocker'; owner: string; path: string; line?: number | null; detail: string }[] }
  experience?: ExperienceReport
  strategy_comparisons?: StrategyComparison[]
  review_results?: ReviewResult[]
  playtests?: PlaytestEvidence[]
  deferred_issues?: string[]
  visual_issue_ids?: string[]
  /** 已被制作人的补救计划替代，不再计入交付 */
  superseded?: boolean
  started_at: string | null
  finished_at: string | null
}

export type TeamNote = { seq?: number; task_id: string; role: string; kind: 'decision' | 'interface' | 'issue' | 'handoff' | 'rejected'; text: string; ts: string; mentions?: { task_ids?: string[]; roles?: string[] } }

export type HandoffReview = {
  id: string; task_id: string; started_at: string; finished_at: string | null; tokens?: number | null
  status: 'advice' | 'no_finding' | 'unverified' | 'stale' | 'budget_skipped'
  findings: { detail: string; recommendation: string; affected_task_ids: string[]
    evidence: { task_id: string; role: string; path: string; revision: string; line: number; quote: string }[] }[]
}

export type RunStatus = 'queued' | 'planning' | 'awaiting_approval' | 'running' | 'completed' | 'incomplete' | 'failed' | 'cancelled' | 'interrupted'
export type RunMode = NonNullable<Schemas['Submission']['mode']>
export type AgentRuntime = NonNullable<Schemas['Submission']['runtime']>
export type PermissionMode = NonNullable<Schemas['Submission']['permission_mode']>
export type WorkflowMode = NonNullable<Schemas['Submission']['workflow']>
export type WorkflowStep = NonNullable<Schemas['Submission']['workflow_steps']>[number]
export type ProductionRoute = NonNullable<Schemas['Submission']['production_route']>
export type GenerationOptions = Required<Pick<Schemas['GenerationOptions'], 'image' | 'model3d'>> & Omit<Schemas['GenerationOptions'], 'image' | 'model3d'>
export type StageDecision = 'retry' | 'skip' | 'revise'
export type McpAppSummary = { id: string; title: string; tool: string; server: string }
export type McpAppResource = { html: string; arguments: Record<string, unknown>; result: Record<string, unknown> }
export type McpAppRequest = { id: string; name: string; arguments: Record<string, unknown>; server: string }
export type CallResolution = { session_id: string; key: string; decision: StageDecision | 'answer' | 'reconnect' | 'allow_run'; value?: string }
export type LivePermission = {
  id: string; run_id: string; task_id?: string | null; call_id?: string | null
  tool: string; detail: string; options: { id: string; label: string; allow: boolean }[]
}
export type PermissionRecord = {
  ts: string; seq: number; session_id: string; task_id?: string; tool: string
  decision: 'allow' | 'deny' | 'ask'; actor: 'policy' | 'user'; rule: string; reason: string
  policy_version?: number; arguments_hash?: string; target?: string | null
}

export type PlanQuestion = { id: string; question: string; options: string[]; recommended: number; reason?: string }

export type TuningContract = {
  digest: string; parameter: GameTuningParameter; target: number; owners: Record<string, string>
  baseline_count: number; acceptance_hash: string; unavailable: string
  bindings: [string, 'rule' | 'event' | 'listener', string, (string | null)[] | null][]
  graph: { id: string; title: string; role: string; depends_on: string[]; tuning_gate?: boolean }[]
}

type TuningCheck = {
  status: 'passed' | 'failed' | 'unverified'; round: number; task_id: string
  manifest?: string; revision?: string; changed: string[]
  issues: { code: string; owner: string; detail: string }[]
  baseline_results?: Record<string, BaselineResult>
}

/** A producer plan waiting for the creator's approval (runs started with review_plan). */
export type PlanProposal = {
  tuning_contract?: TuningContract
  tuning_impact?: Pick<TuningImpact, 'parameter' | 'proposed' | 'reads' | 'checks' | 'warnings' | 'snapshot' | 'baseline_count'> & {
    affected_count: number; read_count: number; check_count: number; design_count: number; decision_count: number
  }
  review_hash?: string
  round: number
  max_rounds: number
  summary: string
  tasks: Pick<Task, 'id' | 'role' | 'title' | 'instructions' | 'depends_on' | 'decision_ids' | 'skill_ids'>[]
  acceptance: AcceptanceContract | null
  questions: PlanQuestion[]
  history: { round: number; feedback: string; summary: string }[]
}

export type SteeringMemoryScope = NonNullable<Schemas['SteeringIn']['memory_scope']>

export type SteeringInput = {
  id: string
  seq: number
  text: string
  created_at: string
  updated_at?: string
  status: 'queued' | 'scheduled' | 'withdrawn'
  received?: boolean
  received_by?: string[]
  memory_scope?: SteeringMemoryScope
  target_task_id?: string
  attachments?: (RunAttachment & { kind: 'asset'; asset_kind: 'image'; url: string })[]
  tasks: string[]
  visual_decision?: { evidence_id: string; issue_id: string; action: 'accept_difference' | 'request_change'; reason: string;
    revision?: string; frame_sha256?: string; actor?: 'user'; effect?: 'replan_and_recheck' }
}

/** 运行引用的用户附件：资产库条目或工程文件，创建运行时冻结名称与类型。 */
export type AttachmentRef = { kind: 'asset' | 'file'; ref: string; effect_usage?: string }
export type RunAttachment = AttachmentRef & { name: string; asset_kind?: AssetKind; source?: string; url?: string; preview_url?: string | null;
  pixel_effect?: Pick<import('./pixel-effects').PixelEffectSheet, 'effect_id' | 'name' | 'dimension' | 'style' | 'frames' | 'fps' | 'loop' | 'reference_effect_id'> }

export type PendingCall = { session_id: string; key: string; tool: string; arguments: string; message?: string
  reason?: 'approval' | 'question' | 'uncertain'; scope?: 'task'; run_grantable?: boolean; resumable?: boolean
  external_tasks?: { provider: string; operation: string; task_id: string }[] }

type ChampionEvidenceStatus = 'passed' | 'failed' | 'unverified'

export type ChampionMetrics = {
  revision: string; evaluated: boolean; delivery_passed: boolean; engine_ok: boolean; baselines_ok: boolean
  baseline_passed_count: number; blocker_count: number; major_count: number; minor_count: number
  visual_rubric_score: number; acceptance_passed: number; playtest_checks_passed: number; issue_ids: string[]
  coverage?: {
    scope_hash: string; contract_hash: string | null
    engine: Record<string, ChampionEvidenceStatus>; baselines: Record<string, ChampionEvidenceStatus>
    criteria: Record<string, ChampionEvidenceStatus>
  }
}
export type ChampionCheckpoint = {
  id: string; round: number; label: string; revision: string; metrics: ChampionMetrics
  promoted: boolean; regressed: boolean; critical_regression: boolean; reasons: string[]
  champion_after: string | null; stale_checkpoints: number; at: string
}
export type ChampionRestore = { from_checkpoint: string; to_checkpoint: string; reason: string; revision: string; at: string }
export type ChampionState = {
  best_id: string | null; best_round: number | null; best_revision: string | null
  best_qa_id?: string | null; best_playtest_id?: string | null; best_metrics?: ChampionMetrics | null
  stale_checkpoints: number; restores: ChampionRestore[]; checkpoints: ChampionCheckpoint[]
  stopped_reason: string; stop_vetoes: { checkpoint_id: string; reason: string; at: string }[]
}

export type ReviewCost = { tokens: number; output: number; ms: number }
export type ReviewForecast = {
  revision: string; samples: number; method: 'fallback' | 'history'; covered?: number
  baseline: ReviewCost; estimate: ReviewCost; actual?: ReviewCost; over?: (keyof ReviewCost)[]
  ineligible?: 'usage' | 'evidence' | 'configuration'; cache_unavailable?: boolean
  devices?: Partial<Record<'desktop' | 'mobile', ReviewCost & { request_id: string }>>
}
export type ExperimentConfig = {
  version: number
  model: Record<string, string | number | null>
  switches: Record<string, boolean | number>
  active: Record<string, boolean>
  limits: Record<string, boolean | number>
  execution: Record<string, string | null>
}
export type Run = {
  runtime_sha?: string
  tool_schema_sha?: string
  harness_sha?: string
  web_runtime_sha?: string | null
  web_runtime_files?: Record<string, string | null>
  experiment_config?: ExperimentConfig
  experiment_config_sha?: string
  delivery_revision?: string
  quality_results?: { id: string; description?: string; revision?: string; required?: boolean; status: string; detail?: string }[]
  champion?: ChampionState
  execution_plan_revision?: string | null
  phase?: 'plan' | 'review' | 'tasks' | 'summary'
  queue_after_run_id?: string
  runtime?: AgentRuntime
  tool_profile?: 'dsl_repair'
  computer_use?: 'blender' | 'computer'
  computer_use_app?: string
  purpose?: 'creation' | 'verification'
  verification?: { expected_revision: string; source_revision: string; source_run_id?: string | null; contract_origin: 'post_creation'; contract_hash: string; stale?: boolean }
  repair_draft?: string
  expert_roles?: string[] | null
  generation_options?: GenerationOptions | null
  conversation_id?: string
  conversation_sequence?: number
  permission_mode?: PermissionMode
  creation_stage?: CreationStage | null
  validation_brief?: ValidationBrief | null
  feedback_id?: string | null
  iteration_feedback?: IterationFeedback | null
  production_route?: ProductionRoute
  workflow?: WorkflowMode
  workflow_steps?: string[]
  requested_mode?: RunMode
  team_fusion?: TeamFusionSettings
  fusion_escalations?: { task_id: string; reason: string; at: string; in_session?: boolean }[]
  routing?: { version: number; strategy: 'pending' | 'focused' | 'team'; reason: string; escalated?: boolean;
    history: { strategy: string; reason: string; at: string }[] }
  session_model_calls?: Record<string, { model: string; connection?: string; purpose: string; role: string; tier: string | null;
    request_id?: string; error_code?: string; budget_phase?: string; budget_replay?: boolean; reasoning_effort?: string; review_evidence_id?: string
    dsh_session_id?: string; dsh_descendant?: boolean
    status: string; prompt_tokens: number | null; completion_tokens: number | null; cached_tokens?: number | null; cache_creation_tokens?: number | null; retries?: number; network_attempts?: number; elapsed_ms: number | null;
    canvas_input?: CanvasInput
    mind_turn?: { phase: 'draft' | 'delivery'; step: number; before_first_edit?: boolean; read_only?: boolean;
      file_reads?: number; project_reads?: number; index?: { files: number; chars: number } }
    skill_inputs?: { skill_id: string; version: number; via: 'system' | 'tool' }[] }[]>
  cost_summary?: CostEstimate
  review_results?: ReviewResult[]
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
  live_permissions?: LivePermission[]
  pending_calls?: PendingCall[]
  runtime_settings?: Settings['agent']
  pause_reason?: 'run_token_budget' | 'rate_limited' | 'quota_exceeded' | 'model_connection' | 'user_pause' | 'task_questions' | null
  token_budget?: TokenBudget
  quality?: GameQuality
  production?: { id: GameQuality; version: number; label: string; target: string; polish: boolean; polish_focus?: string; max_steps: number; max_fix_rounds: number }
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
  next_before_seq?: number | null
  context?: RunContext
  final_qa_id?: string
  final_playtest_id?: string
  notes?: TeamNote[]
  note_receipts?: Record<string, string[]>
  staged_candidate?: string
  tuning_review?: TuningReview
  tuning_contract?: TuningContract
  tuning_gate_id?: string
  tuning_checks?: TuningCheck[]
  project_baselines?: { id: string; scenario: { name: string } }[]
  baseline_results?: Record<string, BaselineResult>
  tuning_publication?: { revision: string; version_id: string; sync: 'pending' | 'completed' }
  staged_publication?: { revision: string; files: string[] }
  godot_publication?: { revision: string; files: string[]; verification?: Record<string, unknown> }
  handoff_reviews?: HandoffReview[]
  skill_loads?: SkillLoad[]
  mcp_apps?: McpAppSummary[]
  skill_reference_reads?: { skill_id: string; path: string; offset: number; chars: number; role: string; task_id: string | null; session_id: string; ts: string }[]
  knowledge_reads?: KnowledgeRead[]
  game_wiki_searches?: GameWikiSearch[]
  replans?: { round: number; summary: string; replaced: string[]; tasks: string[] }[]
}

/** List rows omit execution context, outputs, tool arguments and replay events. */
export type RunSummary = Pick<Run, 'id' | 'project_id' | 'prompt' | 'mode' | 'role' | 'requested_mode' | 'status' | 'computer_use' | 'computer_use_app'
  | 'runtime'
  | 'purpose' | 'verification'
  | 'conversation_id' | 'conversation_sequence' | 'queue_after_run_id'
  | 'expert_roles' | 'generation_options'
  | 'created_at' | 'finished_at' | 'production_route' | 'creation_stage' | 'validation_brief' | 'feedback_id'
  | 'plan_summary' | 'summary' | 'error'> & {
  tasks: Pick<Task, 'id' | 'title' | 'status' | 'role' | 'superseded'>[]
  acceptance?: Pick<AcceptanceContract, 'scope'> | null
  plan_proposal?: Pick<PlanProposal, 'summary'> | null
}
export type RunPage = { items: RunSummary[]; next_cursor: string | null }
export type ConversationSearchPage = { items: { id: string; prompt: string; created_at: string; field: string; excerpt: string }[]
  next_cursor: string | null }

export type GameHealthReport = Schemas['GameHealthReport']
export type GameMind = Schemas['GameMind']
export type TuningImpact = Schemas['TuningImpact']
export type MindAssetGraph = Schemas['MindAssetGraph']
export type TuningReview = Schemas['TuningReview']
export type MindSection = Schemas['MindSection']
export type MindPlan = Schemas['MindPlan']
export type WorldModel = Schemas['WorldModel']
export type CreativeDeck = Schemas['CreativeDeck']
export type CreativeIdea = Schemas['CreativeIdea']
export type WorldNode = Schemas['WorldNode']
export type WorldLink = Schemas['WorldLink']
export type LabRequest = Schemas['LabRequest']
export type LabHint = Schemas['LabHint']
export type LabDecision = Schemas['LabDecision']
export type LabResult = Schemas['LabResult']
export type LabTrial = Schemas['LabTrial']
export type CohortRequest = Schemas['CohortRequest']
export type CohortResult = Schemas['CohortResult']
export type CohortMember = Schemas['CohortMember']
export type CohortPoint = Schemas['CohortPoint']
export type EvolutionRequest = Schemas['EvolutionRequest']
export type EvolutionResult = Schemas['EvolutionResult']
export type EvolutionTrial = Schemas['EvolutionTrial']
export type CoPlayVariants = Schemas['CoPlayVariants']
export type CoPlayAdopt = Schemas['CoPlayAdopt']
export type TuningDemo = Schemas['TuningDemo']
export type FusionRequest = Schemas['FusionRequest']
export type FusionResult = Schemas['FusionResult']
export type FusionTrial = Schemas['FusionTrial']
export type HealthCheck = Schemas['HealthCheck']

export type DeliveryStatus = {
  target?: 'web'; build_issue?: string
  accepted: boolean; state: 'unverified' | 'checking' | 'passed' | 'failed' | 'incomplete' | 'stale'
  current_revision: string; current_source_revision: string; checked_revision?: string | null
  run_id: string | null; version_id: string | null; purpose?: 'creation' | 'verification'
  contract_origin?: 'post_creation' | 'before_creation'; acceptance: AcceptanceContract | null
  results: AcceptanceResult[]; issues: { severity: string; detail: string; owner?: string }[]
  reason: string; repair_draft?: string | null
}

/** 作品封面：只来自与当前版本一致的试玩截图或首屏拍摄，对应后端 promo.CoverChoice。 */
export type CoverChoice = { source_id: string; file: string }
export type CoverCandidate = CoverChoice & { source: 'capture' | 'playtest'; label: string; device: 'desktop' | 'mobile'
  width: number | null; height: number | null; note: string; url: string }
export type PromoTemplateParam = { key: string; label: string } & ({ type: 'text' | 'color'; default: string }
  | { type: 'number'; default: number } | { type: 'bool'; default: boolean })
export type PromoTemplate = { id: string; label: string; width: number; height: number; params: PromoTemplateParam[] }
export type PromoInfo = { revision: string; candidates: CoverCandidate[]; templates: PromoTemplate[] }
export type PromoCapture = { id: string; revision: string; device: 'desktop' | 'mobile'; ok: boolean; created_at: string
  errors: string[]; screenshots: { file: string; label: string; width: number; height: number }[] }

// Named RuoEvent to avoid clashing with the DOM Event type.
export type ReplayMetadata = { id: string; project_id: string; prompt?: string; created_at?: string }
export type RunReplaySource = { version: 1; run: ReplayMetadata; source: 'events.jsonl' | 'legacy' | 'missing'; jsonl: string }
export type ReplayRange = [offset: number, length: number, digest?: string]
export type ReplayPage = { count: number; end_time: number; ranges: ReplayRange[];
  has_state: boolean; model_calls: number; plain_feed: boolean }
export type ReplayManifest = Omit<RunReplaySource, 'jsonl' | 'version'> & {
  version: 2; boundary: number; start_ms: number; total: number; pages: ReplayPage[]; warnings: string[]
}

export type { RuoEvent } from './ruo-events'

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
  cover_url?: string
  controls?: string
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
  share_url?: string | null
  cover_url?: string | null
  latest_release?: CommunityRelease | null
  releases?: CommunityRelease[]
}

export type CommunityRelease = {
  id: string
  version: string
  revision: string
  source_revision?: string
  scope: 'full' | 'trial'
  created_at: string
  share_access?: 'local' | 'pending' | 'verified'
  public_verified_at?: string
  url?: string
  cover_url?: string | null
}

export type CommunitySaleProduct = {
  id: string
  release_id: string
  version: string
  filename: string
  price_cents: number
  state: 'selling' | 'stopped'
}

export type CommunitySaleOrder = {
  id: string
  version: string
  filename: string
  price_cents: number
  status: 'pending' | 'paid' | 'closed'
  mode: 'sandbox' | 'production'
  managed: boolean
  refund_pending: boolean
  refunded: boolean
}

export type CommunitySaleAction = 'query' | 'close' | 'refund' | 'refund-query'

export type CommunitySale = {
  ready: boolean
  issue: string
  mode: string
  product: CommunitySaleProduct | null
  orders: CommunitySaleOrder[]
  has_more: boolean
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
      openUrl?: (url: string) => Promise<void>
      selectDirectory?: (defaultPath?: string) => Promise<string | null>
      selectModelFile?: () => Promise<string | null>
      updates?: import('./updates').UpdateBridge
    }
  }
}
export type CommerceProduct = { id: string; title: string; description: string; price_cents: number; support: string }
export type CommerceState = { product: CommerceProduct | null; default_title: string; issues: string[]; trial: boolean }

// Game rule canvas (core/ruojing/canvas_api.py): one game as a workflow of rule / value nodes
export type CanvasGenerationType = 'text' | 'image' | 'video' | 'model3d' | 'audio'
export type CanvasAudioKind = 'sfx' | 'music' | 'speech'
export type CanvasNodeType = Schemas['Node']['type']
/** Page assembly (core/ruojing/page_layout.py): installed UI components placed on a design screen. */
export type PageScreen = { preset: string; width: number; height: number }
/** fit: 'scale' lays the component out at no less than its design size and scales it down to fill the slot;
 * 'stretch' lays it out at the slot's own size, for components that adapt to any size.
 * Absent follows the component's preview.fit. */
export type PageSlotFit = 'scale' | 'stretch'
export type PageSlot = { id: string; name: string; component_id: string; x: number; y: number; width: number; height: number; params: ComponentParamValues; fit?: PageSlotFit }
export type PageLayout = { slug: string; title: string; screen: PageScreen; background: string; slots: PageSlot[] }
export type PageExport = { path: string; revisions: Record<string, string> }
export type PageExportResult = PageExport & { entry: string; files: string[] }
export type CanvasEffectRecipe = { effect_id: string; options: import('./pixel-effects').EffectOptions;
  composition?: import('./effect-composition').EffectComposition | null }
export type CanvasEffectData = CanvasEffectRecipe & {
  description: string
  prompt?: string
  ai_draft?: import('./effect-composition').EffectDraft | null
  asset_id: string | null
  rendered: CanvasEffectRecipe | null
  workbench: { background: 'dark' | 'light' | 'checker'; mode?: 'library' | 'ai' | 'manual' }
}
export type CanvasGenerationInput = {
  reference_url?: string | null
  version: 1
  type: CanvasGenerationType
  prompt: string
  provider: string
  size: string | null
  seconds: number | null
  audio_kind?: CanvasAudioKind
  mode: 'text' | 'image' | null
  images: string[]
}
export type CanvasGenerationData = {
  prompt: string
  provider: string
  asset_id: string | null
  candidates: string[]
  output_text: string
  job_id: string | null
  applied_job_id: string | null
  result_input?: CanvasGenerationInput | null
}
export type ModelWorkbenchSettings = {
  view: 'perspective' | 'front' | 'right' | 'back' | 'top'
  wireframe: boolean
  grid: boolean
  auto_rotate: boolean
  exposure: number
}
export type CanvasGenerationJob = {
  id: string
  node_id: string
  type: CanvasGenerationType
  status: 'queued' | 'running' | 'completed' | 'failed' | 'interrupted' | 'cancelled' | 'incomplete'
  version?: number
  resumable?: boolean
  finish_reason?: string | null
  error_code?: string | null
  created_at: string
  created_ns?: number
  updated_at: string
  finished_at?: string | null
  assets: Asset[]
  text: string
  error: string
  previous_job_id?: string | null
  previous_job_ids?: (string | null)[]
  workflow_id?: string | null
  workflow_attempt?: number | null
  input?: CanvasGenerationInput
}
export type CanvasWorkflowStep = {
  node_id: string; name: string; type: CanvasGenerationType; depends_on: string[]
  status: 'pending' | 'running' | 'completed' | 'failed' | 'blocked' | 'interrupted' | 'cancelled' | 'incomplete'
  resumable?: boolean
  job_id: string | null; error: string
  timings?: CanvasWorkflowTiming[]
}
export type CanvasWorkflowTiming = {
  attempt: number; queued_at: string; ready_at: string | null; started_at: string | null
  finished_at: string | null; outcome: Exclude<CanvasWorkflowStep['status'], 'pending' | 'running'> | null
}
export type CanvasWorkflow = {
  id: string; status: 'queued' | 'running' | 'cancelling' | 'completed' | 'failed' | 'interrupted' | 'cancelled'
  created_at: string; updated_at: string; version: number; attempt: number; source_revision: string | null
  error: string; uncertain: boolean; nodes: CanvasWorkflowStep[]
  requires_retry_confirmation?: boolean
}
export type CanvasWorkflowPreview = {
  valid: boolean; revision: string | null
  nodes: Pick<CanvasWorkflowStep, 'node_id' | 'name' | 'type' | 'depends_on'>[]
  issues: { node_id: string | null; name: string; message: string }[]
}
export type CanvasGenerationState = {
  revision: string; changed: boolean; active: boolean
  jobs?: CanvasGenerationJob[]; workflows?: CanvasWorkflow[]
}
export type CharacterStageId = 'references' | 'candidates' | 'materials' | 'proportions' | 'rigging' | 'animation' | 'avatar'
export type CharacterAvatarMeta = { name: string; authors: string[]; avatar_permission: 'onlyAuthor' | 'onlySeparatelyLicensedPerson' | 'everyone'
  commercial_usage: 'personalNonProfit' | 'personalProfit' | 'corporation'; allow_redistribution: boolean
  modification: 'prohibited' | 'allowModification' | 'allowModificationRedistribution'; copyright_information: string; third_party_licenses: string }
export type CharacterCapabilities = Record<'llm' | 'image' | 'image_reference' | 'model3d' | 'model_multiview' | 'blender' | 'blender_live', boolean> & Partial<Record<'tripo' | 'meshy', boolean>>
export type CharacterTool = 'blender' | 'web' | 'tripo' | 'meshy' | 'ue' | 'unity' | 'other'
export type CharacterRoute = 'refined' | 'quick' | 'free'
export type CharacterMethod = { id: string; tool: CharacterTool; label: string; stages: CharacterStageId[]; modes: ('agent' | 'manual' | 'external')[]
  requires: (keyof CharacterCapabilities)[]; availability: Partial<Record<'agent' | 'manual' | 'external', { available: boolean; missing: string[] }>>
  export_notes?: string }
export type CharacterProjectFile = { tool: CharacterTool; path: string; sha256: string; url: string; asset_id?: string }
export type CharacterStageSpec = {
  id: CharacterStageId; title: string; short: string; description: string; role: string
  requires: (keyof CharacterCapabilities)[]; checks: string[]
  slots: { id: string; label: string; kind: 'image' | 'model'; select: boolean; format?: 'vrm' }[]
}
export type CharacterOutput = { slot: string; asset_id: string; sha256: string; source_asset_id?: string }
export type CharacterResult = {
  outputs: CharacterOutput[]; summary: string; limitations: string[]; evidence_urls: string[]
  working_file: { path: string; sha256: string; url: string } | null
  project_file?: CharacterProjectFile | null; tool?: CharacterTool
  avatar_report?: { humanoid_bones: number; expressions: string[]; spring_chains: number; colliders: number; mtoon_materials: number; limits: string[] }
}
export type CharacterRepairPlan = {
  fixes: { id: 'units' | 'up_axis' | 'ground' | 'clip_names'; title: string; detail: string }[]; remaining: string[]
  clips: { index: number; name: string; duration: number; channels: number }[]
  needs: ('idle' | 'walk')[]; suggested: Partial<Record<'idle' | 'walk', number>>
}
export type CharacterValidation = {
  status: 'passed' | 'failed' | 'unknown'; checked_at: string; url: string; scope: string
  checks: { id: string; title: string; status: 'passed' | 'failed' | 'unknown'; detail: string }[]
  warnings: string[]; fingerprints: { model: string; working: string | null }
  layers?: Record<string, { status: string; scope: string }>
  repair?: CharacterRepairPlan
}
// 导入检查是登记前的只读实测，还没有绑定尝试、摘要和报告文件
export type CharacterImportReport = Pick<CharacterValidation, 'status' | 'checks' | 'warnings' | 'scope' | 'layers' | 'repair'>
export type CharacterPartRole = 'unassigned' | 'body' | 'head' | 'hair' | 'inner' | 'outer' | 'socks' | 'shoes' | 'accessory'
export type CharacterPart = { id: string; node: number; name: string; role: CharacterPartRole; covers: string | null }
export type CharacterPartChange = Pick<CharacterPart, 'id' | 'role' | 'covers'> & { transform?: import('./model-viewer-state').PartTransform }
export type CharacterPartCheck = { asset_id: string; sha256: string; pairs: {
  outer: string; inner: string; status: 'intersection' | 'clear' | 'unknown'; count?: number; bounds?: [import('./model-viewer-state').Vec3, import('./model-viewer-state').Vec3]
}[] }
export type CharacterAttempt = {
  id: string; request_id: string; run_id: string | null; source?: 'external' | 'blender' | 'proportions' | 'motion_bake' | 'assembly' | 'repair' | 'parts'; intent?: 'edit'
  comparison_asset_id?: string | null
  tool?: CharacterTool; method?: string
  status: 'prepared' | 'running' | 'paused' | 'blocked' | 'review'; run_status: string | null
  created_at: string; feedback: string; error: string; result?: CharacterResult
  target_slots?: string[]; previous_outputs?: CharacterOutput[]; validation?: CharacterValidation
}
export type CharacterPhase = {
  id: CharacterStageId; attempts: CharacterAttempt[]
  edits?: { id: string; created_at: string; request_id: string; base_attempt_id: string | null; working_file: string; absolute_path: string; directory: string; submitted_at?: string
    tool?: CharacterTool; input_file?: string; project_file?: { tool: CharacterTool; path: string } | null }[]
  seed?: { working_asset_id?: string; outputs?: CharacterOutput[] }
  repair_seed?: CharacterResult; repair_targets?: string[]
  approval: { attempt_id: string; at: string; checks: string[]; selections: Record<string, string>; notes?: string
    outputs: CharacterOutput[]; working_asset_id?: string; project_file?: CharacterProjectFile; tool?: CharacterTool; validation?: CharacterValidation } | null
}
export type CharacterVersion = {
  id: string; name: string; created_at: string; parent_id: string | null; brief: string; reference_asset_id: string | null
  source_model_id?: string
  provider: string; candidate_count: number; height_m: number; stages: CharacterPhase[]; final_asset_id?: string
  forked_from?: CharacterStageId; completed_at?: string
  delivery_package?: { asset_id: string; url: string; created_at: string }
  render_sheets?: { asset_id: string; renderer: CharacterRenderSequence['renderer']; url: string; json_url: string; sha256: string; json_sha256: string; created_at: string }[]
  delivery?: 'glb' | 'vrm'; avatar_meta?: CharacterAvatarMeta | null
  route?: CharacterRoute
}
export type CharacterWorkflowResponse = {
  workflow: { version: number; revision: number; project_id: string; node_id: string; active_version_id: string
    versions: CharacterVersion[]; receipts: Record<string, string>; restorations?: { from_version_id: string; to_version_id: string; at: string }[] } | null
  stages: CharacterStageSpec[]; assets: Asset[]; capabilities: CharacterCapabilities
  methods?: Record<CharacterStageId, CharacterMethod[]>
  route_stages?: Record<CharacterRoute, CharacterStageSpec[]>
  parts_stage?: CharacterStageSpec
}
export type CharacterCreate = { request_id: string; expected_canvas_revision: string | null; reference_asset_id: string | null; source_model_id?: string
  brief: string; provider: string; candidate_count: number; height_m: number; delivery?: 'glb' | 'vrm'; avatar_meta?: CharacterAvatarMeta; route?: CharacterRoute }
export type CharacterChange = { request_id: string; expected_revision: number; version_id: string; stage: CharacterStageId }
export type CharacterRenderSequence = { renderer: 'ue' | 'unity' | 'blender' | 'other'; view: 'front' | 'side' | 'three_quarter' | 'turntable'; fps: number
  anchor: [number, number]; animations: { name: string; loop: boolean; frames: string[] }[] }
export type CharacterExternalResult = { outputs: { slot: string; asset_id: string }[]; summary: string
  working_file: string; evidence_urls: string[]; limitations: string[]; tool?: CharacterTool; project_file?: { tool: CharacterTool; path: string } | null }
export type CanvasItemKind = 'number' | 'boolean' | 'text'
/** 节点的执行意图：谁来做、带哪些技能/工具、是否单独成组。 */
export type CanvasNodeExec = Schemas['Exec']
export type CanvasUsage = { model: string; status: string; prompt_tokens: number | null; completion_tokens: number | null
  cached_tokens?: number; cache_creation_tokens?: number; elapsed_ms: number }
/** 画布 AI 的模型档：快速 / 均衡 / 高质量，映射到设置中的任务模型档。 */
export type CanvasModelPolicy = 'fast' | 'balanced' | 'quality'
/** A unique source snippet or a DSL declaration identified by file, target and expected literal. */
export type CanvasBinding = Schemas['BindingResult']['binding']
type CanvasApply = paths['/api/projects/{pid}/canvas/apply']['post']
export type CanvasApplyInput = CanvasApply['requestBody']['content']['application/json']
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
  runtime?: boolean | null
  persist?: boolean
}
export type CanvasReference = { node_id: string; item_id?: string | null }
export type CanvasFieldRef = { node_id: string; item_id: string }
export type CanvasRuleAction = { id: string; kind: 'custom' | 'set' | 'add' | 'spawn' | 'destroy' | 'notify' | 'chain'; target: string; target_ref?: CanvasReference | null; value: string; delay_ms?: number; rule_id?: string | null }
export type CanvasInputAction = { id: string; label: string; key: string; mouse: 'left' | 'right' | null; gamepad: number | null; touch: boolean }
export type CanvasAnimationState = { id: string; name: string; clip: string; motion_asset_id: string | null; motion_clip_index?: number; first_frame: number; frames: number; fps: number }
export type CanvasAnimationCondition = { field_ref: CanvasFieldRef; operator: '==' | '!=' | '>' | '>=' | '<' | '<='; value: string }
export type CanvasTransition = { from_state: string; to_state: string } & ({ input_ref: CanvasFieldRef } | { condition: CanvasAnimationCondition })
export type CanvasRuleStructure = {
  event: { kind: 'custom' | 'start' | 'collision' | 'timer' | 'input'; subject: string; subject_ref?: CanvasReference | null; input_ref?: CanvasFieldRef | null; detail: string }
  match: 'all' | 'any'
  conditions: { id: string; field: string; field_ref?: CanvasReference | null; operator: '==' | '!=' | '>' | '>=' | '<' | '<='; value: string }[]
  actions: CanvasRuleAction[]
  else_actions?: CanvasRuleAction[]
}
export type CanvasRecipeAmount = { name: string; quantity: number }
export type CanvasRecipe = { ingredients: CanvasRecipeAmount[]; product: CanvasRecipeAmount }
export type CanvasLocation = { x: number; y: number; quest_id: string | null; map_id?: string }
export type CanvasTerrain = 'g' | 'w' | 'r' | 'x' | 'f' | 'd' // 草地 水面 道路 墙 地板 门
export type CanvasStampKind = 'tree' | 'pine' | 'flower' | 'lamp' | 'well' | 'boat' | 'crate' | 'hazard'
/** 地图上的地名标注（码头、后厨等），落在某一格；旧地图没有该字段。 */
export type CanvasMapLabel = { text: string; x: number; y: number }
export type CanvasTilemap = {
  cols: number; rows: number; tiles: string; stamps: { kind: CanvasStampKind; x: number; y: number }[]; labels?: CanvasMapLabel[]
  /** One height digit (0–4) per cell, in the same order as tiles. Absent on level ground. */
  elevations?: string
}
/** 任务制作进度：草案 / 编写中 / 已实装；旧数据没有该字段时按草案处理。 */
export type CanvasQuestStatus = 'draft' | 'writing' | 'implemented'
export type CanvasQuest = { lane: 'main' | 'side' | 'hidden'; next: string[]; status?: CanvasQuestStatus }
/** 角色定位：主角 / 配角 / 导师 / 盟友 / 反派 / NPC / 势力（组织、城市等也可进入关系网）；旧数据缺省为配角。 */
export type CanvasCharacterRole = 'protagonist' | 'deuteragonist' | 'supporting' | 'mentor' | 'ally' | 'antagonist' | 'npc' | 'faction'
export type CanvasCharacter = {
  identity: string; motivation: string; portrait: string | null; relations: { target: string; label: string }[]
  role?: CanvasCharacterRole; personality?: string
}
export type CanvasNodeData = {
  audio: CanvasGenerationData & { audio_kind: CanvasAudioKind; seconds: number }
  playtest: { baseline_id: string | null }
  input: { actions: CanvasInputAction[] }
  animation: { columns: number; states: CanvasAnimationState[]; transitions: CanvasTransition[] }
  game: { summary: string; goal: string; save_on?: 'manual' | 'change' | 'checkpoint' | null }
  params: { items: CanvasItem[] }
  entity: { description: string; items: CanvasItem[]; character?: CanvasCharacter }
  level: { description: string; items: CanvasItem[]; location?: CanvasLocation; tilemap?: CanvasTilemap }
  rule: { when: string; then: string; enabled: boolean; quest?: CanvasQuest; recipe?: CanvasRecipe; structure?: CanvasRuleStructure | null }
  note: { text: string }
  text: CanvasGenerationData
  image: CanvasGenerationData & { size: string; reference_asset_id?: string | null }
  video: CanvasGenerationData & { size: string; seconds: 4 | 8 | 12; reference_asset_id: string | null; reference_url?: string }
  model3d: CanvasGenerationData & { mode: 'text' | 'image'; reference_asset_id: string | null; workbench: ModelWorkbenchSettings }
  effect: CanvasEffectData
  blockout: {
    prompt: string
    scene: import('./canvas-blockout-scene').BlockoutScene | null
    library: string
    selected_slot: string | null
  }
  component: { component_id: string; params: ComponentParamValues }
  page: PageLayout & { selected_slot: string | null; exported: PageExport | null }
}
type CanvasNodeOf<T extends CanvasNodeType> = Omit<Schemas['Node'], 'type' | 'data' | 'synced'> & {
  type: T
  data: CanvasNodeData[T]
  /** Data as of the last sync with the game; null/absent = a new node the game does not have yet. */
  synced?: CanvasNodeData[T] | null
}
export type CanvasNode = { [T in CanvasNodeType]: CanvasNodeOf<T> }[CanvasNodeType]
export type CanvasGenerationNode = Extract<CanvasNode, { type: CanvasGenerationType }>
export type CanvasEdge = Schemas['Edge']
export type CanvasViewport = Schemas['Viewport']
export type CanvasRemoved = Schemas['Removed'] & { summary: string }
export type CanvasDoc = Omit<Schemas['CanvasDoc'], 'version' | 'game_source_revision' | 'nodes' | 'edges' | 'removed'> & {
  version: 1
  game_source_revision?: string
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  /** Synced nodes the user deleted; the next sync asks the expert to remove them from the game. */
  removed: CanvasRemoved[]
}
/** A node proposed by the model, before it gets an id and a position. */
export type CanvasDraftNode = { id?: string; source_key?: string; type: CanvasNodeType; name: string; data: CanvasNodeData[CanvasNodeType] }
export type CanvasExtract = { nodes: CanvasDraftNode[]; edges: [number, number][]; source: 'ai' | 'scan'; warning: string; usage?: CanvasUsage | null; source_revision?: string; dependency_dirs?: string[] }
export type CanvasApplyResult = CanvasApply['responses'][200]['content']['application/json']
export type CanvasProposal = { summary: string; changes: { id: string; name: string; data: CanvasNodeData[CanvasNodeType] }[]; new_nodes: CanvasDraftNode[]; usage?: CanvasUsage | null }
/** 画布编译出的工作流预览；tasks 与运行时 task 形状一致。 */
export type CanvasCompileTask = { id: string; role: string; title: string; instructions: string; depends_on: string[]
  canvas_node_ids: string[]; skill_ids: string[]; model: string; tools: string[]; retries: number; approval: boolean
  required_artifacts: string[]; status: string }
export type CanvasCompile = { tasks: CanvasCompileTask[]; groups: { task_id: string; node_ids: string[]; group: string | null }[]
  warnings: string[]; doc_revision: string | null; node_ids: string[]; game_node_id: string | null }
export type CanvasRunMeta = { doc_revision: string | null; node_ids: string[]; game_node_id: string | null
  groups: { task_id: string; node_ids: string[]; group: string | null }[]; warnings: string[]
  tasks: { id: string; node_ids: string[] }[] }
export type CanvasRunResult = { run_id: string; canvas: CanvasRunMeta; warnings: string[] }
export type CanvasBindingCheck = { node_id: string; item_id: string; ok: boolean; error: string; value?: number | boolean
  candidates: { binding: CanvasBinding; value: number | boolean; key: string }[] }
