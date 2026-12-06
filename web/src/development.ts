import type { CapabilityCatalogItem, EngineId, SkillCapability, SkillFields, TeamFields } from './types'

export type DevelopmentKind = 'skill' | 'expert' | 'plugin'
export type DevelopmentCanvas = {
  name: string; description: string; kind: 'rule' | 'params' | 'entity' | 'level'; role: string | null
  skill_names: string[]; skill_ids: string[]; tools: string[]; model: string | null; group: string | null; data: Record<string, unknown>
}
export type DevelopmentPlugin = { name: string; description: string; version: string; skills: SkillFields[]; canvas: DevelopmentCanvas[] }
export type DevelopmentArtifact = SkillFields | TeamFields | DevelopmentPlugin
export type DevelopmentCall = {
  id: string; prompt: string; status: 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted'
  model: string; base_revision: number; started_at: string; finished_at: string | null; error: string
  prompt_tokens: number | null; completion_tokens: number | null; elapsed_ms: number | null
}
export type DevelopmentTrial = {
  request_id: string; project_id: string; run_id: string | null; revision: number; digest: string
  prompt: string; engine: EngineId; at: string; status: string; error: string; summary?: string
  skills: string[]; capability_warnings?: string[]; task_count?: number; usage?: { prompt_tokens: number; completion_tokens: number }
}
export type DevelopmentInstallation = {
  id: string; name: string; revision: number; digest: string; library_version: number; at: string; available: boolean; modified: boolean
}
export type DevelopmentSummary = {
  id: string; kind: DevelopmentKind; name: string; version: number; revision: number; digest: string; updated_at: string
  generating: boolean; installed: boolean; trial_count: number
}
export type DevelopmentProjectSource = {
  project_id: string; name: string; engine: EngineId; dimension: string; project_updated_at: string; captured_at: string
  run_ids: string[]; run_count: number; completed_run_count: number; task_count: number; canvas_count: number
  context: string; warnings: string[]; focus?: string; available?: boolean
}
export type DevelopmentProjectInput = { project_id: string; kind: DevelopmentKind; name: string; focus: string; request_id: string }
export type DevelopmentDraft = Omit<DevelopmentSummary, 'generating' | 'installed' | 'trial_count'> & {
  source_project?: DevelopmentProjectSource
  artifact: DevelopmentArtifact; created_at: string; trial_prompt: string
  messages: { role: 'user' | 'assistant'; content: string; at: string }[]
  calls: DevelopmentCall[]; trials: DevelopmentTrial[]; installations: DevelopmentInstallation[]
  history: { revision: number; digest: string; name: string; at: string }[]
}
export type DevelopmentCatalog = {
  templates: Record<DevelopmentKind, DevelopmentArtifact>
  engines: { id: EngineId; name: string }[]
  roles: { id: string; name: string; engines: string[]; tools?: string[] }[]
  capabilities?: CapabilityCatalogItem[]
  skills: { id: string; name: string; description: string; roles: string[]; engines: string[]; capabilities?: SkillCapability[] }[]
}

export const DEVELOPMENT_LABELS: Record<DevelopmentKind, string> = { skill: 'Skill', expert: '专家预设', plugin: '技能插件包' }
export const developmentJson = (artifact: DevelopmentArtifact) => JSON.stringify(artifact, null, 2)

export type DevelopmentFilters = {
  kind: DevelopmentKind | 'all'
  query: string
  status: 'all' | 'generating' | 'installed' | 'uninstalled' | 'tested'
  sort: 'updated' | 'name'
}

export function filterDevelopmentDrafts(items: DevelopmentSummary[], filters: DevelopmentFilters): DevelopmentSummary[] {
  const terms = filters.query.trim().normalize('NFKC').toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return items.filter(item => {
    if (filters.kind !== 'all' && item.kind !== filters.kind) return false
    if (filters.status === 'generating' && !item.generating) return false
    if (filters.status === 'installed' && !item.installed) return false
    if (filters.status === 'uninstalled' && item.installed) return false
    if (filters.status === 'tested' && !item.trial_count) return false
    const text = `${item.name} ${DEVELOPMENT_LABELS[item.kind]}`.normalize('NFKC').toLocaleLowerCase()
    return terms.every(term => text.includes(term))
  }).sort((a, b) => filters.sort === 'name'
    ? a.name.localeCompare(b.name, 'zh-CN', { numeric: true }) || b.updated_at.localeCompare(a.updated_at)
    : b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id))
}

export function copyDevelopmentArtifact(artifact: DevelopmentArtifact, existingNames: string[]): DevelopmentArtifact {
  const copy = structuredClone(artifact)
  const names = new Set(existingNames)
  let index = 1
  do {
    const suffix = index === 1 ? ' · 副本' : ` · 副本 ${index}`
    copy.name = Array.from(artifact.name).slice(0, 80 - Array.from(suffix).length).join('') + suffix
    index++
  } while (names.has(copy.name))
  return copy
}

export function parseDevelopmentJson(text: string): Record<string, unknown> {
  let value: unknown
  try { value = JSON.parse(text) } catch { throw new Error('JSON 格式不正确，请检查逗号、引号和括号。') }
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('资源 JSON 必须是一个对象，请保留模板的字段结构。')
  return value as Record<string, unknown>
}

