import { lazy, Suspense, useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import {
  Box, Cylinder, Eraser, Flower, Grid2x2, Hand, House, Lamp, Layers, Map, MapPin, Minus, Mountain, Package, PaintBucket, Paintbrush, Plus,
  RotateCcw, RotateCw, Sailboat, Square, TreeDeciduous, TreePine, TriangleAlert, Type, type LucideIcon,
} from 'lucide-react'
import {
  MAP_LABEL_MAX, STAMPS, TERRAINS, cellCenter, drawRoom, elevationAt, fillRect, floodFill, lineCells, paintCells, paintElevation, setMapLabel, setStamp,
  type Cell,
} from '../canvas-tilemap'
import { buildMapScene, drawMapScene, pickSceneCell, type MapScene } from '../canvas-map-scene'
import type { CanvasLocation, CanvasStampKind, CanvasTerrain, CanvasTilemap } from '../types'
import './tilemap-editor.css'

const Tilemap3DPreview = lazy(() => import('./Tilemap3DPreview'))

type Shape = 'brush' | 'rect' | 'fill'
type Tool = 'pin' | 'pan' | 'terrain' | 'room' | 'label' | 'erase' | 'height' | CanvasStampKind
export type MapProjection = (point: Cell) => Cell

const STAMP_ICONS: Record<CanvasStampKind, LucideIcon> = {
  tree: TreeDeciduous, pine: TreePine, flower: Flower, lamp: Lamp,
  well: Cylinder, boat: Sailboat, crate: Package, hazard: TriangleAlert,
}

const PX = 16

function drawStamp(ctx: CanvasRenderingContext2D, kind: CanvasStampKind, x: number, y: number) {
  const X = x * PX, Y = y * PX
  if (kind === 'tree') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 7, Y + 10, 2, 5)
    ctx.fillStyle = '#3f9142'; ctx.beginPath(); ctx.arc(X + 8, Y + 6, 5, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#5cb35f'; ctx.beginPath(); ctx.arc(X + 6, Y + 4, 2, 0, Math.PI * 2); ctx.fill()
  } else if (kind === 'pine') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 7, Y + 12, 2, 3)
    ctx.fillStyle = '#2e7d4f'; ctx.beginPath(); ctx.moveTo(X + 8, Y + 1); ctx.lineTo(X + 3, Y + 13); ctx.lineTo(X + 13, Y + 13); ctx.closePath(); ctx.fill()
  } else if (kind === 'flower') {
    ctx.fillStyle = '#2e7d4f'; ctx.fillRect(X + 4, Y + 9, 2, 5); ctx.fillRect(X + 10, Y + 8, 2, 6)
    for (const [dx, dy, c] of [[4, 6, '#e26a9a'], [10, 5, '#f2d13d'], [7, 9, '#e26a9a']] as const) {
      ctx.fillStyle = c; ctx.fillRect(X + dx, Y + dy, 3, 3)
    }
  } else if (kind === 'lamp') {
    ctx.fillStyle = '#3d3f4f'; ctx.fillRect(X + 7, Y + 5, 2, 10); ctx.fillRect(X + 5, Y + 13, 6, 2)
    ctx.fillStyle = '#f7d354'; ctx.fillRect(X + 5, Y + 1, 6, 4)
  } else if (kind === 'well') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 3, Y + 2, 10, 3)
    ctx.fillStyle = '#8d8d99'; ctx.beginPath(); ctx.arc(X + 8, Y + 10, 5, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#3d3f4f'; ctx.beginPath(); ctx.arc(X + 8, Y + 10, 3, 0, Math.PI * 2); ctx.fill()
  } else if (kind === 'boat') {
    ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.moveTo(X + 9, Y + 2); ctx.lineTo(X + 9, Y + 9); ctx.lineTo(X + 3, Y + 9); ctx.closePath(); ctx.fill()
    ctx.fillStyle = '#a05a2c'; ctx.beginPath(); ctx.moveTo(X + 2, Y + 10); ctx.lineTo(X + 14, Y + 10); ctx.lineTo(X + 11, Y + 14); ctx.lineTo(X + 5, Y + 14); ctx.closePath(); ctx.fill()
  } else if (kind === 'crate') {
    ctx.fillStyle = '#b07842'; ctx.fillRect(X + 3, Y + 3, 10, 10)
    ctx.strokeStyle = '#6e4520'; ctx.strokeRect(X + 3.5, Y + 3.5, 9, 9)
    ctx.beginPath(); ctx.moveTo(X + 4, Y + 4); ctx.lineTo(X + 12, Y + 12); ctx.moveTo(X + 12, Y + 4); ctx.lineTo(X + 4, Y + 12); ctx.stroke()
  } else {
    ctx.fillStyle = '#e8c33a'; ctx.beginPath(); ctx.moveTo(X + 8, Y + 2); ctx.lineTo(X + 14, Y + 13); ctx.lineTo(X + 2, Y + 13); ctx.closePath(); ctx.fill()
    ctx.fillStyle = '#c03434'; ctx.fillRect(X + 7, Y + 6, 2, 4); ctx.fillRect(X + 7, Y + 11, 2, 2)
  }
}

