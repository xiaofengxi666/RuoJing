import type { SetStateAction } from 'react'
import { createStore } from 'zustand/vanilla'
import type { FeedItem } from '../../feed'
import { selectableQuality } from '../../production-quality'
import type { AgentRuntime, ConversationList, CreationStage, GameQuality, GenerationOptions, ProductionRoute, Project,
  Run, RunMode, RunSummary, ValidationBrief, WorkflowMode, WorkflowStep } from '../../types'

type Options = {
  mode: RunMode
  selectedRuntime: AgentRuntime
  expertRoles: string[] | null
  generation: GenerationOptions
  creationSettingsOpen: boolean
  quality: GameQuality
  creationStage: CreationStage
  validationBrief: ValidationBrief | null
  role: string
  teamId: string
  workflow: WorkflowMode
  workflowSteps: WorkflowStep[]
  productionRoute: ProductionRoute
}

type History = {
  conversations: ConversationList | null
  conversationId: string | null
  conversationBusy: boolean
  conversationRevision: number
  runs: RunSummary[]
  nextCursor: string | null
  listLoading: boolean
  hasActiveRuns: boolean
  runId: string | null
  run: Run | null
  detailLoading: boolean
  feed: FeedItem[]
  olderLoading: boolean
  olderError: string
  taskFilter: string | null
  side: 'runs' | 'roles'
  runsLoaded: boolean
}

/** Each TeamPanel owns its own state. Conversation drafts are persisted separately. */
function createTeamStore<T extends object>(initial: T) {
  return createStore(() => initial)
}

export function setTeamField<T extends object, K extends keyof T>(
  store: { setState: (update: (current: T) => T) => void }, key: K, value: SetStateAction<T[K]>,
) {
  store.setState(current => ({
    ...current, [key]: typeof value === 'function' ? (value as (previous: T[K]) => T[K])(current[key]) : value,
  }))
}

export function createTeamOptions(project: Project) {
  return createTeamStore<Options>({
    mode: project.creation_mode ?? 'agent', selectedRuntime: 'native',
    expertRoles: project.expert_roles ?? null, generation: project.generation_options ?? { image: false, model3d: false },
    creationSettingsOpen: false, quality: selectableQuality(project.quality),
    creationStage: project.creation_stage ?? 'refine', validationBrief: project.validation_brief ?? null,
    role: '', teamId: '', workflow: 'auto', workflowSteps: ['viewer'], productionRoute: project.production_route ?? 'engine',
  })
}

export function createTeamHistory() {
  return createTeamStore<History>({
    conversations: null, conversationId: null, conversationBusy: true, conversationRevision: 0,
    runs: [], nextCursor: null, listLoading: false, hasActiveRuns: false, runId: null, run: null,
    detailLoading: false, feed: [], olderLoading: false, olderError: '', taskFilter: null, side: 'runs', runsLoaded: false,
  })
}
