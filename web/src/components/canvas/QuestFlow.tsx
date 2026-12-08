import { useEffect, useId, useRef, useState, type PointerEvent } from 'react'
import { MapPin, Plus, TriangleAlert } from 'lucide-react'
import { questLanes, questStatuses, questStatusOf, type QuestBoard, type QuestLane } from '../../canvas-design'
import type { CanvasNode } from '../../types'

type Rule = Extract<CanvasNode, { type: 'rule' }>

interface QuestFlowProps {
  quests: Rule[]
  board: QuestBoard
  selected?: string
  /** 刚新建的任务，短暂高亮提示位置。 */
  fresh?: string
  places: Map<string, string[]>
  flagged: Set<string>
  matches?: Set<string>
  onSelect: (id: string) => void
  onAdd: (lane: QuestLane) => void
  /** 从卡片拖出的连线落在另一张卡片上：接为后续任务。 */
  onLink: (from: string, to: string) => void
  /** 连线落在泳道空白处（或直接点击连接点）：在该泳道新建后续任务。 */
  onAddAfter: (from: string, lane: QuestLane) => void
}

const CARD_W = 172,
  CARD_H = 66,
  GAP_X = 52,
  GAP_Y = 12,
  PAD = 12,
  HEAD_W = 118,
  PORT = 14,
  // 指针移动不足这个距离视为点击连接点。
  DRAG_MIN = 6
const LANES = Object.keys(questLanes) as QuestLane[]

type Drag = { from: string; x: number; y: number; moved: boolean }
type Drop = { kind: 'link'; to: string } | { kind: 'new'; lane: QuestLane } | null

/**
 * 主线 / 支线 / 隐藏三条泳道，任务按剧情先后从左到右排开，连线表示「完成后解锁」，
 * 跨泳道的分支也画在同一张图里。整张图在自身容器里横向滚动，不撑宽弹窗。
 * 每张卡片右侧有连接点：拖到另一张卡片上即连接后续任务，拖到泳道空白处即新建一个后续任务。
 */
