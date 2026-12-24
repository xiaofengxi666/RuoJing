import createClient from 'openapi-fetch'
import { accessHeaders, accessExpired } from './access.ts'
import type { components, paths } from './generated/creator-api'
import { RunSubmissions } from './run-submission.ts'
import { decodeRuoEvent, decodeRuoEvents } from './ruo-events.ts'
import type { UndoDecisions, UndoPreview } from './undo-run'
import type { RuntimeOverview } from './runtime-overview.ts'
import type { ConversationList, RunPage, RunSummary } from './types'
import type { IterationFeedback, IterationFeedbackInput, IterationDraft, PlaytestRegression, ExampleTuning, ExampleTuningPreview } from './types'
import type { GameTuning } from './types'
import type { CanvasPlaytestInput, CanvasPlaytestState } from './types'

export type CloudModelStatus = components['schemas']['CloudStatus']
export type CloudWallet = components['schemas']['Wallet']
export type CloudRechargeOrder = components['schemas']['RechargeOrder']
export type CloudRunCharges = components['schemas']['RunCharges']
export type WechatPreview = components['schemas']['WechatPreview']
export type GodotRecording = {
  frames: { url: string; elapsed_ms: number; step_index: number }[]
  steps: { index: number; label: string; start_ms: number; end_ms: number; input: boolean }[]
  duration_ms: number; sampled_frames: number; fps: number; truncated: boolean
  video_url?: string; video_error?: string
  facts: { flicker: unknown[]; jumps: unknown[]; unchanged_inputs: { label: string }[] }
}
export type GodotSlotReport = {
  id?: string; repair_of?: string; run_id?: string
  ok: boolean; revision: string; slot: string | null; candidate: string | null; sha256: string | null; log: string
  observations: { slot: string; step: number; clip: string; changed_frames?: number; ok: boolean; reason?: string
    facing?: { forward_axis: string | null; moving_frames: number; min_dot: number | null; ok: boolean } }[]
    route_check?: { passed: number; total: number; failed_step?: number; reason?: string }
  frames: { url: string; label: string }[]
  recording?: GodotRecording
}
export type GodotSlots = {
  slots: Record<string, { label?: string; target: string; node: string }>; has_route: boolean; revision: string
  candidates: { id: string; name: string }[]; report: GodotSlotReport | null
}
import type {
  CapabilityInventory, DoctorScope, DoctorTask, ProjectDoctorReport,
  CanvasApplyInput, CanvasCompile, CanvasDoc, CanvasExtract, CanvasModelPolicy, CanvasNode, CanvasProposal, CanvasRunResult,
  CreationCapabilityInput,
  CommerceProduct,
  CommerceState,
  Asset,
  AttachmentRef,
  BuildAction,
  BuildResult,
  CommunityPost,
  CommunitySale,
  CommunitySaleAction,
  CommunitySaleOrder,
  Comment,
  GameComponent,
  InstalledGameComponent,
  ExampleGame,
  GameQuality,
  Engine,
  EnginePaths,
  ToolchainEnvironment,
  FileNode,
  NativePlayStatus,
  Project,
  ProjectVersion, VersionDetail, ProjectMemory, ProjectBaseline, RecordedBaselinePayload, RecordedBaselineResponse, BranchRequest, BranchComparison, WorkspaceContext, WorkspacePolicy, WorkspaceSchedule, ScheduleFields,
  MemoryDream, MemoryRuleChange, WorkspaceReport, WorkspaceSkillFields, SkillDraft, SkillCandidate, SkillEvaluationReport, WorkspaceUsage, FailurePattern, FailurePatternsReport,
  Providers,
  Role,
  Run,
  ReplayManifest, ReplayRange,
  CallResolution,
  RuoEvent,
  Settings,
  SettingsPatch,
  SpeechProvider,
  MediaKind,
  ProjectAssetMatch,
  SteeringInput,
  StorageInfo,
  Skill, SkillFields, SkillPreset, Knowledge, KnowledgeFields, RunContext, KnowledgeSource, KnowledgeSourceFields, KnowledgeSpace,
  TeamFields, TeamProfile, MCPFields, MCPServer, MCPDiscovery, PluginManifest, Plugin, BlenderRTExtension, BlenderRTStatus, BlenderRTLaunch,
} from './types'
import type { McpAppRequest, McpAppResource, TaskDiffs } from './types'

type SubmitRun = paths['/api/projects/{pid}/runs']['post']['requestBody']['content']['application/json']

/** Base URL of the core. Empty string = same origin (served by core or proxied by Vite). */
export const API_BASE: string = (window.ruojing?.coreUrl ?? '').replace(/\/+$/, '')

/** Resolve a core-relative URL (e.g. `/files/...`) to an absolute one when needed. */
export function coreUrl(path: string | null | undefined): string {
  if (!path) return ''
  if (/^(https?:|data:|blob:)/i.test(path)) return path
  return API_BASE + (path.startsWith('/') ? path : '/' + path)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function ensureOk(res: Response, path: string): Promise<Response> {
  if (!res.ok) {
    if (res.status === 401) accessExpired()
    let msg = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      const detail = j?.detail ?? j?.error ?? j?.message
      if (detail) msg = typeof detail === 'string' ? detail : JSON.stringify(detail)
    } catch {
      /* not JSON */
    }
    if (res.status === 404 && msg === 'Not Found') {
      const feature = path.startsWith('/api/teams') ? '专家团' : path.startsWith('/api/extensions/') ? '扩展' : path.startsWith('/api/storage') ? '存储管理' : path.startsWith('/api/community/') ? '社区' : path.startsWith('/api/examples') ? '示例' : /^\/api\/projects\/[^/]+\/canvas/.test(path) ? '画布' : ''
      if (feature) msg = `当前后端尚未加载${feature}接口。请从当前项目的 core 目录重新启动后端，再点击重试。`
    }
    throw new ApiError(res.status, msg)
  }
  return res
}

const creator = createClient<paths>({
  baseUrl: API_BASE || window.location?.origin,
  fetch: request => fetch(request),
})
creator.use({
  onRequest({ request }) {
    for (const [key, value] of Object.entries(accessHeaders())) request.headers.set(key, value)
  },
  onResponse({ response, request }) { return ensureOk(response, new URL(request.url).pathname) },
})

function responseData<T>({ data, response }: { data?: T; response: Response }): T {
  if (data === undefined) throw new ApiError(response.status, '接口响应缺少数据')
  return data
}

function requestResponse(method: string, path: string, body?: unknown, signal?: AbortSignal) {
  const contentType = body instanceof Blob ? body.type : 'application/json'
  return fetch(API_BASE + path, {
    method,
    signal,
    headers: { ...accessHeaders(), ...(body !== undefined ? { 'Content-Type': contentType } : {}) },
    body: body instanceof Blob ? body : body !== undefined ? JSON.stringify(body) : undefined,
  }).then(response => ensureOk(response, path))
}

export async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await requestResponse(method, path, body, signal)
  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

const enc = encodeURIComponent
const runSubmissions = new RunSubmissions(() => window.sessionStorage)

/** Grant only this resource, never place the creator's bearer token in a URL. */
export async function resourceUrl(path: string): Promise<{ url: string; expires_in: number }> {
  const base = API_BASE || window.location.origin
  const resolved = new URL(path, base)
  if (resolved.origin !== new URL(base).origin || !/^\/(files|play|api)\//.test(resolved.pathname)) {
    if (!['http:', 'https:', 'blob:'].includes(resolved.protocol)) throw new Error('不支持的资源地址')
    return { url: resolved.href, expires_in: 3600 }
  }
  return creator.POST('/api/access/url', { body: { path: resolved.pathname + resolved.search } }).then(responseData)
}

export async function resourceBlob(path: string, signal?: AbortSignal) {
  const grant = await resourceUrl(path)
  const response = await fetch(grant.url, { signal })
  if (!response.ok) throw new Error('文件下载失败')
  return response.blob()
}

export async function downloadResource(path: string, filename: string) {
  saveDownload(await resourceBlob(path), filename)
}

export function saveDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60000)
}

