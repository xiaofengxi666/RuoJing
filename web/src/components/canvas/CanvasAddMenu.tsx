import { useState } from 'react'
import { Star, X } from 'lucide-react'
import { NODE_SPECS, NODE_TYPES } from '../../canvas'
import type { CanvasNodeType } from '../../types'
import { FloatingMenu } from './CanvasMenus'
import { NODE_ICONS } from './CanvasNodes'

const KEY = 'ruojing.canvasNodeMenu.v1'
function read() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    const valid = (v: unknown): CanvasNodeType[] => Array.isArray(v) ? [...new Set(v.filter((s): s is CanvasNodeType => NODE_TYPES.includes(s)))].slice(0, 6) : []
    return { favorites: valid(saved.favorites), recent: valid(saved.recent) }
  } catch { return { favorites: [] as CanvasNodeType[], recent: [] as CanvasNodeType[] } }
}
export default function CanvasAddMenu({ x, y, bounds, types, connecting, close, add }: {
  x: number; y: number; bounds: { w: number; h: number }; types: CanvasNodeType[] | null; connecting: boolean
  close: () => void; add: (type: CanvasNodeType) => void
}) {
  const [query, setQuery] = useState(''), [saved, setSaved] = useState(read)
  const update = (next: typeof saved) => { setSaved(next); try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* Optional preferences; adding nodes still works. */ } }
  const available = (types ?? NODE_TYPES).filter(t => `${NODE_SPECS[t].label} ${NODE_SPECS[t].desc}`.includes(query.trim()))
  const rank = (t: CanvasNodeType) => saved.favorites.includes(t) ? saved.favorites.indexOf(t) : saved.recent.includes(t) ? 10 + saved.recent.indexOf(t) : 100
  available.sort((a,b) => rank(a) - rank(b))
  const choose = (type: CanvasNodeType) => { update({ ...saved, recent: [type, ...saved.recent.filter(t => t !== type)].slice(0,6) }); add(type) }
  return <FloatingMenu x={x} y={y} bounds={bounds} className="cv-add-menu" label={connecting ? '连接到新节点' : '添加节点'} onClose={close}>
    <div className="cv-add-head"><span>{connecting ? '连接到新节点' : '添加节点'}</span><button aria-label="关闭" onClick={close}><X size={14} /></button></div>
    <input className="cv-add-search" aria-label="搜索可创建节点" placeholder="搜索节点…" value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && available.length) { e.preventDefault(); choose(available[0]) } }} />
    {available.map(type => { const Icon = NODE_ICONS[type], favorite = saved.favorites.includes(type); return <div className="cv-add-option" key={type}>
      <button role="menuitem" onClick={() => choose(type)}><Icon size={15} /><span><strong>{NODE_SPECS[type].label}</strong><em>{NODE_SPECS[type].desc}</em>{saved.recent.includes(type) && <small>最近使用</small>}</span></button>
      <button className="cv-favorite" title={favorite ? '取消收藏' : '收藏'} aria-label={`${favorite ? '取消收藏' : '收藏'}${NODE_SPECS[type].label}`} aria-pressed={favorite} onClick={() => update({ ...saved, favorites: favorite ? saved.favorites.filter(t => t !== type) : [...saved.favorites, type] })}><Star size={14} fill={favorite ? 'currentColor' : 'none'} /></button>
    </div> })}
    {!available.length && <p className="cv-hint">没有匹配的可连接节点</p>}
  </FloatingMenu>
}
