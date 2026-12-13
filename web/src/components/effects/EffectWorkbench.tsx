import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, Check, Download, LoaderCircle, Pause, Play, RotateCcw, Search, Sparkles } from 'lucide-react'
import type { CanvasEffectData, CanvasNode } from '../../types'
import { errMsg } from '../../api'
import { effectDataFromAsset, effectRecipeKey, effectResultIsCurrent } from '../../canvas-effects'
import { CUSTOM_EFFECT_ID, readEffectComposition, type EffectComposition } from '../../effect-composition'
import { composedEffect, resolveCanvasEffect } from '../../composed-effects'
import { godotEffectScene } from '../../godot-effect'
import {
  ALL_EFFECTS, DEFAULT_EFFECT_OPTIONS, EFFECT_FAMILIES, FX_PALETTES, blobBase64, canRender3D, canvasBlob,
  describeSheet, downloadBlob, matchesEffectSearch, renderSheet, sheetJson, type EffectFamily, type EffectOptions,
} from '../../pixel-effects'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'
import PixelEffectCanvas from './PixelEffectCanvas'
import EffectComposer, { EffectLayerProperties, EffectTimeline } from './EffectComposer'
import { useMedia } from '../canvas/useCanvasMedia'
import './effect-workbench.css'
import { SMALL_MAGIC_SOURCE } from '../../effects/3d/small-magic/index'

const FAMILIES: EffectFamily[] = ['pixel', '2d', '3d', 'own']

