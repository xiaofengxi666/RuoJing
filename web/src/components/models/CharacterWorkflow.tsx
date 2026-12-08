import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Box, Check, Copy, GitBranch, LoaderCircle, Play, Upload } from 'lucide-react'
import { api, errMsg } from '../../api'
import { canApprove, phaseLabels, phaseStatus, repairStages } from '../../character-workflow'
import type { CanvasNode, CharacterCapabilities, CharacterCreate, CharacterExternalResult, CharacterPart, CharacterPartChange, CharacterPartCheck, CharacterStageSpec, CharacterWorkflowResponse, ModelWorkbenchSettings, CharacterRoute, CharacterTool } from '../../types'
import type { CharacterVersion } from '../../types'
import CharacterAgentPanel, { useCharacterRun } from './CharacterAgentPanel'
import CharacterToolPanel from './CharacterToolPanel'
import CharacterLocalImport from './CharacterLocalImport'
import CharacterVersions from './CharacterVersions'
import CharacterProportions from './CharacterProportions'
import CharacterAssembly from './CharacterAssembly'
import CharacterPartsPanel from './CharacterPartsPanel'
import CharacterRenderSequence from './CharacterRenderSequence'
import type { ProportionDraft } from './CharacterProportions'
import CharacterValidation from './CharacterValidation'
import { CharacterImportCheck } from './CharacterImportRepair'
import type { ModelInfo } from './ModelViewer'
import { ModelViewerSync } from '../../model-viewer-state'
import type { PartInspection, ProportionAdjustment } from '../../model-viewer-state'
import CharacterAvatarSettings from './CharacterAvatarSettings'
import VrmMotionLibrary from './VrmMotionLibrary'
import type { AvatarMotion } from '../../avatar-motion'
import { motionBakeRunning } from '../../avatar-bakes'
import type { CharacterAvatarMeta } from '../../types'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { useMedia } from '../canvas/useCanvasMedia'
import './character-workflow.css'
import './character-inspection.css'

const ModelViewer = lazy(() => import('./ModelViewer'))
const capabilityLabels: Record<keyof CharacterCapabilities, string> = { llm: '大模型', image: '图片生成', image_reference: '参考图编辑', model3d: 'AI 3D', model_multiview: '多视图建模', blender: 'Blender', blender_live: 'Blender 实时通道', tripo: 'Tripo', meshy: 'Meshy' }
const defaultView: ModelWorkbenchSettings = { view: 'perspective', wireframe: false, grid: true, auto_rotate: false, exposure: 1 }
const toolLabels: Record<CharacterTool, string> = { blender: 'Blender', web: '工作台 / Python', tripo: 'Tripo', meshy: 'Meshy', ue: 'Unreal Engine', unity: 'Unity', other: '其他工具' }

function routeDefaultMethod(version: CharacterVersion | undefined, stage: string | undefined): string {
  if (stage === 'references') return 'image_agent'
  if (stage === 'candidates') return 'model_agent'
  if (version?.source_model_id && stage === 'materials') return 'web'
  if (!version?.route || version.route === 'refined') return 'blender'
  if (version.route === 'free') return 'other'
  if (stage === 'rigging') return ['tripo', 'meshy'].includes(version.provider) ? version.provider : 'other'
  return 'web'
}
type Props = { node: Extract<CanvasNode, { type: 'model3d' }>; close: () => void; startFromModel?: boolean }

