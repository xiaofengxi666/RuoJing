import { createContext, useContext } from 'react'
import type { Engine, Providers, Role, Settings } from './types'

/** What the top bar shows about the configured LLM; null until settings load. */
export type LlmInfo = { model: string; configured: boolean } | null

export type Meta = {
  roles: Role[]
  engines: Engine[]
  providers: Providers
  llm: LlmInfo
  settings: Settings | null
  changingModel: boolean
  changeModel: (model: string, effort?: Settings['llm']['reasoning_effort']) => Promise<void>
  /** Blender availability, inferred from the parametric 3D provider. */
  blender: boolean
  reloadMeta: () => void
}

export const MetaContext = createContext<Meta>({
  roles: [],
  engines: [],
  providers: { image: [], video: [], model3d: [], tts: [] },
  llm: null,
  settings: null,
  changingModel: false,
  changeModel: async () => {},
  blender: false,
  reloadMeta: () => {},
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
