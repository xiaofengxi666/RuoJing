import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Boxes, Check, LoaderCircle, RotateCcw, Sparkles, Undo2, Wand2 } from 'lucide-react'
import type { CanvasNode } from '../../types'
import { api, errMsg, resourceUrl } from '../../api'
import { clearSlot, getSlot, matchAssets, replaceSlot, sceneProgress, slotSize, type CatalogAsset } from '../../canvas-blockout-scene'
import Modal from '../shared/Modal'
import { useMedia } from './useCanvasMedia'
import { useToast } from '../../ui'
import './blockout-workbench.css'

const BlockoutViewer = lazy(() => import('./BlockoutViewer'))
const CANDIDATES = 6

function useCatalog(path: string) {
  const [state, setState] = useState<{ assets: CatalogAsset[]; error: string }>({ assets: [], error: '' })
  useEffect(() => {
    let alive = true
    fetch(path).then(r => r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)))
      .then(body => { if (alive) setState({ assets: body.assets ?? [], error: '' }) })
      .catch(e => { if (alive) setState({ assets: [], error: '内置资产库读取失败：' + errMsg(e) }) })
    return () => { alive = false }
  }, [path])
  return state
}

/** Exchange each fitted asset's protected /files/ path for a loadable URL. */
function useFittedUrls(paths: Record<string, string>) {
  const [urls, setUrls] = useState<Record<string, string>>({})
  const key = JSON.stringify(paths)
  useEffect(() => {
    let alive = true
    const entries = Object.entries(paths)
    Promise.all(entries.map(async ([slot, path]) => {
      try { return [slot, (await resourceUrl(path)).url] as const } catch { return null }
    })).then(granted => {
      if (alive) setUrls(Object.fromEntries(granted.filter((g): g is readonly [string, string] => !!g)))
    })
    return () => { alive = false }
  }, [key])
  return urls
}