export default function EffectWorkbench({ node, close }: { node: Extract<CanvasNode, { type: 'effect' }>; close: () => void }) {
  const media = useMedia()!
  const notify = useToast()
  const resolved = useMemo(() => resolveCanvasEffect(node.data), [node.data.effect_id, node.data.composition])
  const [mode, setMode] = useState<'library' | 'ai' | 'manual'>(node.data.workbench.mode ?? (node.data.composition ? 'manual' : 'library'))
  const [selected, setSelected] = useState(node.data.composition?.layers[0]?.id ?? '')
  const [family, setFamily] = useState<EffectFamily>(() => resolved?.kind === '3d' ? '3d' : resolved?.kind === '2d' ? '2d' : 'pixel')
  const [query, setQuery] = useState(''), [hovered, setHovered] = useState('')
  const [paused, setPaused] = useState(false), [restart, setRestart] = useState(0), [time, setTime] = useState(0)
  const [seek, setSeek] = useState<number | undefined>()
  const [busy, setBusy] = useState(false), [progress, setProgress] = useState(0), [error, setError] = useState('')
  const preview = useRef<HTMLCanvasElement>(null)
  const operation = useRef<AbortController | null>(null), alive = useRef(true)
  const cache = useRef<(Awaited<ReturnType<typeof renderSheet>> & { key: string }) | null>(null)
  useEffect(() => { alive.current = true; return () => { alive.current = false; operation.current?.abort() } }, [])
  const draft = node.data.ai_draft
  const draftEffect = useMemo(() => draft ? composedEffect(draft.composition) : null, [draft])
  const previewingDraft = mode === 'ai' && !!draftEffect
  const effect = previewingDraft ? draftEffect : resolved
  const options = previewingDraft ? DEFAULT_EFFECT_OPTIONS : node.data.options, background = node.data.workbench.background
  const composition = previewingDraft ? draft!.composition : node.data.composition
  const working = busy || media.busy.has(node.id)
  const empty = !!composition && !composition.layers.some(layer => layer.enabled)
  const unsupported = effect?.kind === '3d' && !canRender3D()
  const available = EFFECT_FAMILIES[family].effects.filter(item => matchesEffectSearch(item, query))
  const saved = media.assets.filter(asset => !!effectDataFromAsset(asset))
  const current = effectResultIsCurrent(node.data) && media.assets.some(asset => asset.id === node.data.asset_id)
  const meta = effect ? describeSheet(effect, options) : null
  const patch = (value: Partial<CanvasEffectData>, key?: string) => media.set(node.id, value, key)
  const resetPlayer = () => { setSeek(undefined); setTime(0); setError('') }
  const changeMode = (value: typeof mode) => { setMode(value); patch({ workbench: { ...node.data.workbench, mode: value } }, 'workbench'); resetPlayer() }
  const updateOptions = (value: Partial<EffectOptions>) => { patch({ options: { ...node.data.options, ...value } }, 'options'); resetPlayer() }
  const choose = (id: string) => { patch({ effect_id: id, composition: null }, 'effect_id'); resetPlayer(); setPaused(false) }
  function changeComposition(value: EffectComposition, key?: string) {
    const composition = readEffectComposition(value)
    if (!composition) { setError('图层或粒子数量超出限制，或图层时间超出总时长；请调整后重试。'); return }
    patch({ effect_id: CUSTOM_EFFECT_ID, composition,
      ...(node.data.effect_id !== CUSTOM_EFFECT_ID ? { options: { ...DEFAULT_EFFECT_OPTIONS } } : {}),
      workbench: { ...node.data.workbench, mode: 'manual' } }, key ? `composition.${key}` : undefined)
    setMode('manual'); resetPlayer()
    if (!composition.layers.some(layer => layer.id === selected)) setSelected(composition.layers[0]?.id ?? '')
  }
  function adopt() {
    if (!draft) return
    const composition = readEffectComposition(draft.composition)
    if (!composition) { setError('草稿工程无法读取，请重新制作'); return }
    patch({ effect_id: CUSTOM_EFFECT_ID, composition, options: { ...DEFAULT_EFFECT_OPTIONS },
      ai_draft: null, workbench: { ...node.data.workbench, mode: 'manual' } })
    setMode('manual'); setSelected(draft.composition.layers[0]?.id ?? ''); resetPlayer(); setPaused(false)
  }
  const leave = () => { operation.current?.abort(); close() }
  function restore(id: string) {
    const asset = media.assets.find(asset => asset.id === id), data = asset && effectDataFromAsset(asset)
    if (!data || !resolveCanvasEffect(data)) { setError('此资产的特效或参数暂不受支持，请选择其他资产'); return }
    const nextMode = data.composition ? 'manual' : 'library'
    patch({ ...data, workbench: { ...node.data.workbench, mode: nextMode } }); resetPlayer(); setMode(nextMode)
    setSelected(data.composition?.layers[0]?.id ?? '')
    const selected = resolveCanvasEffect(data)!
    setFamily(selected.kind === '3d' ? '3d' : selected.kind === '2d' ? '2d' : 'pixel')
  }
  async function perform(action: 'save' | 'sheet' | 'frame') {
    if (!effect || unsupported || operation.current || working || previewingDraft || empty) return
    const controller = new AbortController(); operation.current = controller
    setBusy(true); setProgress(0); setError('')
    try {
      if (action === 'frame') {
        if (!preview.current) throw Error('预览尚未准备好，请稍后重试')
        const png = await canvasBlob(preview.current)
        controller.signal.throwIfAborted()
        downloadBlob(png, `${effect.name}_预览.png`)
      } else {
        const key = effectRecipeKey(node.data)
        if (cache.current?.key !== key) cache.current = { key, ...await renderSheet(effect, options, controller.signal, value => { if (alive.current) setProgress(value) }) }
        controller.signal.throwIfAborted()
        const { png, meta } = cache.current
        if (action === 'sheet') downloadBlob(png, `${effect.name}.png`)
        else {
          const encoded = await blobBase64(png)
          controller.signal.throwIfAborted()
          const { attached } = await media.saveEffect(node.id, `${effect.name}.png`, encoded, meta)
          if (alive.current) notify(attached ? '特效已保存到项目资产并绑定到节点' : '特效已保存到项目资产，节点已修改，可从已保存特效中恢复')
        }
      }
    } catch (e) { if (alive.current && !controller.signal.aborted) setError(errMsg(e)) }
    finally { operation.current = null; if (alive.current) setBusy(false) }
  }
  return <Modal wide fullWindow className="effect-workbench-modal" onClose={leave} title={<div className="efw-heading">
    <button className="efw-back" onClick={leave}><ArrowLeft size={15} />返回画布</button><span className="efw-mark"><Sparkles size={20} /></span>
    <div><strong>特效工作台</strong><small>{node.name}</small></div>
  </div>} headerActions={<span className="efw-sync">与画布实时同步</span>}>
    <div className="efw-layout">
      <aside className="efw-library" aria-label="工作台特效库">
        <nav className="efw-modes" aria-label="特效工作台模式"><button aria-pressed={mode === 'library'} onClick={() => changeMode('library')}>特效库</button><button aria-pressed={mode === 'ai'} onClick={() => changeMode('ai')}>AI 制作</button><button aria-pressed={mode === 'manual'} onClick={() => changeMode('manual')}>手动编辑</button></nav>
        {mode !== 'library' ? <EffectComposer node={node} mode={mode} selected={selected} select={setSelected} change={changeComposition} busy={working} adopt={adopt} error={setError} /> : <>
        <div className="efw-library-title"><strong>特效库</strong><small>{ALL_EFFECTS.length} 款 · 本地渲染</small></div>
        <label className="efw-search"><Search size={15} /><input type="search" aria-label="搜索工作台特效" placeholder="搜索名称、用途…" value={query} onChange={e => setQuery(e.target.value)} /></label>
        <nav className="efw-families" aria-label="特效分类">{FAMILIES.map(value => <button key={value} aria-pressed={family === value} onClick={() => setFamily(value)}>{EFFECT_FAMILIES[value].name}</button>)}</nav>
        <div className="efw-effect-grid">{available.map(item => <button key={item.id} className="efw-effect" disabled={working} aria-label={`选择${item.name}`} aria-pressed={item.id === effect?.id}
          onMouseEnter={() => setHovered(item.id)} onMouseLeave={() => setHovered('')} onFocus={() => setHovered(item.id)} onBlur={() => setHovered('')} onClick={() => choose(item.id)}>
          <span className="efw-thumb">{item.kind !== '3d' || canRender3D() ? <PixelEffectCanvas effect={item} active={hovered === item.id} thumbnail /> : <Sparkles size={24} />}{item.id === effect?.id && <Check size={13} />}</span>
          <strong>{item.name}</strong><small>{item.category} · {item.module.meta.loop ? '循环' : `${item.module.meta.duration}s`}</small>
        </button>)}</div>
        {!available.length && <p className="efw-hint">没有匹配的特效，请尝试其他名称或分类。</p>}
        <p className="efw-source">像素库：<a href="/licenses/pixelfx/NOTICE.md" target="_blank" rel="noreferrer">pixelfx · MIT</a><br />2D / 3D：若境自制 · <a href={SMALL_MAGIC_SOURCE.source} target="_blank" rel="noreferrer">Small Magic · blendi</a></p>
        </>}
      </aside>
      <main className="efw-stage">
        <div className="efw-stage-title"><div><span>{previewingDraft ? 'AI 草稿预览 · 采用后可保存导出' : '实时预览'}</span><h2>{effect?.name || '选择一个特效'}</h2></div><span>{effect?.kind === '3d' ? '3D 特效' : effect?.composition?.style === 'pixel' || !effect?.kind ? '像素特效' : '2D 特效'}</span></div>
        <div className={`efw-preview efw-bg-${background}`}>
          {effect && !unsupported ? <PixelEffectCanvas effect={effect} options={options} paused={paused} restart={restart} seek={seek} canvasRef={preview} onTime={setTime} />
            : <p className="efw-preview-error">{unsupported ? '当前环境无法使用 WebGL，请选择像素或 2D 特效继续制作。' : '原特效暂不可用，请从左侧特效库重新选择。'}</p>}
          {meta && <span className="efw-preview-meta">{meta.frame_width} × {meta.frame_height} · 透明背景</span>}
        </div>
        <div className="efw-player"><button aria-label={paused ? '播放工作台特效' : '暂停工作台特效'} aria-pressed={paused} disabled={!effect || unsupported} onClick={() => setPaused(value => !value)}>{paused ? <Play size={17} /> : <Pause size={17} />}</button>
          <button aria-label="重播工作台特效" disabled={!effect || unsupported} onClick={() => { setRestart(value => value + 1); setSeek(undefined); setTime(0) }}><RotateCcw size={16} /></button>
          <div className="efw-progress"><span style={{ width: `${effect ? Math.min(100, time / effect.module.meta.duration * 100) : 0}%` }} /></div><small>{time.toFixed(1)}s</small><span>{options.speed}×</span></div>
        <p className="efw-description">{effect?.description}</p>
        {composition && <EffectTimeline composition={composition} selected={selected} select={setSelected} change={changeComposition} time={time} seek={value => { setPaused(true); setSeek(value); setTime(value) }} disabled={working || previewingDraft} />}
        {(error || media.errors[node.id]) && <p className="efw-error" role="alert">{error || media.errors[node.id]}</p>}
      </main>
      <aside className="efw-properties" aria-label="工作台特效参数">
        {node.data.composition && mode !== 'library' && !previewingDraft && <EffectLayerProperties composition={node.data.composition} selected={selected} select={setSelected} change={changeComposition} busy={working} />}
        <fieldset disabled={working || previewingDraft}><legend>特效参数</legend>
          <label className="efw-property"><span>配色方案</span><select aria-label="工作台特效配色" value={options.palette} onChange={e => updateOptions({ palette: e.target.value as EffectOptions['palette'] })}>{Object.entries(FX_PALETTES).map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}</select></label>
          <label className="efw-property"><span>播放速度</span><select aria-label="工作台特效速度" value={options.speed} onChange={e => updateOptions({ speed: Number(e.target.value) as EffectOptions['speed'] })}>{[.5, 1, 1.5, 2].map(value => <option key={value} value={value}>{value}×</option>)}</select></label>
          <label className="efw-property"><span>水平镜像</span><input type="checkbox" aria-label="工作台特效水平镜像" checked={options.mirror} onChange={e => updateOptions({ mirror: e.target.checked })} /></label>
          <div className="efw-property"><span>粒子变化</span><button onClick={() => updateOptions({ seed: options.seed >= 2147483647 ? 0 : options.seed + 1 })}><RotateCcw size={13} />换一组</button></div>
          <button className="efw-reset" onClick={() => updateOptions(DEFAULT_EFFECT_OPTIONS)}>恢复默认参数</button>
          <label className="efw-property"><span>预览背景</span><select aria-label="工作台预览背景" value={background} onChange={e => patch({ workbench: { ...node.data.workbench, background: e.target.value as CanvasEffectData['workbench']['background'] } }, 'workbench')}><option value="dark">深色</option><option value="light">浅色</option><option value="checker">透明棋盘</option></select></label>
          <label className="efw-usage"><span>使用说明</span><textarea aria-label="工作台特效使用说明" rows={3} maxLength={1500} placeholder="例如：攻击命中时在敌人身上播放" value={node.data.description} onChange={e => patch({ description: e.target.value }, 'description')} /></label>
        </fieldset>
        <section className="efw-output"><h3>保存与导出</h3>{meta && <dl><div><dt>帧数 / 帧率</dt><dd>{meta.frames} 帧 / {meta.fps} FPS</dd></div><div><dt>动画时长</dt><dd>{(meta.frames / meta.fps).toFixed(2)} 秒 · {meta.loop ? '循环' : '单次'}</dd></div><div><dt>图集尺寸</dt><dd>{meta.columns * meta.frame_width} × {Math.ceil(meta.frames / meta.columns) * meta.frame_height}</dd></div></dl>}
          <button className="efw-save" disabled={working || !effect || unsupported || current || previewingDraft || empty} onClick={() => void perform('save')}>{busy ? <LoaderCircle size={15} className="spin" /> : current ? <Check size={15} /> : <Sparkles size={15} />}{busy ? `正在处理 ${progress}%` : previewingDraft ? '先采用 AI 草稿' : current ? '已保存到节点' : '保存到项目资产'}</button>
          {empty && <p className="efw-hint">添加并启用至少一个图层后即可保存和导出。</p>}
          {node.data.asset_id && !current && <p className="efw-hint">参数已修改或资产未载入，保存后更新节点的精灵图。</p>}
          <select aria-label="恢复项目特效资产" value="" disabled={working || !saved.length} onChange={e => { if (e.target.value) restore(e.target.value) }}><option value="">恢复已保存特效 · {saved.length} 份</option>{saved.map(asset => <option key={asset.id} value={asset.id}>{asset.name} · {new Date(asset.created_at).toLocaleString('zh-CN')}</option>)}</select>
          <div className="efw-downloads"><button disabled={working || !effect || unsupported || previewingDraft || empty} onClick={() => void perform('frame')}><Download size={13} />当前帧 PNG</button><button disabled={working || !effect || unsupported || previewingDraft || empty} onClick={() => void perform('sheet')}>精灵图 PNG</button><button disabled={working || !effect || unsupported || previewingDraft || empty} onClick={() => { if (effect && meta) downloadBlob(new Blob([sheetJson(meta, `${effect.name}.png`)], { type: 'application/json' }), `${effect.name}.json`) }}>动画 JSON</button>{node.data.composition && <button disabled={working || previewingDraft} onClick={() => downloadBlob(new Blob([JSON.stringify(node.data.composition, null, 2)], { type: 'application/json' }), `${node.data.composition!.name}.effect.json`)}>可编辑工程 JSON</button>}</div>
          {composition?.dimension === '2d' && <button aria-label="导出 Godot 2D 场景" disabled={working || previewingDraft || empty} onClick={() => {
            try {
              const scene = godotEffectScene(composition, options, FX_PALETTES[options.palette].colors)
              downloadBlob(new Blob([scene], { type: 'text/plain;charset=utf-8' }), `${composition.name}.tscn`)
            } catch (e) { setError(errMsg(e)) }
          }}><Download size={13} />Godot 2D 场景</button>}
          <p className="efw-hint">精灵图与动画 JSON 配套使用。保存后可连接规则或游戏节点，再「同步到游戏」加入播放逻辑。3D 特效导出为烘焙精灵图。</p>
        </section>
      </aside>
    </div>
    <footer className="efw-status"><span><i />{busy ? '正在制作透明精灵图…' : media.busy.has(node.id) ? 'AI 正在制作新特效…' : previewingDraft ? '预览草稿，采用后继续编辑' : current ? '特效与已保存资产一致' : '本地实时渲染 · 随时制作与编辑'}</span><button onClick={leave}>返回画布</button></footer>
  </Modal>
}
