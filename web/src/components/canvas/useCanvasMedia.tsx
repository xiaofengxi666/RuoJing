import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useSyncExternalStore } from 'react'
import { useConfirm } from '../shared/ConfirmDialog'
import { api, errMsg } from '../../api'
import { isGenerationNode } from '../../canvas'
import { generationBusy, generationResult, latestGenerationJob, readMediaFile, recoverGenerationJob } from '../../canvas-generation'
import { CanvasMediaStore, emptyMediaNode } from '../../canvas-media-store'
import { effectDataFromAsset, effectRecipeKey } from '../../canvas-effects'
import type { PixelEffectSheet } from '../../pixel-effects'
import type { Asset, CanvasDoc, CanvasGenerationJob, CanvasGenerationNode, CanvasModelPolicy, CanvasNodeData, CanvasNodeType, CanvasWorkflowPreview } from '../../types'

type Options = {
  pid: string
  doc: CanvasDoc
  getDoc: () => CanvasDoc
  set: (id: string, patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) => void
  flush: () => Promise<{ revision: string | null }>
  openWorkbench: (id: string) => void
  openTasks: (runId?: string) => void
}

function createMediaController(initial: Options, confirm: (message: string) => Promise<boolean>) {
  let options = initial, alive = true
  const pid = initial.pid, store = new CanvasMediaStore(initial.doc)
  const inFlight = new Set<string>(), delivered = new Set<string>()
  const requestIds = new Map<string, string>(), retryIds = new Map<string, string>()
  const submittedWorkflows = new Set<string>()
  let refresh = () => {}
  const rememberAssets = (items: Asset[]) => { if (alive) store.rememberAssets(items) }
  const deliver = (items: CanvasGenerationJob[]) => {
    const nodes = new Map(options.getDoc().nodes.map(node => [node.id, node]))
    for (const job of items) {
      const node = nodes.get(job.node_id)
      if (!node || !isGenerationNode(node) || node.type !== job.type) continue
      const recovered = recoverGenerationJob(node, job)
      const associated = recovered ? { ...node, data: { ...node.data, ...recovered } } as CanvasGenerationNode : node
      const result = delivered.has(job.id) ? null : generationResult(associated, job)
      if (result) delivered.add(job.id)
      if (recovered || result) options.set(node.id, { ...recovered, ...result })
    }
  }
  const receive = (items: CanvasGenerationJob[]) => {
    if (!alive) return
    for (const job of items) if (`gen_${requestIds.get(job.node_id)}` === job.id) {
      requestIds.delete(job.node_id); store.setError(job.node_id, '')
    }
    // Unchanged jobs retain identity and never reprocess their asset lists.
    deliver(store.receiveJobs(items))
  }

  async function generate(id: string) {
    if (store.getSnapshot().busy.has(id) || generationBusy(store.getSnapshot().jobs[id])) return
    const previous = store.getSnapshot().jobs[id]
    const acknowledge = previous?.status === 'interrupted' ? previous.id : undefined
    if (acknowledge && (!await confirm('上次生成结果尚未确认。重新生成会创建新任务，可能重复计费。请先核对服务商记录；有完整回执时可接回原任务。仍要重新生成吗？') || !alive)) return
    inFlight.add(id); store.setBusy(id, true); store.setError(id, '')
    let submittedRequest: string | undefined
    try {
      const saved = await options.flush()
      const requestId = requestIds.get(id) ?? crypto.randomUUID()
      submittedRequest = requestId; requestIds.set(id, requestId)
      const job = await api.generateCanvasNode(pid, { node_id: id, request_id: requestId, expected_revision: saved.revision,
        acknowledge_job_id: acknowledge })
      requestIds.delete(id)
      if (!alive) return
      if (latestGenerationJob(store.getSnapshot().jobs[id], job).id === job.id) options.set(id, { job_id: job.id })
      receive([job]); refresh()
    } catch (e) {
      // Keep the ID after a lost response so retrying cannot duplicate a paid task.
      const status = (e as { status?: number }).status
      if (status && status < 500) requestIds.delete(id)
      const acknowledged = submittedRequest && store.getSnapshot().jobs[id]?.id === `gen_${submittedRequest}`
      if (alive) { store.setError(id, acknowledged ? '' : errMsg(e)); refresh() }
    } finally { inFlight.delete(id); if (alive) store.setBusy(id, false) }
  }

  async function resume(id: string) {
    const job = store.getSnapshot().jobs[id]
    if (!job?.resumable || job.workflow_id || store.getSnapshot().busy.has(id) || generationBusy(job)) return
    inFlight.add(id); store.setBusy(id, true); store.setError(id, '')
    try {
      receive([await api.resumeCanvasGeneration(pid, job.id)])
    } catch (e) { if (alive) store.setError(id, errMsg(e)) }
    finally { inFlight.delete(id); if (alive) { store.setBusy(id, false); refresh() } }
  }

  async function upload(file: File) {
    const asset = await api.uploadAsset(pid, file.name, await readMediaFile(file))
    rememberAssets([asset]); return asset
  }
  async function saveEffect(id: string, name: string, data: string, sheet: PixelEffectSheet) {
    const before = options.getDoc().nodes.find(n => n.id === id)
    if (!before || before.type !== 'effect') throw Error('特效节点已不存在，请返回画布')
    if (inFlight.has(id)) throw Error('特效正在保存，请稍候')
    inFlight.add(id); store.setBusy(id, true)
    try {
      await options.flush()
      const asset = await api.uploadPixelEffect(pid, name, data, sheet)
      rememberAssets([asset])
      const current = options.getDoc().nodes.find(n => n.id === id), patch = effectDataFromAsset(asset)
      const attached = !!(alive && patch && current?.type === 'effect' && current.data.asset_id === before.data.asset_id
        && effectRecipeKey(current.data) === effectRecipeKey(sheet))
      if (attached && patch) options.set(id, { asset_id: asset.id, rendered: patch.rendered })
      return { asset, attached }
    } finally { inFlight.delete(id); if (alive) store.setBusy(id, false) }
  }
  async function composeEffect(id: string, modelPolicy: CanvasModelPolicy = 'balanced') {
    if (inFlight.has(id)) return
    const before = options.getDoc().nodes.find(node => node.id === id)
    if (before?.type !== 'effect') return
    const prompt = before.data.prompt?.trim() ?? ''
    if (prompt.length < 2) { store.setError(id, '请先描述要制作的特效'); return }
    inFlight.add(id); store.setBusy(id, true); store.setError(id, '')
    try {
      await options.flush()
      const result = await api.composeCanvasEffect(pid, { prompt, composition: before.data.composition, model_policy: modelPolicy })
      const current = options.getDoc().nodes.find(node => node.id === id)
      if (alive && current?.type === 'effect') options.set(id, { ai_draft: { composition: result.composition, summary: result.summary, prompt } })
    } catch (error) { if (alive) store.setError(id, errMsg(error)) }
    finally { inFlight.delete(id); if (alive) store.setBusy(id, false) }
  }
  async function importToNode(id: string, file: File, reference = false) {
    if (inFlight.has(id) || store.getSnapshot().busy.has(id)) return
    inFlight.add(id); store.setBusy(id, true); store.setError(id, '')
    try {
      const before = options.getDoc().nodes.find(n => n.id === id)
      if (!before || !isGenerationNode(before)) return
      const pattern = reference || before.type === 'image' ? /\.(png|jpe?g|webp|gif)$/i : before.type === 'model3d' ? /\.(glb|vrm)$/i
        : before.type === 'audio' ? /\.(mp3|wav|ogg)$/i : /\.(mp4|webm)$/i
      if (!pattern.test(file.name)) throw Error(reference ? '请选择图片作为参考' : '文件类型与当前节点不匹配')
      const asset = await upload(file)
      const node = options.getDoc().nodes.find(n => n.id === id)
      if (!alive || !node || !isGenerationNode(node) || node.type !== before.type) return
      options.set(id, reference ? { reference_asset_id: asset.id, ...(node.type === 'model3d' ? { mode: 'image' as const } : {}) } : {
        asset_id: asset.id, candidates: [...new Set([asset.id, ...node.data.candidates])].slice(0, 40),
      })
    } catch (e) { if (alive) store.setError(id, errMsg(e)) }
    finally { inFlight.delete(id); if (alive) store.setBusy(id, false) }
  }

  async function previewWorkflow(ids: string[]) {
    const saved = await options.flush()
    return api.previewCanvasWorkflow(pid, { node_ids: ids, expected_revision: saved.revision })
  }
  async function startWorkflow(plan: CanvasWorkflowPreview, requestId: string) {
    const saved = await options.flush()
    if (!submittedWorkflows.has(requestId) && saved.revision !== plan.revision) throw Error('画布已修改，请重新检查依赖关系和输入后再生成。')
    submittedWorkflows.add(requestId)
    try {
      const workflow = await api.startCanvasWorkflow(pid, { node_ids: plan.nodes.map(node => node.node_id), request_id: requestId, expected_revision: plan.revision })
      if (alive) store.receiveWorkflows([workflow])
      return workflow
    } finally { if (alive) refresh() }
  }
  async function retryWorkflow(id: string, acknowledge: boolean) {
    const requestId = retryIds.get(id) ?? crypto.randomUUID()
    retryIds.set(id, requestId)
    try {
      const workflow = await api.retryCanvasWorkflow(pid, id, { request_id: requestId, acknowledge_uncertain: acknowledge })
      retryIds.delete(id)
      if (alive) store.receiveWorkflows([workflow])
    } catch (error) {
      const status = (error as { status?: number }).status
      if (status && status < 500) retryIds.delete(id)
      throw error
    } finally { if (alive) refresh() }
  }
  async function cancelWorkflow(id: string) {
    try {
      const workflow = await api.cancelCanvasWorkflow(pid, id)
      if (alive) store.receiveWorkflows([workflow])
    } finally { if (alive) refresh() }
  }

  return { pid, store, generate, resume, upload, saveEffect, composeEffect, importToNode, rememberAssets, previewWorkflow, startWorkflow, retryWorkflow, cancelWorkflow,
    set: (...args: Parameters<Options['set']>) => options.set(...args), flush: () => options.flush(), getDoc: () => options.getDoc(),
    openWorkbench: (id: string) => options.openWorkbench(id), openTasks: (id?: string) => options.openTasks(id),
    update: (value: Options) => { options = value },
    sync: () => { if (store.setDoc(options.doc)) deliver(Object.values(store.getSnapshot().jobs)) },
    receive, activate: (value: boolean) => { alive = value }, setRefresh: (value: () => void) => { refresh = value },
  }
}

