import type { Run, Task } from './types.ts'

export type PendingCall = NonNullable<Run['pending_calls']>[number]

const IMAGE = /\.(png|jpe?g|webp|gif|avif)$/i
const ASSET_ID = /^ast_[a-f0-9]{12}$/

/** 阶段确认（approve_task / approve_task_result）的参数是任务快照，解析失败时退回只读的原始参数。 */
export type StageSpec = {
  id: string; role: string; title: string; instructions: string; depends_on: string[]
  result: string; artifacts: string[]; revision: string; skill_ids: string[]
  review_round: number; review_feedback: string
}

export function isStageGate(pending: PendingCall): boolean {
  return pending.tool === 'approve_task' || pending.tool === 'approve_task_result'
}

export function parseStageSpec(argumentsText: string): StageSpec | null {
  try {
    const value: unknown = JSON.parse(argumentsText)
    if (!value || typeof value !== 'object') return null
    const data = value as Record<string, unknown>
    if (typeof data.id !== 'string' || typeof data.title !== 'string') return null
    const text = (key: string) => typeof data[key] === 'string' ? data[key] as string : ''
    const list = (key: string) => Array.isArray(data[key]) ? (data[key] as unknown[]).filter((item): item is string => typeof item === 'string') : []
    return { id: data.id, role: text('role'), title: data.title, instructions: text('instructions'), depends_on: list('depends_on'),
      result: text('result'), artifacts: list('artifacts'), revision: text('revision'), skill_ids: list('skill_ids'),
      review_round: typeof data.review_round === 'number' && Number.isSafeInteger(data.review_round) && data.review_round > 0 ? data.review_round : 0,
      review_feedback: text('review_feedback') }
  } catch {
    return null
  }
}

/**
 * 卡片要回答三件事：谁交付了什么、在哪里看、确认后谁开始。
 * 图片来自本任务实际写入的工程文件，以及 artifacts 中仍存在于资产库的 ast_ 编号。
 */
export type StageReview = {
  spec: StageSpec
  task: Task | undefined
  after: boolean
  /** 等待确认期间工程版本或任务范围变了，这是重新发起的确认 */
  changed: boolean
  images: { key: string; name: string; url: string }[]
  files: { path: string; deleted: boolean }[]
  downstream: Task[]
  skills: { name: string; version: number }[]
  skillReferences: string[]
  references: string[]
}

export function stageReview(pending: PendingCall, run: Run, assets: { id: string; name: string; kind: string; url: string; preview_url: string | null }[] = []): StageReview | null {
  if (!isStageGate(pending)) return null
  const spec = parseStageSpec(pending.arguments)
  if (!spec) return null
  const task = run.tasks.find(item => item.id === spec.id)
  const changes = task?.changes ?? []
  const images: StageReview['images'] = []
  const gameImage = (path: string) => `/files/${encodeURIComponent(run.project_id)}/game/${path.split('/').map(encodeURIComponent).join('/')}`
  for (const change of changes) {
    if (!change.deleted && IMAGE.test(change.path)) images.push({ key: 'file:' + change.path, name: change.path, url: gameImage(change.path) })
  }
  for (const id of spec.artifacts) {
    if (!ASSET_ID.test(id)) continue
    const asset = assets.find(item => item.id === id)
    if (asset?.kind === 'image' && (asset.preview_url || asset.url)) images.push({ key: 'asset:' + id, name: asset.name, url: asset.preview_url || asset.url })
  }
  const after = pending.tool === 'approve_task_result'
  const downstream = after ? run.tasks.filter(item => !item.superseded && item.depends_on.includes(spec.id) && item.status === 'pending') : []
  const seen = new Set<string>()
  const skills = (run.skill_loads ?? []).filter(item => item.task_id === spec.id)
    .filter(item => { const key = `${item.skill_id}@${item.version}`; return !seen.has(key) && !!seen.add(key) })
    .map(item => ({ name: item.name, version: item.version }))
  const references = [...new Set((run.knowledge_reads ?? []).filter(item => item.task_id === spec.id).map(item => `${item.title} v${item.version}`))]
  const skillReferences = [...new Set((run.skill_reference_reads ?? [])
    .filter(item => item.task_id === spec.id)
    .map(item => `${item.skill_id}/${item.path}`))]
  return {
    spec, task, after, images: images.slice(0, 6),
    changed: /有变化|已变化/.test(pending.message ?? ''),
    files: changes.map(item => ({ path: item.path, deleted: item.deleted })),
    downstream, skills, skillReferences, references,
  }
}
