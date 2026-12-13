import { isGenerationNode } from './canvas.ts'
import { generationInputStates, generationSourceIndex, latestGenerationJob, type GenerationInputState } from './canvas-generation.ts'
import { same } from './canvas-reliability.ts'
import type { Asset, CanvasDoc, CanvasGenerationJob, CanvasNode, CanvasWorkflow } from './types.ts'

type Listener = () => void
export const workflowBusy = (workflow: CanvasWorkflow) => ['queued', 'running', 'cancelling'].includes(workflow.status)
const emptyAssets: Asset[] = []

export type MediaNodeSnapshot = {
  job?: CanvasGenerationJob
  asset?: Asset
  busy: boolean
  error: string
  provenance?: GenerationInputState
  images: Asset[]
  audioChoices: Asset[]
  inputAssets: Asset[]
  imageInputs: number
  textInputs: number
  workflowId?: string
}
export const emptyMediaNode: MediaNodeSnapshot = { busy: false, error: '', images: emptyAssets, audioChoices: emptyAssets, inputAssets: emptyAssets, imageInputs: 0, textInputs: 0 }
export type MediaSnapshot = {
  doc: CanvasDoc
  assets: Asset[]
  jobs: Record<string, CanvasGenerationJob>
  inputStates: Map<string, GenerationInputState>
  busy: Set<string>
  errors: Record<string, string>
  loadError: string
  workflows: CanvasWorkflow[]
}

/** Geometry, routing handles and viewport changes do not change generation inputs. */
export function sameMediaDocument(a: CanvasDoc, b: CanvasDoc): boolean {
  return a.nodes.length === b.nodes.length && a.edges.length === b.edges.length
    && a.nodes.every((node, index) => {
      const other = b.nodes[index]
      return node.id === other.id && node.type === other.type && node.name === other.name
        && node.data === other.data
    })
    && a.edges.every((edge, index) => edge.from === b.edges[index].from && edge.to === b.edges[index].to && edge.kind === b.edges[index].kind)
}

const sameItems = <T,>(a: T[], b: T[]) => a.length === b.length && a.every((item, index) => item === b[index])
function sameNode(a: MediaNodeSnapshot, b: MediaNodeSnapshot): boolean {
  return a.job === b.job && a.asset === b.asset && a.busy === b.busy && a.error === b.error && a.provenance === b.provenance
    && a.imageInputs === b.imageInputs && a.textInputs === b.textInputs && a.workflowId === b.workflowId
    && sameItems(a.images, b.images) && sameItems(a.audioChoices, b.audioChoices) && sameItems(a.inputAssets, b.inputAssets)
}

/** Stable external store: polling notifies only subscribers whose data changed. */
export class CanvasMediaStore {
  private state: MediaSnapshot
  private byNode: Map<string, CanvasNode>
  private byAsset = new Map<string, Asset>()
  private incoming: Map<string, CanvasNode[]>
  private images: Asset[] = emptyAssets
  private audio: Asset[] = emptyAssets
  private operations = new Set<string>()
  private reserved = new Map<string, string>()
  private loadErrors = { assets: '', generations: '' }
  private listeners = new Set<Listener>()
  private uiListeners = new Set<Listener>()
  private nodeListeners = new Map<string, Set<Listener>>()
  private nodeSnapshots = new Map<string, MediaNodeSnapshot>()
  private ui: Pick<MediaSnapshot, 'loadError' | 'workflows'>

  constructor(doc: CanvasDoc) {
    this.byNode = new Map(doc.nodes.map(node => [node.id, node]))
    this.incoming = generationSourceIndex(doc)
    this.state = { doc, assets: [], jobs: {}, inputStates: generationInputStates(doc, [], this.incoming), busy: new Set(), errors: {}, loadError: '', workflows: [] }
    this.ui = { loadError: '', workflows: this.state.workflows }
  }

  getSnapshot = () => this.state
  getUiSnapshot = () => this.ui
  subscribe = (listener: Listener) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  subscribeUi = (listener: Listener) => { this.uiListeners.add(listener); return () => { this.uiListeners.delete(listener) } }
  subscribeNode(id: string | null, listener: Listener) {
    if (!id) return () => {}
    this.getNodeSnapshot(id)
    if (!this.nodeListeners.has(id)) this.nodeListeners.set(id, new Set())
    this.nodeListeners.get(id)!.add(listener)
    return () => { this.nodeListeners.get(id)?.delete(listener) }
  }
  getNodeSnapshot = (id: string | null): MediaNodeSnapshot => {
    if (!id) return emptyMediaNode
    if (!this.nodeSnapshots.has(id)) this.nodeSnapshots.set(id, this.buildNode(id))
    return this.nodeSnapshots.get(id)!
  }