function drawTilemap(ctx: CanvasRenderingContext2D, map: CanvasTilemap, grid: boolean) {
  for (let y = 0; y < map.rows; y++) for (let x = 0; x < map.cols; x++) {
    const t = map.tiles[y * map.cols + x] as CanvasTerrain
    ctx.fillStyle = TERRAINS[t]?.color ?? '#888'
    ctx.fillRect(x * PX, y * PX, PX, PX)
    if ((t === 'g' || t === 'f' || t === 'w') && (x * 11 + y * 7) % 5 < 2) {
      ctx.fillStyle = 'rgba(29,63,47,0.045)'; ctx.fillRect(x * PX, y * PX, PX, PX)
    }
    const h = elevationAt(map, x, y)
    if (h) {
      ctx.fillStyle = `rgba(255,246,192,${h * 0.085})`
      ctx.fillRect(x * PX, y * PX, PX, PX)
      ctx.fillStyle = 'rgba(61,77,50,.44)'
      if (y + 1 === map.rows || elevationAt(map, x, y + 1) < h) ctx.fillRect(x * PX, (y + 1) * PX - 2, PX, 2)
      if (x + 1 === map.cols || elevationAt(map, x + 1, y) < h) ctx.fillRect((x + 1) * PX - 1, y * PX, 1, PX)
    }
    if (t === 'w' && (x * 7 + y * 13) % 5 === 0) {
      ctx.strokeStyle = 'rgba(255,255,255,0.55)'; ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x * PX + 3, y * PX + 9); ctx.quadraticCurveTo(x * PX + 6, y * PX + 6, x * PX + 8, y * PX + 9)
      ctx.moveTo(x * PX + 8, y * PX + 9); ctx.quadraticCurveTo(x * PX + 11, y * PX + 12, x * PX + 13, y * PX + 9)
      ctx.stroke()
    }
    if (t === 'x') { ctx.fillStyle = 'rgba(255,255,255,0.12)'; ctx.fillRect(x * PX, y * PX, PX, 3) }
  }
  ctx.strokeStyle = 'rgba(0,0,0,0.06)'; ctx.lineWidth = 1; ctx.beginPath()
  for (let x = 1; x < map.cols; x++) { ctx.moveTo(x * PX + 0.5, 0); ctx.lineTo(x * PX + 0.5, map.rows * PX) }
  for (let y = 1; y < map.rows; y++) { ctx.moveTo(0, y * PX + 0.5); ctx.lineTo(map.cols * PX, y * PX + 0.5) }
  if (grid) ctx.stroke()
  for (const s of map.stamps) drawStamp(ctx, s.kind, s.x, s.y)
}

