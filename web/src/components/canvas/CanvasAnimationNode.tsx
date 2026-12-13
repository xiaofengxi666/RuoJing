import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { newId } from '../../canvas'
import { errMsg } from '../../api'
import { inputActions, resolveReference } from '../../canvas-rules'
import { ModelViewerSync } from '../../model-viewer-state'
import type { Asset, CanvasAnimationCondition, CanvasAnimationState, CanvasFieldRef, CanvasNode, CanvasNodeData, CanvasTransition, VrmMotionReport } from '../../types'
import type { ModelInfo } from '../models/ModelViewer'
import { useResourceUrl } from '../shared/Resource'
import { InputPicker } from './CanvasInputNode'
import { useMedia } from './useCanvasMedia'

const ModelViewer = lazy(() => import('../models/ModelViewer'))
type Data = CanvasNodeData['animation']

function SpritePreview({ asset, columns, state }: { asset: Asset; columns: number; state: CanvasAnimationState }) {
  const { url, error } = useResourceUrl(asset.url)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [failure, setFailure] = useState('')
  useEffect(() => {
    const el = canvas.current, ctx = el?.getContext('2d')
    if (!url || !el || !ctx) return
    let frame = 0, active = true
    const img = new Image()
    setFailure('')
    img.onload = () => {
      if (!active) return
      const w = img.naturalWidth / columns, h = img.naturalHeight
      const scale = Math.min(1, 320 / w, 200 / h)
      el.width = Math.max(1, Math.round(w * scale)); el.height = Math.max(1, Math.round(h * scale))
      ctx.imageSmoothingEnabled = false
      const start = performance.now()
      function draw(now: number) {
        const index = state.first_frame + Math.floor((now - start) * state.fps / 1000) % state.frames
        ctx!.clearRect(0, 0, el!.width, el!.height)
        ctx!.drawImage(img, w * index, 0, w, h, 0, 0, el!.width, el!.height)
        if (state.frames > 1) frame = requestAnimationFrame(draw)
      }
      draw(start)
    }
    img.onerror = () => { if (active) setFailure('精灵图载入失败') }
    img.src = url
    return () => { active = false; cancelAnimationFrame(frame) }
  }, [url, columns, state])
  return <>{(error || failure) && <p role="alert">{error || failure}</p>}<canvas ref={canvas} aria-label={state.name + ' 精灵动画预览'} /></>
}

function ModelPreview({ asset, motion, state, onClips }: { asset: Asset; motion?: Asset; state: CanvasAnimationState; onClips: (clips: string[]) => void }) {
  const [sync] = useState(() => new ModelViewerSync())
  const [info, setInfo] = useState<ModelInfo | null>(null)
  const clipIndex = state.motion_clip_index ?? 0
  const clip = motion ? 'vrma:' + motion.id + ':' + clipIndex : state.clip || info?.sourceAnimations?.[0] || null
  useEffect(() => { onClips(info?.sourceAnimations ?? []) }, [info, onClips])
  useEffect(() => {
    const duration = info?.durations[info.animations.indexOf(clip ?? '')] ?? 0
    sync.setPlayback('canvas-animation', { clip, duration, playing: true, speed: 1, time: 0, started: performance.now() })
  }, [clip, info, sync])
  return <Suspense fallback={<p>正在载入模型…</p>}><ModelViewer url={asset.url} interactive sync={sync} onInfo={setInfo}
    motion={motion ? { id: motion.id, name: motion.name, url: motion.url, clipIndex, inPlace: true } : undefined} /></Suspense>
}