export default function CharacterWorkflow({ node, close, startFromModel }: Props) {
  const media = useMedia()!
  const latest = useRef(media); latest.current = media
  const [data, setData] = useState<CharacterWorkflowResponse | null>(null)
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false)
  const [versionId, setVersionId] = useState(''), [stageId, setStageId] = useState(''), [attemptId, setAttemptId] = useState('')
  const [checks, setChecks] = useState<string[]>([]), [selections, setSelections] = useState<Record<string, string>>({})
  const [previewId, setPreviewId] = useState(''), [view, setView] = useState(defaultView)
  const [viewReset, setViewReset] = useState(0)
  const [feedback, setFeedback] = useState(''), [handoff, setHandoff] = useState(''), [external, setExternal] = useState(false)
  const [methodChoice, setMethodChoice] = useState('')
  const [panel, setPanel] = useState<'review' | 'agent' | 'blender' | 'versions' | 'proportions' | 'parts'>('review')
  const [compareId, setCompareId] = useState(''), [notes, setNotes] = useState('')
  const [linkedViews, setLinkedViews] = useState(true), [modelInfo, setModelInfo] = useState<ModelInfo | null>(null)
  const [motion, setMotion] = useState<AvatarMotion>()
  const [proportions, setProportions] = useState<{ key: string; draft: ProportionDraft } | null>(null)
  const [partDisplay, setPartDisplay] = useState<{ assetId: string; view: PartInspection } | null>(null)
  const [partDraftId, setPartDraftId] = useState<string | null>(null)
  const [partFeedback, setPartFeedback] = useState('')
  const [partEvidenceId, setPartEvidenceId] = useState<string>()
  const partCapture = useRef<(() => Promise<Blob>) | null>(null)
  const partContext = useRef('')
  const alive = useRef(true), mutation = useRef(false)
  const reviewPanel = useRef<HTMLElement>(null), libraryPanel = useRef<HTMLElement>(null)
  const retryIds = useRef(new Map<string, string>())
  const receive = (value: CharacterWorkflowResponse) => {
    if (!alive.current) return
    setData(previous => (previous?.workflow?.revision ?? 0) > (value.workflow?.revision ?? 0) ? previous : value)
    latest.current.rememberAssets(value.assets)
  }
  const receiveRef = useRef(receive); receiveRef.current = receive
  useEffect(() => {
    alive.current = true
    let disposed = false, timer: ReturnType<typeof setTimeout>
    const refresh = async () => {
      try {
        if (!mutation.current) {
          const value = await api.characterWorkflow(media.pid, node.id)
          if (!disposed && !mutation.current) receiveRef.current(value)
        }
      } catch (e) { if (!disposed) setError('工作流读取失败：' + errMsg(e)) }
      finally { if (!disposed) timer = setTimeout(refresh, 2500) }
    }
    void refresh()
    return () => { disposed = true; alive.current = false; clearTimeout(timer) }
  }, [media.pid, node.id])

  const state = data?.workflow
  const version = state?.versions.find(v => v.id === (versionId || state.active_version_id))
  const current = version?.stages.find(s => !s.approval)
  const phase = version?.stages.find(s => s.id === (stageId || current?.id || version?.stages.at(-1)?.id))
  const modular = !!version?.source_model_id
  const partStage = modular && phase?.id === 'materials'
  const standardSpec = (data?.route_stages?.[version?.route ?? 'refined'] ?? data?.stages)?.find(s => s.id === phase?.id)
  const spec = partStage ? data?.parts_stage ?? standardSpec : standardSpec
  const methods = (phase && data?.methods?.[phase.id] || []).filter(m => (version?.route ?? 'refined') !== 'refined' || ['references', 'candidates'].includes(phase!.id) || m.tool === 'blender')
  const attempt = phase?.attempts.find(a => a.id === attemptId) ?? phase?.attempts.at(-1)
  const defaultMethod = methods.find(m => m.id === attempt?.method)?.id
    ?? methods.find(m => attempt?.tool && m.tool === attempt.tool)?.id
    ?? routeDefaultMethod(version, phase?.id)
  const defaultModes = methods.find(m => m.id === defaultMethod)?.modes ?? []
  const previousMode = attempt?.run_id ? 'agent' : attempt?.source === 'external' ? 'external' : 'manual'
  const defaultMode = attempt && defaultModes.includes(previousMode) ? previousMode : defaultModes[0] ?? 'manual'
  const [methodMode, methodId] = (methodChoice || `${defaultMode}:${defaultMethod}`).split(':')
  const selectedMethod = methods.find(m => m.id === methodId)
  const selectedTool = selectedMethod?.tool ?? 'other'
  const agent = useCharacterRun(attempt?.run_id)
  const isLatest = attempt === phase?.attempts.at(-1)
  const active = version?.id === state?.active_version_id
  const actionable = active && phase?.id === current?.id && isLatest
  const status = version && phase ? phaseStatus(version, phase) : 'ready'
  const pending = ['running', 'paused', 'prepared'].includes(status)
  const result = attempt?.result
  const assets = new Map(media.assets.map(a => [a.id, a]))
  const approved = phase?.approval && phase.approval.attempt_id === attempt?.id ? phase.approval : null
  const outputs = approved?.outputs ?? result?.outputs ?? attempt?.previous_outputs ?? phase?.repair_seed?.outputs ?? []
  const partAsset = partStage ? assets.get(outputs[0]?.asset_id ?? '') : undefined
  const partRows = partAsset?.meta.character_parts as CharacterPart[] | undefined
  const partDraft = !!partAsset && partDraftId === partAsset.id
  partContext.current = `${version?.id ?? ''}:${attempt?.id ?? ''}:${partAsset?.id ?? ''}`
  const editOutputs = [...(phase?.attempts ?? [])].reverse().find(a => a.result)?.result?.outputs
    ?? phase?.seed?.outputs ?? [...(version?.stages.slice(0, version.stages.indexOf(phase!)) ?? [])].reverse().find(s => s.approval?.outputs.length)?.approval?.outputs
  const editingSource = assets.get(editOutputs?.[0]?.asset_id ?? '')
  const proportionTool = selectedTool === 'blender' ? 'blender' : 'web'
  const editingKey = `${version?.id}:${phase?.id}:${editingSource?.id}:${proportionTool}`
  const draft = proportions?.key === editingKey ? proportions.draft : null
  const preview = (panel === 'parts' ? partAsset : panel === 'proportions' ? editingSource : assets.get(previewId)) ?? assets.get(outputs[0]?.asset_id) ?? assets.get(version?.reference_asset_id ?? '')
  const comparison = compareId === preview?.id ? undefined : assets.get(compareId)
  const inspection = preview?.id === partDisplay?.assetId ? partDisplay?.view : undefined
  const comparisonParts = comparison?.meta.character_parts as CharacterPart[] | undefined
  const compareInspection = inspection && comparisonParts ? { ...inspection, transforms: {}, focus: undefined } : undefined
  const projectAvatars = media.assets.filter(a => a.kind === 'model' && /\.vrm$/i.test(a.path) && a.id !== preview?.id && !data?.assets.some(known => known.id === a.id))
  const projectReferences = partStage ? media.assets.filter(a => a.kind === 'image' && a.id !== preview?.id && !data?.assets.some(known => known.id === a.id)) : []
  const synchronized = useMemo(() => new ModelViewerSync(), [version?.id, phase?.id, attempt?.id])
  const comparableModels = preview?.kind === 'model' && comparison?.kind === 'model'
  const viewerSync = linkedViews && comparableModels ? synchronized : undefined
  const referenceSide = view.view === 'right' || view.view === 'back' ? view.view : 'front'
  const proportionReference = assets.get(version?.stages.find(s => s.id === 'references')?.approval?.outputs.find(o => o.slot === `proportion_${referenceSide}`)?.asset_id ?? '')
  const overlay = panel === 'proportions' && draft?.overlay.enabled && proportionReference ? {
    url: proportionReference.url, opacity: draft.overlay.opacity, height_m: draft.overlay.height_m,
    horizontal: draft.overlay.horizontal[referenceSide], floor: draft.overlay.floor,
  } : undefined
  const missing = selectedMethod?.availability.agent?.missing ?? spec?.requires.filter(k => !data?.capabilities[k]) ?? []
  const workingAsset = assets.get(approved?.project_file?.asset_id ?? approved?.working_asset_id ?? '')
  const workingUrl = workingAsset?.url ?? result?.project_file?.url ?? result?.working_file?.url
  const projectTool = approved?.project_file?.tool ?? result?.project_file?.tool ?? 'blender'
  useEffect(() => { setChecks([]); setSelections({}); setPreviewId(''); setHandoff(''); setExternal(false); setFeedback('') }, [version?.id, phase?.id, attempt?.id])
  useEffect(() => { setCompareId(attempt?.comparison_asset_id ?? ''); setNotes(''); setMotion(undefined); setPartFeedback(''); setPartEvidenceId(undefined) }, [version?.id, phase?.id, attempt?.id, attempt?.comparison_asset_id])
  useEffect(() => { setPanel(modular && phase?.id === 'materials' ? 'parts' : 'review') }, [version?.id, phase?.id, modular])
  useEffect(() => { setMethodChoice('') }, [version?.id, phase?.id])
  useEffect(() => { reviewPanel.current?.scrollTo(0, 0); libraryPanel.current?.scrollTo(0, 0) }, [version?.id, phase?.id, attempt?.id])

  async function perform(key: string, work: (id: string) => Promise<CharacterWorkflowResponse>, after?: (value: CharacterWorkflowResponse) => void) {
    if (mutation.current) return
    mutation.current = true; setBusy(true); setError(''); setNotice('')
    const id = retryIds.current.get(key) ?? crypto.randomUUID()
    retryIds.current.set(key, id)
    try {
      const value = await work(id)
      retryIds.current.delete(key); receive(value)
      if (alive.current) after?.(value)
    } catch (e) {
      const statusCode = (e as { status?: number }).status
      if (statusCode && statusCode < 500) retryIds.current.delete(key)
      if (alive.current) setError(errMsg(e))
      try { receive(await api.characterWorkflow(media.pid, node.id)) } catch { /* Keep the actionable error. */ }
    } finally { mutation.current = false; if (alive.current) setBusy(false) }
  }

  const refreshWorkflow = () => { void api.characterWorkflow(media.pid, node.id).then(receive).catch(e => setError(errMsg(e))) }
  function change(action: 'start' | 'approve' | 'fork' | 'external' | 'edit-copy' | 'validate' | 'export', payload: { result?: CharacterExternalResult; edit_id?: string; intent?: 'edit'; feedback?: string; target_slots?: string[] } = {}) {
    if (!state || !version || !phase || (action === 'approve' && partDraft)) return
    const evidence_asset_id = action === 'start' && payload.intent === 'edit' && partStage ? partEvidenceId : undefined
    void perform(`${action}:${version.id}:${phase.id}:${payload.target_slots?.join(',') ?? ''}`, request_id => api.changeCharacterWorkflow(media.pid, node.id, action, {
      request_id, expected_revision: state.revision, version_id: version.id, stage: action === 'export' ? 'animation' : phase.id,
      ...(action === 'approve' ? { attempt_id: attempt!.id, checks, selections, notes } : action === 'validate' ? { attempt_id: attempt!.id }
        : action === 'external' ? { method: methodId, ...payload } : action === 'edit-copy' ? { tool: selectedTool } : action === 'export' ? {} : { feedback, ...(action === 'start' ? { method: methodId, evidence_asset_id } : {}), ...payload }),
    }), value => {
      if (action === 'approve') { setStageId(''); setAttemptId(''); setPanel('review'); setNotice('本阶段已确认并保存独立副本。下一阶段需要你点击开始。') }
      if (action === 'fork') { setVersionId(''); setStageId(''); setAttemptId(''); setNotice('新版本已建立，旧版本及其产物仍可查看。') }
      if (action === 'external') { setExternal(false); setAttemptId(''); setPanel(modular && phase.id === 'materials' ? 'parts' : 'review'); setNotice('产物已登记，请检查效果后确认。') }
      if (action === 'edit-copy') setNotice('独立编辑副本已保存，可在所选工具中打开并修改。')
      if (action === 'start') setAttemptId('')
      if (action === 'start' && payload.target_slots?.length) setNotice('局部返工已提交，其他槽位的产物已保留。')
      if (action === 'validate') setNotice('交付检查已完成，请查看检查结果与限制。')
      if (action === 'export') setNotice('游戏角色交付包已准备好，可以下载。')
      if (action === 'start' && payload.intent === 'edit') setPanel('agent')
      if (value.workflow?.versions.find(v => v.id === value.workflow?.active_version_id)?.final_asset_id && action === 'approve') setNotice('全部阶段已确认，可以将最终模型应用到画布。')
    })
  }
  function saveProportions(value: ProportionAdjustment) {
    if (!state || !version || !phase || !editingSource) return
    void perform(`proportions:${editingKey}:${JSON.stringify(value)}`, request_id => api.adjustCharacterProportions(media.pid, node.id, {
      request_id, expected_revision: state.revision, version_id: version.id, stage: phase.id, source_asset_id: editingSource.id, tool: proportionTool, ...value,
    }), response => {
      const saved = response.workflow?.versions.find(item => item.id === version.id)?.stages.find(item => item.id === phase.id)?.attempts.at(-1)
      if (saved?.status === 'blocked') { setError(saved.error || '比例保存失败，请检查当前产物。'); return }
      setAttemptId(''); setPreviewId(''); setPanel('review'); setNotice('已保存比例调整，请检查新模型与交付报告。')
    })
  }
  function saveParts(parts: CharacterPartChange[]) {
    if (!state || !version || !partAsset) return
    void perform(`parts:${version.id}:${partAsset.id}:${JSON.stringify(parts)}`, request_id => api.saveCharacterParts(media.pid, node.id, {
      request_id, expected_revision: state.revision, version_id: version.id, stage: 'materials', source_asset_id: partAsset.id, parts,
    }), () => { setAttemptId(''); setPreviewId(''); setPanel('parts'); setNotice('已另存装配尝试，可同尺度对比并重新检查。') })
  }
  async function preparePartRepair(part: CharacterPart, issue?: CharacterPartCheck['pairs'][number]) {
    if (!partAsset || mutation.current) return
    const context = partContext.current
    mutation.current = true
    setBusy(true); setError('')
    const inner = partRows?.find(row => row.id === issue?.inner)
    const detail = issue?.bounds ? `\n与 ${inner?.name ?? issue.inner} 相交的位置，采用 glTF 世界坐标（米）${JSON.stringify(issue.bounds)}。请先确认此处是否外露。` : ''
    let task = `从当前已保存的分件模型继续，仅调整 ${part.name}（${part.id}），锁定素体与其他部件。${detail}`
    let evidenceId: string | undefined
    try {
      if (partCapture.current) {
        const image = await partCapture.current()
        const evidence = await media.upload(new File([image], `部件检查-${part.id.replace(':', '-')}.png`, { type: 'image/png' }))
        evidenceId = evidence.id
        task += `\n当前机位截图 ${evidence.id}（${evidence.path}）。`
      }
    } catch (error) {
      if (alive.current && partContext.current === context) setError('截图保存失败，可继续填写修复要求。' + errMsg(error))
    } finally { mutation.current = false; if (alive.current) setBusy(false) }
    if (!alive.current || partContext.current !== context) return
    setPartEvidenceId(evidenceId); setPartFeedback(task); setFeedback(task); setMethodChoice('manual:blender'); setPanel('blender')
  }
  function repairImport(source_asset_id: string, clips: Partial<Record<'idle' | 'walk', number>>, tool?: CharacterTool) {
    if (!state || !version || !phase) return
    void perform(`repair:${version.id}:${phase.id}:${source_asset_id}:${JSON.stringify(clips)}`, request_id => api.repairCharacterImport(media.pid, node.id, {
      request_id, expected_revision: state.revision, version_id: version.id, stage: phase.id, source_asset_id, clips, ...(tool ? { tool } : {}),
    }), () => { setExternal(false); setAttemptId(''); setPreviewId(''); setPanel('review'); setNotice('已修复并另存为新尝试，原文件保留。请在预览中确认朝向与外观。') })
  }
  function restoreVersion(target: CharacterVersion) {
    if (!state) return
    void perform(`restore:${target.id}`, request_id => api.changeCharacterWorkflow(media.pid, node.id, 'restore', {
      request_id, expected_revision: state.revision, version_id: target.id, stage: target.stages.find(s => !s.approval)?.id ?? target.stages.at(-1)!.id,
    }), () => { setVersionId(''); setStageId(''); setAttemptId(''); setNotice(`已恢复${target.name}的制作状态，可在效果确认中检查和应用模型。`) })
  }
  function saveAvatar(meta: CharacterAvatarMeta, upgrade = false) {
    if (!state || !version || !phase) return
    void perform(`avatar:${version.id}`, request_id => api.characterAvatarSettings(media.pid, node.id, {
      request_id, expected_revision: state.revision, version_id: version.id, stage: phase.id, avatar_meta: meta, upgrade,
    }), () => { if (upgrade) { setVersionId(''); setStageId('avatar'); setAttemptId('') }; setNotice(upgrade ? '已保留原版并建立 VRM 制作版本。' : '模型信息与使用条件已保存。') })
  }
  async function copyHandoff() {
    if (!version || !spec) return
    setError('')
    try {
      const value = await api.characterHandoff(media.pid, node.id, version.id, spec.id, methodId)
      if (feedback.trim()) value.prompt += '\n\n用户本次修改意见：\n' + feedback.trim()
      setHandoff(value.prompt)
      try { await navigator.clipboard.writeText(value.prompt); setNotice('阶段说明已复制，请粘贴到外部 Agent 聊天。') }
      catch { setNotice('说明已展开，可选中文字后复制。') }
    } catch (e) { setError(errMsg(e)) }
  }
  async function applyModel(assetId: string, label: string) {
    if (busy) return
    setBusy(true); setError('')
    try {
      media.set(node.id, { asset_id: assetId, candidates: [...new Set([assetId, ...node.data.candidates])].slice(0, 40) })
      await media.flush(); setNotice(`${label}已保存到画布。`)
    } catch (e) { setError('模型已选中，但画布尚未保存：' + errMsg(e)) }
    finally { setBusy(false) }
  }

  return <div className="character-workflow">
    {error && <div className="cw-alert error" role="alert">{error}</div>}
    {notice && <div className="cw-alert" role="status">{notice}</div>}
    {!data ? <div className="cw-loading"><LoaderCircle className="spin" />正在读取角色工作流…</div> : !state ? <CharacterSetup node={node} data={data} busy={busy} startFromModel={startFromModel} create={form => void perform(`create:${JSON.stringify(form)}`, async request_id => {
      const saved = await media.flush()
      return api.createCharacterWorkflow(media.pid, node.id, { ...form, request_id, expected_canvas_revision: saved.revision })
    })} /> : version && phase && spec ? <>
      <header className="cw-header"><div><span className="cw-eyebrow">CHARACTER PIPELINE</span><strong>{version.brief}</strong></div>
        <label>制作版本<select aria-label="角色制作版本" value={version.id} onChange={e => { setVersionId(e.target.value); setStageId(''); setAttemptId('') }}>{state.versions.map(v => <option value={v.id} key={v.id}>{v.name}{v.id === state.active_version_id ? ' · 当前' : ' · 历史'}{v.final_asset_id ? ' · 已交付' : ''}</option>)}</select></label>
        <span className="cw-progress">{version.stages.filter(s => s.approval).length}<small> / {version.stages.length} 已确认</small></span></header>
      <nav className="cw-stages" data-vrm={version.delivery === 'vrm'} data-parts={modular} aria-label="角色制作阶段">{version.stages.map((s, i) => <button key={s.id} aria-current={s.id === phase.id ? 'step' : undefined} data-status={phaseStatus(version, s)} onClick={() => { setStageId(s.id); setAttemptId('') }}><i>{s.approval ? <Check size={15} /> : String(i + 1).padStart(2, '0')}</i><span>{(modular && s.id === 'materials' ? data.parts_stage : undefined)?.short ?? data.stages.find(spec => spec.id === s.id)?.short}<small>{phaseLabels[phaseStatus(version, s)]}</small></span></button>)}</nav>
      <div className="cw-execution-strip" role="status"><span><i data-running={status === 'running'} />{spec.title} · {agent.progress || phaseLabels[status]}</span>{agent.error && <small>任务动态暂时不可用</small>}{attempt?.run_id && <button onClick={() => setPanel('agent')}>查看执行与授权</button>}</div>
      <div className="cw-layout">
        <aside className="cw-library" ref={libraryPanel}><h3>阶段产物 <span>{outputs.length}</span></h3>
          {phase.attempts.length > 0 && <select aria-label="阶段尝试记录" value={attempt?.id ?? ''} onChange={e => setAttemptId(e.target.value)}>{phase.attempts.map((a, i) => <option key={a.id} value={a.id}>第 {i + 1} 次 · {a.source === 'parts' ? '分件装配' : a.source === 'assembly' ? '头身拼装' : a.source === 'repair' ? '导入修复' : a.source === 'motion_bake' ? '动作保存' : a.source === 'proportions' ? '比例编辑' : a.source === 'blender' ? 'Blender 编辑' : a.source === 'external' ? '外部导入' : a.intent === 'edit' ? 'Agent 编辑' : a.target_slots?.length ? '局部返工' : '内置 Agent'} · {phaseLabels[a.status]}</option>)}</select>}
          {!outputs.length && <p className="cw-muted">{status === 'locked' ? '确认前面的阶段后，再开始这里的制作。' : '开始制作后，实际生成的图片和模型会出现在这里。'}</p>}
          {spec.slots.map(slot => { const items = outputs.filter(o => o.slot === slot.id); return items.length > 0 && <section key={slot.id} className="cw-slot"><h4>{slot.label}{slot.select && !approved && <small>需选定一个</small>}</h4><div className="cw-artifacts">{items.map((o, i) => {
            const a = assets.get(o.asset_id); if (!a) return null
            const chosen = selections[slot.id] === a.id || !!approved
            return <div key={a.id} className={`cw-artifact${preview?.id === a.id ? ' previewing' : ''}`}><button className="cw-preview-button" aria-label={`预览 ${slot.label} ${i + 1}`} onClick={() => setPreviewId(a.id)}>{a.kind === 'image' || a.preview_url ? <ResourceImage src={a.kind === 'image' ? a.url : a.preview_url!} alt={slot.label} loading="lazy" /> : <Box size={27} />}<span>{a.kind === 'model' ? `模型 ${i + 1}` : slot.label}</span></button>
              {slot.select && !approved && actionable && <button className="cw-select-candidate" aria-pressed={chosen} onClick={() => setSelections(s => ({ ...s, [slot.id]: a.id }))}>{chosen ? '已选定' : '选用此候选'}</button>}
              <ResourceLink href={a.url} download={a.path.split('/').pop()}>下载</ResourceLink></div>
          })}</div>{['references', 'candidates'].includes(phase.id) && <button className="cw-repair-slot" disabled={busy || pending || !isLatest || (actionable && missing.length > 0)} onClick={() => change(actionable ? 'start' : 'fork', { target_slots: [slot.id] })}>{actionable ? '只重做' : '建立分支重做'}{slot.label}</button>}</section> })}
          <div className="cw-source">{version.reference_asset_id && assets.has(version.reference_asset_id) && <><h4>原始参考</h4><button onClick={() => { setPreviewId(version.reference_asset_id!); if (panel === 'parts') setPanel('review') }}><ResourceImage src={assets.get(version.reference_asset_id)!.url} alt="原始角色参考" /></button></>}<p>{modular ? `导入分件 · 目标身高 ${version.height_m} m` : `${version.provider} · 每部位 ${version.candidate_count} 个候选 · ${version.height_m} m`}</p></div>
          {preview?.kind === 'model' && /\.vrm$/i.test(preview.path) && <VrmMotionLibrary key={preview.id} model={preview} value={motion} change={setMotion}
            clips={modelInfo?.sourceAnimations ?? []} working={outputs.some(output => output.asset_id === preview.id) ? workingAsset ? { assetId: workingAsset.id } : result?.working_file ? { path: result.working_file.path } : undefined : undefined}
            workflow={phase?.id === 'avatar' && outputs.some(output => output.asset_id === preview.id) ? { node_id: node.id, version_id: version.id, expected_revision: state!.revision, attempt_id: attempt?.id } : undefined}
            onBake={job => {
              if (job.workflow) {
                setVersionId(motionBakeRunning(job) ? version.id : job.workflow.version_id)
                if (!motionBakeRunning(job)) { setStageId('avatar'); setAttemptId(''); setPanel('review') }
                refreshWorkflow()
              }
            }} />}
        </aside>
        <main className="cw-preview"><div className="cw-preview-title"><span>{preview?.name ?? '产物预览'}</span>{preview?.kind === 'model' && <button aria-pressed={view.wireframe} onClick={() => setView(v => ({ ...v, wireframe: !v.wireframe }))}>线框</button>}</div>
          <label className="cw-compare-controls">效果对比<select aria-label="效果对比基准" value={comparison?.id ?? ''} onChange={e => setCompareId(e.target.value)}><option value="">只看当前产物</option><optgroup label="工作流产物">{data.assets.filter(a => ['image', 'model'].includes(a.kind) && a.id !== preview?.id).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>{projectReferences.length > 0 && <optgroup label="项目参考图">{projectReferences.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>}{projectAvatars.length > 0 && <optgroup label="项目中的 VRM 角色">{projectAvatars.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>}</select></label>
          {comparableModels && <label className="cw-linked-views"><input type="checkbox" checked={linkedViews} onChange={e => setLinkedViews(e.target.checked)} />同尺度、同步视角与动作</label>}
          {(preview?.kind === 'model' || comparison?.kind === 'model') && <div className="cw-views">{(['perspective', 'front', 'right', 'back', 'top'] as const).map((v, i) => <button key={v} aria-pressed={view.view === v} onClick={() => { setView(s => ({ ...s, view: v })); setViewReset(value => value + 1) }}>{['透视', '正面', '右侧', '背面', '顶部'][i]}</button>)}</div>}
          <div className={`cw-preview-panes${comparison ? ' comparing' : ''}`}><div className="cw-preview-pane">
          {comparison && <span className="cw-comparison-label">当前 · {preview?.name ?? '阶段产物'}</span>}
          {preview?.kind === 'model' ? <Suspense fallback={<div className="cw-loading">加载 3D 视图…</div>}><ModelViewer key={preview.id} url={preview.url} settings={view} resetView={viewReset} interactive sync={viewerSync} onInfo={setModelInfo} portableEdit={panel === 'proportions' && proportionTool === 'web'} edit={panel === 'proportions' ? draft?.adjustment : undefined} reference={overlay} motion={motion}
            parts={preview.id === partAsset?.id ? partRows : undefined} inspection={inspection} preserveOrigin={preview.id === partAsset?.id} capture={preview.id === partAsset?.id ? partCapture : undefined}
            onMotionClip={index => setMotion(value => value && value.clipIndex !== index ? { ...value, clipIndex: index } : value)} /></Suspense>
            : preview?.kind === 'image' ? <ResourceImage className="cw-image-preview" src={preview.url} alt={preview.name} /> : <div className="cw-loading"><Box size={64} /><p>等待本阶段的实际产物</p></div>}
          </div>{comparison && <div className="cw-preview-pane cw-comparison"><span className="cw-comparison-label">对比 · {comparison.name}</span>{comparison.kind === 'model' ? <Suspense fallback={<div className="cw-loading">加载对比模型…</div>}><ModelViewer key={comparison.id} url={comparison.url} settings={view} resetView={viewReset} interactive sync={viewerSync} motion={motion} parts={comparisonParts} inspection={compareInspection} preserveOrigin={!!partAsset} /></Suspense> : <ResourceImage className="cw-image-preview" src={comparison.url} alt={comparison.name} />}</div>}</div>
          <div className="cw-preview-caption">{preview?.kind === 'model' ? '左键旋转 · 右键平移 · 滚轮缩放' : '逐张检查造型、配色与比例'}<span>浏览产物后，请单独确认选择</span></div>
        </main>
        <aside className="cw-review" ref={reviewPanel}><div className="cw-phase-title"><span>{phaseLabels[status]}</span><h2>{spec.title}</h2><p>{spec.description}</p></div>
          <div className="cw-panel-tabs" data-parts={!!partRows?.length} role="tablist" aria-label="角色工作台工具">{([['parts', '部件'], ['review', '效果确认'], ['agent', 'Agent'], ['blender', '工具'], ['versions', '版本']] as const).filter(([key]) => key !== 'parts' || partRows?.length).map(([key, title]) => <button role="tab" aria-selected={panel === key} key={key} onClick={() => setPanel(key)}>{title}{key === 'agent' && status === 'paused' && <i />}</button>)}</div>
          {partAsset && !!partRows?.length && <div hidden={panel !== 'parts'}><CharacterPartsPanel key={partAsset.id} assetId={partAsset.id} parts={partRows} active={panel === 'parts'} editable={!!actionable && !pending && !approved} busy={busy}
            blender={!!data.capabilities.blender} inspect={setPartDisplay} draftChanged={setPartDraftId} save={saveParts} check={() => api.checkCharacterParts(media.pid, node.id, version.id, partAsset.id)} repair={preparePartRepair} /></div>}
          {phase.id === 'proportions' && editingSource && <button className="cw-open-proportions" aria-pressed={panel === 'proportions'} onClick={() => { setPanel(panel === 'proportions' ? 'review' : 'proportions'); setView(v => ({ ...v, view: 'front' })) }}>可视化调整比例</button>}
          {panel === 'proportions' && editingSource && <CharacterProportions key={editingKey} tool={proportionTool} height={version.height_m} view={view.view} info={modelInfo} disabled={!actionable || pending || !!approved} busy={busy} changed={draft => setProportions({ key: editingKey, draft })} save={saveProportions} />}
          {panel === 'agent' && <><CharacterAgentPanel key={attempt?.id ?? 'empty'} snapshot={agent} editable={!!active && isLatest && !approved} changed={refreshWorkflow} />{attempt?.run_id && <button className="cw-full-task" onClick={() => { close(); media.openTasks(attempt.run_id!) }}>在项目中打开完整任务</button>}</>}
          {panel === 'blender' && <CharacterToolPanel key={version.id + phase.id + selectedTool} tool={selectedTool} exportNotes={selectedMethod?.export_notes} nodeId={node.id} versionId={version.id} phase={phase} editable={!!actionable} pending={pending} busy={busy} changed={refreshWorkflow} prepare={() => change('edit-copy')} edit={feedback => change('start', { intent: 'edit', feedback })} submit={(result, edit_id) => change('external', { result, edit_id })} repair={(assetId, clips) => repairImport(assetId, clips, selectedTool)} partFeedback={partFeedback} modular={!!partAsset} />}
          {panel === 'versions' && <CharacterVersions state={state} viewing={version.id} disabled={busy} view={id => { setVersionId(id); setStageId(''); setAttemptId('') }} restore={restoreVersion} />}
          {panel === 'review' && <div className="cw-review-content">
          {phase.id === 'materials' && !modular && selectedTool === 'web' && methodMode === 'manual' && actionable && !approved && <CharacterAssembly key={version.id + (attempt?.id ?? '')} busy={busy || pending}
            saved={attempt?.source === 'assembly' ? data.assets.find(asset => asset.id === result?.outputs[0]?.asset_id)?.meta.adjustment : undefined} save={(head_fraction, offset) => {
            void perform(`assemble:${version.id}:${head_fraction}:${offset.join(',')}`, request_id => api.assembleCharacter(media.pid, node.id, {
              request_id, expected_revision: state.revision, version_id: version.id, stage: phase.id, head_fraction, offset,
            }), () => { setAttemptId(''); setPreviewId(''); setNotice('拼装模型已生成，请检查头颈接缝与贴图。') })
          }} />}
          {!active && <p className="cw-muted">正在查看历史版本。可以从已具备前置产物的阶段建立新版本。</p>}
          {phase.id === 'avatar' && <CharacterAvatarSettings key={version.id} value={version.avatar_meta} disabled={busy || !active || phase.attempts.length > 0} submit={meta => saveAvatar(meta)} />}
          {result?.avatar_report && <section className="cw-avatar-report"><h3>文件结构检查</h3><p>{result.avatar_report.humanoid_bones} 个人形骨骼 · {result.avatar_report.mtoon_materials} 个 MToon 材质 · {result.avatar_report.spring_chains} 条摆动链 · {result.avatar_report.colliders} 个碰撞体</p><p>表情：{result.avatar_report.expressions.join('、')}</p><p className="cw-muted">请在预览中实际开关物理、轻推模型并测试表情后确认效果。</p></section>}
          {result && <section className="cw-result"><h3>制作记录</h3><p>{result.summary}</p><p className="cw-muted">来源工具：{toolLabels[attempt?.tool ?? result.tool ?? (result.working_file ? 'blender' : 'other')]}</p>{result.limitations.length > 0 && <ul>{result.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>}{workingUrl && <ResourceLink href={workingUrl} download={workingAsset?.path.split('/').pop() ?? result.project_file?.path.split('/').pop() ?? 'character.blend'}>下载 {projectTool === 'blender' ? 'Blender' : projectTool} 工程</ResourceLink>}{result.evidence_urls.map((url, i) => <ResourceLink key={url} href={url} target="_blank">评审证据 {i + 1}</ResourceLink>)}</section>}
          {attempt?.error && <p className="cw-error">{attempt.error}</p>}
          {pending && <p className="cw-muted">{attempt?.source === 'motion_bake' ? '正在本机保存动作并重新打开文件检查，完成后进入效果确认。' : status === 'paused' ? '任务等待授权或恢复，请在 Agent 面板处理。' : status === 'prepared' ? '已保存提交记录，可以继续提交同一个任务。' : 'Agent 正在制作，可在 Agent 面板查看动态和补充指令。'}</p>}
          {attempt?.run_id && <button className="cw-task-link" onClick={() => setPanel('agent')}>查看 Agent 任务与授权</button>}
          {result && ['materials', 'proportions', 'rigging', 'animation', 'avatar'].includes(phase.id) && <CharacterValidation report={approved?.validation ?? attempt?.validation} busy={busy} enabled={!!actionable && !approved && status === 'review'} final={phase === version.stages.at(-1)} validate={() => change('validate')}
            repair={(version.route ?? 'refined') !== 'refined' && result.outputs.length === 1 ? clips => repairImport(result.outputs[0].asset_id, clips) : undefined} />}
          {(result || approved) && <section className="cw-checks"><h3>人工验收</h3>{(approved?.checks ?? spec.checks).map(check => <label key={check}><input type="checkbox" checked={approved ? true : checks.includes(check)} disabled={!!approved || !actionable || busy || status !== 'review'} onChange={e => setChecks(v => e.target.checked ? [...v, check] : v.filter(c => c !== check))} /><span>{check}</span></label>)}
            <label className="cw-review-notes">效果确认意见<textarea aria-label="效果确认意见" rows={2} maxLength={2000} value={approved?.notes ?? notes} disabled={!!approved || !actionable || busy} onChange={e => setNotes(e.target.value)} placeholder="记录本次确认的效果，以及可接受的限制" /></label>
            {partDraft && <p className="cw-muted" role="status">请在「部件」中另存或丢弃装配草稿后再确认。</p>}
            {actionable && !approved && <button className="cw-primary" disabled={busy || partDraft || !canApprove(spec, phase, checks, selections, phase === version.stages.at(-1))} onClick={() => change('approve')}><Check size={15} />{phase === version.stages.at(-1) ? '确认最终交付' : '确认并解锁下一阶段'}</button>}</section>}
          {actionable && !['running', 'paused'].includes(status) && <section className="cw-actions"><label>制作要求 / 返工意见<textarea aria-label="阶段制作反馈" value={feedback} onChange={e => setFeedback(e.target.value)} placeholder="说明需要保留或修改的具体细节" maxLength={2000} rows={3} /></label>
            {methods.length > 0 && <label>这一步怎么做<select aria-label="阶段做法" value={methodChoice || `${defaultMode}:${defaultMethod}`} disabled={busy || pending} onChange={e => { setMethodChoice(e.target.value); setHandoff(''); setExternal(false) }}>
              {(['agent', 'manual', 'external'] as const).map(mode => <optgroup key={mode} label={mode === 'agent' ? '内置 Agent' : mode === 'manual' ? '我自己做' : '交给外部 Agent'}>{methods.filter(m => m.modes.includes(mode)).map(m => <option key={m.id} value={`${mode}:${m.id}`}>{m.label}{!m.availability[mode]?.available ? ` · 缺少 ${m.availability[mode]?.missing.map(k => capabilityLabels[k as keyof CharacterCapabilities] ?? k).join('、')}` : ''}</option>)}</optgroup>)}
            </select></label>}
            {phase.repair_targets?.length ? <p className="cw-muted">本分支仅重做：{spec.slots.filter(s => phase.repair_targets!.includes(s.id)).map(s => s.label).join('、')}。其余产物继续保留。</p> : null}
            {methodMode === 'agent' && missing.length > 0 && <p className="cw-muted">内置执行尚需配置：{missing.map(k => capabilityLabels[k as keyof CharacterCapabilities] ?? k).join('、')}。可在设置和扩展中完成。</p>}
            {methodMode === 'agent' && <button className="cw-primary" disabled={busy || missing.length > 0 || !selectedMethod?.modes.includes('agent') || (phase.id === 'avatar' && !version.avatar_meta)} onClick={() => change('start')}><Play size={14} />{status === 'prepared' ? '继续提交任务' : phase.attempts.length ? '按反馈重做本阶段' : '让 Agent 制作本阶段'}</button>}
            {methodMode === 'manual' && <button disabled={busy || pending} onClick={() => setPanel('blender')}>打开工具与文件面板</button>}
            <button disabled={busy || pending} onClick={() => void copyHandoff()}><Copy size={14} />复制外部 Agent 任务</button>
            <button disabled={busy || pending} onClick={() => setExternal(v => !v)}><Upload size={14} />登记外部完成的产物</button>
            {handoff && <label>外部交接说明<textarea readOnly value={handoff} rows={7} onFocus={e => e.target.select()} /></label>}
            {external && <ExternalResults key={phase.id + selectedTool} tool={selectedTool} route={version.route ?? 'refined'} nodeId={node.id} versionId={version.id} repair={(assetId, clips) => repairImport(assetId, clips, selectedTool)} spec={phase.repair_targets?.length ? { ...spec, slots: spec.slots.filter(s => phase.repair_targets!.includes(s.id)) } : spec} count={version.candidate_count} busy={busy} submit={result => change('external', { result })} />}
          </section>}
          {version.stages.slice(0, version.stages.indexOf(phase)).every(s => s.approval) && <section className="cw-fork"><p>从这里返工，会建立新版本并重新制作后续阶段。</p>{!actionable && <label>新版本返工意见<textarea value={feedback} onChange={e => setFeedback(e.target.value)} maxLength={2000} rows={2} /></label>}<button disabled={busy || state.versions.find(v => v.id === state.active_version_id)?.stages.some(s => s.attempts.some(a => ['prepared', 'running', 'paused'].includes(a.status)))} onClick={() => change('fork')}><GitBranch size={14} />从此阶段建立新版本</button></section>}
          {active && version.final_asset_id && version.delivery !== 'vrm' && <CharacterAvatarSettings upgrade disabled={busy || pending} submit={meta => saveAvatar(meta, true)} />}
          {partAsset && approved && !version.final_asset_id && <button className="cw-primary cw-apply" disabled={busy} onClick={() => void applyModel(approved.outputs[0].asset_id, '已确认装配')}>将已确认装配应用到画布</button>}
          {version.final_asset_id && <button className="cw-primary cw-apply" disabled={busy} onClick={() => void applyModel(version.final_asset_id!, `${version.name}的最终模型`)}>将{version.name}最终模型应用到画布</button>}
          {phase.id === 'animation' && approved && <CharacterRenderSequence key={version.id} version={version} model={assets.get(approved.outputs[0]?.asset_id)} editable={!!active} busy={busy} submit={(payload, saved) =>
            perform(`render:${version.id}:${JSON.stringify(payload)}`, request_id => api.returnCharacterFrames(media.pid, node.id, {
              ...payload, request_id, expected_revision: state.revision, version_id: version.id, stage: 'animation',
            }), () => { saved(); setNotice('精灵图已登记。重新准备游戏角色交付包即可包含图集和帧清单。') })} />}
          {version.final_asset_id && version.delivery !== 'vrm' && <section className="cw-delivery-package"><button disabled={busy} onClick={() => change('export')}>准备游戏角色交付包</button>{version.delivery_package && <ResourceLink href={version.delivery_package.url} download="character-delivery.zip">下载模型、工程与检查报告</ResourceLink>}</section>}
          </div>}
        </aside>
      </div>
    </> : null}
  </div>
}

type SetupForm = Omit<CharacterCreate, 'request_id' | 'expected_canvas_revision'>
function CharacterSetup({ node, data, startFromModel, busy, create }: { node: Props['node']; data: CharacterWorkflowResponse; startFromModel?: boolean; busy: boolean; create: (form: SetupForm) => void }) {
  const media = useMedia()!
  const linked = media.doc.edges.filter(e => e.to === node.id).map(e => media.doc.nodes.find(n => n.id === e.from)).find(n => n?.type === 'image')
  const models = media.assets.filter(asset => asset.kind === 'model' && /\.glb$/i.test(asset.path))
  const [fromModel, setFromModel] = useState(!!startFromModel)
  const [modelId, setModelId] = useState(models.find(asset => asset.id === node.data.asset_id)?.id ?? '')
  const [form, setForm] = useState<SetupForm>({ reference_asset_id: node.data.reference_asset_id || linked?.data.asset_id || null, brief: node.data.prompt || (startFromModel ? node.name : ''), provider: node.data.provider === 'parametric' ? '' : node.data.provider, candidate_count: 2, height_m: 1.7, delivery: 'glb', route: 'refined' })
  const [uploading, setUploading] = useState(false), [error, setError] = useState('')
  const stages = data.stages.filter(s => (form.delivery === 'vrm' || s.id !== 'avatar') && (!fromModel || (s.id !== 'references' && s.id !== 'candidates')))
    .map(s => fromModel && s.id === 'materials' ? data.parts_stage ?? s : s)
  async function upload(file: File | undefined, model: boolean) {
    if (!file) return
    setUploading(true); setError('')
    try {
      const asset = await media.upload(file)
      if (model) setModelId(asset.id)
      else setForm(value => ({ ...value, reference_asset_id: asset.id }))
    } catch (error) { setError(errMsg(error)) }
    finally { setUploading(false) }
  }
  return <div className="cw-setup"><div className="cw-setup-intro"><h2>{fromModel ? '整理分件角色' : '建立角色工作流'}</h2><p>{fromModel ? '从包含独立网格的静态 GLB 开始，直接检查部件与纹理。' : '选择内置 Agent、自己制作或外部协作。每个阶段先查看产物，再确认继续。'}</p><div className="cw-setup-stages">{stages.map((s, i) => <span key={s.id}><i>{String(i + 1).padStart(2, '0')}</i>{s.short}</span>)}</div>{!fromModel && <p className="cw-muted">{form.route === 'refined' ? '精修路线保留 Blender 工程与深检查，可使用内置 Agent 或外部工具往返。' : '快速和自由路线按图片、GLB / VRM 验收，工程文件可选。可以在外部工具制作后逐阶段导回。'}</p>}<div className="cw-capabilities">{Object.entries(data.capabilities).filter(([key]) => !fromModel || key === 'blender' || key === 'blender_live').map(([key, value]) => <span key={key} data-ready={value}><i />{capabilityLabels[key as keyof CharacterCapabilities]}{value ? '已配置' : '未配置'}</span>)}</div></div>
    <form className="cw-setup-form" onSubmit={e => { e.preventDefault(); create(fromModel ? { ...form, route: 'free', source_model_id: modelId } : form) }}>
      <label>制作起点<select aria-label="角色制作起点" value={fromModel ? 'model' : 'reference'} disabled={busy || uploading} onChange={e => {
        const model = e.target.value === 'model'; setFromModel(model)
        if (model) setForm(value => ({ ...value, brief: value.brief || node.name }))
      }}><option value="reference">从参考图制作</option><option value="model">从已有分件 GLB 开始</option></select></label>
      {fromModel && <><label>分件模型<select required aria-label="分件 GLB" value={modelId} onChange={e => setModelId(e.target.value)}><option value="">选择项目中的 GLB</option>{models.map(asset => <option key={asset.id} value={asset.id}>{asset.name}</option>)}</select></label>
        <label className="cw-upload">上传分件 GLB<input aria-label="上传分件 GLB" type="file" accept=".glb" disabled={uploading || busy} onChange={e => { void upload(e.target.files?.[0], true); e.target.value = '' }} /></label>
        <CharacterLocalImport disabled={busy || uploading} busyChanged={setUploading} imported={asset => {
          if (/\.glb$/i.test(asset.path)) { setModelId(asset.id); setError('') }
          else setError('请选择分件 GLB')
        }} /></>}
      <label>{fromModel ? '角色参考图（可选）' : '角色参考图'}<select required={!fromModel} aria-label="角色工作流参考图" value={form.reference_asset_id ?? ''} onChange={e => setForm(v => ({ ...v, reference_asset_id: e.target.value || null }))}><option value="">选择项目中的图片</option>{media.assets.filter(a => a.kind === 'image').map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      <label className="cw-upload">{uploading ? '正在上传…' : '上传参考图'}<input type="file" accept="image/png,image/jpeg,image/webp,image/gif" disabled={uploading || busy} onChange={e => { void upload(e.target.files?.[0], false); e.target.value = '' }} /></label>
      {media.assets.find(a => a.id === form.reference_asset_id) && <ResourceImage className="cw-setup-reference" src={media.assets.find(a => a.id === form.reference_asset_id)!.url} alt="工作流参考图" />}
      <label>角色设定与风格<textarea required minLength={2} maxLength={3000} rows={3} aria-label="角色设定与风格" value={form.brief} onChange={e => setForm(v => ({ ...v, brief: e.target.value }))} placeholder="例如：保留参考图的短发与外套，偏动画风格，用于第三人称游戏" /></label>
      {!fromModel && <><label>制作路线<select aria-label="角色制作路线" value={form.route} onChange={e => setForm(v => ({ ...v, route: e.target.value as CharacterRoute }))}><option value="refined">精修 · Blender 工程与深检查</option><option value="quick">快速 · 头身分别生成，工程可选</option><option value="free">自由 · 每阶段选择工具，工程可选</option></select></label>
        {form.route !== 'refined' && <p className="cw-muted">头、身分别选定后可在网页拼装，也可从其他工具导回 GLB。请在比例和动作阶段检查接缝。</p>}
        <label>3D 生成服务<select aria-label="角色生成服务" value={form.provider} onChange={e => setForm(v => ({ ...v, provider: e.target.value }))}><option value="">使用已配置服务</option><option value="tripo">Tripo</option><option value="meshy">Meshy</option><option value="hunyuan3d_local">本地混元 3D</option></select></label></>}
      <label>交付目标<select aria-label="角色交付目标" value={form.delivery} onChange={e => setForm(v => ({ ...v, delivery: e.target.value as SetupForm['delivery'] }))}><option value="glb">{form.route === 'refined' && !fromModel ? 'GLB + Blender' : 'GLB（工程可选）'}</option><option value="vrm">VRM + 表情与物理</option></select></label>
      <div className="cw-form-pair">{!fromModel && <label>每个部位候选数<input type="number" min={1} max={4} required value={form.candidate_count} onChange={e => setForm(v => ({ ...v, candidate_count: Number(e.target.value) }))} /></label>}<label>目标身高（米）<input type="number" min={0.2} max={5} step={0.01} required value={form.height_m} onChange={e => setForm(v => ({ ...v, height_m: Number(e.target.value) }))} /></label></div>
      {error && <p className="cw-error" role="alert">{error}</p>}<button className="cw-primary" disabled={busy || uploading || !(fromModel ? modelId : form.reference_asset_id) || form.brief.trim().length < 2} type="submit">{busy ? '正在建立…' : '建立角色工作流'}</button></form></div>
}

function ExternalResults({ spec, count, busy, submit, tool, route, nodeId, versionId, repair }: { spec: CharacterStageSpec; count: number; busy: boolean; tool: CharacterTool; route: CharacterRoute; submit: (result: CharacterExternalResult) => void
  nodeId: string; versionId: string; repair: (assetId: string, clips: Partial<Record<'idle' | 'walk', number>>) => void }) {
  const media = useMedia()!
  const [ids, setIds] = useState<Record<string, string>>({}), [summary, setSummary] = useState(''), [working, setWorking] = useState(''), [limitations, setLimitations] = useState(''), [error, setError] = useState(''), [uploading, setUploading] = useState(false)
  const entries = spec.slots.flatMap(s => Array.from({ length: s.select ? count : 1 }, (_, i) => ({ ...s, key: `${s.id}:${i}`, label: s.label + (s.select ? ` ${i + 1}` : '') })))
  const production = !['references', 'candidates'].includes(spec.id)
  const needsBlend = production && (route === 'refined' || tool === 'blender')
  return <form className="cw-external" onSubmit={e => { e.preventDefault(); submit({ outputs: entries.map(s => ({ slot: s.id, asset_id: ids[s.key] })), summary, tool,
    working_file: needsBlend ? working : '', project_file: !needsBlend && working.trim() ? { tool, path: working.trim() } : null,
    evidence_urls: [], limitations: limitations.split('\n').map(s => s.trim()).filter(Boolean) }) }}><h3>外部产物登记</h3><p>选择实际产物，或上传后登记。提交后仍需人工验收。</p>{entries.map(s => <div className="cw-import-row" key={s.key}><label>{s.label}<select required value={ids[s.key] ?? ''} onChange={e => setIds(v => ({ ...v, [s.key]: e.target.value }))}><option value="">选择{s.kind === 'image' ? '图片' : s.format === 'vrm' ? 'VRM' : 'GLB'}</option>{media.assets.filter(a => a.kind === s.kind).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label><label className="cw-upload">导入<input type="file" disabled={busy || uploading} accept={s.kind === 'image' ? 'image/png,image/jpeg,image/webp,image/gif' : s.format === 'vrm' ? '.vrm' : '.glb'} onChange={async e => { const file = e.target.files?.[0]; if (!file) return; setError(''); setUploading(true); try { const a = await media.upload(file); setIds(v => ({ ...v, [s.key]: a.id })) } catch (e) { setError(errMsg(e)) } finally { setUploading(false) } }} /></label>{s.kind === 'model' && <CharacterLocalImport disabled={busy || uploading} busyChanged={setUploading} imported={a => setIds(v => ({ ...v, [s.key]: a.id }))} />}
      {s.kind === 'model' && !needsBlend && repairStages.includes(spec.id) && ids[s.key] && <CharacterImportCheck nodeId={nodeId} versionId={versionId} stage={spec.id} assetId={ids[s.key]} tool={tool} busy={busy || uploading} repair={clips => repair(ids[s.key], clips)} />}</div>)}
    {production && <label>{needsBlend ? 'Blender 工程在 game 目录内的相对路径' : '工程在 game 目录内的相对路径（可选）'}<input required={needsBlend} placeholder={needsBlend ? 'character-studio/…/working.blend' : 'character-studio/…/project.zip'} value={working} onChange={e => setWorking(e.target.value)} /><small>{needsBlend ? '请保存未压缩的 .blend，登记时会校验文件头。' : '仅在同一工具内延续工程；换工具请从确认的 GLB 继续。'}</small></label>}
    <label>实际完成情况<textarea required minLength={2} maxLength={2000} value={summary} onChange={e => setSummary(e.target.value)} rows={2} /></label><label>未完成项或已知限制（每行一项）<textarea maxLength={500} value={limitations} onChange={e => setLimitations(e.target.value)} rows={2} /></label>{error && <p className="cw-error">{error}</p>}<button type="submit" disabled={busy || uploading || entries.some(s => !ids[s.key]) || summary.trim().length < 2 || (needsBlend && !working.trim())}>登记并进入验收</button></form>
}
