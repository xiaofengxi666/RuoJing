// 画布的右键菜单、缩放菜单与小地图。交互设计参考 Dify 工作流画布（右键菜单、对齐分布、缩放预设、MiniMap），未复制代码。
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, ReactNode, RefObject } from 'react'
import {
  AlignCenterHorizontal, AlignCenterVertical, AlignEndHorizontal, AlignEndVertical, AlignHorizontalDistributeCenter, AlignStartHorizontal,
  AlignStartVertical, AlignVerticalDistributeCenter, Check, CopyPlus, Download, LayoutGrid, Layers, LoaderCircle, Maximize, Minus, Plus, Sparkles, Ungroup,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ZOOM_PRESETS, minimapFrame, unionRects } from '../../canvas'
import type { AlignMode, Rect } from '../../canvas'
import type { CanvasNode, CanvasViewport } from '../../types'

export type MenuEntry = { label: string; icon: LucideIcon; keys?: string; danger?: boolean; disabled?: boolean; run: () => void } | 'sep'

const focusable = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>('[role=menuitem]:not(:disabled)')]

/** 菜单共用行为：打开时聚焦第一项，方向键切换，Esc 或点到外面（ignore 选中的触发按钮除外）关闭。 */
function useMenu(ref: RefObject<HTMLDivElement | null>, onClose: () => void, ignore?: string) {
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const down = (e: PointerEvent) => {
      const target = e.target as Element | null
      if (ref.current?.contains(target) || (ignore && target?.closest(ignore))) return
      close.current()
    }
    addEventListener('pointerdown', down, true)
    return () => removeEventListener('pointerdown', down, true)
  }, [ref, ignore])
  // 键盘事件不再冒泡到画布的全局快捷键，避免方向键同时移动节点。
  return (e: ReactKeyboardEvent) => {
    e.stopPropagation()
    const items = ref.current ? focusable(ref.current) : []
    const i = items.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const step = e.key === 'ArrowDown' ? 1 : -1
      items[i < 0 ? (step > 0 ? 0 : items.length - 1) : (i + step + items.length) % items.length]?.focus()
    } else if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); items[e.key === 'Home' ? 0 : items.length - 1]?.focus() }
    else if (e.key === 'Escape') { e.preventDefault(); close.current() }
  }
}

/** 画布内的浮层菜单：在 (x, y) 打开，超出画布时收回可见区域。 */
export function FloatingMenu({ x, y, bounds, label, className = 'cv-ctx', onClose, children }:
  { x: number; y: number; bounds: { w: number; h: number }; label: string; className?: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState({ left: x, top: y })
  const keys = useMenu(ref, onClose)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    setPos({ left: Math.max(8, Math.min(x, bounds.w - el.offsetWidth - 8)), top: Math.max(8, Math.min(y, bounds.h - el.offsetHeight - 8)) })
    focusable(el)[0]?.focus({ preventScroll: true })
  }, [x, y, bounds.w, bounds.h])
  return <div ref={ref} className={className + ' cv-ui'} style={pos} role="menu" aria-label={label} onKeyDown={keys}
    onContextMenu={e => e.preventDefault()}>{children}</div>
}

export function MenuItems({ items, close }: { items: MenuEntry[]; close: () => void }) {
  return <>{items.map((item, i) => item === 'sep' ? <i key={'sep' + i} className="cv-ctx-sep" role="separator" /> : (
    <button key={item.label} type="button" role="menuitem" className={item.danger ? 'danger' : ''} disabled={item.disabled}
      onClick={() => { close(); item.run() }}>
      <item.icon size={14} /><span>{item.label}</span>{item.keys && <kbd>{item.keys}</kbd>}
    </button>
  ))}</>
}

const ALIGN: { mode: AlignMode; icon: LucideIcon; label: string }[] = [
  { mode: 'left', icon: AlignStartVertical, label: '左对齐' },
  { mode: 'center', icon: AlignCenterVertical, label: '水平居中' },
  { mode: 'right', icon: AlignEndVertical, label: '右对齐' },
  { mode: 'distribute-x', icon: AlignHorizontalDistributeCenter, label: '水平等距分布' },
  { mode: 'top', icon: AlignStartHorizontal, label: '顶部对齐（连线拉直）' },
  { mode: 'middle', icon: AlignCenterHorizontal, label: '垂直居中' },
  { mode: 'bottom', icon: AlignEndHorizontal, label: '底部对齐' },
  { mode: 'distribute-y', icon: AlignVerticalDistributeCenter, label: '垂直等距分布' },
]

