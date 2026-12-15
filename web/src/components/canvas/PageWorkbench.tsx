import { useConfirm } from '../shared/ConfirmDialog'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { DragEvent, KeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { ArrowDown, ArrowLeft, ArrowUp, Code2, Copy, Eye, LayoutTemplate, LoaderCircle, Maximize2, MousePointer2, Puzzle, Trash2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import { fieldBinding, ruleBinding } from '../../canvas-rules'
import { initialComponentParams } from '../../game-components'
import { newId } from '../../canvas'
import {
  clampRect, createSlot, defaultSlotRect, exportConflicts, layoutOf, MAX_SLOTS, rescaleSlots, resizeRect, SCREEN_PRESETS, slotFit, slotKeys, slotLayout, snapMove, validSlug,
  type Guides, type Handle, type Rect,
} from '../../page-assembly'
import type { CanvasNode, CanvasNodeData, ComponentParamValues, InstalledGameComponent, PageSlot, PageSlotFit } from '../../types'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'
import { NumberInput } from './CanvasNodes'
import { ComponentParams, previewLayout, previewParams, ScaledFrame, useInstalledComponents, usePreviewUrl } from './ComponentNode'
import { useMedia } from './useCanvasMedia'
import './page-workbench.css'

type PageNode = Extract<CanvasNode, { type: 'page' }>
type PageData = CanvasNodeData['page']
type Drag = { id: string; handle: Handle | 'move'; start: Rect; x: number; y: number; rect: Rect; guides: Guides; moved: boolean }
const HANDLES: Handle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const MIME = 'application/x-ruojing-component'
const NO_GUIDES: Guides = { x: [], y: [] }

/** One placed component, rendered at its slot size through the component preview endpoint. */
function SlotFrame({ pid, component, slot, zoom }: { pid: string; component: InstalledGameComponent | undefined; slot: PageSlot; zoom: number }) {
  // Same geometry as the generated page: lay out at layout.width × layout.height, then scale onto the slot.
  const layout = slotLayout(slot, component?.preview)
  const w = Math.max(8, layout.width), h = Math.max(8, layout.height)
  const params = previewParams(slot.params, useMedia()?.doc.nodes ?? [])
  const key = component?.preview ? `c:${pid}:${component.id}@${component.version}:${w}x${h}:${JSON.stringify(params)}` : null
  const state = usePreviewUrl(key, signal => api.previewGameComponent(pid, component!.id, params, signal, { width: w, height: h }), 450)
  if (!component?.preview) return <div className="pw-slot-missing">{component ? '组件版本没有预览，请更新' : `未安装 ${slot.component_id}`}</div>
  return <>
    {state.url && <iframe src={state.url} title={`${slot.name} 预览`} tabIndex={-1} sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"
      style={{ width: w, height: h, transform: `scale(${zoom * layout.scale})` }} />}
    {(state.loading || state.error) && <div className={'pw-slot-state' + (state.error ? ' error' : '')}>{state.error || <LoaderCircle size={14} className="spin" />}</div>}
  </>
}

function useBox<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = new ResizeObserver(() => setSize({ width: el.clientWidth, height: el.clientHeight }))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, size] as const
}

const uniqueName = (name: string, slots: PageSlot[]) => {
  const names = new Set(slots.map(slot => slot.name))
  if (!names.has(name)) return name
  let n = 2
  while (names.has(`${name} ${n}`)) n++
  return Array.from(`${name} ${n}`).slice(-40).join('')
}