async function archiveResponse(path: string, file?: File) {
  const response = await fetch(coreUrl(path), file
    ? { method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/zip' }, body: file }
    : { headers: accessHeaders() })
  if (!response.ok) {
    if (response.status === 401) accessExpired()
    const error = await response.json().catch(() => null)
    throw new ApiError(response.status, typeof error?.detail === 'string' ? error.detail : '归档传输失败，请重试')
  }
  return response
}

export const api = {
  discuss: (body: components['schemas']['DiscussionRequest'], signal: AbortSignal) =>
    request<components['schemas']['DiscussionTurn']>('POST', '/api/creation/discuss', body, signal),
  exportCanvasRuntime: (pid: string, game_id: string, expected_revision: string, existing_only = false) =>
    request<{ path: string | null }>('POST', '/api/projects/' + enc(pid) + '/canvas/runtime/export', { game_id, expected_revision, existing_only }),
  canvasPlaytest: (pid: string, nodeId: string) =>
    request<CanvasPlaytestState>('GET', `/api/projects/${enc(pid)}/canvas/playtests/${enc(nodeId)}`),
  runCanvasPlaytest: (pid: string, nodeId: string, body: CanvasPlaytestInput) =>
    request<CanvasPlaytestState>('POST', `/api/projects/${enc(pid)}/canvas/playtests/${enc(nodeId)}`, body),
  exampleTuning: (pid: string) => request<ExampleTuning>('GET', '/api/projects/' + enc(pid) + '/example-tuning'),
  gameTuning: (pid: string, signal?: AbortSignal) => request<GameTuning | null>('GET', '/api/projects/' + enc(pid) + '/game-tuning', undefined, signal),
  exploration: (pid: string, signal: AbortSignal) =>
    request<components['schemas']['ExplorationState']>('GET', `/api/projects/${enc(pid)}/play-exploration`, undefined, signal),
  exploreTuning: (pid: string, body: components['schemas']['ExploreRequest'], signal: AbortSignal) =>
    request<components['schemas']['ExploreResult']>('POST', `/api/projects/${enc(pid)}/play-exploration`, body, signal),
  verifyExploration: (pid: string, body: components['schemas']['ExploreChoice'], signal: AbortSignal) =>
    request<components['schemas']['ExploreResult']>('POST', `/api/projects/${enc(pid)}/play-exploration/verify`, body, signal),
  adoptExploration: (pid: string, body: components['schemas']['ExploreChoice']) =>
    request<GameTuning>('POST', `/api/projects/${enc(pid)}/play-exploration/apply`, body),
  exportHubAsset: async (pid: string, body: components['schemas']['ProjectHubExport']) => {
    const response = await requestResponse('POST', `/api/projects/${enc(pid)}/agentic-hub/export`, body)
    const blob = await response.blob()
    const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())),
      byte => byte.toString(16).padStart(2, '0')).join('')
    return { blob, sha256 }
  },
  publishHubAsset: (pid: string, body: components['schemas']['ProjectHubPublish']) =>
    request<{ status?: string; publish_result?: string; asset_id?: string }>('POST', `/api/projects/${enc(pid)}/agentic-hub/publish`, body),
  saveGameTuning: (pid: string, values: Record<string, number>, expected_revision: string) =>
    request<GameTuning>('PUT', '/api/projects/' + enc(pid) + '/game-tuning', { values, expected_revision }),
  undoGameTuning: (pid: string, expected_revision: string) =>
    request<GameTuning>('POST', '/api/projects/' + enc(pid) + '/game-tuning/undo', { expected_revision }),
  previewBallSpeed: (pid: string, speed: number, expected_revision: string) =>
    request<ExampleTuningPreview>('POST', '/api/projects/' + enc(pid) + '/example-tuning/preview', { speed, expected_revision }),
  saveBallSpeed: (pid: string, speed: number, expected_revision: string) =>
    request<ExampleTuning>('PUT', '/api/projects/' + enc(pid) + '/example-tuning', { speed, expected_revision }),
  undoBallSpeed: (pid: string, expected_revision: string) =>
    request<ExampleTuning>('POST', '/api/projects/' + enc(pid) + '/example-tuning/undo', { expected_revision }),
  confirmCommunityPublicPlay: (postId: string, releaseId: string, expected_url: string) =>
    request<CommunityPost>('POST', '/api/community/posts/' + enc(postId) + '/releases/' + enc(releaseId) + '/confirm-public-play',
      { expected_url, public_play_confirmed: true }),
  projectMemories: (pid: string) => request<{ enabled: boolean; items: ProjectMemory[]; pending_rule_changes?: MemoryRuleChange[];
    memory_shadow?: { samples: number; reordered: number; changed_set: number; correction_delta: number } }>('GET', `/api/projects/${enc(pid)}/memories`),
  playtestBaselines: (pid: string) => request<{ items: ProjectBaseline[]; limit: number }>('GET', `/api/projects/${enc(pid)}/playtest-baselines`),
  playtestRegression: (pid: string) => request<PlaytestRegression>('GET', `/api/projects/${enc(pid)}/playtest-regression`),
  runPlaytestRegression: (pid: string, expected_revision: string) =>
    request<PlaytestRegression>('POST', `/api/projects/${enc(pid)}/playtest-regression`, { expected_revision }),
  pinBaseline: (pid: string, version_id: string, evidence_id: string) => request<ProjectBaseline>('POST', `/api/projects/${enc(pid)}/playtest-baselines`, { version_id, evidence_id }),
  replaceBaseline: (pid: string, item: ProjectBaseline, version_id: string, evidence_id: string) => request<ProjectBaseline>('PUT', `/api/projects/${enc(pid)}/playtest-baselines/${enc(item.id)}`, { version_id, evidence_id, expected_revision: item.revision }),
  recordBaseline: (pid: string, body: RecordedBaselinePayload) => request<RecordedBaselineResponse>('POST', `/api/projects/${enc(pid)}/playtest-baselines/record`, body),
  compareBranches: (pid: string, body: BranchRequest) => request<BranchComparison>('POST', `/api/projects/${enc(pid)}/playtest-branches`, body),
  addProjectMemory: (pid: string, text: string, kind: ProjectMemory['kind']) => request<ProjectMemory>('POST', `/api/projects/${enc(pid)}/memories`, { text, kind }),
  editProjectMemory: (pid: string, mid: string, body: components['schemas']['MemoryIn'] & { expected_revision: number }) => request<ProjectMemory>('PATCH', `/api/projects/${enc(pid)}/memories/${enc(mid)}`, body),
  workspaceContext: (pid: string) => request<WorkspaceContext>('GET', `/api/projects/${enc(pid)}/workspace`),
  updateWorkspace: (pid: string, policy: WorkspacePolicy, expected_version: number, options?: Pick<WorkspaceContext, 'auto_dream' | 'skill_presets'>) => request<WorkspaceContext>('PUT', `/api/projects/${enc(pid)}/workspace`, { ...policy, expected_version, ...options }),
  memoryDreams: (pid: string) => request<{ auto_dream: boolean; last_scan_at: string | null; batches: MemoryDream[] }>('GET', `/api/projects/${enc(pid)}/memories/dreams`),
  dreamMemories: (pid: string) => request<MemoryDream>('POST', `/api/projects/${enc(pid)}/memories/dream`),
  undoDream: (pid: string, did: string) => request<MemoryDream>('POST', `/api/projects/${enc(pid)}/memories/dreams/${enc(did)}/undo`),
  workspaceReports: (pid: string) => request<{ directory: string; items: WorkspaceReport[];
    pending?: { run_id: string; schedule_name: string; attempts: number; error: string; next_retry_at: string }[] }>('GET', `/api/projects/${enc(pid)}/reports`),
  workspaceReport: (pid: string, name: string) => request<WorkspaceReport & { content: string }>('GET', `/api/projects/${enc(pid)}/reports/${enc(name)}`),
  distillSkill: (pid: string, run_id: string) => request<SkillDraft>('POST', `/api/projects/${enc(pid)}/workspace/skills/distill`, { run_id }),
  workspaceUsage: (pid: string) => request<WorkspaceUsage>('GET', `/api/projects/${enc(pid)}/usage`),
  createWorkspaceSkill: (pid: string, skill: WorkspaceSkillFields) => request<Skill>('POST', `/api/projects/${enc(pid)}/workspace/skills`, skill),
  skillVersions: (item: Skill, pid?: string) => request<Skill[]>('GET', `${pid ? `/api/projects/${enc(pid)}/workspace` : '/api'}/skills/${enc(item.id)}/versions`),
  restoreSkill: (item: Skill, version: number, pid?: string) => request<Skill>('POST', `${pid ? `/api/projects/${enc(pid)}/workspace` : '/api'}/skills/${enc(item.id)}/restore`, { version, expected_version: item.version }),
  skillCandidates: (pid: string) => request<SkillCandidate[]>('GET', `/api/projects/${enc(pid)}/workspace/skill-candidates`),
  failurePatterns: (pid: string) => request<FailurePatternsReport>('GET', `/api/projects/${enc(pid)}/workspace/failure-patterns`),
  failureCandidate: (pid: string, pattern: FailurePattern) => request<SkillCandidate>('POST', `/api/projects/${enc(pid)}/workspace/failure-patterns/${enc(pattern.id)}/candidate`, { expected_digest: pattern.digest }),
  createSkillCandidate: (pid: string, skill: WorkspaceSkillFields, target?: Skill) => request<SkillCandidate>('POST', `/api/projects/${enc(pid)}/workspace/skill-candidates`, { skill: { name: skill.name, description: skill.description, instructions: skill.instructions, roles: skill.roles, engines: skill.engines, enabled: skill.enabled, activation: skill.activation, parameters: skill.parameters, source_run_id: skill.source_run_id }, target_id: target?.id, expected_version: target?.version }),
  evaluateSkillCandidate: (pid: string, item: SkillCandidate, limits: { repeat: number; max_requests: number; max_run_tokens: number; timeout: number }) => request<SkillCandidate>('POST', `/api/projects/${enc(pid)}/workspace/skill-candidates/${enc(item.id)}/evaluate`, { expected_version: item.version, ...limits }),
  resumeSkillCandidate: (pid: string, item: SkillCandidate) => request<SkillCandidate>('POST', `/api/projects/${enc(pid)}/workspace/skill-candidates/${enc(item.id)}/resume`, { expected_version: item.version }),
  skillCandidateReport: (pid: string, cid: string, evaluation?: string) => request<SkillEvaluationReport>('GET', `/api/projects/${enc(pid)}/workspace/skill-candidates/${enc(cid)}/report${evaluation ? '?evaluation_id=' + enc(evaluation) : ''}`),
  publishSkillCandidate: (pid: string, item: SkillCandidate) => request<Skill>('POST', `/api/projects/${enc(pid)}/workspace/skill-candidates/${enc(item.id)}/publish`, { expected_version: item.version }),
  editWorkspaceSkill: (pid: string, skill: Skill) => request<Skill>('PUT', `/api/projects/${enc(pid)}/workspace/skills/${enc(skill.id)}`, { name: skill.name, description: skill.description, instructions: skill.instructions, roles: skill.roles, engines: skill.engines, enabled: skill.enabled, activation: skill.activation, parameters: skill.parameters, expected_version: skill.version }),
  deleteWorkspaceSkill: (pid: string, skill: Skill) => request<{ ok: boolean }>('DELETE', `/api/projects/${enc(pid)}/workspace/skills/${enc(skill.id)}?version=${skill.version}`),
  workspaceSchedules: (pid: string) => request<WorkspaceSchedule[]>('GET', `/api/projects/${enc(pid)}/schedules`),
  createSchedule: (pid: string, body: ScheduleFields) => request<WorkspaceSchedule>('POST', `/api/projects/${enc(pid)}/schedules`, body),
  toggleSchedule: (pid: string, job: WorkspaceSchedule) => request<WorkspaceSchedule>('PATCH', `/api/projects/${enc(pid)}/schedules/${enc(job.id)}`, { enabled: !job.enabled, expected_version: job.version }),
  deleteSchedule: (pid: string, job: WorkspaceSchedule) => request<{ ok: boolean }>('DELETE', `/api/projects/${enc(pid)}/schedules/${enc(job.id)}?version=${job.version}`),
  toggleProjectMemory: (pid: string, mid: string, enabled: boolean) => request<ProjectMemory>('PATCH', `/api/projects/${enc(pid)}/memories/${enc(mid)}`, { enabled }),
  confirmProjectMemory: (pid: string, mid: string) => request<ProjectMemory>('PATCH', `/api/projects/${enc(pid)}/memories/${enc(mid)}`, { confirm: true }),
  setProjectMemoryState: (pid: string, mid: string, state: NonNullable<ProjectMemory['state']>) => request<ProjectMemory>('PATCH', `/api/projects/${enc(pid)}/memories/${enc(mid)}`, state === 'active' ? { state, enabled: true } : { state }),
  versions: (pid: string) => request<{ versions: ProjectVersion[]; current_revision: string; current_source_revision: string }>('GET', `/api/projects/${enc(pid)}/versions`),
  delivery: (pid: string) => request<import('./types').DeliveryStatus>('GET', `/api/projects/${enc(pid)}/delivery`),
  gameHealth: (pid: string) => request<import('./types').GameHealthReport>('GET', `/api/projects/${enc(pid)}/game-health`),
  gameMind: (pid: string, signal?: AbortSignal) => request<import('./types').GameMind>('GET', `/api/projects/${enc(pid)}/game-mind`, undefined, signal),
  mindAssets: (pid: string, revision: string, fps?: number, signal?: AbortSignal) =>
    request<import('./types').MindAssetGraph>('GET', `/api/projects/${enc(pid)}/game-mind/assets?expected_revision=${enc(revision)}${fps ? '&fps=' + fps : ''}`, undefined, signal),
  tuningImpact: (pid: string, body: components['schemas']['TuningImpactRequest'], signal?: AbortSignal) =>
    creator.POST('/api/projects/{pid}/game-mind/impact', { params: { path: { pid } }, body, signal }).then(responseData),
  tuningForecast: (pid: string, body: components['schemas']['ForecastRequest'], signal?: AbortSignal) =>
    request<components['schemas']['TuningForecast']>('POST', `/api/projects/${enc(pid)}/game-mind/forecast`, body, signal),
  observeGodot: (pid: string, revision: string) =>
    creator.POST('/api/projects/{pid}/world-model/godot', { params: { path: { pid } }, body: { expected_revision: revision } }).then(responseData),
  worldModel: (pid: string, signal?: AbortSignal) => request<import('./types').WorldModel>('GET', `/api/projects/${enc(pid)}/world-model`, undefined, signal),
  worldRules: (pid: string, body: components['schemas']['WorldRulesRequest'], signal?: AbortSignal) =>
    creator.POST('/api/projects/{pid}/world-model/rules', { params: { path: { pid } }, body, signal }).then(responseData),
  worldBindings: (pid: string, body: components['schemas']['WorldBindingsRequest'], signal?: AbortSignal) =>
    creator.POST('/api/projects/{pid}/world-model/bindings', { params: { path: { pid } }, body, signal }).then(responseData),
  worldExperiment: (pid: string, body: components['schemas']['WorldExperimentRequest']) =>
    creator.POST('/api/projects/{pid}/world-model/experiment', { params: { path: { pid } }, body }).then(responseData),
  worldSource: (pid: string, body: components['schemas']['WorldSourceRequest']) =>
    creator.POST('/api/projects/{pid}/world-model/source', { params: { path: { pid } }, body }).then(responseData),
  genes: (pid: string, signal?: AbortSignal) => request<components['schemas']['Gene'][]>('GET', `/api/projects/${enc(pid)}/mechanics`, undefined, signal),
  solveMechanics: (pid: string, body: components['schemas']['MechanicRequest']) => request<components['schemas']['MechanicResult']>('POST', `/api/projects/${enc(pid)}/mechanics/solve`, body),
  keepMechanic: (pid: string, body: components['schemas']['KeepMechanic']) => request<Project>('POST', `/api/projects/${enc(pid)}/mechanics/create`, body),
  creativeDirector: (pid: string, signal?: AbortSignal) => request<components['schemas']['CreativeDeck']>('GET', `/api/projects/${enc(pid)}/creative-director`, undefined, signal),
  previewIdea: (pid: string, body: components['schemas']['CreativeChoice'], signal?: AbortSignal) => request<components['schemas']['CreativePreview']>('POST', `/api/projects/${enc(pid)}/creative-director/preview`, body, signal),
  keepIdea: (pid: string, body: components['schemas']['CreativeCreate']) => request<Project>('POST', `/api/projects/${enc(pid)}/creative-director/create`, body),
  labHints: (pid: string) => request<components['schemas']['LabHints']>('GET', `/api/projects/${enc(pid)}/play-lab/hints`),
  traceLabInputs: (pid: string, body: components['schemas']['LabTraceRequest']) =>
    request<components['schemas']['LabRecording']>('POST', `/api/projects/${enc(pid)}/play-lab/trace`, body),
  explore: (pid: string, body: components['schemas']['LabRequest']) => request<components['schemas']['LabResult']>('POST', `/api/projects/${enc(pid)}/play-lab`, body),
  pinExploration: (pid: string, body: components['schemas']['LabPin']) => request<RecordedBaselineResponse>('POST', `/api/projects/${enc(pid)}/play-lab/pin`, body),
  latestCohort: (pid: string, signal?: AbortSignal) => request<components['schemas']['CohortResult'] | null>('GET', `/api/projects/${enc(pid)}/player-cohort`, undefined, signal),
  simulateCohort: (pid: string, body: components['schemas']['CohortRequest']) => request<components['schemas']['CohortResult']>('POST', `/api/projects/${enc(pid)}/player-cohort`, body),
  latestEvolution: (pid: string, signal?: AbortSignal) => request<components['schemas']['EvolutionResult'] | null>('GET', `/api/projects/${enc(pid)}/evolution`, undefined, signal),
  evolve: (pid: string, body: components['schemas']['EvolutionRequest']) => request<components['schemas']['EvolutionResult']>('POST', `/api/projects/${enc(pid)}/evolution`, body),
  adoptEvolution: (pid: string, body: components['schemas']['EvolutionApply']) => request<GameTuning>('POST', `/api/projects/${enc(pid)}/evolution/apply`, body),
  coPlayVariants: (pid: string, body: components['schemas']['CoPlayRequest'], signal?: AbortSignal) =>
    request<components['schemas']['CoPlayVariants']>('POST', `/api/projects/${enc(pid)}/co-play/variants`, body, signal),
  adoptCoPlay: (pid: string, body: components['schemas']['CoPlayAdopt']) =>
    request<{ tuning: GameTuning; verified: number }>('POST', `/api/projects/${enc(pid)}/co-play/adopt`, body),
  latestFusion: (pid: string, signal?: AbortSignal) =>
    request<components['schemas']['FusionResult'] | null>('GET', `/api/projects/${enc(pid)}/evolution/fusion`, undefined, signal),
  compareFusion: (pid: string, body: components['schemas']['FusionRequest']) =>
    request<components['schemas']['FusionResult']>('POST', `/api/projects/${enc(pid)}/evolution/fusion`, body),
  verifyFusion: (pid: string, body: components['schemas']['FusionChoice']) =>
    request<components['schemas']['FusionResult']>('POST', `/api/projects/${enc(pid)}/evolution/fusion/verify`, body),
  applyFusion: (pid: string, body: components['schemas']['FusionChoice']) =>
    request<GameTuning>('POST', `/api/projects/${enc(pid)}/evolution/fusion/apply`, body),
  verifyProject: (pid: string, body: { request_id: string; expected_revision: string; acceptance: import('./types').AcceptanceContract; source_run_id?: string; max_run_tokens?: number }) =>
    request<Run>('POST', `/api/projects/${enc(pid)}/verifications`, body),
  version: (pid: string, vid: string) => request<VersionDetail>('GET', `/api/projects/${enc(pid)}/versions/${enc(vid)}`),
  forkVersion: (pid: string, vid: string) => request<Project>('POST', `/api/projects/${enc(pid)}/versions/${enc(vid)}/fork`),
  restoreVersion: (pid: string, vid: string, expected_revision: string) => request<{ version: ProjectVersion; backup_id: string }>('POST', `/api/projects/${enc(pid)}/versions/${enc(vid)}/restore`, { expected_revision }),
  undoPreview: (pid: string) => request<UndoPreview | null>('GET', `/api/projects/${enc(pid)}/undo-run`),
  undoRun: (pid: string, preview: UndoPreview, decisions: UndoDecisions) =>
    request<{ version: ProjectVersion; backup_id: string }>('POST', `/api/projects/${enc(pid)}/undo-run`,
      { version_id: preview.version_id, expected_revision: preview.revision, decisions }),
  health: () => creator.GET('/api/health').then(responseData),
  runtimeOverview: () => request<RuntimeOverview>('GET', '/api/runtime/overview'),
  getSettings: () => request<Settings>('GET', '/api/settings'),
  cloudModel: (refresh = false, signal?: AbortSignal) =>
    creator.GET('/api/cloud-model', { params: { query: { refresh } }, signal }).then(responseData),
  cloudLogin: (username: string, password: string) =>
    creator.POST('/api/cloud-model/session', { body: { username, password } }).then(responseData),
  cloudLogout: () => creator.DELETE('/api/cloud-model/session').then(responseData),
  cloudModelActive: (active: boolean) => creator.PUT('/api/cloud-model/active', { body: { active } }).then(responseData),
  selectCloudModel: (model: string) => creator.PUT('/api/cloud-model/model', { body: { model } }).then(responseData),
  cloudWallet: (signal?: AbortSignal) => creator.GET('/api/cloud-model/wallet', { signal }).then(responseData),
  cloudRunCharges: (runId: string, offset: number, limit: number, signal?: AbortSignal) =>
    creator.GET('/api/cloud-model/runs/{run_id}/charges', { params: { path: { run_id: runId }, query: { offset, limit } }, signal }).then(responseData),
  cloudRecharge: (pack: string) => creator.POST('/api/cloud-model/recharges', { body: { package: pack } }).then(responseData),
  refreshCloudRecharge: (id: string) =>
    creator.POST('/api/cloud-model/recharges/{order_id}/refresh', { params: { path: { order_id: id } } }).then(responseData),
  onboarding: () => creator.GET('/api/onboarding').then(responseData),
  completeOnboarding: () => creator.POST('/api/onboarding/complete').then(responseData),
  creationCapabilities: (body: CreationCapabilityInput, signal: AbortSignal) =>
    creator.POST('/api/capabilities/creation', { body, signal }).then(responseData),
  trialCapabilities: (identity: string, engine: string, expected_version: number, shared_mcps: boolean, signal: AbortSignal) =>
    creator.GET('/api/development/drafts/{identity}/trial-capabilities', {
      params: { path: { identity }, query: { engine, expected_version, shared_mcps } }, signal,
    }).then(responseData),
  defaultSettings: () => request<Settings>('GET', '/api/settings/defaults'),
  models: () => request<{ models: string[] }>('GET', '/api/settings/models'),
  putSettings: (patch: SettingsPatch) => request<Settings>('PUT', '/api/settings', patch),
  testModel: (body: components['schemas']['ModelTest']) =>
    request<{ ok: boolean; latency_ms: number; model: string; notice?: string }>('POST', '/api/settings/model/test', body),
  previewSpeech: async (text: string, provider: SpeechProvider, signal?: AbortSignal) =>
    (await requestResponse('POST', '/api/settings/tts/preview', { text, provider }, signal)).blob(),
  generateSpeech: (pid: string, text: string, provider?: SpeechProvider) =>
    request<Asset>('POST', `/api/projects/${pid}/speech`, { text, provider }),
  generateGameAudio: (pid: string, kind: 'music' | 'sfx', prompt: string, seconds: number) =>
    request<Asset>('POST', `/api/projects/${enc(pid)}/game-audio`, { kind, prompt, seconds, name: prompt.slice(0, 32) }),
  skills: (pid?: string, teamId?: string) => {
    const query = new URLSearchParams()
    if (pid) query.set('project_id', pid)
    if (teamId) query.set('team_id', teamId)
    return request<Skill[]>('GET', query.size ? `/api/skills?${query}` : '/api/skills')
  },
  exportSkillHub: async (body: { skill: SkillFields; slug: string; author: string; version: string }): Promise<Blob> => {
    const response = await fetch(coreUrl('/api/skills/skillhub-export'), {
      method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: AbortSignal.timeout(30000),
    })
    if (!response.ok) {
      if (response.status === 401) accessExpired()
      const result = await response.json().catch(() => null)
      throw new ApiError(response.status, typeof result?.detail === 'string' ? result.detail : '技能包导出失败，请检查技能内容和发布信息')
    }
    return response.blob()
  },
  teams: () => request<TeamProfile[]>('GET', '/api/teams'),
  gameSkillPresets: (engine: string) => request<SkillPreset[]>('GET', `/api/skills/presets?engine=${enc(engine)}`),
  saveTeam: (body: TeamFields, item?: TeamProfile) => item
    ? request<TeamProfile>('PUT', `/api/teams/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<TeamProfile>('POST', '/api/teams', body),
  deleteTeam: (item: TeamProfile) => request('DELETE', `/api/teams/${enc(item.id)}?version=${item.version}`),
  computerUseCatalog: () => request<components['schemas']['ComputerUseCatalog']>('GET', '/api/extensions/computer-use'),
  mcps: () => request<MCPServer[]>('GET', '/api/extensions/mcp'),
  saveMcp: (body: MCPFields, item?: MCPServer) => item
    ? request<MCPServer>('PUT', `/api/extensions/mcp/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<MCPServer>('POST', '/api/extensions/mcp', body),
  deleteMcp: (item: MCPServer) => request('DELETE', `/api/extensions/mcp/${enc(item.id)}?version=${item.version}`),
  testMcp: (id: string) => request<MCPDiscovery>('POST', `/api/extensions/mcp/${enc(id)}/test`),
  plugins: () => request<Plugin[]>('GET', '/api/extensions/plugins'),
  extensionCatalog: () => request<import('./types').CatalogPlugin[]>('GET', '/api/extensions/catalog'),
  installCatalogPlugin: (slug: string, version?: number) => request<Plugin>('POST', `/api/extensions/catalog/${enc(slug)}/install${version === undefined ? '' : '?expected_version=' + version}`),
  installCatalogSkill: (slug: string, key: string, version?: number) => request<Skill>('POST', `/api/extensions/catalog/${enc(slug)}/install?skill=${enc(key)}${version === undefined ? '' : '&expected_version=' + version}`),
  installCatalogConnection: (slug: string, key: string) => request<MCPServer>('POST', `/api/extensions/catalog/${enc(slug)}/mcp/${enc(key)}`),
  pluginProjectTypes: () => request<import('./types').PluginProjectType[]>('GET', '/api/extensions/project-types'),
  installPlugin: (body: PluginManifest) => request<Plugin>('POST', '/api/extensions/plugins', body),
  previewPlugin: (body: unknown) => request<PluginManifest>('POST', '/api/extensions/plugins/preview', body),
  togglePlugin: (item: Plugin, enabled: boolean) => request<Plugin>('PATCH', `/api/extensions/plugins/${enc(item.id)}`, { enabled, expected_version: item.version }),
  blenderRt: () => request<BlenderRTExtension>('GET', '/api/extensions/blender-rt'),
  toggleBlenderRt: (item: BlenderRTExtension, enabled: boolean) => request<BlenderRTExtension>('PATCH', '/api/extensions/blender-rt', { enabled, expected_version: item.version }),
  testBlenderRt: () => request<BlenderRTStatus>('POST', '/api/extensions/blender-rt/test'),
  startBlenderRt: () => request<BlenderRTLaunch>('POST', '/api/extensions/blender-rt/start'),
  deletePlugin: (item: Plugin) => request('DELETE', `/api/extensions/plugins/${enc(item.id)}?version=${item.version}`),
  saveSkill: (body: SkillFields, item?: Skill) => item
    ? request<Skill>('PUT', `/api/skills/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<Skill>('POST', '/api/skills', body),
  toggleSkill: (id: string, enabled: boolean) => request<Skill>('PATCH', `/api/skills/${enc(id)}`, { enabled }),
  togglePackSkills: (ids: string[], enabled: boolean) => request<Skill[]>('PATCH', '/api/skills', { ids, enabled }),
  deleteSkill: (item: Skill) => request('DELETE', `/api/skills/${enc(item.id)}?version=${item.version}`),
  knowledge: () => request<Knowledge[]>('GET', '/api/knowledge'),
  knowledgeSpace: () => request<KnowledgeSpace>('GET', '/api/knowledge-space'),
  searchGameWiki: (query: string, platform: string, version: string) => request<{ revision: string; results: { title: string; excerpt: string; url: string }[] }>(
    'GET', '/api/knowledge/game-wiki/search?' + new URLSearchParams({ q: query, platform, version })),
  checkKnowledgeCitations: (item: Knowledge) => request<{ checked: number; remaining: number }>('POST', `/api/knowledge/${enc(item.id)}/check-citations`, { expected_version: item.version }),
  knowledgeSources: () => request<KnowledgeSource[]>('GET', '/api/knowledge-sources'),
  createKnowledgeSource: (body: KnowledgeSourceFields) => request<KnowledgeSource>('POST', '/api/knowledge-sources', body),
  patchKnowledgeSource: (item: KnowledgeSource, body: { use_enabled?: boolean; auto_publish?: boolean; interval_seconds?: number; token?: string; app_id?: string; app_secret?: string }) => request<KnowledgeSource>('PATCH', `/api/knowledge-sources/${enc(item.id)}`, { ...body, expected_version: item.version }),
  stopKnowledgeSource: (item: KnowledgeSource) => request<KnowledgeSource>('POST', `/api/knowledge-sources/${enc(item.id)}/stop`),
  syncKnowledgeSource: (item: KnowledgeSource) => request<KnowledgeSource>('POST', `/api/knowledge-sources/${enc(item.id)}/sync`, { expected_version: item.version }),
  resolveKnowledgeSource: (item: KnowledgeSource, path: string, action: 'use_source' | 'keep_local' | 'resume') => request<KnowledgeSource>('POST', `/api/knowledge-sources/${enc(item.id)}/resolve`, { expected_version: item.version, path, action }),
  deleteKnowledgeSource: (item: KnowledgeSource) => request('DELETE', `/api/knowledge-sources/${enc(item.id)}?version=${item.version}`),
  saveKnowledge: (body: KnowledgeFields, item?: Knowledge) => item
    ? request<Knowledge>('PUT', `/api/knowledge/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<Knowledge>('POST', '/api/knowledge', body),
  deleteKnowledge: (item: Knowledge) => request('DELETE', `/api/knowledge/${enc(item.id)}?version=${item.version}`),
  restoreKnowledge: (item: Knowledge, version: number) => request<Knowledge>('POST', `/api/knowledge/${enc(item.id)}/restore`, { version, expected_version: item.version }),
  previewContext: (body: { project_id: string | null; prompt: string }) => request<RunContext>('POST', '/api/context/preview', body),
  roles: () => request<Role[]>('GET', '/api/roles'),
  engines: () => request<Engine[]>('GET', '/api/engines'),
  capabilityStatus: () => request<CapabilityInventory>('GET', '/api/capabilities/status'),
  projectDoctor: (pid: string, task: DoctorTask, scope: DoctorScope = 'expert', options: { role?: string; teamId?: string } = {}) =>
    request<ProjectDoctorReport>('GET', `/api/projects/${enc(pid)}/doctor?task=${enc(task)}&scope=${enc(scope)}`
      + (options.role ? `&role=${enc(options.role)}` : '') + (options.teamId ? `&team_id=${enc(options.teamId)}` : '')),
  enginePaths: () => request<EnginePaths>('GET', '/api/engines/paths'),
  toolchains: () => request<Record<string, ToolchainEnvironment>>('GET', '/api/engines/toolchains'),
  providers: () => request<Providers>('GET', '/api/providers'),

  projects: (): Promise<Project[]> => creator.GET('/api/projects').then(responseData),
  goalProgress: (pid: string, signal?: AbortSignal) => request<components['schemas']['ExperienceProgress']>(
    'GET', '/api/projects/' + enc(pid) + '/experience-goal', undefined, signal),
  updateGoal: (pid: string, body: components['schemas']['UpdateExperienceGoal'], signal?: AbortSignal) =>
    request<components['schemas']['ExperienceProgress']>('PUT', '/api/projects/' + enc(pid) + '/experience-goal', body, signal),
  goalAction: (pid: string, action: 'archive' | 'replay', body: components['schemas']['GoalSnapshot'], signal?: AbortSignal) =>
    request<components['schemas']['ExperienceProgress']>('POST', '/api/projects/' + enc(pid) + '/experience-goal/' + action, body, signal),
  iterations: (pid: string) => request<{ current_revision: string; items: IterationFeedback[]; experience_goal?: import('./types').FeedbackTarget | null }>('GET', '/api/projects/' + enc(pid) + '/iterations'),
  addIteration: (pid: string, body: IterationFeedbackInput) => request<IterationFeedback>('POST', '/api/projects/' + enc(pid) + '/iterations', body),
  iterationDraft: (pid: string, id: string, signal?: AbortSignal) => request<IterationDraft>('GET', '/api/projects/' + enc(pid) + '/iterations/' + enc(id) + '/draft', undefined, signal),
  createProject: (body: components['schemas']['ProjectIn']): Promise<Project> =>
    creator.POST('/api/projects', { body }).then(responseData),
  openProject: (body: components['schemas']['ProjectOpen']): Promise<Project> =>
    creator.POST('/api/projects/open', { body }).then(responseData),
  project: (pid: string): Promise<Project> => creator.GET('/api/projects/{pid}', { params: { path: { pid } } }).then(responseData),
  nativePlayStatus: (pid: string) => request<NativePlayStatus>('GET', `/api/projects/${enc(pid)}/native-play`),
  launchNativePlay: (pid: string) => request<{ ok: boolean; already_running: boolean; pid: number }>('POST', `/api/projects/${enc(pid)}/native-play`),
  preview: (pid: string, snapshot = false, signal?: AbortSignal) => request<{ url: string; revision?: string; source_revision?: string; accepted?: boolean; snapshot?: boolean }>('GET', `/api/projects/${enc(pid)}/preview${snapshot ? '?snapshot=true' : ''}`, undefined, signal),
  previewConsole: (pid: string, body: { level: string; message: string; source: string; line: number }) =>
    request('POST', `/api/projects/${enc(pid)}/console`, body),
  commerce: (pid: string) => request<CommerceState>('GET', `/api/projects/${enc(pid)}/commerce`),
  saveCommerce: (pid: string, product: Omit<CommerceProduct, 'id'>) =>
    request<CommerceState>('PUT', `/api/projects/${enc(pid)}/commerce`, product),
  downloadStorefront: async (pid: string): Promise<Blob> => {
    const response = await fetch(coreUrl(`/api/projects/${enc(pid)}/commerce/download`), { headers: accessHeaders(), signal: AbortSignal.timeout(120000) })
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      throw new ApiError(response.status, body?.detail || '商店导出失败，请稍后重试')
    }
    return response.blob()
  },
  editProject: (pid: string, body: Pick<Project, 'name' | 'description'>) =>
    creator.PATCH('/api/projects/{pid}', { params: { path: { pid } }, body }).then(responseData),
  previewCanvasOffice: async (pid: string, file: File) => {
    const response = await fetch(API_BASE + `/api/projects/${enc(pid)}/canvas/office-preview?filename=${enc(file.name)}`, {
      method: 'POST', headers: accessHeaders(), body: file,
    })
    if (response.status === 401) accessExpired()
    if (!response.ok) throw new Error((await response.json()).detail || '无法读取文档')
    return (await response.json()).rows as import('./canvas-office').OfficeRow[]
  },
  downloadCanvasDesign: async (pid: string, body: { game_id: string; expected_revision: string; node_ids: string[]; prompt: string }) => {
    const response = await fetch(coreUrl(`/api/projects/${enc(pid)}/canvas/design-package`), {
      method: 'POST', headers: { ...accessHeaders(), 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
    if (!response.ok) {
      if (response.status === 401) accessExpired()
      const error = await response.json().catch(() => null)
      throw new ApiError(response.status, typeof error?.detail === 'string' ? error.detail : '导出设计包失败')
    }
    return response.blob()
  },
  downloadProject: async (pid: string): Promise<Blob> => {
    const response = await fetch(coreUrl(`/api/projects/${enc(pid)}/download`), { headers: accessHeaders(), signal: AbortSignal.timeout(120000) })
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      throw new ApiError(response.status, body?.detail || '下载失败，请稍后重试')
    }
    return response.blob()
  },
  exportCreatorProject: async (pid: string) => (await archiveResponse(`/api/projects/${enc(pid)}/transfer`)).blob(),
  restoreCreatorProject: async (file: File): Promise<Project> => (await archiveResponse('/api/projects/transfer', file)).json(),
  downloadPlayerRelease: async (postId: string, releaseId: string) =>
    (await archiveResponse(`/api/community/posts/${enc(postId)}/releases/${enc(releaseId)}/download`)).blob(),
  deleteProject: (pid: string) => request<void>('DELETE', `/api/projects/${enc(pid)}`),
  assets: (pid: string) => request<Asset[]>('GET', `/api/projects/${enc(pid)}/assets`),
  allAssets: (opts?: { kind?: import('./types').AssetKind; projectId?: string }) => {
    const params = new URLSearchParams()
    if (opts?.kind) params.set('kind', opts.kind)
    if (opts?.projectId) params.set('project_id', opts.projectId)
    const qs = params.toString()
    return request<import('./types').WorkspaceAsset[]>('GET', `/api/assets${qs ? `?${qs}` : ''}`)
  },
  searchProjectAssets: (pid: string, query: string, kind: MediaKind | '') => {
    const params = new URLSearchParams({ query })
    if (kind) params.set('kind', kind)
    return request<{ assets: ProjectAssetMatch[] }>('GET', `/api/projects/${enc(pid)}/asset-library?${params}`)
  },
  reuseProjectAsset: (pid: string, match: ProjectAssetMatch) =>
    request<Asset>('POST', `/api/projects/${enc(pid)}/asset-library/reuse`, {
      source_project_id: match.project_id, asset_id: match.id, expected_sha256: match.sha256,
    }),
  files: (pid: string) => request<FileNode[]>('GET', `/api/projects/${enc(pid)}/files`),
  /** data 为 base64（不含 data: 前缀）。 */
  uploadAsset: (pid: string, name: string, data: string, request_id?: string) => request<Asset>('POST', `/api/projects/${enc(pid)}/uploads`, { name, data, request_id }),
  importLocalModel: (pid: string, path: string, request_id: string) => request<Asset>('POST', `/api/projects/${enc(pid)}/imports/local-model`, { path, request_id }),
  uploadPixelEffect: (pid: string, name: string, data: string, pixel_effect: import('./pixel-effects').PixelEffectSheet, request_id?: string) =>
    request<Asset>('POST', `/api/projects/${enc(pid)}/uploads`, { name, data, pixel_effect, request_id }),
  recommendEffects: (body: import('./effect-requests').EffectContext & { presets: import('./effect-requests').EffectPreset[] }, signal?: AbortSignal) =>
    request<{ matches: import('./effect-requests').EffectMatch[] }>('POST', '/api/effects/recommend', body, signal),
  remixEffect: (body: import('./effect-requests').EffectContext & { preset: import('./effect-requests').EffectPreset; prompt: string }, signal?: AbortSignal) =>
    request<{ composition: import('./effect-composition').EffectComposition; summary: string }>('POST', '/api/effects/remix', body, signal),
  planBlockout: (pid: string, body: { prompt: string; model_policy?: CanvasModelPolicy; previous?: import('./canvas-blockout-scene').BlockoutScene }) =>
    request<{ scene: import('./canvas-blockout-scene').BlockoutScene; measured: boolean; warning: string; blender_version: string | null; blend: string | null }>('POST', `/api/projects/${enc(pid)}/canvas/blockout/plan`, body),
  fitBlockout: (pid: string, body: { slot: Pick<import('./canvas-blockout-scene').BlockoutSlot, 'id' | 'bbox' | 'anchor' | 'rotationY' | 'check_id'>; asset_id: string }) =>
    request<{ asset: Asset; scale: number; fitted_bbox: [import('./canvas-blockout-scene').Vec3, import('./canvas-blockout-scene').Vec3] }>('POST', `/api/projects/${enc(pid)}/canvas/blockout/fit`, body),
  godotSlots: (pid: string) => request<GodotSlots>('GET', `/api/projects/${enc(pid)}/godot-slots`),
  repairGodotSlot: (pid: string, report_id: string, expected_revision: string) =>
    request<{ id: string }>('POST', `/api/projects/${enc(pid)}/godot-slots/repair`, { report_id, expected_revision }),
  shieldSlot: (pid: string) => request<{ available: boolean; revision: string }>('GET', `/api/projects/${enc(pid)}/godot-feedback`),
  applyShield: (pid: string, asset_id: string, expected_revision: string) =>
    request<{ available: boolean; revision: string }>('POST', `/api/projects/${enc(pid)}/godot-feedback`, { asset_id, expected_revision }),
  tryGodotSlot: (pid: string, body: { expected_revision: string; slot: string | null; asset_id: string | null; capture: boolean; record?: boolean }) =>
    request<GodotSlotReport>('POST', `/api/projects/${enc(pid)}/godot-slots`, body),
  composeCanvasEffect: (pid: string, body: { prompt: string; composition?: import('./effect-composition').EffectComposition | null; model_policy?: CanvasModelPolicy }) =>
    request<{ composition: import('./effect-composition').EffectComposition; summary: string }>('POST', `/api/projects/${enc(pid)}/canvas/effects/compose`, body),
  file: (pid: string, path: string) =>
    creator.GET('/api/projects/{pid}/file', { params: { path: { pid }, query: { path } } }).then(responseData),
  saveFile: (pid: string, path: string, content: string, revision: string) =>
    creator.PUT('/api/projects/{pid}/file', { params: { path: { pid }, query: { path } }, body: { content, expected_revision: revision } }).then(responseData),
  generateImage: (pid: string, body: { prompt: string; purpose?: string; size?: string; provider?: string }) =>
    request<Asset>('POST', `/api/projects/${enc(pid)}/images`, body),
  generateModel: (
    pid: string,
    body: { mode: 'parametric' | 'text' | 'image'; prompt: string; image_asset_id?: string; provider?: string },
  ) => request<Asset>('POST', `/api/projects/${enc(pid)}/models`, body),
  build: (pid: string, action: BuildAction, target?: string) =>
    request<BuildResult>('POST', `/api/projects/${enc(pid)}/build`, { action, target }),
  wechatPreview: (pid: string) => request<WechatPreview | null>('GET', `/api/projects/${enc(pid)}/wechat-preview`),
  reviewWechatPreview: (pid: string, body: components['schemas']['DeviceReview']) =>
    request<WechatPreview>('POST', `/api/projects/${enc(pid)}/wechat-preview/review`, body),

  conversations: (pid: string) => request<ConversationList>('GET', `/api/projects/${enc(pid)}/conversations`),
  searchConversation: (pid: string, cid: string, query: string, cursor?: string | null) =>
    request<import('./types').ConversationSearchPage>('GET',
      `/api/projects/${enc(pid)}/conversations/${enc(cid)}/search?q=${enc(query)}${cursor ? `&cursor=${enc(cursor)}` : ''}`),
  createConversation: (pid: string, sourceId?: string) => request<ConversationList>('POST',
    `/api/projects/${enc(pid)}/conversations`, { source_id: sourceId }),
  activateConversation: (pid: string, cid: string) => request<ConversationList>('POST',
    `/api/projects/${enc(pid)}/conversations/${enc(cid)}/activate`),
  createRun: (pid: string, body: Omit<SubmitRun, 'channel' | 'request_id' | 'full_access_confirmed'>, requestId?: string) =>
    runSubmissions.submit(`/api/projects/${enc(pid)}/runs`,
      { ...body, ...(body.permission_mode === 'full' ? { full_access_confirmed: true } : {}) },
      submission => request<Run>('POST', `/api/projects/${enc(pid)}/runs`, submission), requestId),
  runs: (pid: string) => request<Run[]>('GET', `/api/projects/${enc(pid)}/runs`),
  runsPage: (pid: string, cursor?: string | null, limit = 30, conversationId?: string | null) => request<RunPage>('GET',
    `/api/projects/${enc(pid)}/runs/page?limit=${limit}${cursor ? `&cursor=${enc(cursor)}` : ''}${conversationId ? `&conversation_id=${enc(conversationId)}` : ''}`),
  activeRuns: (pid: string) => request<RunSummary[]>('GET', `/api/projects/${enc(pid)}/runs/active`),
  run: (rid: string): Promise<Run> => request<Omit<Run, 'events'> & { events?: unknown[] }>('GET', `/api/runs/${enc(rid)}`)
    .then(run => ({ ...run, events: run.events && decodeRuoEvents(run.events) })),
  runEventsPage: (rid: string, beforeSeq: number, limit = 200) =>
    request<{ items: unknown[]; next_before_seq: number | null }>('GET',
      `/api/runs/${enc(rid)}/events?before_seq=${beforeSeq}&limit=${limit}`)
      .then(page => ({ ...page, items: decodeRuoEvents(page.items) })),
  pauseRun: (rid: string) => request<{ ok: boolean }>('POST', `/api/runs/${enc(rid)}/pause`),
  cancelRun: (rid: string) => request<unknown>('POST', `/api/runs/${enc(rid)}/cancel`),
  decidePlan: (rid: string, body: { action: 'approve' | 'revise'; feedback?: string; answers?: Record<string, number>; review_hash?: string }) =>
    request<{ action: 'approve' | 'revise'; feedback: string }>('POST', `/api/runs/${enc(rid)}/plan`, body),
  steerRun: (rid: string, text: string, request_id: string, visual_decision?: Pick<NonNullable<SteeringInput['visual_decision']>, 'evidence_id' | 'issue_id' | 'action' | 'reason'>, target_task_id?: string, attachment_refs?: AttachmentRef[], memory_scope?: SteeringInput['memory_scope']) => request<SteeringInput>('POST', `/api/runs/${enc(rid)}/steering`, { text, request_id, visual_decision, target_task_id, attachment_refs, memory_scope }),
  updateSteering: (rid: string, sid: string, text: string, memory_scope?: SteeringInput['memory_scope']) => request<SteeringInput>('PATCH', `/api/runs/${enc(rid)}/steering/${enc(sid)}`, { text, memory_scope }),
  withdrawSteering: (rid: string, sid: string) => request<SteeringInput>('DELETE', `/api/runs/${enc(rid)}/steering/${enc(sid)}`),
  resumeRun: (rid: string, resolutions: CallResolution[] = [], maxRunTokens?: number, stageTokens?: Record<string, number>) => request<Run>('POST', `/api/runs/${enc(rid)}/resume`, { resolutions, max_run_tokens: maxRunTokens, stage_tokens: stageTokens }),
  runReplay: (rid: string, signal?: AbortSignal): Promise<ReplayManifest> =>
    requestResponse('GET', `/api/runs/${enc(rid)}/replay?paged=true`, undefined, signal).then(res => res.json()),
  replayRange: (rid: string, boundary: number, [offset, length, digest]: ReplayRange, signal?: AbortSignal) =>
    requestResponse('GET', `/api/runs/${enc(rid)}/replay/page?boundary=${boundary}&offset=${offset}&length=${length}&digest=${digest}`,
      undefined, signal).then(res => res.arrayBuffer()),
  decideLivePermission: (rid: string, id: string, option: string) =>
    request<{ ok: boolean }>('POST', `/api/runs/${enc(rid)}/permissions/${enc(id)}`, { option }),
  runPermissions: (rid: string) => request<{ records: import('./types').PermissionRecord[]; total: number }>('GET', `/api/runs/${enc(rid)}/permissions`),
  taskChanges: (rid: string, tid: string) => request<TaskDiffs>('GET', `/api/runs/${enc(rid)}/tasks/${enc(tid)}/changes`),
  mcpApp: (rid: string, aid: string) => request<McpAppResource>('GET', `/api/runs/${enc(rid)}/mcp-apps/${enc(aid)}`),
  prepareAppTool: (rid: string, aid: string, name: string, args: Record<string, unknown>) =>
    request<McpAppRequest>('POST', `/api/runs/${enc(rid)}/mcp-apps/${enc(aid)}/requests`, { name, arguments: args }),
  decideAppTool: (rid: string, aid: string, id: string, approve: boolean) =>
    request<{ result: Record<string, unknown> }>('POST', `/api/runs/${enc(rid)}/mcp-apps/${enc(aid)}/requests/${enc(id)}/decision`, { approve }),

  // Storage APIs
  getStorage: () => request<StorageInfo>('GET', '/api/storage'),
  cleanCache: () => request<{ cleaned_bytes: number; skipped_entries: number; failed_entries: number }>('POST', '/api/storage/clean'),

  // Game rule canvas
  gameComponents: () => request<GameComponent[]>('GET', '/api/game-components'),
  validateGameComponent: (component: unknown) => request<GameComponent>('POST', '/api/game-components/validate', component),
  projectGameComponents: (pid: string) => request<InstalledGameComponent[]>('GET', `/api/projects/${enc(pid)}/components`),
  projectGameComponentManifest: (pid: string, id: string) => request<GameComponent>('GET', `/api/projects/${enc(pid)}/components/${enc(id)}/manifest`),
  installGameComponent: (pid: string, component: GameComponent, effect_asset_ids: string[] = []) =>
    request<{ component: InstalledGameComponent; items: InstalledGameComponent[] }>('POST', `/api/projects/${enc(pid)}/components`, { component, effect_asset_ids }),
  removeGameComponent: (pid: string, id: string) =>
    request<{ items: InstalledGameComponent[] }>('DELETE', `/api/projects/${enc(pid)}/components/${enc(id)}`),
  previewGameComponent: (pid: string, id: string, params: import('./types').ComponentParamValues, signal?: AbortSignal, size?: { width: number; height: number }) =>
    request<{ url: string }>('POST', `/api/projects/${enc(pid)}/components/${enc(id)}/preview`, { params, ...size }, signal),
  previewPage: (pid: string, layout: import('./types').PageLayout, signal?: AbortSignal) =>
    request<{ url: string }>('POST', `/api/projects/${enc(pid)}/pages/preview`, { layout }, signal),
  exportPage: (pid: string, body: { layout: import('./types').PageLayout; revisions: Record<string, string>; overwrite: boolean }) =>
    request<import('./types').PageExportResult>('POST', `/api/projects/${enc(pid)}/pages/export`, body),
  canvas: async (pid: string): Promise<{ doc: CanvasDoc | null; revision: string | null }> => {
    const { doc, revision } = responseData(await creator.GET('/api/projects/{pid}/canvas', { params: { path: { pid } } }))
    return { revision, doc: doc && {
      version: doc.version ?? 1,
      game_source_revision: doc.game_source_revision ?? undefined,
      // The server validates each node's data against its type before serializing the document.
      nodes: (doc.nodes ?? []) as CanvasNode[],
      edges: doc.edges ?? [],
      removed: (doc.removed ?? []).map(item => ({ ...item, summary: item.summary ?? '' })),
      viewport: doc.viewport,
    } }
  },
  canvasEntityMap: (pid: string, signal?: AbortSignal) =>
    creator.GET('/api/projects/{pid}/canvas/entity-map', { params: { path: { pid } }, signal }).then(responseData),
  canvasGenerations: (pid: string) => request<import('./types').CanvasGenerationJob[]>('GET', `/api/projects/${enc(pid)}/canvas/generations`),
  canvasGenerationState: (pid: string, since?: string) => request<import('./types').CanvasGenerationState>('GET', `/api/projects/${enc(pid)}/canvas/generations/state${since ? `?since=${enc(since)}` : ''}`),
  previewCanvasWorkflow: (pid: string, body: { node_ids: string[]; expected_revision: string | null }) =>
    request<import('./types').CanvasWorkflowPreview>('POST', `/api/projects/${enc(pid)}/canvas/workflows/preview`, body),
  startCanvasWorkflow: (pid: string, body: { node_ids: string[]; request_id: string; expected_revision: string | null }) =>
    request<import('./types').CanvasWorkflow>('POST', `/api/projects/${enc(pid)}/canvas/workflows`, body),
  retryCanvasWorkflow: (pid: string, id: string, body: { request_id: string; acknowledge_uncertain: boolean }) =>
    request<import('./types').CanvasWorkflow>('POST', `/api/projects/${enc(pid)}/canvas/workflows/${enc(id)}/retry`, body),
  cancelCanvasWorkflow: (pid: string, id: string) =>
    request<import('./types').CanvasWorkflow>('POST', `/api/projects/${enc(pid)}/canvas/workflows/${enc(id)}/cancel`),
  characterWorkflow: (pid: string, nid: string) => request<import('./types').CharacterWorkflowResponse>('GET', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow`),
  exportAvatarMotions: (pid: string, body: { source_asset_id: string; clip_names: string[]; working_file?: string; working_asset_id?: string; look_at_node?: string }) =>
    request<{ assets: Asset[] }>('POST', `/api/projects/${enc(pid)}/avatar-animations/export`, body),
  bakeAvatarMotion: (pid: string, body: import('./avatar-bakes').BakeMotion) =>
    request<import('./avatar-bakes').MotionBakeJob>('POST', `/api/projects/${enc(pid)}/avatar-animations/bakes`, body),
  avatarMotionBakes: (pid: string, source: string) =>
    request<{ jobs: import('./avatar-bakes').MotionBakeJob[] }>('GET', `/api/projects/${enc(pid)}/avatar-animations/bakes?source_asset_id=${enc(source)}`),
  createCharacterWorkflow: (pid: string, nid: string, body: import('./types').CharacterCreate) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow`, body),
  changeCharacterWorkflow: (pid: string, nid: string, action: 'start' | 'approve' | 'fork' | 'external' | 'restore' | 'edit-copy' | 'validate' | 'export', body: import('./types').CharacterChange & {
    feedback?: string; intent?: 'produce' | 'edit'; method?: string; tool?: import('./types').CharacterTool; attempt_id?: string; selections?: Record<string, string>; checks?: string[]; notes?: string; result?: import('./types').CharacterExternalResult; edit_id?: string; target_slots?: string[]; evidence_asset_id?: string
  }) => request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/${action}`, body),
  adjustCharacterProportions: (pid: string, nid: string, body: import('./types').CharacterChange & import('./model-viewer-state').ProportionAdjustment & { source_asset_id: string; tool?: 'blender' | 'web' }) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/proportions`, body),
  assembleCharacter: (pid: string, nid: string, body: import('./types').CharacterChange & { head_fraction: number; offset: number[] }) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/assemble`, body),
  saveCharacterParts: (pid: string, nid: string, body: import('./types').CharacterChange & { source_asset_id: string; parts: import('./types').CharacterPartChange[] }) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/parts`, body),
  checkCharacterParts: (pid: string, nid: string, versionId: string, assetId: string) =>
    request<import('./types').CharacterPartCheck>('GET', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/parts-check?version_id=${enc(versionId)}&asset_id=${enc(assetId)}`),
  returnCharacterFrames: (pid: string, nid: string, body: import('./types').CharacterChange & import('./types').CharacterRenderSequence) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/render-sequence`, body),
  characterImportCheck: (pid: string, nid: string, version: string, stage: string, asset: string, tool: import('./types').CharacterTool) => request<import('./types').CharacterImportReport>('GET',
    `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/import-check?version_id=${enc(version)}&stage=${enc(stage)}&asset_id=${enc(asset)}&tool=${enc(tool)}`),
  repairCharacterImport: (pid: string, nid: string, body: import('./types').CharacterChange & { source_asset_id: string; tool?: import('./types').CharacterTool; clips: Partial<Record<'idle' | 'walk', number>> }) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/repair`, body),
  characterHandoff: (pid: string, nid: string, version: string, stage: string, method = '') => request<{ prompt: string }>('GET',
    `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/handoff?version_id=${enc(version)}&stage=${enc(stage)}&method=${enc(method)}`),
  characterBlenderFrame: (pid: string, nid: string) => request<{ url: string; captured_at: string; label: string }>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/blender-frame`),
  characterAvatarSettings: (pid: string, nid: string, body: import('./types').CharacterChange & { avatar_meta: import('./types').CharacterAvatarMeta; upgrade: boolean }) =>
    request<import('./types').CharacterWorkflowResponse>('POST', `/api/projects/${enc(pid)}/canvas/${enc(nid)}/character-workflow/avatar-settings`, body),
  generateCanvasNode: (pid: string, body: { node_id: string; request_id: string; expected_revision: string | null; acknowledge_job_id?: string }) =>
    request<import('./types').CanvasGenerationJob>('POST', `/api/projects/${enc(pid)}/canvas/generations`, body),
  resumeCanvasGeneration: (pid: string, id: string) =>
    request<import('./types').CanvasGenerationJob>('POST', `/api/projects/${enc(pid)}/canvas/generations/${enc(id)}/resume`),
  saveCanvas: (pid: string, doc: CanvasDoc, expected_revision: string | null, expected_source_revision?: string) =>
    creator.PUT('/api/projects/{pid}/canvas', { params: { path: { pid } },
      body: { doc, expected_revision, expected_source_revision } }).then(responseData),
  validateCanvas: (pid: string, doc: unknown) => request<{ doc: CanvasDoc }>('POST', `/api/projects/${enc(pid)}/canvas/validate`, { doc }),
  canvasBindings: (pid: string, expected_revision: string | null) => request<{ items: import('./types').CanvasBindingCheck[] }>('POST', `/api/projects/${enc(pid)}/canvas/bindings`, { expected_revision }),
  canvasBalance: (pid: string) =>
    creator.GET('/api/projects/{pid}/canvas/balance', { params: { path: { pid } } }).then(responseData),
  runCanvasBalance: (pid: string, seeds: number) =>
    creator.POST('/api/projects/{pid}/canvas/balance', { params: { path: { pid } }, body: { seeds } }).then(responseData),
  canvasExperience: (pid: string) =>
    creator.GET('/api/projects/{pid}/canvas/experience', { params: { path: { pid } } }).then(responseData),
  saveExperienceGoal: (pid: string, goal: components['schemas']['ExperienceGoal']) =>
    creator.PUT('/api/projects/{pid}/canvas/experience', { params: { path: { pid } }, body: goal }).then(responseData),
  measureExperience: (pid: string, body: components['schemas']['ExperienceRunIn']) =>
    creator.POST('/api/projects/{pid}/canvas/experience', { params: { path: { pid } }, body }).then(responseData),
  applyExperience: (pid: string, reportId: string) =>
    creator.POST('/api/projects/{pid}/canvas/experience/{report_id}/apply', { params: { path: { pid, report_id: reportId } } }).then(responseData),
  validateCanvasBinding: (pid: string, binding: components['schemas']['BindingIn']['binding'], kind: 'number' | 'boolean') =>
    creator.POST('/api/projects/{pid}/canvas/binding', { params: { path: { pid } }, body: { binding, kind } }).then(responseData),
  extractCanvas: (pid: string, model_policy?: CanvasModelPolicy, numeric_only = false) =>
    request<CanvasExtract>('POST', `/api/projects/${enc(pid)}/canvas/extract`, { model_policy, numeric_only } satisfies components['schemas']['ExtractIn']),
  productionCanvas: (pid: string, body: components['schemas']['ProductionIn'] = {}) =>
    request<CanvasExtract | null>('POST', `/api/projects/${enc(pid)}/canvas/production`, body),
  applyCanvas: (pid: string, changes: CanvasApplyInput['changes'], label?: string, expected_revision?: string | null) =>
    creator.POST('/api/projects/{pid}/canvas/apply', { params: { path: { pid } }, body: { changes, label, expected_revision } }).then(responseData),
  assistCanvas: (pid: string, body: { instruction: string; nodes: CanvasNode[]; context: string; model_policy?: CanvasModelPolicy
    skill_ids?: string[]; knowledge_enabled?: boolean }) =>
    request<CanvasProposal>('POST', `/api/projects/${enc(pid)}/canvas/assist`, body),
  compileCanvas: (pid: string, node_ids: string[] = [], expected_revision?: string | null, teamId?: string) =>
    request<CanvasCompile>('POST', `/api/projects/${enc(pid)}/canvas/compile${teamId ? `?team_id=${enc(teamId)}` : ''}`, { node_ids, expected_revision }),
  runCanvas: (pid: string, body: { node_ids?: string[]; expected_revision?: string | null; prompt?: string; team_id?: string; skill_ids?: string[]
    quality?: GameQuality; knowledge_enabled?: boolean; review_plan?: boolean }) =>
    runSubmissions.submit(`/api/projects/${enc(pid)}/canvas/run`, body,
      submission => request<CanvasRunResult>('POST', `/api/projects/${enc(pid)}/canvas/run`, submission)),

  // Example games
  examples: () => request<ExampleGame[]>('GET', '/api/examples'),
  previewExample: (id: string) => request<{ url: string }>('GET', `/api/examples/${enc(id)}/preview`),
  remixExample: (id: string) => request<Project>('POST', `/api/examples/${enc(id)}/remix`),

  // Community APIs (local to this machine)
  getCommunityPosts: (params?: { tag?: string; project_id?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.tag) query.set('tag', params.tag)
    if (params?.project_id) query.set('project_id', params.project_id)
    if (params?.limit) query.set('limit', String(params.limit))
    if (params?.offset) query.set('offset', String(params.offset))
    const qs = query.toString()
    return request<CommunityPost[]>('GET', `/api/community/posts${qs ? '?' + qs : ''}`)
  },
  getPost: (postId: string) => request<CommunityPost>('GET', `/api/community/posts/${enc(postId)}`),
  createPost: (body: {
    title: string
    description: string
    project_id: string
    tags: string[]
  }) => request<CommunityPost>('POST', '/api/community/posts', body),
  updatePost: (postId: string, body: { title: string; description: string; project_id: string; tags: string[] }) =>
    request<CommunityPost>('PATCH', `/api/community/posts/${enc(postId)}`, body),
  publishCommunityRelease: (postId: string, body: {
    expected_revision: string
    scope: 'full' | 'trial'
    public_content_confirmed: true
    cover: import('./types').CoverChoice | null
  }) => request<CommunityPost>('POST', `/api/community/posts/${enc(postId)}/releases`, body),
  getCommunitySale: (postId: string, offset = 0, signal?: AbortSignal) =>
    request<CommunitySale>('GET', `/api/community/posts/${enc(postId)}/sale?offset=${offset}`, undefined, signal),
  publishCommunityBundle: (postId: string, releaseId: string, price: number, file: File) => {
    const query = new URLSearchParams({ release_id: releaseId, price_cents: String(price), filename: file.name })
    return request<CommunitySale>('PUT', `/api/community/posts/${enc(postId)}/sale?${query}`, file.slice(0, file.size, 'application/zip'))
  },
  setCommunitySale: (postId: string, productId: string, active: boolean) =>
    request<CommunitySale>('PATCH', `/api/community/posts/${enc(postId)}/sale`, { product_id: productId, active }),
  manageCommunityOrder: (postId: string, orderId: string, action: CommunitySaleAction) =>
    request<{ order: CommunitySaleOrder }>('POST', `/api/community/posts/${enc(postId)}/sale/orders/${enc(orderId)}`, { action }),
  deletePost: (postId: string) => request<void>('DELETE', `/api/community/posts/${enc(postId)}`),
  likePost: (postId: string) => request<{ likes: number; liked: boolean }>('POST', `/api/community/posts/${enc(postId)}/like`),
  getComments: (postId: string) => request<Comment[]>('GET', `/api/community/posts/${enc(postId)}/comments`),
  addComment: (postId: string, content: string) =>
    request<Comment>('POST', `/api/community/posts/${enc(postId)}/comments`, { content }),
}