export default function TilemapEditor({
  name, tilemap, onChange, place, overlays,
}: {
  name: string
  tilemap: CanvasTilemap
  onChange: (next: CanvasTilemap) => void
  place?: (patch: Partial<CanvasLocation>) => void
  overlays: (project: MapProjection) => ReactNode
}) {
  const [tool, setTool] = useState<Tool>(place ? 'pin' : 'terrain')
  const [mode, setMode] = useState<'2D' | '3D'>('2D')
  const [turn, setTurn] = useState(0)
  const [grid, setGrid] = useState(true)
  const [zoom, setZoom] = useState(1)
  const [height, setHeight] = useState(1)
  const [terrain, setTerrain] = useState<CanvasTerrain>('w')
  const [shape, setShape] = useState<Shape>('brush')
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [draft, setDraft] = useState<CanvasTilemap | null>(null)
  const [hover, setHover] = useState<Cell | null>(null)
  const [focusCell, setFocusCell] = useState<Cell | null>(null)
  const draftRef = useRef<CanvasTilemap | null>(null)
  const stroke = useRef<Cell | null>(null)
  const [drag, setDrag] = useState<{ a: Cell; b: Cell } | null>(null)
  const dragRef = useRef<{ a: Cell; b: Cell } | null>(null)
  // 正在编辑的地名格子；文字框浮在该格上方，回车或失焦保存、Esc 放弃。
  const [naming, setNaming] = useState<(Cell & { text: string }) | null>(null)
  // 地名框在松开指针后才出现：按下时浏览器会把焦点移走，过早出现的输入框会被立刻失焦关闭。
  const pendingLabel = useRef<Cell | null>(null)
  const cancelNaming = useRef(false)
  const view = draft ?? tilemap
  const scene = useMemo(() => mode === '3D' ? buildMapScene(view, turn) : null, [mode, view, turn])
  const strokeScene = useRef<MapScene | null>(null)
  const activePointer = useRef<number | null>(null)
  const scrollArea = useRef<HTMLDivElement>(null)
  const panStart = useRef<{ x: number; y: number; left: number; top: number } | null>(null)
  const width = scene?.width ?? view.cols * PX, canvasHeight = scene?.height ?? view.rows * PX
  function projectPercent(point: Cell) {
    if (!scene) return point
    const p = scene.surfacePoint(point.x * view.cols / 100, point.y * view.rows / 100)
    return { x: p.x * 100 / scene.width, y: p.y * 100 / scene.height }
  }
  const position = (cell: Cell) => {
    const p = projectPercent(cellCenter(view, cell.x, cell.y))
    return { left: p.x + '%', top: p.y + '%' }
  }
  useEffect(() => {
    const ctx = canvasRef.current?.getContext('2d')
    if (!ctx) return
    if (scene) drawMapScene(ctx, scene, grid)
    else drawTilemap(ctx, view, grid)
  }, [view, scene, grid])
  const cellOf = (e: PointerEvent<HTMLCanvasElement>): Cell | null => {
    const r = e.currentTarget.getBoundingClientRect()
    const picking = strokeScene.current ?? scene
    if (picking) return pickSceneCell(picking, {
      x: (e.clientX - r.left) * picking.width / r.width,
      y: (e.clientY - r.top) * picking.height / r.height,
    })
    return {
      x: Math.min(view.cols - 1, Math.max(0, Math.floor(((e.clientX - r.left) / r.width) * view.cols))),
      y: Math.min(view.rows - 1, Math.max(0, Math.floor(((e.clientY - r.top) / r.height) * view.rows))),
    }
  }
  const down = (e: PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 || !e.isPrimary || activePointer.current !== null) return
    if (tool === 'pan' && scrollArea.current) {
      activePointer.current = e.pointerId
      e.currentTarget.setPointerCapture(e.pointerId)
      panStart.current = { x: e.clientX, y: e.clientY, left: scrollArea.current.scrollLeft, top: scrollArea.current.scrollTop }
      return
    }
    const cell = cellOf(e)
    if (!cell) return
    setFocusCell(cell)
    if (tool === 'pin') return place?.(cellCenter(view, cell.x, cell.y))
    if (tool === 'label') {
      pendingLabel.current = cell
      activePointer.current = e.pointerId
      e.currentTarget.setPointerCapture(e.pointerId)
      return
    }
    // 擦除先去掉图标；格子上只有地名时擦掉地名。
    if (tool === 'erase')
      return onChange(
        view.stamps.some((s) => s.x === cell.x && s.y === cell.y)
          ? setStamp(view, cell.x, cell.y, null)
          : setMapLabel(view, cell.x, cell.y, '')
      )
    if (tool === 'pan') return
    if (tool !== 'terrain' && tool !== 'room' && tool !== 'height') return onChange(setStamp(view, cell.x, cell.y, tool))
    if (tool === 'terrain' && shape === 'fill') return onChange(floodFill(view, cell, terrain))
    e.currentTarget.setPointerCapture(e.pointerId)
    activePointer.current = e.pointerId
    strokeScene.current = scene
    if (tool === 'room' || (tool === 'terrain' && shape === 'rect')) {
      dragRef.current = { a: cell, b: cell }
      setDrag(dragRef.current)
    } else {
      stroke.current = cell
      draftRef.current = tool === 'height' ? paintElevation(view, [cell], height) : paintCells(view, [cell], terrain)
      setDraft(draftRef.current)
    }
  }
  const move = (e: PointerEvent<HTMLCanvasElement>) => {
    if (!e.isPrimary || (activePointer.current !== null && activePointer.current !== e.pointerId)) return
    if (panStart.current && scrollArea.current) {
      scrollArea.current.scrollLeft = panStart.current.left + panStart.current.x - e.clientX
      scrollArea.current.scrollTop = panStart.current.top + panStart.current.y - e.clientY
      return
    }
    if (tool === 'pan') return
    const cell = cellOf(e)
    if (!cell) { setHover(null); return }
    setFocusCell(cell)
    if (cell.x !== hover?.x || cell.y !== hover?.y) setHover(cell)
    if (!stroke.current && !dragRef.current) return
    if (stroke.current) {
      if (cell.x === stroke.current.x && cell.y === stroke.current.y) return
      const cells = lineCells(stroke.current, cell)
      draftRef.current = tool === 'height' ? paintElevation(draftRef.current ?? view, cells, height) : paintCells(draftRef.current ?? view, cells, terrain)
      setDraft(draftRef.current)
      stroke.current = cell
    } else {
      dragRef.current = { a: dragRef.current!.a, b: cell }
      setDrag(dragRef.current)
    }
  }
  const up = (e: PointerEvent<HTMLCanvasElement>) => {
    if (activePointer.current !== e.pointerId) return
    activePointer.current = null
    panStart.current = null
    strokeScene.current = null
    if (pendingLabel.current) {
      const cell = pendingLabel.current
      pendingLabel.current = null
      cancelNaming.current = false
      setNaming({ ...cell, text: view.labels?.find((l) => l.x === cell.x && l.y === cell.y)?.text ?? '' })
    } else if (stroke.current) {
      stroke.current = null
      if (draftRef.current) onChange(draftRef.current)
      draftRef.current = null
      setDraft(null)
    } else if (dragRef.current) {
      const { a, b } = dragRef.current
      dragRef.current = null
      setDrag(null)
      onChange(tool === 'room' ? drawRoom(view, a, b) : fillRect(view, a, b, terrain))
    }
  }
  const toolButton = (id: Tool, label: string, icon: ReactNode) => (
    <button key={id} aria-label={label} title={label} disabled={id === 'pin' && !place} aria-pressed={tool === id} onClick={() => setTool(id)}>
      {icon}
      <span className="cv-tool-label">{label}</span>
    </button>
  )
  const focus = hover ?? (focusCell && focusCell.x < view.cols && focusCell.y < view.rows ? focusCell : null)
  const terrainAt = focus ? TERRAINS[view.tiles[focus.y * view.cols + focus.x] as CanvasTerrain]?.label : ''
  const stampAt = focus ? view.stamps.find((s) => s.x === focus.x && s.y === focus.y) : undefined
  const labelAt = focus ? view.labels?.find((l) => l.x === focus.x && l.y === focus.y) : undefined
  const selection = drag ?? (hover && { a: hover, b: hover })
  return (
    <section className="cv-map-studio">
      <header className="cv-map-head">
        <div className="cv-map-heading"><Map size={20} /><div><strong>{name}</strong><small>{view.cols} × {view.rows} 格 · {view.stamps.length} 个布景</small></div></div>
        <div className="cv-map-view-switch" role="group" aria-label="地图视图">
          <button aria-pressed={mode === '2D'} onClick={() => { setMode('2D'); setHover(null) }}><Layers size={15} />2D 平面</button>
          <button aria-pressed={mode === '3D'} onClick={() => { setMode('3D'); setHover(null) }}><Box size={15} />3D 立体</button>
        </div>
      </header>
      <div className="cv-map-workarea">
        <div className="cv-tilemap-tools" role="toolbar" aria-label="地图工具">
          <div className="cv-tilemap-group" role="group" aria-label="地形">
            <span className="cv-tilemap-group-title">地形</span>
            {(Object.entries(TERRAINS) as [CanvasTerrain, (typeof TERRAINS)[CanvasTerrain]][]).map(([t, info]) => (
              <button
                key={t}
                aria-label={info.label}
                aria-pressed={tool === 'terrain' && terrain === t}
                onClick={() => {
                  setTerrain(t)
                  setTool('terrain')
                }}
                title={info.label}
              >
                <span className="cv-terrain-swatch" style={{ background: info.color }} />
                <span className="cv-tool-label">{info.label}</span>
              </button>
            ))}
          </div>
          <div className="cv-tilemap-group" role="group" aria-label="笔刷">
            <span className="cv-tilemap-group-title">笔刷</span>
            <button aria-label="画笔" title="画笔" aria-pressed={tool === 'terrain' && shape === 'brush'} onClick={() => { setShape('brush'); setTool('terrain') }}>
              <Paintbrush size={14} />
              <span className="cv-tool-label">画笔</span>
            </button>
            <button aria-label="矩形" title="矩形" aria-pressed={tool === 'terrain' && shape === 'rect'} onClick={() => { setShape('rect'); setTool('terrain') }}>
              <Square size={14} />
              <span className="cv-tool-label">矩形</span>
            </button>
            <button aria-label="填充" title="把相连的同种地形整片替换" aria-pressed={tool === 'terrain' && shape === 'fill'} onClick={() => { setShape('fill'); setTool('terrain') }}>
              <PaintBucket size={14} />
              <span className="cv-tool-label">填充</span>
            </button>
          </div>
          <div className="cv-tilemap-group" role="group" aria-label="布置">
            <span className="cv-tilemap-group-title">布置</span>
            {toolButton('pin', '放置地点', <MapPin size={14} />)}
            {toolButton('label', '地名', <Type size={14} />)}
            {toolButton('room', '房间', <House size={14} />)}
            {(Object.entries(STAMPS) as [CanvasStampKind, (typeof STAMPS)[CanvasStampKind]][]).map(([kind, info]) => {
              const Icon = STAMP_ICONS[kind]
              return toolButton(kind, info.label, <Icon size={14} />)
            })}
            {toolButton('erase', '擦除图标', <Eraser size={14} />)}
          </div>
          <div className="cv-tilemap-group cv-height-tools" role="group" aria-label="地形高度">
            {toolButton('height', '高程笔刷', <Mountain size={14} />)}
            <select aria-label="绘制高度" value={height} onChange={e => { setHeight(Number(e.target.value)); setTool('height') }}>
              {[0, 1, 2, 3, 4].map(h => <option key={h} value={h}>{h === 0 ? '平地 · 0 层' : `高程 · ${h} 层`}</option>)}
            </select>
          </div>
        </div>
        <div className="cv-map-stage">
          <div className="cv-map-view-tools">
            {scene && <>
              <button aria-label="向左旋转地图" title="向左旋转地图" onClick={() => { setTurn((turn + 3) % 4); setHover(null) }}><RotateCcw size={15} /></button>
              <span>{['东南', '东北', '西北', '西南'][turn]}视角</span>
              <button aria-label="向右旋转地图" title="向右旋转地图" onClick={() => { setTurn((turn + 1) % 4); setHover(null) }}><RotateCw size={15} /></button>
            </>}
            <button aria-label="缩小地图" title="缩小地图" disabled={zoom === 1} onClick={() => setZoom(zoom - 0.5)}><Minus size={14} /></button>
            <span>{zoom * 100}%</span>
            <button aria-label="放大地图" title="放大地图" disabled={zoom === 3} onClick={() => setZoom(zoom + 0.5)}><Plus size={14} /></button>
            <button aria-label="平移地图" title="平移地图" aria-pressed={tool === 'pan'} onClick={() => { setTool('pan'); setHover(null) }}><Hand size={14} /></button>
            <button aria-pressed={grid} onClick={() => setGrid(!grid)}><Grid2x2 size={14} />网格</button>
          </div>
          <div className="cv-map-scroll" ref={scrollArea}>
          <div className="cv-world-map cv-tilemap-box" aria-label="地点地图" data-mode={mode} data-tool={tool} style={{ aspectRatio: `${width} / ${canvasHeight}`, width: zoom * 100 + '%' }}>
            {scene && <Suspense fallback={null}><Tilemap3DPreview map={view} turn={turn} grid={grid} /></Suspense>}
            <canvas
              ref={canvasRef}
              className="cv-tilemap"
              aria-label={scene ? '三维图块地图' : '图块地图'}
              width={width}
              height={canvasHeight}
              onPointerDown={down}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={(e) => {
                if (activePointer.current !== e.pointerId) return
                activePointer.current = null
                panStart.current = null
                pendingLabel.current = null
                stroke.current = null
                strokeScene.current = null
                draftRef.current = null
                dragRef.current = null
                setDraft(null)
                setDrag(null)
                setHover(null)
              }}
              onPointerLeave={() => setHover(null)}
            />
            {scene && (hover || drag) && (
              <svg className="cv-map-selection" viewBox={`0 0 ${width} ${canvasHeight}`} aria-hidden="true">
                {scene.solids.filter(({ cell }) => drag
                  ? cell.x >= Math.min(drag.a.x, drag.b.x) && cell.x <= Math.max(drag.a.x, drag.b.x) && cell.y >= Math.min(drag.a.y, drag.b.y) && cell.y <= Math.max(drag.a.y, drag.b.y)
                  : cell.x === hover?.x && cell.y === hover?.y
                ).map(s => <polygon key={s.cell.x + ':' + s.cell.y} points={s.top.map(p => p.x + ',' + p.y).join(' ')} />)}
              </svg>
            )}
            {!scene && selection && (
              <div
                className="cv-tilemap-preview"
                style={{
                  left: `${(Math.min(selection.a.x, selection.b.x) / view.cols) * 100}%`,
                  top: `${(Math.min(selection.a.y, selection.b.y) / view.rows) * 100}%`,
                  width: `${((Math.abs(selection.b.x - selection.a.x) + 1) / view.cols) * 100}%`,
                  height: `${((Math.abs(selection.b.y - selection.a.y) + 1) / view.rows) * 100}%`,
                }}
              />
            )}
            {view.labels?.map((l) => (
              <span
                key={l.x + ':' + l.y}
                className="cv-map-label"
                style={position(l)}
              >
                {l.text}
              </span>
            ))}
            {overlays(projectPercent)}
            {naming && (
              <input
                key={naming.x + ':' + naming.y}
                className="cv-map-label-input"
                aria-label="地名文字"
                autoFocus
                maxLength={MAP_LABEL_MAX}
                placeholder="如：码头"
                value={naming.text}
                style={position(naming)}
                onChange={(e) => setNaming({ ...naming, text: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') e.currentTarget.blur()
                  if (e.key === 'Escape') {
                    // 不让 Esc 冒泡关闭整个弹窗；放弃本次输入。
                    e.stopPropagation()
                    cancelNaming.current = true
                    e.currentTarget.blur()
                  }
                }}
                onBlur={() => {
                  if (!cancelNaming.current) onChange(setMapLabel(view, naming.x, naming.y, naming.text))
                  cancelNaming.current = false
                  setNaming(null)
                }}
              />
            )}
          </div>
          </div>
        </div>
        <aside className="cv-map-inspector" aria-label="格子信息">
          <header>
            <strong>场景检查器</strong>
            <small>{focus ? `${focus.x + 1} : ${focus.y + 1}` : '—'}</small>
          </header>
          <dl>
            <div><dt>地貌</dt><dd>{terrainAt || '—'}</dd></div>
            <div><dt>高程</dt><dd>{focus ? `${elevationAt(view, focus.x, focus.y)} 层` : '—'}</dd></div>
            <div><dt>布景</dt><dd>{stampAt ? STAMPS[stampAt.kind].label : '—'}</dd></div>
            <div><dt>地名</dt><dd>{labelAt?.text || '—'}</dd></div>
          </dl>
        </aside>
      </div>
    </section>
  )
}
