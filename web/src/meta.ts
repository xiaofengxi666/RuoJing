import { createContext, useContext } from 'react'
import type { Engine, Providers, Role, Settings } from './types'
import type { CloudModelStatus } from './api'

/** What the top bar shows about the configured LLM; null until settings load. */
export type LlmInfo = { model: string; configured: boolean } | null

export function modelConnectionReady({ base_url, api_key, model }: Pick<Settings['llm'], 'base_url' | 'api_key' | 'model'>) {
  try {
    const url = new URL(base_url)
    return ['http:', 'https:'].includes(url.protocol) && !!model.trim()
      && (!!api_key.trim() || ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname))
  } catch {
    return false
  }
}

export type Meta = {
  roles: Role[]
  engines: Engine[]
  providers: Providers
  llm: LlmInfo
  cloudModel: CloudModelStatus | null
  setCloudModel: (status: CloudModelStatus) => void
  settings: Settings | null
  changingModel: boolean
  changeModel: (model: string, effort?: Settings['llm']['reasoning_effort']) => Promise<void>
  /** Blender availability, inferred from the parametric 3D provider. */
  blender: boolean
  reloadMeta: () => void
  modelSetupRequired: boolean
  promptForModel: () => boolean
}

export const MetaContext = createContext<Meta>({
  roles: [],
  engines: [],
  providers: { image: [], video: [], model3d: [], tts: [] },
  llm: null,
  cloudModel: null,
  setCloudModel: () => {},
  settings: null,
  changingModel: false,
  changeModel: async () => {},
  blender: false,
  reloadMeta: () => {},
  modelSetupRequired: false,
  promptForModel: () => false,
})

export const useMeta = () => useContext(MetaContext)

export function roleOf(roles: Role[], id: string | null | undefined): Role | undefined {
  return id ? roles.find((r) => r.id === id) : undefined
}

export function roleColor(roles: Role[], id: string | null | undefined): string {
  return roleOf(roles, id)?.color || '#7c879c'
}

export function roleName(roles: Role[], id: string | null | undefined): string {
  if (id === 'agent') return '创作智能体'
  const r = roleOf(roles, id)
  return r ? r.name : id || '系统'
}
