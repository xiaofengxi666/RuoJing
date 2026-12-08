import { useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Check, Copy, Eye, EyeOff, Layers, LoaderCircle, Plus, Sparkles, Trash2, Upload } from 'lucide-react'
import type { CanvasEffectData, CanvasModelPolicy, CanvasNode } from '../../types'
import {
  EFFECT_LAYER_TYPES, EFFECT_TEMPLATES, LAYER_NUMBER_LIMITS, MAX_EFFECT_LAYERS, newEffectComposition, newEffectLayer,
  readEffectComposition, resizeEffectDuration, updateEffectLayer, type EffectComposition, type EffectLayer, type EffectTemplate,
} from '../../effect-composition'
import { errMsg } from '../../api'
import { useMedia } from '../canvas/useCanvasMedia'

type EffectNode = Extract<CanvasNode, { type: 'effect' }>
type ProjectEditor = { composition: EffectComposition; change: (composition: EffectComposition, key?: string) => void }
const newLayerId = () => 'layer_' + crypto.randomUUID().replaceAll('-', '')

export default function EffectComposer({ node, mode, selected, select, change, busy, adopt, error }: {
  node: EffectNode; mode: 'ai' | 'manual'; selected: string; select: (id: string) => void
  change: ProjectEditor['change']; busy: boolean; adopt: () => void; error: (message: string) => void
}) {
  const media = useMedia()!, input = useRef<HTMLInputElement>(null)
  const [policy, setPolicy] = useState<CanvasModelPolicy>('balanced')
  const composition = node.data.composition, draft = node.data.ai_draft
  const patch = (value: Partial<CanvasEffectData>, key?: string) => media.set(node.id, value, key)
  const create = (template?: EffectTemplate) => {
    const next = template ? EFFECT_TEMPLATES[template].build() : newEffectComposition()
    change(next); select(next.layers[0].id)
  }
  async function importProject(file?: File) {
    if (!file) return
    try {
      if (file.size > 100_000) throw Error('特效工程 JSON 不能超过 100 KB')
      const raw = JSON.parse(await file.text()), value = readEffectComposition(raw.composition ?? raw)
      if (!value) throw Error('特效工程格式无效，或图层、粒子、时间超出范围')
      change(value); select(value.layers[0]?.id ?? '')
    } catch (e) { error(errMsg(e)) }
  }
  function add(type: EffectLayer['type']) {
    if (!composition) return
    const layer = newEffectLayer(type, newLayerId())
    layer.duration = Math.min(layer.duration, composition.duration)
    change({ ...composition, layers: [...composition.layers, layer] }); select(layer.id)
  }
  return <div className="efw-composer">
    {mode === 'ai' && <section className="efw-ai" aria-label="AI 特效制作">
      <h3><Sparkles size={15} />AI 制作特效</h3>
      <p>描述形状、颜色、动作和节奏，制作后可逐层编辑。</p>
      <textarea aria-label="工作台特效制作描述" rows={5} maxLength={2000} placeholder="例如：蓝紫色雷电蓄力 0.5 秒，三道弧光依次斩出，最后炸开金色火花，2 秒内消散" value={node.data.prompt ?? ''} onChange={e => patch({ prompt: e.target.value }, 'prompt')} />
      <label className="efw-property"><span>制作模型</span><select aria-label="特效制作模型档位" value={policy} disabled={busy} onChange={e => setPolicy(e.target.value as CanvasModelPolicy)}><option value="fast">快速</option><option value="balanced">均衡</option><option value="quality">精细</option></select></label>
      <button className="efw-create-ai" disabled={busy || (node.data.prompt?.trim().length ?? 0) < 2} onClick={() => void media.composeEffect(node.id, policy)}>{busy ? <LoaderCircle size={14} className="spin" /> : <Sparkles size={14} />}{busy ? '正在制作…' : composition ? '按描述改造当前特效' : '制作新特效'}</button>
      <small>使用设置中的语言模型，按模型用量计费。生成草稿后预览、采用。</small>
      {draft && <div className="efw-ai-draft" role="status"><strong>草稿已制作，正在预览</strong><p>{draft.summary}</p>{draft.prompt !== node.data.prompt?.trim() && <p>此草稿来自之前的描述。</p>}
        <button disabled={busy} onClick={adopt}><Check size={14} />采用并继续编辑</button><button disabled={busy} onClick={() => patch({ ai_draft: null })}>放弃草稿</button></div>}
    </section>}
    <div className="efw-project-actions"><button disabled={busy} onClick={() => create()}><Plus size={13} />新建特效</button><button disabled={busy} onClick={() => input.current?.click()}><Upload size={13} />导入工程</button>
      <input ref={input} type="file" accept=".json,application/json" hidden onChange={e => { void importProject(e.target.files?.[0]); e.target.value = '' }} /></div>
    <label className="efw-property efw-template"><span>从模板新建</span><select aria-label="从模板新建特效" disabled={busy} value="" onChange={e => { if (e.target.value) create(e.target.value as EffectTemplate) }}>
      <option value="">选择模板…</option>{Object.entries(EFFECT_TEMPLATES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}</select></label>
    {!composition ? <p className="efw-hint">新建特效后可自由添加图层、编排时间线；也可采用 AI 草稿继续编辑。当前预设保留在预览中。</p> : <>
      <fieldset className="efw-project-settings" disabled={busy}><legend>特效工程</legend>
        <label className="efw-usage"><span>名称</span><input aria-label="自制特效名称" maxLength={60} value={composition.name} onChange={e => change({ ...composition, name: e.target.value || '未命名特效' }, 'name')} /></label>
        <label className="efw-property"><span>画风</span><select aria-label="自制特效画风" value={composition.dimension === '3d' ? '3d' : composition.style === 'pixel' ? 'pixel' : '2d'} onChange={e => change({ ...composition, dimension: e.target.value === '3d' ? '3d' : '2d', style: e.target.value === 'pixel' ? 'pixel' : 'smooth' })}><option value="pixel">像素</option><option value="2d">平滑 2D</option><option value="3d">立体 3D</option></select></label>
        <label className="efw-property"><span>总时长（秒）</span><input type="number" aria-label="自制特效总时长" min={.5} max={6} step={.1} value={composition.duration} onChange={e => { if (Number.isFinite(e.target.valueAsNumber)) change(resizeEffectDuration(composition, e.target.valueAsNumber), 'duration') }} /></label>
        <label className="efw-property"><span>循环播放</span><input type="checkbox" aria-label="自制特效循环播放" checked={composition.loop} onChange={e => change({ ...composition, loop: e.target.checked })} /></label>
      </fieldset>
      <section className="efw-layers" aria-label="特效图层"><h3><Layers size={14} />图层 <small>{composition.layers.length} / {MAX_EFFECT_LAYERS}</small></h3>
        <p className="efw-hint">选择图层后在右侧编辑。列表从上到下依次叠加。</p>
        {composition.layers.map((layer, index) => <div className="efw-layer" key={layer.id} data-selected={selected === layer.id}>
          <button aria-label={`${layer.enabled ? '隐藏' : '显示'}图层${layer.name}`} disabled={busy} onClick={() => change(updateEffectLayer(composition, layer.id, { enabled: !layer.enabled }))}>{layer.enabled ? <Eye size={13} /> : <EyeOff size={13} />}</button>
          <button className="efw-layer-name" aria-pressed={selected === layer.id} onClick={() => select(layer.id)}><span style={{ background: layer.color }} /><strong>{layer.name}</strong><small>{EFFECT_LAYER_TYPES[layer.type]} · {layer.start.toFixed(1)}s</small></button>
          <button aria-label={`上移图层${layer.name}`} disabled={busy || index === 0} onClick={() => { const layers = [...composition.layers]; [layers[index - 1], layers[index]] = [layers[index], layers[index - 1]]; change({ ...composition, layers }) }}><ArrowUp size={12} /></button>
          <button aria-label={`下移图层${layer.name}`} disabled={busy || index === composition.layers.length - 1} onClick={() => { const layers = [...composition.layers]; [layers[index + 1], layers[index]] = [layers[index], layers[index + 1]]; change({ ...composition, layers }) }}><ArrowDown size={12} /></button>
        </div>)}
        <div className="efw-add-layers">{Object.entries(EFFECT_LAYER_TYPES).map(([key, label]) => <button key={key} aria-label={`添加${label}图层`} disabled={busy || composition.layers.length >= MAX_EFFECT_LAYERS} onClick={() => add(key as EffectLayer['type'])}><Plus size={12} />{label}</button>)}</div>
      </section>
    </>}
  </div>
}

export function EffectLayerProperties({ composition, change, selected, select, busy }: ProjectEditor & {
  selected: string; select: (id: string) => void; busy: boolean
}) {
  const layer = composition.layers.find(layer => layer.id === selected)
  if (!layer) return <p className="efw-select-layer">在左侧选择或添加图层，开始制作。</p>
  const update = (patch: Partial<EffectLayer>, key?: string) => change(updateEffectLayer(composition, layer.id, patch), key ? `${layer.id}.${key}` : undefined)
  function numeric(key: keyof typeof LAYER_NUMBER_LIMITS, label: string, step = 1) {
    const [min, max] = LAYER_NUMBER_LIMITS[key]
    return <label className="efw-property" key={key}><span>{label}</span><input type="number" aria-label={`图层${label}`} min={min} max={max} step={step} value={layer![key]} onChange={e => {
      if (Number.isFinite(e.target.valueAsNumber)) update({ [key]: Math.max(min, Math.min(max, key === 'count' ? Math.round(e.target.valueAsNumber) : e.target.valueAsNumber)) }, key)
    }} /></label>
  }
  return <fieldset className="efw-layer-properties" disabled={busy}><legend>{EFFECT_LAYER_TYPES[layer.type]}图层</legend>
    <label className="efw-usage"><span>图层名称</span><input aria-label="图层名称" maxLength={40} value={layer.name} onChange={e => update({ name: e.target.value || EFFECT_LAYER_TYPES[layer.type] }, 'name')} /></label>
    {numeric('start', '开始时间（秒）', .05)}{numeric('duration', '持续时间（秒）', .05)}
    <div className="efw-layer-colors"><label>起始颜色<input type="color" aria-label="图层起始颜色" value={layer.color} onChange={e => update({ color: e.target.value }, 'color')} /></label><label>结束颜色<input type="color" aria-label="图层结束颜色" value={layer.end_color} onChange={e => update({ end_color: e.target.value }, 'end_color')} /></label></div>
    {numeric('opacity', '不透明度', .05)}
    <label className="efw-property"><span>混合方式</span><select aria-label="图层混合方式" value={layer.blend} onChange={e => update({ blend: e.target.value as EffectLayer['blend'] })}><option value="add">叠加发光</option><option value="normal">普通透明</option></select></label>
    {numeric('x', '水平位置')}{numeric('y', '垂直位置')}{composition.dimension === '3d' && numeric('z', '深度位置')}
    {numeric('size', '开始大小')}{numeric('end_size', '结束大小')}
    {layer.type === 'particles' && <>{numeric('count', '粒子数量')}<label className="efw-property"><span>发射方式</span><select aria-label="图层发射方式" value={layer.emission} onChange={e => update({ emission: e.target.value as EffectLayer['emission'] })}><option value="burst">瞬间爆发</option><option value="continuous">连续发射</option></select></label>{numeric('speed', '初始速度')}{numeric('direction', '发射角度')}{numeric('spread', '发射范围')}{numeric('gravity', '重力')}</>}
    {layer.type === 'lightning' ? numeric('direction', '闪电方向') : layer.type !== 'particles' && numeric('rotation', '旋转速度')}
    <div className="efw-layer-actions"><button disabled={composition.layers.length >= MAX_EFFECT_LAYERS} onClick={() => { const copy = { ...layer, id: newLayerId(), name: `${layer.name.slice(0, 37)}副本` }; change({ ...composition, layers: [...composition.layers, copy] }); select(copy.id) }}><Copy size={12} />复制图层</button><button onClick={() => { const layers = composition.layers.filter(item => item.id !== layer.id); change({ ...composition, layers }); select(layers[0]?.id ?? '') }}><Trash2 size={12} />删除图层</button></div>
  </fieldset>
}

export function EffectTimeline({ composition, change, selected, select, time, seek, disabled }: ProjectEditor & {
  selected: string; select: (id: string) => void; time: number; seek: (time: number) => void; disabled: boolean
}) {
  const drag = useRef<{ x: number; start: number; width: number } | null>(null)
  return <section className="efw-timeline" aria-label="特效时间线"><div className="efw-timeline-heading"><strong>时间线</strong><span>拖动图层条调整开始时间</span><small>{time.toFixed(2)} / {composition.duration.toFixed(2)} 秒</small></div>
    <input type="range" aria-label="特效时间线播放位置" min={0} max={composition.duration} step={.01} value={Math.min(time, composition.duration)} onChange={e => seek(Number(e.target.value))} />
    <div className="efw-time-ruler"><span>0s</span><span>{(composition.duration / 2).toFixed(1)}s</span><span>{composition.duration}s</span></div>
    {composition.layers.map(layer => <div className="efw-time-row" key={layer.id}><button aria-label={`选择时间线图层${layer.name}`} onClick={() => select(layer.id)}>{layer.name}</button>
      <div className="efw-time-track"><i style={{ left: `${Math.min(100, time / composition.duration * 100)}%` }} />
        <div className="efw-time-bar" role="slider" aria-label={`${layer.name}开始时间`} aria-valuemin={0} aria-valuemax={composition.duration - layer.duration} aria-valuenow={layer.start} aria-disabled={disabled} tabIndex={disabled ? -1 : 0}
          data-selected={layer.id === selected} style={{ left: `${layer.start / composition.duration * 100}%`, width: `${layer.duration / composition.duration * 100}%`, opacity: layer.enabled ? 1 : .35, background: layer.color }}
          onKeyDown={e => { if (disabled || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return; e.preventDefault(); change(updateEffectLayer(composition, layer.id, { start: Math.max(0, Math.min(composition.duration - layer.duration, layer.start + (e.key === 'ArrowLeft' ? -.05 : .05))) }), `${layer.id}.start`) }}
          onPointerDown={e => { if (disabled) return; e.preventDefault(); select(layer.id); e.currentTarget.setPointerCapture(e.pointerId); drag.current = { x: e.clientX, start: layer.start, width: e.currentTarget.parentElement!.clientWidth } }}
          onPointerMove={e => { if (disabled || !drag.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return; const d = drag.current; const start = Math.round((d.start + (e.clientX - d.x) / d.width * composition.duration) * 20) / 20; change(updateEffectLayer(composition, layer.id, { start: Math.max(0, Math.min(composition.duration - layer.duration, start)) }), `${layer.id}.start`) }}
          onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }} />
      </div></div>)}
    {!composition.layers.length && <p className="efw-hint">添加第一个图层，开始编排。</p>}
  </section>
}