  private buildNode(id: string): MediaNodeSnapshot {
    const node = this.byNode.get(id)
    if (node?.type === 'effect') return { ...emptyMediaNode, asset: this.byAsset.get(node.data.asset_id ?? ''),
      busy: this.state.busy.has(id), error: this.state.errors[id] ?? '' }
    if (!node || !isGenerationNode(node)) return emptyMediaNode
    const sources = this.incoming.get(id) ?? []
    const provenance = this.state.inputStates.get(id)
    return {
      job: this.state.jobs[id], asset: this.byAsset.get(node.data.asset_id ?? ''),
      busy: this.state.busy.has(id), error: this.state.errors[id] ?? '', provenance,
      images: node.type === 'image' || node.type === 'video' || (node.type === 'model3d' && node.data.mode === 'image') ? this.images : emptyAssets,
      audioChoices: node.type === 'audio' ? this.audio : emptyAssets,
      inputAssets: provenance?.input?.images.flatMap(id => { const asset = this.byAsset.get(id); return asset ? [asset] : [] }) ?? emptyAssets,
      imageInputs: sources.filter(node => node.type === 'image').length,
      textInputs: sources.filter(node => node.type === 'text').length,
      workflowId: this.reserved.get(id),
    }
  }

  private commit(patch: Partial<MediaSnapshot>) {
    const previous = this.state
    this.state = { ...previous, ...patch }
    if (patch.doc) {
      this.byNode = new Map(patch.doc.nodes.map(node => [node.id, node]))
      this.incoming = generationSourceIndex(patch.doc)
    }
    if (patch.assets) {
      this.byAsset = new Map(patch.assets.map(asset => [asset.id, asset]))
      const images = patch.assets.filter(asset => asset.kind === 'image')
      if (!sameItems(this.images, images)) this.images = images
      this.audio = patch.assets.filter(asset => asset.kind === 'audio')
    }
    if (patch.doc || patch.assets) {
      const states = generationInputStates(this.state.doc, this.state.assets, this.incoming)
      for (const [id, state] of states) {
        const before = previous.inputStates.get(id)
        if (before && before.stale === state.stale && before.reason === state.reason && same(before.input, state.input)) states.set(id, before)
      }
      this.state.inputStates = states
    }
    if (patch.workflows || patch.busy) {
      this.reserved = new Map(this.state.workflows.filter(workflowBusy).flatMap(workflow => workflow.nodes
        .filter(step => step.status === 'pending' || step.status === 'running').map(step => [step.node_id, workflow.id] as const)))
      this.state.busy = new Set([...this.operations, ...this.reserved.keys()])
    }
    for (const [id, before] of this.nodeSnapshots) {
      const next = this.buildNode(id)
      if (sameNode(before, next)) continue
      this.nodeSnapshots.set(id, next)
      this.nodeListeners.get(id)?.forEach(listener => listener())
    }
    if (this.ui.loadError !== this.state.loadError || this.ui.workflows !== this.state.workflows) {
      this.ui = { loadError: this.state.loadError, workflows: this.state.workflows }
      this.uiListeners.forEach(listener => listener())
    }
    this.listeners.forEach(listener => listener())
  }

  setDoc(doc: CanvasDoc) {
    if (sameMediaDocument(this.state.doc, doc)) return false
    this.commit({ doc })
    return true
  }

  private mergeAssets(items: Asset[]): Asset[] {
    let changed = false
    const byId = new Map(this.state.assets.map(asset => [asset.id, asset]))
    for (const asset of items) {
      const previous = byId.get(asset.id)
      if (previous === asset || (previous && same(previous, asset))) continue
      byId.set(asset.id, asset); changed = true
    }
    return changed ? [...byId.values()] : this.state.assets
  }

  rememberAssets(items: Asset[]) {
    if (!items.length) return
    const assets = this.mergeAssets(items)
    if (assets !== this.state.assets) this.commit({ assets })
  }

  receiveJobs(items: CanvasGenerationJob[]): CanvasGenerationJob[] {
    const changed: CanvasGenerationJob[] = []
    const jobs = { ...this.state.jobs }
    for (const item of items) {
      const current = jobs[item.node_id]
      const next = latestGenerationJob(current, item)
      if (next === current || (current && same(current, next))) continue
      jobs[item.node_id] = next; changed.push(next)
    }
    if (changed.length) {
      const assets = this.mergeAssets(changed.flatMap(job => job.assets))
      this.commit({ jobs, ...(assets !== this.state.assets ? { assets } : {}) })
    }
    return changed
  }

  receiveWorkflows(items: CanvasWorkflow[]) {
    const byId = new Map(this.state.workflows.map(workflow => [workflow.id, workflow]))
    let changed = false
    for (const item of items) {
      const current = byId.get(item.id)
      if (current && (current.version > item.version || same(current, item))) continue
      byId.set(item.id, item); changed = true
    }
    if (changed) this.commit({ workflows: [...byId.values()].sort((a, b) => b.created_at.localeCompare(a.created_at)) })
  }

  setBusy(id: string, busy: boolean) {
    if (this.operations.has(id) === busy) return
    if (busy) this.operations.add(id); else this.operations.delete(id)
    this.commit({ busy: new Set(this.operations) })
  }
  setError(id: string, message: string) {
    if ((this.state.errors[id] ?? '') !== message) this.commit({ errors: { ...this.state.errors, [id]: message } })
  }
  setLoadError(kind: keyof CanvasMediaStore['loadErrors'], message: string) {
    this.loadErrors[kind] = message
    const loadError = Object.values(this.loadErrors).filter(Boolean).join('；')
    if (this.state.loadError !== loadError) this.commit({ loadError })
  }
}
