import type {
  Asset,
  BuildAction,
  BuildResult,
  CommunityPost,
  Comment,
  Dimension,
  Engine,
  FileNode,
  Project,
  Providers,
  Role,
  Run,
  RunMode,
  RuoEvent,
  Settings,
  SettingsPatch,
  StorageInfo,
  Skill, SkillFields, Knowledge, KnowledgeFields, RunContext,
  TeamFields, TeamProfile, MCPFields, MCPServer, MCPDiscovery, PluginManifest, Plugin,
} from './types'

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

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(API_BASE + path, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      const detail = j?.detail ?? j?.error ?? j?.message
      if (detail) msg = typeof detail === 'string' ? detail : JSON.stringify(detail)
    } catch {
      /* not JSON */
    }
    if (res.status === 404 && msg === 'Not Found') {
      const feature = path.startsWith('/api/teams') ? '专家团' : path.startsWith('/api/extensions/') ? '扩展' : path.startsWith('/api/storage') ? '存储管理' : ''
      if (feature) msg = `当前后端尚未加载${feature}接口。请从当前项目的 core 目录重新启动后端，再点击重试。`
      if (path.startsWith('/api/community/')) msg = '社区服务尚未接入，作品发布与浏览暂不可用。'
    }
    throw new ApiError(res.status, msg)
  }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

const enc = encodeURIComponent