export default function QuestFlow({ quests, board, selected, fresh, places, flagged, matches, onSelect, onAdd, onLink, onAddAfter }: QuestFlowProps) {
  const marker = 'quest-arrow-' + useId().replace(/[^A-Za-z0-9_-]/g, '')
  const boardRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const board = boardRef.current, viewport = board?.parentElement
    const card = board?.querySelector<HTMLElement>('.cv-quest-card[aria-pressed="true"]')
    if (!viewport || !card) return
    function reveal() {
      if (!viewport || !card) return
      const left = card.offsetLeft, top = card.offsetTop
      if (left < viewport.scrollLeft || left + card.offsetWidth > viewport.scrollLeft + viewport.clientWidth)
        viewport.scrollLeft = left - (viewport.clientWidth - card.offsetWidth) / 2
      if (top < viewport.scrollTop || top + card.offsetHeight > viewport.scrollTop + viewport.clientHeight)
        viewport.scrollTop = top - (viewport.clientHeight - card.offsetHeight) / 2
    }
    reveal()
    const observer = new ResizeObserver(reveal)
    observer.observe(viewport)
    return () => observer.disconnect()
  }, [selected])
  const [drag, setDrag] = useState<Drag | null>(null)
  const byId = new Map(quests.map((q) => [q.id, q]))
  const laneTop = new Map<QuestLane, number>()
  const laneHeight = (lane: QuestLane) => board.laneRows[lane] * CARD_H + (board.laneRows[lane] - 1) * GAP_Y + PAD * 2
  let height = 0
  for (const lane of LANES) {
    laneTop.set(lane, height)
    height += laneHeight(lane)
  }
  // 末尾多留一列空位，方便把新任务拖到最右侧。
  const width = HEAD_W + GAP_X / 2 + (board.columns + 1) * (CARD_W + GAP_X)
  const at = new Map(
    board.placements.map((p) => [
      p.id,
      {
        lane: p.lane,
        x: HEAD_W + GAP_X / 2 + p.column * (CARD_W + GAP_X),
        y: laneTop.get(p.lane)! + PAD + p.row * (CARD_H + GAP_Y)
      }
    ])
  )
  const links = quests.flatMap((q) =>
    (q.data.quest?.next ?? []).flatMap((t) => (at.has(t) && t !== q.id ? [{ from: q.id, to: t }] : []))
  )

  /** 板面坐标（随滚动换算）。 */
  function point(e: PointerEvent) {
    const r = boardRef.current!.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }
  function dropAt(d: Drag): Drop {
    if (d.x < 0 || d.y < 0 || d.x > width || d.y > height) return null
    for (const [id, p] of at)
      if (d.x >= p.x && d.x <= p.x + CARD_W && d.y >= p.y && d.y <= p.y + CARD_H) return id === d.from ? null : { kind: 'link', to: id }
    const lane = LANES.find((l) => d.y >= laneTop.get(l)! && d.y < laneTop.get(l)! + laneHeight(l))
    return lane ? { kind: 'new', lane } : null
  }
  const target = drag?.moved ? dropAt(drag) : null
  const linked = target?.kind === 'link' && !!byId.get(drag!.from)?.data.quest?.next.includes(target.to)

  function start(e: PointerEvent<HTMLButtonElement>, id: string) {
    if (e.button !== 0) return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({ from: id, ...point(e), moved: false })
  }
  function move(e: PointerEvent<HTMLButtonElement>) {
    if (!drag) return
    const p = point(e),
      origin = at.get(drag.from)!
    const moved = drag.moved || Math.hypot(p.x - (origin.x + CARD_W), p.y - (origin.y + CARD_H / 2)) > DRAG_MIN
    setDrag({ ...drag, ...p, moved })
  }
  function end(e: PointerEvent<HTMLButtonElement>) {
    if (!drag) return
    const d = { ...drag, ...point(e) }
    setDrag(null)
    if (!d.moved) return onAddAfter(d.from, at.get(d.from)!.lane)
    const drop = dropAt(d)
    if (drop?.kind === 'link') onLink(d.from, drop.to)
    else if (drop?.kind === 'new') onAddAfter(d.from, drop.lane)
  }

  const curve = (x1: number, y1: number, x2: number, y2: number) => {
    const bend = Math.max(28, Math.abs(x2 - x1) / 2)
    return `M${x1} ${y1} C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`
  }
  const source = drag && at.get(drag.from)
  // 拖到空白处时，在落点所在泳道预览一张新任务卡片。
  const ghost =
    drag && target?.kind === 'new'
      ? {
          lane: target.lane,
          x: Math.max(HEAD_W + 4, Math.min(width - CARD_W - 4, drag.x - CARD_W / 2)),
          y: Math.max(laneTop.get(target.lane)! + 4, Math.min(laneTop.get(target.lane)! + laneHeight(target.lane) - CARD_H - 4, drag.y - CARD_H / 2))
        }
      : null
  return (
    <div className="cv-quest-lanes cv-quest-flow" role="group" aria-label="任务流程图" data-dragging={drag?.moved || undefined}>
      <div className="cv-quest-board" ref={boardRef} style={{ width, height }}>
        {LANES.map((lane) => {
          const inLane = quests.filter((q) => q.data.quest?.lane === lane)
          const done = inLane.filter((q) => questStatusOf(q.data.quest!) === 'implemented').length
          return (
            <section
              key={lane}
              className="cv-quest-lane"
              data-lane={lane}
              data-drop={(target?.kind === 'new' && target.lane === lane) || undefined}
              style={{ top: laneTop.get(lane), height: laneHeight(lane) }}
            >
              <header style={{ width: HEAD_W }}>
                <strong className="cv-lane-pill" data-lane={lane}>
                  {questLanes[lane]}
                </strong>
                <small>{inLane.length ? `已实装 ${done}/${inLane.length}` : '暂无任务'}</small>
                <button
                  className="icon-btn"
                  aria-label={'新建' + questLanes[lane] + '任务'}
                  title={'新建' + questLanes[lane] + '任务'}
                  onClick={() => onAdd(lane)}
                >
                  <Plus size={16} />
                </button>
              </header>
            </section>
          )
        })}
        <svg className="cv-quest-links" width={width} height={height} aria-hidden="true">
          <defs>
            <marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0 0 L10 5 L0 10 z" />
            </marker>
          </defs>
          {links.map(({ from, to }) => {
            const a = at.get(from)!,
              b = at.get(to)!
            const x1 = a.x + CARD_W,
              y1 = a.y + CARD_H / 2,
              x2 = b.x,
              y2 = b.y + CARD_H / 2
            const forward = x2 > x1
            // 回到更早一列的连线（循环）从卡片下方绕回，避免穿过卡片。
            const d = forward
              ? curve(x1, y1, x2, y2)
              : `M${x1} ${y1} C${x1 + 60} ${y1 + CARD_H} ${x2 - 60} ${y2 + CARD_H} ${x2} ${y2}`
            return (
              <path
                key={from + '>' + to}
                d={d}
                data-lane={a.lane}
                data-active={from === selected || to === selected || undefined}
                data-loop={!forward || undefined}
                markerEnd={`url(#${marker})`}
              />
            )
          })}
          {drag?.moved && source && (
            <path
              className="cv-quest-drag"
              data-lane={source.lane}
              data-state={target?.kind === 'link' ? (linked ? 'exists' : 'link') : target ? 'new' : 'none'}
              d={curve(source.x + CARD_W, source.y + CARD_H / 2, drag.x, drag.y)}
              markerEnd={`url(#${marker})`}
            />
          )}
        </svg>
        {ghost && (
          <div className="cv-quest-ghost" data-lane={ghost.lane} style={{ left: ghost.x, top: ghost.y, width: CARD_W, height: CARD_H }}>
            松开新建{questLanes[ghost.lane]}任务
          </div>
        )}
        {quests.map((q) => {
          const p = at.get(q.id)
          if (!p) return null
          const status = questStatusOf(q.data.quest!)
          const place = places.get(q.id)?.join('、')
          return (
            <button
              key={q.id}
              className="cv-design-card cv-quest-card"
              data-lane={p.lane}
              data-status={status}
              data-fresh={q.id === fresh || undefined}
              data-muted={matches && !matches.has(q.id) || undefined}
              data-drop={(target?.kind === 'link' && target.to === q.id) || undefined}
              aria-pressed={q.id === selected}
              title={`${q.name} · ${questStatuses[status]}${place ? ' · ' + place : ''}${
                q.data.quest!.next.length
                  ? ' → ' + q.data.quest!.next.map((id) => byId.get(id)?.name).filter(Boolean).join('、')
                  : ''
              }`}
              style={{ left: p.x, top: p.y, width: CARD_W, height: CARD_H }}
              onClick={() => onSelect(q.id)}
            >
              <strong>{q.name}</strong>
              <span className="cv-quest-meta">
                <span className="cv-status-badge" data-status={status}>
                  {questStatuses[status]}
                </span>
                {place && (
                  <span className="cv-quest-place">
                    <MapPin size={11} aria-hidden="true" />
                    {place}
                  </span>
                )}
                {flagged.has(q.id) && <TriangleAlert className="cv-quest-flag" size={13} aria-label="有待完善的设计" />}
              </span>
            </button>
          )
        })}
        {quests.map((q) => {
          const p = at.get(q.id)
          if (!p) return null
          return (
            <button
              key={'port:' + q.id}
              type="button"
              className="cv-quest-port"
              data-lane={p.lane}
              data-active={drag?.from === q.id || undefined}
              aria-label={`为「${q.name}」新建后续任务`}
              title="拖到另一张卡片：连接后续任务；拖到空白处或点击：新建后续任务"
              style={{ left: p.x + CARD_W - PORT / 2, top: p.y + CARD_H / 2 - PORT / 2, width: PORT, height: PORT }}
              onPointerDown={(e) => start(e, q.id)}
              onPointerMove={move}
              onPointerUp={end}
              onPointerCancel={() => setDrag(null)}
              // 指针操作在 pointerup 里处理；键盘回车 / 空格（detail 为 0）直接新建同泳道后续任务。
              onClick={(e) => e.detail === 0 && onAddAfter(q.id, p.lane)}
            />
          )
        })}
      </div>
    </div>
  )
}