export function useCanvasMedia(options: Options) {
  const confirm = useConfirm()
  const controller = useMemo(() => createMediaController(options, confirm), [options.pid, confirm])
  controller.update(options)
  useLayoutEffect(() => { controller.sync() }, [controller, options.doc.nodes, options.doc.edges])
  useEffect(() => {
    controller.activate(true)
    let disposed = false, polling = false, queued = false, active = false
    let revision: string | undefined, timer: ReturnType<typeof setTimeout> | undefined
    const refresh = async () => {
      if (disposed || document.hidden) return
      if (polling) { queued = true; return }
      polling = true; clearTimeout(timer)
      try {
        const state = await api.canvasGenerationState(controller.pid, revision)
        if (disposed) return
        revision = state.revision; active = state.active
        if (state.changed) {
          controller.store.receiveWorkflows(state.workflows ?? [])
          controller.receive(state.jobs ?? [])
        }
        controller.store.setLoadError('generations', '')
      } catch (e) { if (!disposed) controller.store.setLoadError('generations', '生成记录读取失败：' + errMsg(e)) }
      finally {
        polling = false
        if (!disposed && !document.hidden) {
          if (queued) { queued = false; void refresh() }
          else timer = setTimeout(refresh, active ? 2000 : 6000)
        }
      }
    }
    const visible = () => { clearTimeout(timer); if (!document.hidden) void refresh() }
    controller.setRefresh(() => { void refresh() })
    void api.assets(controller.pid).then(items => {
      if (!disposed) { controller.rememberAssets(items); controller.store.setLoadError('assets', '') }
    }).catch(e => { if (!disposed) controller.store.setLoadError('assets', '素材读取失败：' + errMsg(e)) })
    void refresh()
    document.addEventListener('visibilitychange', visible)
    return () => { disposed = true; controller.activate(false); controller.setRefresh(() => {}); clearTimeout(timer); document.removeEventListener('visibilitychange', visible) }
  }, [controller])
  return controller
}

