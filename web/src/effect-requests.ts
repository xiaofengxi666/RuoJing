import type { Dimension } from './types'

export type EffectPreset = { id: string; name: string; kind: 'pixel' | '2d' | '3d'; description: string; loop: boolean }
export type EffectContext = { project_id?: string; dimension: Dimension; context: string }
export type EffectMatch = { id: string; usage: string }