const comparableJson = (value: unknown): string | undefined => JSON.stringify(value, (_, entry) =>
  entry && typeof entry === 'object' && !Array.isArray(entry)
    ? Object.fromEntries(Object.entries(entry).sort(([a], [b]) => a.localeCompare(b)))
    : entry)

export function developmentHasChanges(saved: DevelopmentArtifact, artifact: DevelopmentArtifact | null, jsonText?: string): boolean {
  try { return comparableJson(jsonText === undefined ? artifact : JSON.parse(jsonText)) !== comparableJson(saved) }
  catch { return true }
}

// Polling may refresh runtime records while the form contains unsaved changes.
// Keep the old content/version on conflicts so saving cannot overwrite another window's edits.
export function refreshDevelopmentDraft(current: DevelopmentDraft, next: DevelopmentDraft, dirty: boolean): DevelopmentDraft {
  if (current.id !== next.id || next.version < current.version) return current
  if (!dirty || current.digest === next.digest) return next
  return { ...current, calls: next.calls, trials: next.trials, installations: next.installations }
}

export function draftSummary(draft: DevelopmentDraft): DevelopmentSummary {
  return { id: draft.id, kind: draft.kind, name: draft.name, version: draft.version, revision: draft.revision,
    digest: draft.digest, updated_at: draft.updated_at, generating: draft.calls.some(call => call.status === 'running'),
    installed: draft.installations.some(item => item.digest === draft.digest && item.available), trial_count: draft.trials.length }
}

export function importDevelopment(content: string): { kind: DevelopmentKind; artifact: DevelopmentArtifact } {
  let value: unknown
  try { value = JSON.parse(content) } catch { throw new Error('文件不是有效的 JSON，请导入从开发工作台导出的资源。') }
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('资源内容需要是 JSON 对象。')
  const row = value as Record<string, unknown>
  if (row.format === 'ruojing-development-v1') {
    if (!['skill', 'expert', 'plugin'].includes(String(row.kind)) || !row.artifact || typeof row.artifact !== 'object' || Array.isArray(row.artifact)) throw new Error('开发资源的类型或正文不完整。')
    return { kind: row.kind as DevelopmentKind, artifact: row.artifact as DevelopmentArtifact }
  }
  if (Array.isArray(row.skills)) return { kind: 'plugin', artifact: row as DevelopmentPlugin }
  if (Array.isArray(row.members)) return { kind: 'expert', artifact: row as TeamFields }
  if (typeof row.instructions === 'string') return { kind: 'skill', artifact: row as SkillFields }
  throw new Error('未识别的资源格式，请选择 Skill、专家预设或技能插件包。')
}

export function exportDevelopment(draft: DevelopmentDraft): { filename: string; content: string } {
  // Plugin JSON remains directly importable by the existing Extensions page.
  const value = draft.kind === 'plugin' ? draft.artifact : { format: 'ruojing-development-v1', kind: draft.kind, artifact: draft.artifact }
  return { filename: `ruojing-${draft.kind}-${draft.id}-r${draft.revision}.json`, content: JSON.stringify(value, null, 2) + '\n' }
}

export function trialEngines(kind: DevelopmentKind, artifact: DevelopmentArtifact, all: EngineId[]): EngineId[] {
  if (kind === 'expert') return [(artifact as TeamFields).engine]
  const skills = kind === 'skill' ? [artifact as SkillFields] : (artifact as DevelopmentPlugin).skills
  return all.filter(engine => skills.some(skill => skill.enabled && (!skill.engines.length || skill.engines.includes(engine))))
}

export function changeExpertEngine(artifact: TeamFields, engine: EngineId): TeamFields {
  const engineer = engine === 'web' ? 'web_engineer' : engine === 'godot' ? 'godot_engineer' : 'engine_engineer'
  const engineering = ['web_engineer', 'godot_engineer', 'engine_engineer']
  const members = artifact.members.filter(member => !engineering.includes(member.role) && (engine === 'web' || member.role !== 'playtester'))
  const previous = artifact.members.find(member => engineering.includes(member.role))
  members.push({ role: engineer, instructions: previous?.instructions ?? '' })
  if (engine === 'web' && !members.some(member => member.role === 'playtester')) members.push({ role: 'playtester', instructions: '' })
  return { ...artifact, engine, members, skill_ids: [] }
}

export function renamePluginSkill(artifact: DevelopmentPlugin, index: number, skill: SkillFields): DevelopmentPlugin {
  const oldName = artifact.skills[index].name
  return { ...artifact, skills: artifact.skills.map((value, i) => i === index ? skill : value),
    canvas: artifact.canvas.map(preset => ({ ...preset, skill_names: preset.skill_names.map(name => name === oldName ? skill.name : name) })) }
}

export const developmentStatus = (status: string) => ({ running: '运行中', queued: '等待开始', preparing: '准备中', planning: '制定计划',
  completed: '已完成', failed: '失败', cancelled: '已停止', interrupted: '已中断', waiting_approval: '等待确认',
  awaiting_approval: '等待确认', awaiting_plan: '等待计划确认', paused: '已暂停', missing: '记录已移除' })[status] ?? status
