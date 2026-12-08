import { lazy, Suspense, useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import {
  Box, Cylinder, Eraser, Flower, Grid2x2, Hand, House, Lamp, Layers, MapPin, Minus, Mountain, Package, PaintBucket, Paintbrush, Plus,
  RotateCcw, RotateCw, Sailboat, Square, TreeDeciduous, TreePine, TriangleAlert, Type, type LucideIcon,
} from 'lucide-react'
import {
  MAP_LABEL_MAX, STAMPS, TERRAINS, cellCenter, drawRoom, elevationAt, fillRect, floodFill, lineCells, paintCells, paintElevation, setMapLabel, setStamp,
  type Cell,
} from '../../canvas-tilemap'
import { buildMapScene, drawMapScene, pickSceneCell, type MapScene } from '../../canvas-map-scene'
import { TILE_PX, drawTilemap } from './tilemap-render'
import type { CanvasLocation, CanvasStampKind, CanvasTerrain, CanvasTilemap } from '../../types'
import './tilemap-editor.css'

const Tilemap3DPreview = lazy(() => import('./Tilemap3DPreview'))

type Shape = 'brush' | 'rect' | 'fill'
export type MapTool = 'pin' | 'pan' | 'terrain' | 'room' | 'label' | 'erase' | 'height' | CanvasStampKind
export type MapProjection = (point: Cell) => Cell

const STAMP_ICONS: Record<CanvasStampKind, LucideIcon> = {
  tree: TreeDeciduous, pine: TreePine, flower: Flower, lamp: Lamp,
  well: Cylinder, boat: Sailboat, crate: Package, hazard: TriangleAlert,
}

export default function TilemapEditor({
  tilemap, onChange, place, placeName, tool, setTool, overlays,
}: {
  tilemap: CanvasTilemap
  onChange: (next: CanvasTilemap) => void
  place?: (patch: Partial<CanvasLocation>) => void
  placeName?: string
  tool: MapTool
  setTool: (tool: MapTool) => void
  overlays: (project: MapProjection) => ReactNode
}) {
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
  const width = scene?.width ?? view.cols * TILE_PX, canvasHeight = scene?.height ?? view.rows * TILE_PX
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
    const cell = cellOf(e)
    if (cell) setFocusCell(cell)
    if (tool === 'pan') {
      if (!scrollArea.current) return
      activePointer.current = e.pointerId
      e.currentTarget.setPointerCapture(e.pointerId)
      panStart.current = { x: e.clientX, y: e.clientY, left: scrollArea.current.scrollLeft, top: scrollArea.current.scrollTop }
      return
    }
    if (!cell) return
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
  const toolButton = (id: MapTool, label: string, icon: ReactNode) => (
    <button key={id} aria-label={label} title={label} disabled={id === 'pin' && !place} aria-pressed={tool === id} onClick={() => setTool(id)}>
      {icon}
      <span className="cv-tool-label">{label}</span>
    </button>
  )
  const focus = hover ?? (focusCell && focusCell.x < view.cols && focusCell.y < view.rows ? focusCell : null)
  const terrainAt = focus ? TERRAINS[view.tiles[focus.y * view.cols + focus.x] as CanvasTerrain]?.label : ''
  const stampAt = focus ? view.stamps.find((s) => s.x === focus.x && s.y === focus.y) : undefined
  const labelAt = focus ? view.labels?.find((l) => l.x === focus.x && l.y === focus.y) : undefined
  const decorating = tool in STAMP_ICONS || tool === 'erase'
  const selection = drag ?? (hover && { a: hover, b: hover })
  return (
    <section className="cv-map-studio" aria-label="图块编辑器">
      <header className="cv-map-palette">
        <div className="cv-map-head">
          <div className="cv-tilemap-tools" role="group" aria-label="地图工具">
            <button aria-pressed={tool === 'pan'} title="浏览地点，放大后可拖动平移" onClick={() => setTool('pan')}><Hand size={15} />浏览</button>
            <button aria-pressed={tool === 'terrain' || tool === 'room'} onClick={() => setTool('terrain')}><Paintbrush size={15} />地形</button>
            <button aria-pressed={decorating} onClick={() => setTool(decorating ? tool : 'tree')}><TreePine size={15} />布景</button>
            {toolButton('pin', '放置地点', <MapPin size={15} />)}
            {toolButton('label', '地名', <Type size={15} />)}
            {toolButton('height', '高程', <Mountain size={15} />)}
          </div>
          <div className="cv-map-view-switch" role="group" aria-label="地图视图">
            <button aria-label="2D 平面" aria-pressed={mode === '2D'} onClick={() => { setMode('2D'); setHover(null) }}><Layers size={14} />2D</button>
            <button aria-label="3D 立体" aria-pressed={mode === '3D'} onClick={() => { setMode('3D'); setHover(null) }}><Box size={14} />3D</button>
          </div>
        </div>
        {(tool === 'terrain' || tool === 'room') && <div className="cv-map-options">
          <div role="group" aria-label="地形材料">
            {(Object.entries(TERRAINS) as [CanvasTerrain, (typeof TERRAINS)[CanvasTerrain]][]).map(([t, info]) =>
              <button key={t} aria-pressed={tool === 'terrain' && terrain === t} onClick={() => { setTerrain(t); setTool('terrain') }}>
                <span className="cv-terrain-swatch" style={{ background: info.color }} />{info.label}</button>)}
          </div>
          <div role="group" aria-label="笔刷">
            {([['brush', '画笔', Paintbrush], ['rect', '矩形', Square], ['fill', '填充', PaintBucket]] as const).map(([id, label, Icon]) =>
              <button key={id} title={label} aria-label={label} aria-pressed={tool === 'terrain' && shape === id}
                onClick={() => { setShape(id); setTool('terrain') }}><Icon size={15} /></button>)}
            {toolButton('room', '房间', <House size={14} />)}
          </div>
        </div>}
        {decorating && <div className="cv-map-options"><div role="group" aria-label="布景图标">
          {(Object.entries(STAMPS) as [CanvasStampKind, (typeof STAMPS)[CanvasStampKind]][]).map(([kind, info]) => {
            const Icon = STAMP_ICONS[kind]
            return toolButton(kind, info.label, <Icon size={14} />)
          })}
          {toolButton('erase', '擦除图标', <Eraser size={14} />)}
        </div></div>}
        {tool === 'height' && <div className="cv-map-options"><label>绘制高度
          <select value={height} onChange={e => setHeight(Number(e.target.value))}>
            {[0, 1, 2, 3, 4].map(h => <option key={h} value={h}>{h === 0 ? '平地' : h + ' 层'}</option>)}
          </select></label></div>}
      </header>
      <div className="cv-map-stage">
        <div className="cv-map-scroll" ref={scrollArea}>
          <div className="cv-world-map cv-tilemap-box" aria-label="地点地图" data-mode={mode} data-tool={tool} data-zoom={zoom}
            style={{ aspectRatio: `${width} / ${canvasHeight}`, width: `calc(min(100cqw, ${100 * width / canvasHeight}cqh) * ${zoom})` }}>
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
      <footer className="cv-map-status">
        <span className="cv-map-readout" aria-label="格子信息">{focus
          ? [`第 ${focus.x + 1} 列 · 第 ${focus.y + 1} 行`, terrainAt, elevationAt(view, focus.x, focus.y) + ' 层', stampAt && STAMPS[stampAt.kind].label, labelAt?.text].filter(Boolean).join(' · ')
          : tool === 'pin' && placeName ? `点选格子放置「${placeName}」` : tool === 'label' ? '点选格子输入地名' : '点选格子查看地形'}</span>
        <div className="cv-map-view-tools" role="group" aria-label="地图视口">
          {scene && <>
            <button aria-label="向左旋转地图" title="向左旋转地图" onClick={() => { setTurn((turn + 3) % 4); setHover(null) }}><RotateCcw size={15} /></button>
            <span>{['东南', '东北', '西北', '西南'][turn]}</span>
            <button aria-label="向右旋转地图" title="向右旋转地图" onClick={() => { setTurn((turn + 1) % 4); setHover(null) }}><RotateCw size={15} /></button>
          </>}
          <button aria-label="网格" title="网格" aria-pressed={grid} onClick={() => setGrid(!grid)}><Grid2x2 size={15} /></button>
          <button aria-label="缩小地图" title="缩小地图" disabled={zoom === 1} onClick={() => setZoom(zoom - 0.5)}><Minus size={14} /></button>
          <span>{zoom * 100}%</span>
          <button aria-label="放大地图" title="放大地图" disabled={zoom === 3} onClick={() => setZoom(zoom + 0.5)}><Plus size={14} /></button>
        </div>
      </footer>
    </section>
  )
}