export default function AnimationNode({ node, set }: { node: Extract<CanvasNode, { type: 'animation' }>; set: (patch: Partial<Data>, key?: string) => void }) {
  const media = useMedia(), nodes = media?.doc.nodes ?? [], assets = media?.assets ?? []
  const sourceId = media?.doc.edges.find(e => e.to === node.id && e.kind !== 'dependency')?.from
  const source = nodes.find(n => n.id === sourceId)
  const asset = source && (source.type === 'image' || source.type === 'model3d') ? assets.find(a => a.id === source.data.asset_id) : undefined
  const { states, transitions, columns } = node.data
  const [selected, select] = useState(''), [preview, showPreview] = useState(false), [clips, setClips] = useState<string[]>([])
  const [uploadError, setUploadError] = useState(''), [uploading, setUploading] = useState(false)
  const [trigger, setTrigger] = useState<CanvasFieldRef | null>(null), [to, setTo] = useState('')
  const [triggerType, setTriggerType] = useState('input'), [condition, setCondition] = useState<CanvasAnimationCondition | null>(null)
  const state = states.find(s => s.id === selected) ?? states[0]
  const destination = states.find(s => s.id === to && s.id !== state?.id) ?? states.find(s => s.id !== state?.id)
  const outgoing = transitions.filter(t => t.from_state === state?.id)
  const actions = inputActions(nodes)
  const fields = nodes.flatMap(n => 'items' in n.data ? n.data.items.map(i => ({ key: n.id + '/' + i.id, ref: { node_id: n.id, item_id: i.id }, label: n.name + ' / ' + i.label, item: i })) : [])
  const field = fields.find(f => f.ref.node_id === condition?.field_ref.node_id && f.ref.item_id === condition?.field_ref.item_id)
  const nextTrigger = triggerType === 'input' ? trigger && { input_ref: trigger } : field && condition && { condition }
  const transition = state && destination && nextTrigger ? { ...nextTrigger, from_state: state.id, to_state: destination.id } : null
  const triggerKey = (t: CanvasTransition) => 'input_ref' in t ? JSON.stringify([t.input_ref.node_id, t.input_ref.item_id])
    : JSON.stringify([t.condition.field_ref.node_id, t.condition.field_ref.item_id, t.condition.operator, t.condition.value])
  const duplicate = transition && outgoing.some(t => triggerKey(t) === triggerKey(transition))
  const edit = (patch: Partial<CanvasAnimationState>) => set({ states: states.map(s => s.id === state.id ? { ...s, ...patch } : s) }, 'states')
  const motions = assets.filter(a => a.kind === 'file' && /\.vrma$/i.test(a.path))
  const motion = motions.find(a => a.id === state?.motion_asset_id)
  const isVrm = source?.type === 'model3d' && asset && /\.vrm$/i.test(asset.path)
  const motionClips = (motion?.meta.vrma as VrmMotionReport | undefined)?.clips ?? []
  async function importMotion(file: File) {
    if (!media || !state || uploading) return
    if (!/\.vrma$/i.test(file.name)) { setUploadError('请选择 .vrma 动作文件'); return }
    setUploading(true); setUploadError('')
    try {
      const result = await media.upload(file)
      const current = media.getDoc().nodes.find(n => n.id === node.id)
      if (current?.type === 'animation' && current.data.states.some(s => s.id === state.id && s.motion_asset_id === state.motion_asset_id)) {
        media.set(node.id, { states: current.data.states.map(s => s.id === state.id ? { ...s, motion_asset_id: result.id, motion_clip_index: undefined } : s) }, 'states')
      }
    } catch (error) { setUploadError(errMsg(error)) }
    finally { setUploading(false) }
  }
  return <div className="cv-rule-editor cv-runtime-editor">
    <p className="cv-hint">{source ? source.name + (asset ? ' · ' + asset.name : ' · 等待素材') : '请从模型或横向精灵图连入素材。'}</p>
    <label>编辑状态<select value={state?.id ?? ''} onChange={e => select(e.target.value)}>{!states.length && <option value="">尚未添加</option>}{states.map((s, i) => <option key={s.id} value={s.id}>{s.name}{i === 0 ? '（初始）' : ''}</option>)}</select></label>
    <button disabled={states.length >= 32} onClick={() => {
      const id = newId('st')
      set({ states: [...states, { id, name: states.length ? '状态 ' + (states.length + 1) : '待机', clip: '', motion_asset_id: null, first_frame: 0, frames: 1, fps: 12 }] }, 'states'); select(id)
    }}>添加动画状态</button>
    {state && <>
      <label>状态名称<input value={state.name} maxLength={60} onChange={e => edit({ name: e.target.value })} /></label>
      {states[0].id !== state.id && <button onClick={() => set({ states: [state, ...states.filter(s => s !== state)] }, 'states')}>设为初始状态</button>}
      {state.motion_asset_id && (!isVrm || !motion) && <p role="alert">当前素材无法播放此 VRMA。<button onClick={() => edit({ motion_asset_id: null, motion_clip_index: undefined })}>清除外接动作</button></p>}
      {source?.type === 'image' ? <>
        <label>图集列数<input type="number" min="1" max="256" value={columns} onChange={e => set({ columns: Math.max(1, Math.min(256, Math.trunc(Number(e.target.value)))) }, 'columns')} /></label>
        {([['first_frame', '首帧（从 0 起）', 0, 255], ['frames', '帧数', 1, 256], ['fps', '帧率', 1, 60]] as const).map(([k, label, min, max]) =>
          <label key={k}>{label}<input type="number" min={min} max={max} value={state[k]} onChange={e => edit({ [k]: Math.max(min, Math.min(max, Math.trunc(Number(e.target.value)))) })} /></label>)}
        {state.first_frame + state.frames > columns && <p role="alert">所选帧超过图集列数。</p>}
      </> : source?.type === 'model3d' && <>
        {isVrm && <>
          <label>VRMA 动作<select value={state.motion_asset_id ?? ''} onChange={e => edit({ motion_asset_id: e.target.value || null, motion_clip_index: undefined })}>
            <option value="">模型内置片段</option>{motions.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          {motionClips.length > 0 && <label>VRMA 片段<select value={state.motion_clip_index ?? 0} onChange={e => edit({ motion_clip_index: Number(e.target.value) || undefined })}>
            {motionClips.map(c => <option value={c.index} key={c.index}>{c.name}</option>)}</select></label>}
          <label>导入 VRMA<input type="file" accept=".vrma" disabled={uploading} onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void importMotion(file) }} /></label>
          {uploadError && <p role="alert">{uploadError}</p>}
        </>}
        {!state.motion_asset_id && <label>模型片段<input list={'clips-' + node.id} value={state.clip} maxLength={200} placeholder="默认使用第一个片段" onChange={e => edit({ clip: e.target.value })} />
          <datalist id={'clips-' + node.id}>{clips.map(c => <option key={c} value={c} />)}</datalist></label>}
      </>}
      {asset && <button aria-expanded={preview} onClick={() => showPreview(!preview)}>{preview ? '关闭动画预览' : '播放动画预览'}</button>}
      {preview && asset && (source?.type === 'image' ? <SpritePreview asset={asset} columns={columns} state={state} /> : <ModelPreview asset={asset} motion={isVrm ? motion : undefined} state={state} onClips={setClips} />)}
      <fieldset><legend>从「{state.name}」切换</legend>
        {outgoing.map(t => {
          const label = 'input_ref' in t ? actions.find(a => a.ref.node_id === t.input_ref.node_id && a.ref.item_id === t.input_ref.item_id)?.label ?? '缺失动作'
            : (resolveReference(nodes, t.condition.field_ref)?.label ?? '缺失属性') + ' ' + t.condition.operator + ' ' + t.condition.value
          return <div key={triggerKey(t)}><button title="预览此转换" onClick={() => { select(t.to_state); showPreview(true) }}>{label} → {states.find(s => s.id === t.to_state)?.name}</button>
            <button aria-label="移除转换" onClick={() => set({ transitions: transitions.filter(other => t !== other) }, 'transitions')}>×</button></div>
        })}
        <select aria-label="动画切换条件" value={triggerType} onChange={e => setTriggerType(e.target.value)}><option value="input">输入按下时</option><option value="field">属性改变并满足条件时</option></select>
        {triggerType === 'input' ? <InputPicker nodes={nodes} value={trigger} label="转换输入动作" change={setTrigger} /> : <>
          <select aria-label="动画条件属性" value={field?.key ?? ''} onChange={e => {
            const f = fields.find(f => f.key === e.target.value)
            setCondition(f ? { field_ref: f.ref, operator: '==', value: String(f.item.value) } : null)
          }}><option value="">选择属性</option>{fields.map(f => <option key={f.key} value={f.key}>{f.label}</option>)}</select>
          {field && condition && <><select aria-label="动画比较方式" value={condition.operator} onChange={e => setCondition({ ...condition, operator: e.target.value as CanvasAnimationCondition['operator'] })}>
            {(field.item.kind === 'number' ? ['==', '!=', '<', '<=', '>', '>='] : ['==', '!=']).map(op => <option key={op}>{op}</option>)}</select>
            {field.item.kind === 'boolean' ? <select aria-label="动画条件值" value={condition.value} onChange={e => setCondition({ ...condition, value: e.target.value })}><option>true</option><option>false</option></select>
              : <input aria-label="动画条件值" type={field.item.kind === 'number' ? 'number' : 'text'} maxLength={200} value={condition.value} onChange={e => setCondition({ ...condition, value: e.target.value })} />}</>}
        </>}
        <select aria-label="目标动画状态" value={destination?.id ?? ''} onChange={e => setTo(e.target.value)}>{states.filter(s => s.id !== state.id).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <button disabled={!transition || !!duplicate || transitions.length >= 100} onClick={() => transition && set({ transitions: [...transitions, transition] }, 'transitions')}>添加转换</button>
      </fieldset>
      <button onClick={() => set({ states: states.filter(s => s.id !== state.id), transitions: transitions.filter(t => t.from_state !== state.id && t.to_state !== state.id) }, 'states')}>移除当前状态</button>
    </>}
  </div>
}
