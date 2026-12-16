import { request } from './api'
import type { Dimension, EngineId, GameTuningParameter, Project, ProjectVersion, Skill, SkillFields, TuningGuide } from './types'

export type TemplateCustomization = { key: string; label: string; description: string; default_value: string }
export type TemplateFields = {
  name: string
  description: string
  instructions: string
  tags: string[]
  customizations: TemplateCustomization[]
}
export type TemplateSelection = { source_version_id: string; expected_revision: string }
export type GameTemplate = TemplateFields & {
  id: string; created_at: string; engine: EngineId; dimension: Dimension; file_count: number; size: number; is_builtin: boolean
  cover_url?: string
  controls?: string
  playable_options?: Record<string, string[]>
  live_tuning?: boolean
  themes?: { id: string; name: string }[]
  source: { kind: 'project' | 'builtin'; project_id: string; project_name: string; version_id: string; run_id: string | null; revision: string; accepted: boolean }
  skills: (SkillFields & { source_id: string; source_version: number })[]
}
export type TemplateSources = { project: Project; versions: ProjectVersion[]; total_versions: number; skills: Skill[] }
export type TemplateDraft = { draft: TemplateFields; coverage: { files_read: string[]; truncated_files: string[]; total_files: number; source_version_id: string } }

export type TemplateSuggestion = { id: string; name: string; matched: boolean; example: boolean }
export type CreationPlan = {
  templates: TemplateSuggestion[]
  free_creation_eligible: boolean
  components: { id: string; name: string; family: string; version: string; reason: string }[]
}
export type TemplatePreview = {
  url: string
  tuning?: { source_revision: string; parameters: GameTuningParameter[]; guide: TuningGuide }
}
const enc = encodeURIComponent
export const templateApi = {
  list: () => request<GameTemplate[]>('GET', '/api/templates'),
  recommend: (prompt: string, dimension: Dimension) => request<TemplateSuggestion[]>('POST', '/api/templates/recommend', { prompt, dimension }),
  creationPlan: (prompt: string, dimension: Dimension) => request<CreationPlan>('POST', '/api/templates/creation-plan', { prompt, dimension }),
  get: (id: string) => request<GameTemplate>('GET', '/api/templates/' + enc(id)),
  sources: (pid: string) => request<TemplateSources>('GET', `/api/projects/${enc(pid)}/template-sources`),
  create: (pid: string, body: TemplateFields & TemplateSelection & { skills: { id: string; version: number }[] }) =>
    request<GameTemplate>('POST', `/api/projects/${enc(pid)}/templates`, body),
  draft: (pid: string, body: TemplateSelection) => request<TemplateDraft>('POST', `/api/projects/${enc(pid)}/templates/draft`, body),
  preview: (id: string, theme?: string) => request<TemplatePreview>('GET',
    `/api/templates/${enc(id)}/preview` + (theme ? '?theme=' + enc(theme) : '')),
  remix: (id: string, body: { name: string; target_engine?: EngineId; target_dimension?: Dimension; values: Record<string, string>; changes: string; include_skills: boolean
    tuning?: Record<string, number>; theme?: string; source_revision?: string }) =>
    request<{ project: Project; prompt: string }>('POST', `/api/templates/${enc(id)}/remix`, body),
  remove: (id: string) => request<void>('DELETE', `/api/templates/${enc(id)}`),
}

export const templateSize = (bytes: number) => bytes < 1024 * 1024 ? `${Math.ceil(bytes / 1024)} KiB` : `${(bytes / 1024 / 1024).toFixed(1)} MiB`
