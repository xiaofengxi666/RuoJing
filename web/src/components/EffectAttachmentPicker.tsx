import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LoaderCircle, Search, Sparkles } from 'lucide-react'
import { api, errMsg } from '../api'
import { composedEffect } from '../composed-effects'
import type { EffectContext, EffectMatch, EffectPreset } from '../effect-requests'
import type { EffectComposition } from '../effect-composition'
import { ALL_EFFECTS, DEFAULT_EFFECT_OPTIONS, canRender3D, renderSheet, type GameEffect, type PixelEffectSheet } from '../pixel-effects'
import Modal from './Modal'
import PixelEffectCanvas from './PixelEffectCanvas'
import './effect-attachment-picker.css'

const FORMATS = { pixel: '像素', '2d': '2D', '3d': '3D' }
const describe = (effect: GameEffect): EffectPreset => ({ id: effect.id, name: effect.name,
  kind: effect.kind ?? 'pixel', description: effect.description, loop: effect.module.meta.loop })

export default function EffectAttachmentPicker({ context, onAttach, onClose }: {
  context: EffectContext
  onAttach: (png: Blob, sheet: PixelEffectSheet, usage: string) => void
  onClose: () => void
}) {
  const supports3D = useMemo(canRender3D, [])
  const presets = supports3D ? ALL_EFFECTS : ALL_EFFECTS.filter(effect => effect.kind !== '3d')
  const [selection, setSelection] = useState(() => presets.find(item => item.kind === context.dimension) ?? presets[0])
  const [query, setQuery] = useState('')
  const [format, setFormat] = useState<EffectPreset['kind'] | 'all'>('all')
  const [matches, setMatches] = useState<EffectMatch[] | null>(null)
  const [usage, setUsage] = useState('')
  const [editing, setEditing] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [draft, setDraft] = useState<{ composition: EffectComposition; summary: string } | null>(null)
  const [operation, setOperation] = useState<'recommend' | 'remix' | 'render' | null>(null)
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  const effect = useMemo(() => draft ? composedEffect(draft.composition) : selection, [draft, selection])
  const term = query.trim().toLocaleLowerCase()
  const catalog = matches?.length ? matches.flatMap(match => presets.filter(item => item.id === match.id)) : presets
  const visible = catalog.filter(item => (format === 'all' || (item.kind ?? 'pixel') === format)
    && `${item.name} ${item.id} ${item.category} ${item.description}`.toLocaleLowerCase().includes(term))
  const busy = operation !== null
  const supported = effect.kind !== '3d' || supports3D

  function choose(preset: GameEffect, suggestedUsage = '') {
    setSelection(preset)
    setUsage(suggestedUsage)
    setEditing(false)
    setInstruction('')
    setDraft(null)
    setError('')
  }

  async function perform(kind: NonNullable<typeof operation>, action: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setOperation(kind)
    setError('')
    try {
      await action(controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) setError(errMsg(error))
    } finally {
      active.current = null
      if (!controller.signal.aborted) setOperation(null)
    }
  }

  const recommend = () => perform('recommend', async signal => {
    const { matches } = await api.recommendEffects({ ...context, presets: presets.map(describe) }, signal)
    signal.throwIfAborted()
    setMatches(matches)
    setQuery('')
    setFormat('all')
    const first = matches[0]
    const preset = first && presets.find(item => item.id === first.id)
    if (preset) choose(preset, first.usage)
  })

  const remix = () => perform('remix', async signal => {
    const result = await api.remixEffect({ ...context, preset: describe(selection), prompt: instruction.trim() }, signal)
    signal.throwIfAborted()
    setDraft(result)
    setEditing(false)
  })

  const attach = () => perform('render', async signal => {
    setProgress(0)
    const { png, meta } = await renderSheet(effect, DEFAULT_EFFECT_OPTIONS, signal, setProgress)
    signal.throwIfAborted()
    onAttach(png, draft ? { ...meta, reference_effect_id: selection.id } : meta, usage.trim())
  })

  const close = () => { active.current?.abort(); onClose() }

  return createPortal(<Modal title="关联特效" onClose={close} wide className="effect-picker" footer={<>
    <button type="button" className="btn" onClick={close}>取消</button>
    <button type="button" className="btn primary" disabled={busy || !supported} onClick={() => void attach()}>
      {operation === 'render' ? <><LoaderCircle size={15} className="spin"/>生成图集 {progress}%</> : draft ? '关联改作' : '直接使用'}
    </button>
  </>}>
    <div className="effect-picker-layout">
      <section aria-label="特效库" className="effect-picker-library">
        <div className="effect-picker-toolbar">
          <label className="effect-picker-search"><Search size={16}/><input type="search" aria-label="搜索特效" placeholder="搜索特效名称或用途" value={query} disabled={busy} onChange={event => setQuery(event.target.value)}/></label>
          <button type="button" className="btn" disabled={busy || context.context.trim().length < 2} onClick={() => void recommend()}>
            {operation === 'recommend' ? <LoaderCircle size={15} className="spin"/> : <Sparkles size={15}/>}
            {operation === 'recommend' ? '正在筛选' : 'AI 筛选'}
          </button>
        </div>
        <div className="effect-picker-filters" aria-label="特效类型">
          {(['all', 'pixel', '2d', '3d'] as const).map(kind => <button key={kind} type="button" aria-pressed={format === kind}
            disabled={busy || kind === '3d' && !supports3D} onClick={() => setFormat(kind)}>{kind === 'all' ? '全部' : FORMATS[kind]}</button>)}
        </div>
        {context.context.trim().length < 2 && <p className="muted small">填写创作需求后可用 AI 筛选。</p>}
        {!supports3D && <p className="muted small">本机需要 WebGL 才能预览和导出 3D 特效。</p>}
        {matches && <div className="effect-picker-matches" role="status">
          {matches.length ? <>AI 推荐 {matches.length} 款<button type="button" className="text-button" disabled={busy} onClick={() => setMatches(null)}>返回完整库</button></>
            : 'AI 暂未找到合适的预设，可继续手选。'}
        </div>}
        <div className="effect-picker-results">
          {visible.map(item => {
            const suggestedUsage = matches?.find(match => match.id === item.id)?.usage
            return <button key={item.id} type="button" aria-pressed={selection.id === item.id} className="effect-picker-option" disabled={busy} onClick={() => choose(item, suggestedUsage)}>
              <strong>{item.name}</strong><span>{FORMATS[item.kind ?? 'pixel']} · {item.category}</span>
              {suggestedUsage && <small>{suggestedUsage}</small>}
            </button>
          })}
          {!visible.length && <p className="muted small">没有匹配的特效。</p>}
        </div>
      </section>
      <section aria-label="特效预览" className="effect-picker-details">
        <div className="effect-picker-heading"><h2>{effect.name}</h2><span>{draft ? 'AI 改作预览' : effect.module.meta.loop ? '循环' : '单次'}</span></div>
        <div className="effect-picker-preview">
          {supported ? <PixelEffectCanvas effect={effect}/> : <p>此改作为 3D 特效，当前环境无法预览。</p>}
        </div>
        <p className="effect-picker-description">{draft?.summary || selection.description}</p>
        <label className="effect-picker-field"><span>触发时机（选填）</span>
          <input value={usage} maxLength={240} disabled={busy} placeholder="例如：风元素方碑激活时在底座播放" onChange={event => setUsage(event.target.value)}/>
        </label>
        {editing ? <div className="effect-picker-remix">
          <label className="effect-picker-field"><span>改作要求</span>
            <textarea value={instruction} rows={2} maxLength={2000} disabled={busy} placeholder="例如：换成冰蓝色，缩短消散时间" onChange={event => setInstruction(event.target.value)}/>
          </label>
          <div><button type="button" className="btn small" disabled={busy || instruction.trim().length < 2} onClick={() => void remix()}>
            {operation === 'remix' ? <><LoaderCircle size={14} className="spin"/>正在制作</> : '生成改作预览'}
          </button><button type="button" className="text-button" disabled={busy} onClick={() => setEditing(false)}>收起</button></div>
        </div> : <div className="effect-picker-tools">
          <button type="button" className="btn small" disabled={busy} onClick={() => setEditing(true)}><Sparkles size={14}/>AI 二次创作</button>
          {draft && <button type="button" className="text-button" disabled={busy} onClick={() => setDraft(null)}>恢复原特效</button>}
        </div>}
      </section>
    </div>
    {error && <p className="effect-picker-error" role="alert">{error}</p>}
  </Modal>, document.body)
}
