import { request } from './api'
import type { DevelopmentArtifact, DevelopmentCatalog, DevelopmentDraft, DevelopmentKind, DevelopmentProjectInput, DevelopmentProjectSource, DevelopmentSummary } from './development'
import type { EngineId } from './types'

const path = (id: string) => `/api/development/drafts/${encodeURIComponent(id)}`
export const developmentApi = {
  catalog: () => request<DevelopmentCatalog>('GET', '/api/development/catalog'),
  list: () => request<DevelopmentSummary[]>('GET', '/api/development/drafts'),
  get: (id: string) => request<DevelopmentDraft>('GET', path(id)),
  create: (kind: DevelopmentKind, artifact?: DevelopmentArtifact) => request<DevelopmentDraft>('POST', '/api/development/drafts', { kind, artifact }),
  projectSource: (id: string) => request<DevelopmentProjectSource>('GET', `/api/development/projects/${encodeURIComponent(id)}/source`),
  fromProject: (body: DevelopmentProjectInput) => request<DevelopmentDraft>('POST', '/api/development/from-project', body),
  save: (draft: DevelopmentDraft, artifact: unknown) => request<DevelopmentDraft>('PUT', path(draft.id), { expected_version: draft.version, artifact }),
  remove: (draft: DevelopmentDraft) => request('DELETE', `${path(draft.id)}?version=${draft.version}`),
  generate: (draft: DevelopmentDraft, prompt: string, request_id: string) => request<DevelopmentDraft>('POST', `${path(draft.id)}/generate`, { expected_version: draft.version, prompt, request_id }),
  cancel: (draft: DevelopmentDraft) => request<DevelopmentDraft>('POST', `${path(draft.id)}/cancel`, { expected_version: draft.version }),
  install: (draft: DevelopmentDraft) => request<DevelopmentDraft>('POST', `${path(draft.id)}/install`, { expected_version: draft.version }),
  restore: (draft: DevelopmentDraft, revision: number) => request<DevelopmentDraft>('POST', `${path(draft.id)}/restore`, { expected_version: draft.version, revision }),
  trial: (draft: DevelopmentDraft, prompt: string, engine: EngineId, request_id: string, shared_mcps = false) =>
    request<DevelopmentDraft>('POST', `${path(draft.id)}/trials`, { expected_version: draft.version, prompt, engine, request_id, shared_mcps }),
}