/** 多选时的对齐 / 分布按钮组；分布至少需要 3 个节点。 */
export function AlignGrid({ count, onAlign }: { count: number; onAlign: (mode: AlignMode) => void }) {
  return <>
    <small className="cv-ctx-label">对齐与分布 · {count} 个节点</small>
    <div className="cv-ctx-align" role="group" aria-label="对齐与分布">
      {ALIGN.map(a => <button key={a.mode} type="button" role="menuitem" title={a.label} aria-label={a.label}
        disabled={a.mode.startsWith('distribute') && count < 3} onClick={() => onAlign(a.mode)}><a.icon size={15} /></button>)}
    </div>
    <i className="cv-ctx-sep" role="separator" />
  </>
}

export function SelectionToolbar({ box, stage, group, downloading, canEditWithAI, onOrganize, onEditWithAI, onDownload, onGroup, onSaveAsset, onUngroup }: {
  box: Rect; stage: { w: number; h: number }; group: string | null; downloading: boolean; canEditWithAI: boolean
  onOrganize: () => void; onEditWithAI: () => void; onDownload: () => void; onGroup: () => void; onSaveAsset: () => void; onUngroup: () => void
}) {
  const bar = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0, topLimit: 8, bottomLimit: stage.h - 8 })
  useLayoutEffect(() => {
    const el = bar.current!
    const canvas = el.parentElement!
    const viewControls = canvas.querySelector<HTMLElement>('.cv-edge-mode')
    const dock = canvas.querySelector<HTMLElement>('.cv-toolbar')
    const measure = () => setSize({
      w: el.offsetWidth, h: el.offsetHeight,
      topLimit: viewControls ? viewControls.offsetTop + viewControls.offsetHeight + 8 : 8,
      bottomLimit: (dock?.offsetTop ?? canvas.clientHeight) - 8,
    })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    observer.observe(canvas)
    if (viewControls) observer.observe(viewControls)
    if (dock) observer.observe(dock)
    return () => observer.disconnect()
  }, [])

  const left = Math.max(8, Math.min(box.x + (box.w - size.w) / 2, stage.w - size.w - 8))
  // 先放在选框上方，空间不足时移到下方，并避开画布两端的工具条。
  const minTop = Math.max(8, Math.min(size.topLimit, stage.h - size.h - 8))
  const maxTop = Math.max(minTop, size.bottomLimit - size.h)
  const above = Math.max(minTop, box.y - size.h - 26), below = box.y + box.h + 16
  const top = above + size.h + (group ? 21 : 4) > box.y && below <= maxTop ? Math.max(minTop, below) : Math.min(above, maxTop)
  function toolbarKeys(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key === ' ') e.stopPropagation()
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    e.preventDefault(); e.stopPropagation()
    const buttons = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    buttons[(index + (e.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length]?.focus()
  }
  return <div ref={bar} className="cv-selection-toolbar cv-ui" role="toolbar" aria-label={group ? '分组操作' : '所选节点操作'} style={{ left, top }} onKeyDown={toolbarKeys}>
    {group && <span className="cv-group-swatch" aria-hidden="true" />}
    <button type="button" title="整理所选节点" aria-label="整理" onClick={onOrganize}><LayoutGrid size={15} /><span>整理</span></button>
    <button type="button" title={canEditWithAI ? 'AI 编辑所选节点' : '选区中只有便签'} aria-label="AI 编辑所选节点"
      disabled={!canEditWithAI} onClick={onEditWithAI}><Sparkles size={15} /><span>AI 编辑</span></button>
    <button type="button" title="批量下载" aria-label="批量下载" disabled={downloading} onClick={onDownload}>
      {downloading ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />}<span>批量下载</span></button>
    {!group && <button type="button" title="创建分组" aria-label="创建分组" onClick={onGroup}><Layers size={15} /><span>创建分组</span></button>}
    <button type="button" title="存为组合资产" aria-label="存为组合资产" onClick={onSaveAsset}><CopyPlus size={15} /><span>存为组合资产</span></button>
    {group && <button type="button" title="取消分组" aria-label="取消分组" onClick={onUngroup}><Ungroup size={15} /><span>取消分组</span></button>}
  </div>
}

