import { createNode, isGenerationNode, newId } from './canvas.ts'
import { same } from './canvas-reliability.ts'
import type { Asset, CanvasDoc, CanvasGenerationData, CanvasGenerationInput, CanvasGenerationJob, CanvasGenerationNode, CanvasNode } from './types.ts'

export const generationBusy = (job?: CanvasGenerationJob) => job?.status === 'queued' || job?.status === 'running'
export const GENERATION_STATUS = { queued: '排队中', running: '生成中', completed: '已完成', failed: '生成失败', interrupted: '等待确认', cancelled: '已停止', incomplete: '文本未完成' }

/** A late poll or submit response must not replace a newer job or a terminal result. */
export function latestGenerationJob(current: CanvasGenerationJob | undefined, incoming: CanvasGenerationJob): CanvasGenerationJob {
  if (!current) return incoming
  if (current.id === incoming.id) {
    // Resuming keeps the ID. A newer persisted version may move a terminal job
    // back into the queue; late polls must never undo that transition.
    if (current.version !== undefined || incoming.version !== undefined)
      return (incoming.version ?? 0) > (current.version ?? 0) ? incoming : current
    return !generationBusy(current) && generationBusy(incoming) ? current : incoming
  }
  if (incoming.previous_job_id === current.id || incoming.previous_job_ids?.includes(current.id)) return incoming
  if (current.previous_job_id === incoming.id || current.previous_job_ids?.includes(incoming.id)) return current
  const order = incoming.created_at.localeCompare(current.created_at) || (incoming.created_ns ?? 0) - (current.created_ns ?? 0)
  return order < 0 ? current : incoming
}

/** Recover only a job submitted from this node's last known job, never an older poll. */
export function recoverGenerationJob(node: CanvasNode, job: CanvasGenerationJob): Partial<CanvasGenerationData> | null {
  if (!isGenerationNode(node) || node.id !== job.node_id || node.type !== job.type || node.data.job_id === job.id) return null
  const follows = (job.previous_job_id !== undefined && (node.data.job_id ?? null) === job.previous_job_id)
    || job.previous_job_ids?.includes(node.data.job_id ?? null)
  const legacyEmpty = job.previous_job_id === undefined && !node.data.job_id
    && (generationBusy(job) || (!node.data.asset_id && !node.data.output_text))
  return follows || legacyEmpty ? { job_id: job.id } : null
}

/** Apply each job once; edits to the prompt and manually chosen older candidates stay intact. */
export function generationResult(node: CanvasNode, job: CanvasGenerationJob): Partial<CanvasGenerationData> | null {
  if (!isGenerationNode(node) || node.id !== job.node_id || node.type !== job.type || node.data.job_id !== job.id
      || node.data.applied_job_id === job.id || job.status !== 'completed') return null
  return {
    applied_job_id: job.id,
    ...(node.type === 'text' ? { output_text: job.text, result_input: job.input ?? null } : {
      asset_id: job.assets[0]?.id ?? node.data.asset_id,
      candidates: [...new Set([...job.assets.map(a => a.id), ...node.data.candidates])].slice(0, 40),
    }),
  }
}

/** Match the backend's effective inputs, including explicit-reference precedence. */
export function generationSourceIndex(doc: CanvasDoc): Map<string, CanvasNode[]> {
  const byId = new Map(doc.nodes.map((node, index) => [node.id, { node, index }]))
  const incoming = new Map<string, Set<string>>()
  for (const edge of doc.edges) {
    if (!incoming.has(edge.to)) incoming.set(edge.to, new Set())
    incoming.get(edge.to)!.add(edge.from)
  }
  // Backend prompt concatenation follows document order, not edge order.
  return new Map([...incoming].map(([id, sources]) => [id, [...sources].flatMap(source => {
    const entry = byId.get(source)
    return entry ? [entry] : []
  }).sort((a, b) => a.index - b.index).map(entry => entry.node)]))
}

export function generationSources(doc: CanvasDoc, node: CanvasGenerationNode, index = generationSourceIndex(doc)): CanvasNode[] {
  const ignoreImages = (node.type === 'model3d' && node.data.mode === 'text')
    || ((node.type === 'image' || node.type === 'video' || node.type === 'model3d') && !!node.data.reference_asset_id)
    || (node.type === 'video' && !!node.data.reference_url)
  return (index.get(node.id) ?? []).filter(source => source.type === 'text' || (source.type === 'image' && !ignoreImages))
}