export default function BlockoutWorkbench({ node, close }: { node: Extract<CanvasNode, { type: 'blockout' }>; close: () => void }) {
  const media = useMedia()!
  const notify = useToast()
  const { prompt, scene, library, selected_slot: selected } = node.data
  const libraryBase = library.replace(/[^/]*$/, '')
  const catalog = useCatalog(library)
  const [planning, setPlanning] = useState(false), [fitting, setFitting] = useState<string | null>(null)
  const [warning, setWarning] = useState('')
  const set = (patch: Partial<typeof node.data>, key?: string) => media.set(node.id, patch, key)
  const slot = scene && selected ? getSlot(scene, selected) : undefined
  const progress = scene ? sceneProgress(scene) : { replaced: 0, total: 0 }
  const matches = useMemo(() => slot ? matchAssets(slot, catalog.assets).slice(0, CANDIDATES) : [], [slot, catalog.assets])
  const fittedPaths = useMemo(() => {
    const out: Record<string, string> = {}
    for (const s of scene?.slots ?? []) {
      const url = s.fittedAssetId && media.assets.find(a => a.id === s.fittedAssetId)?.url
      if (url) out[s.id] = url
    }
    return out
  }, [scene, media.assets])
  const fittedUrls = useFittedUrls(fittedPaths)

  async function plan() {
    if (!prompt.trim()) { notify('先写下想要的场景'); return }
    setPlanning(true); setWarning('')
    try {
      const result = await api.planBlockout(media.pid, { prompt: prompt.trim(), previous: scene ?? undefined })
      set({ scene: result.scene, selected_slot: result.scene.slots.some(s => s.id === selected) ? selected : result.scene.slots[0]?.id ?? null }, 'scene')
      setWarning(result.warning)
    } catch (e) { notify('白膜生成失败：' + errMsg(e)) } finally { setPlanning(false) }
  }

  async function replace(assetId: string) {
    if (!scene || !slot) return
    setFitting(assetId)
    try {
      const result = await api.fitBlockout(media.pid, { slot: { id: slot.id, bbox: slot.bbox, anchor: slot.anchor, rotationY: slot.rotationY, check_id: slot.check_id }, asset_id: assetId })
      media.rememberAssets([result.asset])
      set({ scene: replaceSlot(scene, slot.id, assetId, result.asset.id) }, 'scene')
      const next = scene.slots.find(s => s.id !== slot.id && !s.replacedWith)
      if (next) set({ selected_slot: next.id })
    } catch (e) {
      // Blender unavailable: keep the choice with an in-browser fit so the scene still progresses.
      set({ scene: replaceSlot(scene, slot.id, assetId) }, 'scene')
      notify('Blender 对齐未完成，已按包围盒在画布内预览摆放：' + errMsg(e))
    } finally { setFitting(null) }
  }

  const size = slot ? slotSize(slot).map(v => v.toFixed(2)).join(' × ') : ''
  return <Modal className="model-workbench-modal blockout-workbench" wide fullWindow onClose={close}
    title={<div className="mw-title"><button className="mw-back" onClick={close}><ArrowLeft size={16} />返回画布</button><span><Boxes size={20} /></span><div><strong>白膜工作台</strong><small>{node.name}</small></div></div>}>
    <div className="mw-steps">
      <span className={scene ? 'done' : 'active'}><i>{scene ? <Check size={12} /> : '1'}</i>AI 搭白膜</span><b />
      <span className={progress.total && progress.replaced === progress.total ? 'done' : scene ? 'active' : ''}><i>{progress.total && progress.replaced === progress.total ? <Check size={12} /> : '2'}</i>逐个替换</span>
      <small>{scene ? `已替换 ${progress.replaced} / ${progress.total}` : '与画布实时同步'}</small>
    </div>
    <div className="mw-layout bw-layout">
      <aside className="mw-library bw-side">
        <label className="bw-field"><span>场景描述</span>
          <textarea aria-label="白膜场景描述" rows={5} maxLength={2000} value={prompt} placeholder="例如：一间客厅，中间一张餐桌和四把椅子，墙边一个柜子，角落一盆植物"
            onChange={e => set({ prompt: e.target.value }, 'prompt')} /></label>
        <button className="bw-primary" disabled={planning || !!fitting || !prompt.trim()} onClick={() => void plan()}>
          {planning ? <LoaderCircle size={15} className="spin" /> : scene ? <RotateCcw size={15} /> : <Wand2 size={15} />}
          {planning ? 'AI 规划并在 Blender 搭建中…' : scene ? '重新生成白膜' : '生成白膜'}</button>
        {warning && <p className="bw-warning">{warning}</p>}
        {scene && <>
          <div className="mw-library-heading"><span>灰盒<em>{scene.slots.length}</em></span></div>
          <ul className="bw-slots" aria-label="灰盒列表">{scene.slots.map(s => <li key={s.id}>
            <button aria-pressed={s.id === selected} onClick={() => set({ selected_slot: s.id })}>
              <span className={'bw-dot' + (s.replacedWith ? ' done' : '')} />
              <strong>{s.label}</strong>
              <small>{s.replacedWith ? catalog.assets.find(a => a.id === s.replacedWith)?.name ?? s.replacedWith : s.tag || '未标注'}</small>
            </button></li>)}</ul>
        </>}
      </aside>
      <section className="mw-stage bw-stage">
        {scene ? <Suspense fallback={<div className="model-viewer-overlay">3D 视图加载中…</div>}>
          <BlockoutViewer scene={scene} catalog={catalog.assets} libraryBase={libraryBase} fittedUrls={fittedUrls}
            selected={selected} onSelect={id => set({ selected_slot: id })} />
        </Suspense> : <div className="mw-stage-empty"><span>BLOCKOUT</span><h2>先让 AI 搭一个白膜</h2>
          <p>在左侧描述场景，AI 规划物体布局，Blender 搭出灰盒；<br />之后点选灰盒，从内置资产库挑成品替换。</p></div>}
      </section>
      <aside className="mw-properties bw-side">
        {catalog.error && <p className="bw-warning">{catalog.error}</p>}
        {!slot ? <p className="mw-tip">{scene ? '在 3D 视图或左侧列表里点选一个灰盒。' : '生成白膜后，这里会列出可替换的资产。'}</p> : <>
          <div className="mw-library-heading"><span>{slot.label}</span><em>{size} m</em></div>
          <small>{{ scenery: '布景', player: '玩家', goal: '目标', hazard: '危险', interactive: '交互' }[slot.role ?? 'scenery']} · {slot.id}</small>
          <label className="bw-field">试玩断言 ID<input key={slot.id} defaultValue={slot.check_id ?? ''} maxLength={40}
            pattern="[a-z][a-z0-9_]{0,39}" disabled={planning || !!fitting}
            onBlur={e => {
              const checkId = e.target.value || null
              if (e.target.reportValidity() && scene && checkId !== (slot.check_id ?? null)) {
                set({ scene: { ...scene, slots: scene.slots.map(s => s.id === slot.id ? { ...s, check_id: checkId, fittedAssetId: undefined } : s) } }, 'scene')
              }
            }} /></label>
          {slot.replacedWith && <button className="bw-secondary" disabled={planning || !!fitting} onClick={() => set({ scene: clearSlot(scene!, slot.id) }, 'scene')}><Undo2 size={14} />恢复为灰盒</button>}
          <p className="mw-tip">按标签、比例和尺寸匹配内置资产，选中后由 Blender 等比缩放对齐进灰盒。</p>
          <ul className="bw-candidates" aria-label="候选资产">{matches.map(m => <li key={m.asset.id}>
            <button className={slot.replacedWith === m.asset.id ? 'selected' : ''} disabled={planning || !!fitting} onClick={() => void replace(m.asset.id)}>
              <div><strong>{m.asset.name}</strong><small>{m.asset.bbox_size.map(v => v.toFixed(2)).join(' × ')} m</small></div>
              <div className="bw-score"><b>{Math.round(m.score * 100)}</b>{m.reasons.map(r => <i key={r}>{r}</i>)}</div>
              {fitting === m.asset.id ? <LoaderCircle size={14} className="spin" /> : slot.replacedWith === m.asset.id ? <Check size={14} /> : <Sparkles size={14} />}
            </button></li>)}</ul>
        </>}
      </aside>
    </div>
  </Modal>
}