export const api = {
  health: () => request<{ ok: boolean; version: string }>('GET', '/api/health'),
  getSettings: () => request<Settings>('GET', '/api/settings'),
  defaultSettings: () => request<Settings>('GET', '/api/settings/defaults'),
  models: () => request<{ models: string[] }>('GET', '/api/settings/models'),
  putSettings: (patch: SettingsPatch) => request<Settings>('PUT', '/api/settings', patch),
  testModel: (body: Pick<Settings['llm'], 'base_url' | 'api_key' | 'model'>) => request<{ ok: boolean; latency_ms: number; model: string }>('POST', '/api/settings/model/test', body),
  skills: () => request<Skill[]>('GET', '/api/skills'),
  teams: () => request<TeamProfile[]>('GET', '/api/teams'),
  saveTeam: (body: TeamFields, item?: TeamProfile) => item
    ? request<TeamProfile>('PUT', `/api/teams/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<TeamProfile>('POST', '/api/teams', body),
  deleteTeam: (item: TeamProfile) => request('DELETE', `/api/teams/${enc(item.id)}?version=${item.version}`),
  mcps: () => request<MCPServer[]>('GET', '/api/extensions/mcp'),
  saveMcp: (body: MCPFields, item?: MCPServer) => item
    ? request<MCPServer>('PUT', `/api/extensions/mcp/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<MCPServer>('POST', '/api/extensions/mcp', body),
  deleteMcp: (item: MCPServer) => request('DELETE', `/api/extensions/mcp/${enc(item.id)}?version=${item.version}`),
  testMcp: (id: string) => request<MCPDiscovery>('POST', `/api/extensions/mcp/${enc(id)}/test`),
  plugins: () => request<Plugin[]>('GET', '/api/extensions/plugins'),
  installPlugin: (body: PluginManifest) => request<Plugin>('POST', '/api/extensions/plugins', body),
  togglePlugin: (item: Plugin, enabled: boolean) => request<Plugin>('PATCH', `/api/extensions/plugins/${enc(item.id)}`, { enabled, expected_version: item.version }),
  deletePlugin: (item: Plugin) => request('DELETE', `/api/extensions/plugins/${enc(item.id)}?version=${item.version}`),
  saveSkill: (body: SkillFields, item?: Skill) => item
    ? request<Skill>('PUT', `/api/skills/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<Skill>('POST', '/api/skills', body),
  toggleSkill: (id: string, enabled: boolean) => request<Skill>('PATCH', `/api/skills/${enc(id)}`, { enabled }),
  deleteSkill: (item: Skill) => request('DELETE', `/api/skills/${enc(item.id)}?version=${item.version}`),
  knowledge: () => request<Knowledge[]>('GET', '/api/knowledge'),
  saveKnowledge: (body: KnowledgeFields, item?: Knowledge) => item
    ? request<Knowledge>('PUT', `/api/knowledge/${enc(item.id)}`, { ...body, expected_version: item.version })
    : request<Knowledge>('POST', '/api/knowledge', body),
  deleteKnowledge: (item: Knowledge) => request('DELETE', `/api/knowledge/${enc(item.id)}?version=${item.version}`),
  restoreKnowledge: (item: Knowledge, version: number) => request<Knowledge>('POST', `/api/knowledge/${enc(item.id)}/restore`, { version, expected_version: item.version }),
  previewContext: (body: { project_id: string | null; prompt: string }) => request<RunContext>('POST', '/api/context/preview', body),
  roles: () => request<Role[]>('GET', '/api/roles'),
  engines: () => request<Engine[]>('GET', '/api/engines'),
  providers: () => request<Providers>('GET', '/api/providers'),

  projects: () => request<Project[]>('GET', '/api/projects'),
  createProject: (body: { name: string; engine: string; dimension: Dimension; description?: string }) =>
    request<Project>('POST', '/api/projects', body),
  project: (pid: string) => request<Project>('GET', `/api/projects/${enc(pid)}`),
  deleteProject: (pid: string) => request<void>('DELETE', `/api/projects/${enc(pid)}`),
  assets: (pid: string) => request<Asset[]>('GET', `/api/projects/${enc(pid)}/assets`),
  files: (pid: string) => request<FileNode[]>('GET', `/api/projects/${enc(pid)}/files`),
  file: (pid: string, path: string) =>
    request<{ path: string; content: string }>('GET', `/api/projects/${enc(pid)}/file?path=${enc(path)}`),
  generateImage: (pid: string, body: { prompt: string; purpose?: string; size?: string; provider?: string }) =>
    request<Asset>('POST', `/api/projects/${enc(pid)}/images`, body),
  generateModel: (
    pid: string,
    body: { mode: 'parametric' | 'text' | 'image'; prompt: string; image_asset_id?: string; provider?: string },
  ) => request<Asset>('POST', `/api/projects/${enc(pid)}/models`, body),
  build: (pid: string, action: BuildAction, target?: string) =>
    request<BuildResult>('POST', `/api/projects/${enc(pid)}/build`, { action, target }),

  createRun: (pid: string, body: { prompt: string; mode: RunMode; role?: string; skill_ids?: string[]; team_id?: string }) =>
    request<Run>('POST', `/api/projects/${enc(pid)}/runs`, body),
  runs: (pid: string) => request<Run[]>('GET', `/api/projects/${enc(pid)}/runs`),
  run: (rid: string) => request<Run>('GET', `/api/runs/${enc(rid)}`),
  cancelRun: (rid: string) => request<unknown>('POST', `/api/runs/${enc(rid)}/cancel`),

  // Storage APIs
  getStorage: () => request<StorageInfo>('GET', '/api/storage'),
  cleanCache: () => request<{ cleaned_bytes: number; skipped_entries: number; failed_entries: number }>('POST', '/api/storage/clean'),

  // Community APIs
  getCommunityPosts: (params?: { tag?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.tag) query.set('tag', params.tag)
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
  likePost: (postId: string) => request<{ likes: number }>('POST', `/api/community/posts/${enc(postId)}/like`),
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
  private projectId?: string
  private onEvent: Listener
  private onStatus?: (connected: boolean) => void

  constructor(projectId: string | undefined, onEvent: Listener, onStatus?: (connected: boolean) => void) {
    this.projectId = projectId
    this.onEvent = onEvent
    this.onStatus = onStatus
    this.connect()
  }

  private connect() {
    if (this.closed) return
    let ws: WebSocket
    try {
      ws = new WebSocket(wsUrl(this.projectId))
    } catch {
      this.scheduleReconnect()
      return
    }
    this.ws = ws
    ws.onopen = () => {
      this.retry = 0
      this.onStatus?.(true)
      this.pingTimer = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }))
      }, 20000)
    }
    ws.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data)
        if (data && data.type && data.type !== 'pong') this.onEvent(data as RuoEvent)
      } catch {
        /* ignore malformed frame */
      }
    }
    ws.onclose = () => {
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