export default function PageWorkbench({ node, close }: { node: PageNode; close: () => void }) {
  const confirm = useConfirm()
  const media = useMedia()!
  const notify = useToast()
  const { items, error: listError, loading } = useInstalledComponents(media.pid, true)
  const components = useMemo(() => new Map(items.map(item => [item.id, item])), [items])
  const usable = items.filter(item => item.preview)
  const data = node.data
  const { screen, slots } = data
  const set = (patch: Partial<PageData>, key?: string) => media.set(node.id, patch, key)
  const setSlots = (next: PageSlot[], key = 'slots') => set({ slots: next }, key)
  const selected = slots.find(slot => slot.id === data.selected_slot) ?? null
  const select = (id: string | null) => { if (id !== data.selected_slot) set({ selected_slot: id }) }
  const patchSlot = (id: string, patch: Partial<PageSlot>, key = `slot:${id}`) => setSlots(slots.map(slot => slot.id === id ? { ...slot, ...patch } : slot), key)

  const [mode, setMode] = useState<'edit' | 'preview'>('edit')
  const [stageRef, stageSize] = useBox<HTMLDivElement>()
  const zoom = stageSize.width ? Math.min((stageSize.width - 64) / screen.width, (stageSize.height - 64) / screen.height, 1.5) : 0
  const screenRef = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const [exporting, setExporting] = useState(false), [exportError, setExportError] = useState('')

  // Component nodes wired into this page node carry tuned parameters; offer them as ready-made presets.
  const presets = useMemo(() => media.doc.edges.filter(edge => edge.to === node.id)
    .map(edge => media.doc.nodes.find(n => n.id === edge.from))
    .filter((n): n is Extract<CanvasNode, { type: 'component' }> => n?.type === 'component' && !!n.data.component_id), [media.doc, node.id])

  const layout = previewLayout(data, media.doc.nodes)
  const pagePreviewKey = mode === 'preview' && slots.length ? `p:${media.pid}:${JSON.stringify(layout)}` : null
  const pagePreview = usePreviewUrl(pagePreviewKey, signal => api.previewPage(media.pid, layout, signal), 200)

  function addSlot(component: InstalledGameComponent, at?: { x: number; y: number }, params?: ComponentParamValues, name?: string) {
    if (slots.length >= MAX_SLOTS) { notify(`一个页面最多摆放 ${MAX_SLOTS} 个组件`); return }
    const slot = createSlot(component, screen, at, params ?? initialComponentParams(component, media.assets ?? []))
    slot.name = uniqueName(name ?? slot.name, slots)
    const others = slots.map(s => ({ x: s.x, y: s.y, width: s.width, height: s.height }))
    Object.assign(slot, snapMove(slot, others, screen).rect)
    set({ slots: [...slots, slot], selected_slot: slot.id }, 'slots')
    setMode('edit')
  }

  function onDrop(event: DragEvent) {
    const raw = event.dataTransfer.getData(MIME)
    if (!raw || !screenRef.current || !zoom) return
    event.preventDefault()
    const { id, params, name } = JSON.parse(raw) as { id: string; params?: ComponentParamValues; name?: string }
    const component = components.get(id)
    if (!component) return
    const box = screenRef.current.getBoundingClientRect()
    addSlot(component, { x: (event.clientX - box.left) / zoom, y: (event.clientY - box.top) / zoom }, params, name)
  }

  function startDrag(event: ReactPointerEvent, slot: PageSlot, handle: Handle | 'move') {
    if (event.button !== 0) return
    event.stopPropagation()
    event.currentTarget.setPointerCapture(event.pointerId)
    const start = { x: slot.x, y: slot.y, width: slot.width, height: slot.height }
    setDrag({ id: slot.id, handle, start, x: event.clientX, y: event.clientY, rect: start, guides: NO_GUIDES, moved: false })
    select(slot.id)
  }
  function moveDrag(event: ReactPointerEvent) {
    if (!drag || !zoom) return
    const dx = (event.clientX - drag.x) / zoom, dy = (event.clientY - drag.y) / zoom
    if (!drag.moved && Math.hypot(dx, dy) * zoom < 3) return
    const others = slots.filter(slot => slot.id !== drag.id)
    const snap = !event.altKey
    const next = drag.handle === 'move'
      ? snap ? snapMove({ ...drag.start, x: drag.start.x + dx, y: drag.start.y + dy }, others, screen)
        : { rect: clampRect({ ...drag.start, x: drag.start.x + dx, y: drag.start.y + dy }, screen), guides: NO_GUIDES }
      : resizeRect(drag.start, drag.handle, dx, dy, others, screen, snap)
    setDrag({ ...drag, ...next, moved: true })
  }
  function endDrag() {
    if (drag?.moved) patchSlot(drag.id, drag.rect, `drag:${drag.id}:${Date.now()}`)
    setDrag(null)
  }

  function onKey(event: KeyboardEvent) {
    if (!selected || (event.target as HTMLElement).closest('input, textarea, select')) return
    const step = event.shiftKey ? 10 : 1
    const delta = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key]
    if (delta) {
      event.preventDefault()
      patchSlot(selected.id, clampRect({ ...selected, x: selected.x + delta[0], y: selected.y + delta[1] }, screen), `nudge:${selected.id}`)
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault()
      removeSlot(selected.id)
    }
  }

  function removeSlot(id: string) {
    const index = slots.findIndex(slot => slot.id === id)
    const next = slots.filter(slot => slot.id !== id)
    set({ slots: next, selected_slot: next[Math.min(index, next.length - 1)]?.id ?? null }, 'slots')
  }
  function reorder(id: string, offset: number) {
    const index = slots.findIndex(slot => slot.id === id), target = index + offset
    if (index < 0 || target < 0 || target >= slots.length) return
    const next = [...slots]
    ;[next[index], next[target]] = [next[target], next[index]]
    setSlots(next)
  }
  function duplicate(slot: PageSlot) {
    if (slots.length >= MAX_SLOTS) { notify(`一个页面最多摆放 ${MAX_SLOTS} 个组件`); return }
    const copy = { ...structuredClone(slot), id: newId('s'),
      name: uniqueName(slot.name, slots), ...clampRect({ ...slot, x: slot.x + 16, y: slot.y + 16 }, screen) }
    set({ slots: [...slots, copy], selected_slot: copy.id }, 'slots')
  }
  function changeScreen(width: number, height: number, preset: string) {
    const next = { preset, width, height }
    set({ screen: next, slots: rescaleSlots(slots, screen, next) }, 'screen')
  }

  async function generate(overwrite = false) {
    if (!slots.length) { notify('先在屏幕上摆放组件'); return }
    if (!validSlug(data.slug)) { setExportError('页面目录名只能用小写字母、数字和短横线，并以字母或数字开头'); return }
    setExporting(true); setExportError('')
    try {
      await media.flush()
      const result = await api.exportPage(media.pid, { layout: layoutOf(data), revisions: data.exported?.revisions ?? {}, overwrite })
      set({ exported: { path: result.path, revisions: result.revisions } }, 'exported')
      notify(`布局代码已写入 ${result.path}`)
    } catch (e) {
      const conflicts = exportConflicts(e)
      if (conflicts && !overwrite) {
        setExporting(false)
        if (await confirm(`这些文件在上次生成后被修改过：\n${conflicts.join('\n')}\n\n覆盖会丢掉这些修改，继续吗？`)) await generate(true)
        else setExportError('已取消生成，文件保持原样。')
        return
      }
      setExportError('生成失败：' + errMsg(e))
    } finally { setExporting(false) }
  }

  const keys = slotKeys(slots)
  const shown = (slot: PageSlot): Rect => drag?.id === slot.id && drag.moved ? drag.rect : slot
  const selectedComponent = selected ? components.get(selected.component_id) : undefined
  const selectedRect = selected ? shown(selected) : null
  const selectedKey = selected ? keys[slots.indexOf(selected)] : ''
  const presetId = SCREEN_PRESETS.some(p => p.id === screen.preset) ? screen.preset : 'custom'
  const exportedDir = data.exported?.path.replace(/\/page\.js$/, '')
  const stale = !!data.exported && data.exported.path !== `ruojing-pages/${data.slug}/page.js`
  const usage = data.exported ? [
    `import { mountPage } from './${data.exported.path}'`, '',
    `const page = mountPage(document.getElementById('app'), {`,
    ...keys.slice(0, 3).map(key => `  '${key}': { /* 覆盖参数或传入回调，如 onStart() {} */ },`),
    slots.some(s => Object.values(s.params).some(v => fieldBinding(v) || ruleBinding(v))) ? '}, runtime) // 传入游戏创建的画布运行时' : '})',
    '// page.slots[键] 是组件挂载的返回值，page.destroy() 卸载整页',
  ].join('\n') : ''

  return <Modal className="model-workbench-modal page-workbench" wide fullWindow onClose={close}
    title={<div className="mw-title"><button className="mw-back" onClick={close}><ArrowLeft size={16} />返回画布</button><span><LayoutTemplate size={20} /></span><div><strong>页面拼装</strong><small>{node.name}</small></div></div>}>
    <div className="mw-steps pw-toolbar">
      <label className="pw-inline"><span>屏幕</span>
        <select aria-label="屏幕尺寸" value={presetId} onChange={e => {
          const preset = SCREEN_PRESETS.find(p => p.id === e.target.value)
          if (preset) changeScreen(preset.width, preset.height, preset.id)
          else set({ screen: { ...screen, preset: 'custom' } }, 'screen')
        }}>
          {SCREEN_PRESETS.map(p => <option key={p.id} value={p.id}>{p.label} · {p.width}×{p.height}</option>)}
          <option value="custom">自定义</option>
        </select></label>
      <label className="pw-inline pw-size"><span>宽</span><NumberInput label="屏幕宽度" value={screen.width} min={120} max={4096} onChange={v => changeScreen(Math.round(v), screen.height, 'custom')} /></label>
      <label className="pw-inline pw-size"><span>高</span><NumberInput label="屏幕高度" value={screen.height} min={120} max={4096} onChange={v => changeScreen(screen.width, Math.round(v), 'custom')} /></label>
      <button className="pw-tool" title="宽高互换" onClick={() => changeScreen(screen.height, screen.width, 'custom')}><Maximize2 size={13} />横竖切换</button>
      <label className="pw-inline"><span>背景</span><input type="color" aria-label="页面背景色" value={data.background} onChange={e => set({ background: e.target.value }, 'background')} /></label>
      <div className="pw-seg" role="tablist" aria-label="编辑或预览">
        <button role="tab" aria-selected={mode === 'edit'} onClick={() => setMode('edit')}><MousePointer2 size={13} />摆放</button>
        <button role="tab" aria-selected={mode === 'preview'} onClick={() => setMode('preview')}><Eye size={13} />整页预览</button>
      </div>
      <small>{slots.length} / {MAX_SLOTS} 个组件 · 拖动吸附，按住 Alt 自由摆放</small>
    </div>
    <div className="mw-layout pw-layout">
      <aside className="mw-library pw-side">
        <div className="mw-library-heading"><span>UI 组件<em>{usable.length}</em></span></div>
        {listError && <p className="pw-warning">{listError}</p>}
        {loading && !items.length && <p className="mw-tip">正在读取已安装组件…</p>}
        {!loading && !usable.length && <p className="mw-tip">项目里还没有带预览的 UI 组件。到「游戏组件」页安装或更新后回到这里。</p>}
        <ul className="pw-palette" aria-label="可摆放的组件">{usable.map(component => <li key={component.id}>
          <button draggable onDragStart={e => { e.dataTransfer.setData(MIME, JSON.stringify({ id: component.id })); e.dataTransfer.effectAllowed = 'copy' }}
            onClick={() => addSlot(component)} title="拖到屏幕上，或点击放到屏幕中间">
            <Puzzle size={14} /><span><strong>{component.name}</strong><small>{component.preview!.width}×{component.preview!.height} · v{component.version}</small></span>
          </button></li>)}</ul>
        {presets.length > 0 && <>
          <div className="mw-library-heading pw-gap"><span>已连接的组件节点<em>{presets.length}</em></span></div>
          <ul className="pw-palette">{presets.map(preset => {
            const component = components.get(preset.data.component_id)
            return <li key={preset.id}><button draggable={!!component?.preview} disabled={!component?.preview}
              onDragStart={e => e.dataTransfer.setData(MIME, JSON.stringify({ id: preset.data.component_id, params: preset.data.params, name: preset.name }))}
              onClick={() => component && addSlot(component, undefined, preset.data.params, preset.name)} title="带着节点里调好的参数摆放">
              <Puzzle size={14} /><span><strong>{preset.name}</strong><small>{component ? `${component.name} · 使用节点参数` : '组件未安装'}</small></span>
            </button></li>
          })}</ul>
        </>}
        <div className="mw-library-heading pw-gap"><span>图层<em>{slots.length}</em></span></div>
        {!slots.length ? <p className="mw-tip">从上方拖一个组件到屏幕上。</p>
          : <ol className="pw-layers" aria-label="图层">{[...slots].reverse().map(slot => <li key={slot.id}>
            <button aria-pressed={slot.id === selected?.id} onClick={() => select(slot.id)}>
              <strong>{slot.name}</strong><small>{components.get(slot.component_id)?.name ?? slot.component_id}</small></button>
          </li>)}</ol>}
      </aside>
      <section className="mw-stage pw-stage" ref={stageRef} tabIndex={0} aria-label="设计屏幕" onKeyDown={onKey} onPointerDown={() => mode === 'edit' && select(null)}
        onDragOver={e => { if (e.dataTransfer.types.includes(MIME)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy' } }} onDrop={onDrop}>
        {mode === 'preview'
          ? <div className="pw-preview" style={{ width: screen.width * zoom, height: screen.height * zoom }}>
            {slots.length ? <ScaledFrame {...pagePreview} width={screen.width} height={screen.height} maxHeight={screen.height * zoom} title="整页预览" interactive />
              : <p className="mw-tip">页面还是空的。</p>}</div>
          : zoom > 0 && <div ref={screenRef} className="pw-screen" style={{ width: screen.width * zoom, height: screen.height * zoom, background: data.background }}
            onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}>
            {slots.map(slot => {
              const rect = shown(slot)
              const active = slot.id === selected?.id
              // While resizing, keep rendering the old size; the new size is fetched once the pointer is released.
              const frameSlot = drag?.id === slot.id && drag.handle !== 'move' ? slot : { ...slot, ...rect }
              return <div key={slot.id} className={'pw-slot' + (active ? ' selected' : '')} data-slot={slot.id}
                style={{ left: rect.x * zoom, top: rect.y * zoom, width: rect.width * zoom, height: rect.height * zoom }}
                onPointerDown={e => startDrag(e, slot, 'move')}>
                <div className="pw-slot-view"><SlotFrame pid={media.pid} component={components.get(slot.component_id)} slot={frameSlot} zoom={zoom} /></div>
                <span className="pw-slot-label">{slot.name}</span>
                {active && HANDLES.map(handle => <i key={handle} className={`pw-handle ${handle}`} onPointerDown={e => startDrag(e, slot, handle)} />)}
              </div>
            })}
            {drag?.moved && drag.guides.x.map(x => <i key={`x${x}`} className="pw-guide v" style={{ left: x * zoom }} />)}
            {drag?.moved && drag.guides.y.map(y => <i key={`y${y}`} className="pw-guide h" style={{ top: y * zoom }} />)}
            {!slots.length && <div className="pw-drop-hint"><LayoutTemplate size={22} /><strong>把左侧组件拖到这里</strong><span>{screen.width} × {screen.height} 设计稿，生成的页面会按比例适配屏幕</span></div>}
          </div>}
        <small className="pw-zoom">{Math.round(zoom * 100)}%</small>
      </section>
      <aside className="mw-properties pw-props">
        {selected && selectedRect ? <section>
          <h3>{selectedComponent?.name ?? selected.component_id}</h3>
          <label className="pw-field"><span>名称</span><input value={selected.name} maxLength={40} onChange={e => patchSlot(selected.id, { name: e.target.value }, `name:${selected.id}`)}
            onBlur={e => { if (!e.target.value.trim()) patchSlot(selected.id, { name: selectedComponent?.name ?? '组件' }) }} /></label>
          <p className="pw-key">代码中的键：<code>{selectedKey}</code></p>
          {(() => {
            const preview = selectedComponent?.preview
            const fit = slotFit(selected, preview), layout = slotLayout(selected, preview)
            const choose = (value: PageSlotFit) => patchSlot(selected.id, { fit: value === (preview?.fit ?? 'scale') ? undefined : value })
            return <div className="pw-field"><span>适配方式{!selected.fit && <em className="pw-fit-default"> · 组件默认</em>}</span>
              <div className="pw-seg pw-fit" role="radiogroup" aria-label="组件适配方式">
                <button role="radio" aria-checked={fit === 'scale'} onClick={() => choose('scale')} title="按组件设计尺寸排版，再整体缩小到格子大小，内容不会被裁掉">等比缩放</button>
                <button role="radio" aria-checked={fit === 'stretch'} onClick={() => choose('stretch')} title="按格子尺寸排版，适合能自适应的组件；不能自适应的组件会被裁掉">按格子排版</button>
              </div>
              {fit === 'scale' && preview && layout.scale < 1 && <small className="pw-fit-note">按 {layout.width}×{layout.height} 排版，缩放 {Math.round(layout.scale * 100)}%</small>}
            </div>
          })()}
          <div className="pw-rect">
            {(['x', 'y', 'width', 'height'] as const).map(field => <label key={field}><span>{{ x: 'X', y: 'Y', width: '宽', height: '高' }[field]}</span>
              <NumberInput label={`组件${field}`} value={Math.round(selectedRect[field])} onChange={v => patchSlot(selected.id, clampRect({ ...selected, [field]: v }, screen), `rect:${selected.id}`)} /></label>)}
          </div>
          <div className="pw-actions">
            <button disabled={!selectedComponent?.preview} onClick={() => selectedComponent && patchSlot(selected.id, defaultSlotRect(selectedComponent, screen, { x: selected.x + selected.width / 2, y: selected.y + selected.height / 2 }))}>原始尺寸</button>
            <button onClick={() => patchSlot(selected.id, { x: 0, y: 0, width: screen.width, height: screen.height })}>铺满屏幕</button>
            <button onClick={() => patchSlot(selected.id, clampRect({ ...selected, x: (screen.width - selected.width) / 2 }, screen))}>水平居中</button>
            <button aria-label="上移一层" title="上移一层" onClick={() => reorder(selected.id, 1)}><ArrowUp size={13} /></button>
            <button aria-label="下移一层" title="下移一层" onClick={() => reorder(selected.id, -1)}><ArrowDown size={13} /></button>
            <button aria-label="复制组件" title="复制" onClick={() => duplicate(selected)}><Copy size={13} /></button>
            <button aria-label="删除组件" title="删除" className="danger" onClick={() => removeSlot(selected.id)}><Trash2 size={13} /></button>
          </div>
          <h3 className="pw-gap">参数</h3>
          {selectedComponent?.preview ? <ComponentParams component={selectedComponent} values={selected.params} set={params => patchSlot(selected.id, { params }, `params:${selected.id}`)} />
            : <p className="mw-tip">组件未安装或版本过旧，无法编辑参数。</p>}
        </section> : <section><h3>页面</h3><p className="mw-tip">点选屏幕上的组件调整位置、尺寸和参数。方向键微调，Shift 加速，Delete 删除。</p></section>}
        <section>
          <h3>生成布局代码</h3>
          <label className="pw-field"><span>页面标题</span><input value={data.title} maxLength={60} placeholder={node.name} onChange={e => set({ title: e.target.value }, 'title')} /></label>
          <label className="pw-field"><span>目录</span><span className="pw-slug"><code>ruojing-pages/</code><input aria-label="页面目录名" value={data.slug} maxLength={40}
            onChange={e => set({ slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '') }, 'slug')} /></span></label>
          <button className="pw-primary" disabled={exporting || !slots.length} onClick={() => void generate()}>
            {exporting ? <LoaderCircle size={14} className="spin" /> : <Code2 size={14} />}{exporting ? '正在生成…' : data.exported ? '重新生成布局代码' : '生成布局代码'}</button>
          {exportError && <p className="pw-warning" role="alert">{exportError}</p>}
          {stale && <p className="pw-warning">目录已改名，重新生成会写到新目录，旧目录 {exportedDir} 不会删除。</p>}
          {data.exported ? <div className="pw-usage">
            <p>已写入 <code>{data.exported.path}</code>、同目录的 index.html 与引用的图片。在画布上修改后重新生成即可；手改过的文件会先提示再覆盖。</p>
            <pre>{usage}</pre>
          </div> : <p className="mw-tip">生成 page.js（导出 mountPage），按设计屏幕等比缩放并居中，组件源码从 ruojing-components 引用。</p>}
        </section>
      </aside>
    </div>
  </Modal>
}