type CanvasMedia = ReturnType<typeof useCanvasMedia>
export const CanvasMediaContext = createContext<CanvasMedia | null>(null)
const subscribeNone = () => () => {}
const noMedia = () => null

/** Full semantic document access for the workbench and character editor. */
export function useMedia() {
  const controller = useContext(CanvasMediaContext)
  const snapshot = useSyncExternalStore(controller?.store.subscribe ?? subscribeNone, controller?.store.getSnapshot ?? noMedia)
  return controller && snapshot ? { ...controller, ...snapshot } : null
}

export function useMediaNode(id: string | null) {
  const controller = useContext(CanvasMediaContext)
  const subscribe = useCallback((listener: () => void) => controller?.store.subscribeNode(id, listener) ?? (() => {}), [controller, id])
  const get = useCallback(() => controller?.store.getNodeSnapshot(id) ?? emptyMediaNode, [controller, id])
  const snapshot = useSyncExternalStore(subscribe, get)
  return controller ? { ...controller, ...snapshot } : null
}

export function useMediaProgress() {
  const controller = useContext(CanvasMediaContext)
  const snapshot = useSyncExternalStore(controller?.store.subscribeUi ?? subscribeNone, controller?.store.getUiSnapshot ?? noMedia)
  return controller && snapshot ? { ...controller, ...snapshot } : null
}

export function CanvasMediaLoadStatus() {
  const media = useMediaProgress()
  return media?.loadError ? <div className="cv-media-load-error cv-ui" role="status">{media.loadError}</div> : null
}
