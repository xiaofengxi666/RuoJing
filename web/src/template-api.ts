import { request } from './api'
import type { Dimension, EngineId, Project, ProjectVersion, Skill, SkillFields } from './types'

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
  source: { kind: 'project' | 'builtin'; project_id: string; project_name: string; version_id: string; run_id: string | null; revision: string; accepted: boolean }
  skills: (SkillFields & { source_id: string; source_version: number })[]
}
export type TemplateSources = { project: Project; versions: ProjectVersion[]; total_versions: number; skills: Skill[] }
export type TemplateDraft = { draft: TemplateFields; coverage: { files_read: string[]; truncated_files: string[]; total_files: number; source_version_id: string } }

const enc = encodeURIComponent
export const templateApi = {
  list: () => request<GameTemplate[]>('GET', '/api/templates'),
  sources: (pid: string) => request<TemplateSources>('GET', `/api/projects/${enc(pid)}/template-sources`),
  create: (pid: string, body: TemplateFields & TemplateSelection & { skills: { id: string; version: number }[] }) =>
    request<GameTemplate>('POST', `/api/projects/${enc(pid)}/templates`, body),
  draft: (pid: string, body: TemplateSelection) => request<TemplateDraft>('POST', `/api/projects/${enc(pid)}/templates/draft`, body),
  preview: (id: string) => request<{ url: string }>('GET', `/api/templates/${enc(id)}/preview`),
  remix: (id: string, body: { name: string; target_engine?: EngineId; target_dimension?: Dimension; values: Record<string, string>; changes: string; include_skills: boolean }) =>
    request<{ project: Project; prompt: string }>('POST', `/api/templates/${enc(id)}/remix`, body),
  remove: (id: string) => request<void>('DELETE', `/api/templates/${enc(id)}`),
}

export const templateSize = (bytes: number) => bytes < 1024 * 1024 ? `${Math.ceil(bytes / 1024)} KiB` : `${(bytes / 1024 / 1024).toFixed(1)} MiB`