export function generationInputs(doc: CanvasDoc, node: CanvasGenerationNode, index = generationSourceIndex(doc)): CanvasGenerationInput {
  const sources = generationSources(doc, node, index)
  const reference = (node.type === 'image' || node.type === 'video' || node.type === 'model3d') && !(node.type === 'model3d' && node.data.mode === 'text')
    ? node.data.reference_asset_id : null
  return {
    version: 1, type: node.type,
    prompt: [...sources.flatMap(source => source.type === 'text' ? [source.data.output_text] : []), node.data.prompt.trim()].join('\n\n').trim(),
    provider: node.data.provider,
    ...(node.type === 'video' && node.data.reference_url ? { reference_url: node.data.reference_url } : {}),
    size: node.type === 'image' || node.type === 'video' ? node.data.size : null,
    seconds: node.type === 'video' || (node.type === 'audio' && node.data.audio_kind !== 'speech') ? node.data.seconds : null,
    ...(node.type === 'audio' ? { audio_kind: node.data.audio_kind } : {}),
    mode: node.type === 'model3d' ? node.data.mode : null,
    images: [...new Set(reference ? [reference] : sources.flatMap(source => source.type === 'image' && source.data.asset_id ? [source.data.asset_id] : []))],
  }
}

export type GenerationInputState = { input: CanvasGenerationInput | null; stale: boolean; reason: string }

/** Results own their provenance; selecting a historical candidate selects its inputs too. */
export function generationInputStates(doc: CanvasDoc, assets: Asset[], index = generationSourceIndex(doc)): Map<string, GenerationInputState> {
  const byAsset = new Map(assets.map(asset => [asset.id, asset]))
  const states = new Map<string, GenerationInputState>()
  const dependents = new Map<string, CanvasGenerationNode[]>()
  const stale: CanvasGenerationNode[] = []
  for (const node of doc.nodes) {
    if (!isGenerationNode(node)) continue
    const value = node.type === 'text' ? node.data.result_input : byAsset.get(node.data.asset_id ?? '')?.meta.canvas_generation_input
    const input = value && typeof value === 'object' && 'version' in value && value.version === 1 && 'type' in value && value.type === node.type
      ? value as CanvasGenerationInput : null
    const changed = !!input && !!(node.data.asset_id || node.data.output_text) && !same(input, generationInputs(doc, node, index))
    states.set(node.id, { input, stale: changed, reason: changed ? '提示词、参考图或生成设置已修改，当前结果需要更新。' : '' })
    if (changed) stale.push(node)
    if (input && (node.data.asset_id || node.data.output_text)) for (const source of generationSources(doc, node, index)) {
      if (!dependents.has(source.id)) dependents.set(source.id, [])
      dependents.get(source.id)!.push(node)
    }
  }
  // Propagate pending upstream edits even before their new output is generated.
  for (let index = 0; index < stale.length; index++) {
    const source = stale[index]
    for (const node of dependents.get(source.id) ?? []) {
      const state = states.get(node.id)!
      if (state.stale) continue
      states.set(node.id, { ...state, stale: true, reason: `上游「${source.name}」的结果待更新，请先更新上游，再重新生成。` })
      stale.push(node)
    }
  }
  return states
}

export function mediaNodeForAsset(asset: Asset, x: number, y: number): CanvasGenerationNode | null {
  const type = asset.kind === 'image' ? 'image' : asset.kind === 'video' ? 'video' : asset.kind === 'audio' ? 'audio' : asset.kind === 'model' && /\.(glb|vrm)$/i.test(asset.path) ? 'model3d' : null
  if (!type) return null
  const node = createNode(type, x, y, asset.name) as CanvasGenerationNode
  node.data.asset_id = asset.id
  node.data.candidates = [asset.id]
  if (node.type === 'audio') node.data.audio_kind = asset.meta?.kind === 'music' ? 'music' : asset.meta?.voice ? 'speech' : 'sfx'
  return node
}

export function creationGraph(cx: number, cy: number): Pick<CanvasDoc, 'nodes' | 'edges'> {
  const text = createNode('text', cx - 740, cy - 240, '灵感与提示词')
  const image = createNode('image', cx - 340, cy - 240, '视觉概念')
  const video = createNode('video', cx + 80, cy - 240, '让画面动起来')
  const model = createNode('model3d', cx + 520, cy - 240, '从画面到 3D')
  return { nodes: [text, image, video, model], edges: [[text, image], [text, video], [image, video], [image, model]].map(([a, b]) => ({ id: newId('e'), from: a.id, to: b.id, kind: 'influence' })) }
}

export function readMediaFile(file: File): Promise<string> {
  if (file.size > 20 * 1024 * 1024) return Promise.reject(new Error('文件不能超过 20 MB'))
  if (!file.size) return Promise.reject(new Error('文件内容为空'))
  if (!/\.(png|jpe?g|webp|gif|mp4|webm|glb|vrm|vrma|mp3|wav|ogg)$/i.test(file.name)) return Promise.reject(new Error('请选择支持的图片、视频、模型、动作或音频文件'))
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1] ?? '')
    reader.onerror = () => reject(new Error('无法读取文件，请重新选择'))
    reader.readAsDataURL(file)
  })
}