/** 缩放菜单：从工具栏的百分比按钮向上弹出。 */
export function ZoomMenu({ zoom, onZoom, onStep, onFit, onClose }:
  { zoom: number; onZoom: (z: number) => void; onStep: (dir: 1 | -1) => void; onFit: () => void; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const keys = useMenu(ref, onClose, '.cv-zoom-wrap')
  useLayoutEffect(() => { if (ref.current) focusable(ref.current)[0]?.focus({ preventScroll: true }) }, [])
  const hint: Record<number, string> = { 0.5: 'Shift 5', 1: 'Shift 1' }
  const entries: MenuEntry[] = [
    { label: '放大', icon: Plus, keys: 'Ctrl +', run: () => onStep(1) },
    { label: '缩小', icon: Minus, keys: 'Ctrl -', run: () => onStep(-1) },
    { label: '适配视图', icon: Maximize, keys: 'Ctrl 1', run: onFit },
    'sep',
  ]
  return (
    <div ref={ref} className="cv-ctx cv-zoom-menu cv-ui" role="menu" aria-label="缩放" onKeyDown={keys}>
      <MenuItems items={entries} close={() => {}} />
      {ZOOM_PRESETS.map(z => (
        <button key={z} type="button" role="menuitem" aria-checked={Math.abs(zoom - z) < 0.005} onClick={() => onZoom(z)}>
          {Math.abs(zoom - z) < 0.005 ? <Check size={14} /> : <i className="cv-ctx-blank" />}<span>{Math.round(z * 100)}%</span>{hint[z] && <kbd>{hint[z]}</kbd>}
        </button>
      ))}
    </div>
  )
}

/** 小地图：显示全部节点与当前视野；点击跳转，拖动平移。 */
export function Minimap({ nodes, rectOf, selection, viewport, stage, onViewport }: {
  nodes: CanvasNode[]; rectOf: (n: CanvasNode) => Rect; selection: Set<string>; viewport: CanvasViewport
  stage: { w: number; h: number }; onViewport: (v: CanvasViewport) => void
}) {
  const view = { x: -viewport.x / viewport.zoom, y: -viewport.y / viewport.zoom, w: stage.w / viewport.zoom, h: stage.h / viewport.zoom }
  const rects = nodes.map(n => [n, rectOf(n)] as const)
  const width = Math.min(200, Math.round(stage.w / 5))
  const size = { w: width, h: Math.round(width * .66) }
  const f = minimapFrame(unionRects(rects.map(r => r[1])), view, size)
  const mini = (r: Rect) => ({ x: r.x * f.scale + f.ox, y: r.y * f.scale + f.oy, width: Math.max(2, r.w * f.scale), height: Math.max(2, r.h * f.scale) })
  const v = mini(view)
  function down(e: ReactPointerEvent<SVGSVGElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const el = e.currentTarget, box = el.getBoundingClientRect(), frame = f, zoom = viewport.zoom
    const px = e.clientX - box.left, py = e.clientY - box.top
    let start = viewport
    // 点在视野框外先跳过去；拖动期间沿用按下时的比例，避免视野变化导致小地图缩放抖动。
    if (px < v.x || px > v.x + v.width || py < v.y || py > v.y + v.height) {
      const wx = (px - frame.ox) / frame.scale, wy = (py - frame.oy) / frame.scale
      start = { zoom, x: stage.w / 2 - wx * zoom, y: stage.h / 2 - wy * zoom }
      onViewport(start)
    }
    const x0 = e.clientX, y0 = e.clientY
    el.setPointerCapture(e.pointerId)
    const move = (ev: PointerEvent) => onViewport({ zoom, x: start.x - (ev.clientX - x0) / frame.scale * zoom, y: start.y - (ev.clientY - y0) / frame.scale * zoom })
    const end = () => {
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', end)
      el.removeEventListener('pointercancel', end)
    }
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', end)
    el.addEventListener('pointercancel', end)
  }
  return (
    <div className="cv-minimap cv-ui" title="小地图：点击跳转，拖动平移">
      <svg width={size.w} height={size.h} role="img" aria-label="画布小地图" onPointerDown={down}>
        {rects.map(([n, r]) => <rect key={n.id} className={'cv-mini-node' + (selection.has(n.id) ? ' selected' : '')} data-type={n.type} rx={2} {...mini(r)} />)}
        <path className="cv-mini-mask" fillRule="evenodd" d={`M0 0H${size.w}V${size.h}H0Z M${v.x} ${v.y}h${v.width}v${v.height}h${-v.width}Z`} />
        <rect className="cv-mini-view" rx={3} {...v} />
      </svg>
    </div>
  )
}
