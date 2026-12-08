import { useLayoutEffect, useRef } from 'react'
import { MapPin } from 'lucide-react'
import { characterRoles, relationLayout, relationTones, roleOf, type RelationTone } from '../../canvas-design'
import type { CanvasNode } from '../../types'
import { useMediaNode } from './useCanvasMedia'
import { ResourceImage } from '../shared/Resource'

export type RelationNode = Extract<CanvasNode, { type: 'entity' | 'level' }>

export function Portrait({ id, name }: { id: string | null; name: string }) {
  const media = useMediaNode(id)
  return media?.asset ? <ResourceImage src={media.asset.url} alt={name + '立绘'} /> :
    <span className="cv-cast-monogram" aria-hidden="true">{Array.from(name.trim())[0] || '人'}</span>
}

interface RelationGraphProps {
  cards: RelationNode[]
  edges: GraphEdge[]
  selected?: string
  onSelect: (id: string) => void
}

export interface GraphEdge {
  from: RelationNode
  to: RelationNode
  label: string
  tone: RelationTone
}

/**
 * 全员关系图：选中角色居中，连线标注关系并按亲缘 / 羁绊 / 敌对分色；
 * 与选中角色无直接关系的角色淡化显示，点击头像切换角色。
 */
export default function RelationGraph({ cards, edges, selected, onSelect }: RelationGraphProps) {
  const pos = relationLayout(
    cards.map((c) => c.id),
    selected
  )
  const pairs = new Set(edges.map((e) => e.from.id + '>' + e.to.id))
  const near = new Set(
    selected ? edges.flatMap((e) => (e.from.id === selected || e.to.id === selected ? [e.from.id, e.to.id] : [])) : []
  )
  const tones = (Object.keys(relationTones) as RelationTone[]).filter((t) => edges.some((e) => e.tone === t))
  // Keep the circumference of the outer ring large enough to separate adjacent portraits.
  const ringSize = cards.length > 11 ? Math.max(8, cards.length - 9) : cards.length - 1
  const graphSize = ringSize >= 7 ? Math.ceil(ringSize * 35) : undefined
  const viewport = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const el = viewport.current
    if (el) el.scrollTo((el.scrollWidth - el.clientWidth) / 2, (el.scrollHeight - el.clientHeight) / 2)
  }, [selected, graphSize])
  return (
    <div className="cv-cast-graph-frame">
    <div ref={viewport} className="cv-cast-graph-scroll" role="region" aria-label="关系图画布" tabIndex={0}>
    <div className="cv-relation-graph" role="group" aria-label="全员关系图" data-focus={near.size > 0 || undefined}
      style={{ minWidth: graphSize, minHeight: graphSize }}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {edges.map((e) => {
          const a = pos.get(e.from.id)!,
            b = pos.get(e.to.id)!
          const active = e.from.id === selected || e.to.id === selected
          return (
            <line
              key={e.from.id + '>' + e.to.id}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              data-tone={e.tone}
              data-active={active || undefined}
              vectorEffect="non-scaling-stroke"
            />
          )
        })}
      </svg>
      {edges.map((e) => {
        const a = pos.get(e.from.id)!,
          b = pos.get(e.to.id)!
        // 双向关系的两条标签分别向两侧错开，避免叠在一起。
        const twoWay = pairs.has(e.to.id + '>' + e.from.id)
        const dx = b.x - a.x,
          dy = b.y - a.y,
          len = Math.hypot(dx, dy) || 1
        const shift = twoWay ? 4 : 0
        return (
          <span
            key={'label:' + e.from.id + '>' + e.to.id}
            className="cv-relation-label"
            data-tone={e.tone}
            data-active={e.from.id === selected || e.to.id === selected || undefined}
            style={{ left: (a.x + b.x) / 2 - (dy / len) * shift + '%', top: (a.y + b.y) / 2 + (dx / len) * shift + '%' }}
            title={`${e.from.name} → ${e.to.name}：${e.label}（${relationTones[e.tone]}）`}
          >
            {e.label}
          </span>
        )
      })}
      {cards.map((c) => {
        const p = pos.get(c.id)!
        const role = c.type === 'entity' ? roleOf(c.data.character ?? {}) : 'place'
        const roleLabel = role === 'place' ? '地图地点' : characterRoles[role]
        return (
          <button
            key={c.id}
            type="button"
            className="cv-relation-node"
            data-role={role}
            data-near={near.has(c.id) || undefined}
            aria-pressed={c.id === selected}
            aria-label={(role === 'place' ? '打开地图地点：' : '关系图：') + c.name}
            title={roleLabel + ' · ' + c.name}
            style={{ left: p.x + '%', top: p.y + '%' }}
            onClick={() => onSelect(c.id)}
          >
            {c.type === 'entity' ? <Portrait id={c.data.character?.portrait ?? null} name={c.name} /> :
              <span className="cv-cast-place-symbol" aria-hidden="true"><MapPin size={20} /></span>}
            <span className="cv-cast-node-name">{c.name}</span>
          </button>
        )
      })}
    </div>
    </div>
      {!!tones.length && (
        <ul className="cv-relation-legend" aria-label="关系图例">
          {tones.map((t) => (
            <li key={t} data-tone={t}>
              {relationTones[t]}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