/** WebSocket URL for the event stream, derived from API_BASE (or the page origin). */
export function wsUrl(projectId?: string): string {
  const base = API_BASE || window.location.origin
  const u = new URL(base + '/api/ws')
  u.protocol = u.protocol === 'https:' ? 'wss:' : 'ws:'
  if (projectId) u.searchParams.set('project', projectId)
  return u.toString()
}

type Listener = (ev: RuoEvent) => void

/**
 * Auto-reconnecting event socket. Sends a ping every 20s to keep the connection alive.
 * `onStatus` reports connectivity so the UI can show a badge.
 */
export class EventSocket {
  private ws: WebSocket | null = null
  private closed = false
  private retry = 0
  private pingTimer: number | undefined
  private reconnectTimer: number | undefined
  private awaitingPong = false
  private projectId?: string
  private cursor?: { instance: string; seq: number }
  private onEvent: Listener
  private onStatus?: (connected: boolean) => void

  constructor(projectId: string | undefined, onEvent: Listener, onStatus?: (connected: boolean) => void) {
    this.projectId = projectId
    this.onEvent = onEvent
    this.onStatus = onStatus
    this.connect()
  }

  private async connect() {
    if (this.closed) return
    let ws: WebSocket
    try {
      const params = new URLSearchParams({ replay: 'true' })
      if (this.projectId) params.set('project', this.projectId)
      if (this.cursor) {
        params.set('instance', this.cursor.instance)
        params.set('after', String(this.cursor.seq))
      }
      const ticket = await resourceUrl('/api/ws?' + params)
      if (this.closed) return
      ws = new WebSocket(ticket.url)
    } catch {
      this.scheduleReconnect()
      return
    }
    this.ws = ws
    ws.onopen = () => {
      if (this.closed || this.ws !== ws) { ws.close(); return }
      this.retry = 0
      this.awaitingPong = false
      this.onStatus?.(true)
      this.pingTimer = window.setInterval(() => {
        if (this.awaitingPong) { ws.close(); return }
        if (ws.readyState === WebSocket.OPEN) {
          this.awaitingPong = true
          ws.send(JSON.stringify({ type: 'ping' } satisfies components['schemas']['Ping']))
        }
      }, 20000)
    }
    ws.onmessage = (msg) => {
      if (this.closed || this.ws !== ws) return
      try {
        const raw: unknown = JSON.parse(msg.data)
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return
        const data = raw as Record<string, unknown>
        if (data.type === 'pong') { this.awaitingPong = false; return }
        if (data.type === 'connection.ready' && typeof data.instance === 'string'
          && typeof data.cursor === 'number' && Number.isSafeInteger(data.cursor)) {
          this.cursor = { instance: data.instance, seq: data.cursor }
          if (typeof data.refresh === 'string' && data.refresh) this.onEvent({
            type: 'connection.restored', seq: -1, project_id: this.projectId ?? '', ts: new Date().toISOString(),
            run_id: null, task_id: null, agent: null, data: { reason: data.refresh },
          })
          return
        }
        const event = decodeRuoEvent(data.type === 'connection.resync'
          ? { ...data, type: 'connection.restored', project_id: data.project_id ?? '' } : data)
        if (!event || (this.cursor && event.seq <= this.cursor.seq)) return
        this.onEvent(event)
        if (this.cursor) this.cursor.seq = event.seq
      } catch {
        /* ignore malformed frame */
      }
    }
    ws.onclose = () => {
      if (this.closed || this.ws !== ws) return
      window.clearInterval(this.pingTimer)
      this.onStatus?.(false)
      this.scheduleReconnect()
    }
    ws.onerror = () => ws.close()
  }

  private scheduleReconnect() {
    if (this.closed) return
    const delay = Math.min(10000, 500 * 2 ** this.retry++)
    this.reconnectTimer = window.setTimeout(() => this.connect(), delay)
  }

  close() {
    this.closed = true
    window.clearTimeout(this.reconnectTimer)
    window.clearInterval(this.pingTimer)
    if (this.ws) {
      this.ws.onopen = null
      this.ws.onmessage = null
      this.ws.onerror = null
      this.ws.onclose = null
      this.ws.close()
    }
  }
}

export function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
