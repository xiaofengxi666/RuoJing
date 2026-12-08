import { useId, useState, type FormEvent } from 'react'
import { ArrowRight, Pencil, Trash2 } from 'lucide-react'
import { RELATION_SUGGESTIONS, relationTone, type DesignEditor } from '../../canvas-design'
import type { CanvasNode } from '../../types'
import RelationGraph, { type GraphEdge, type RelationNode } from '../canvas/RelationGraph'

type Entity = Extract<CanvasNode, { type: 'entity' }>
type Place = Extract<CanvasNode, { type: 'level' }>
type Props = { cards: Entity[]; places: Place[]; node: Entity; select: (id: string) => void; openPlace: (id: string) => void; mutate: DesignEditor }

export default function CharacterRelations({ cards, places, node, select, openPlace, mutate }: Props) {
  const [direct, setDirect] = useState(cards.length > 10)
  const byId = new Map<string, RelationNode>([...cards, ...places].map(c => [c.id, c]))
  const edges = cards.flatMap(from => (from.data.character?.relations ?? []).flatMap(r => {
    const to = byId.get(r.target)
    return to && to.id !== from.id ? [{ from, to, label: r.label, tone: relationTone(r.label) }] : []
  }))
  const attached = edges.filter(e => e.from.id === node.id || e.to.id === node.id)
  const near = new Set([node.id, ...attached.flatMap(e => [e.from.id, e.to.id])])
  const linked = new Set(edges.map(e => e.to.id))
  const graphNodes = [...cards, ...places.filter(p => linked.has(p.id))]
  return <>
    <div className="cv-cast-scope" role="group" aria-label="关系网显示范围">
      <button aria-pressed={!direct} onClick={() => setDirect(false)}>全景关系 <small>{graphNodes.length}</small></button>
      <button aria-pressed={direct} onClick={() => setDirect(true)}>直接关系 <small>{attached.length}</small></button>
    </div>
    <RelationGraph cards={direct ? graphNodes.filter(c => near.has(c.id)) : graphNodes} edges={direct ? attached : edges} selected={node.id}
      onSelect={id => byId.get(id)?.type === 'level' ? openPlace(id) : select(id)} />
    <RelationEditor key={node.id} cards={cards} places={places} node={node} edges={attached} mutate={mutate} />
  </>
}

function RelationEditor({ cards, places, node, edges, mutate }: Omit<Props, 'select' | 'openPlace'> & { edges: GraphEdge[] }) {
  const suggestions = useId()
  const [target, setTarget] = useState('')
  const [label, setLabel] = useState('')
  const [renaming, setRenaming] = useState<GraphEdge | null>(null)
  const [draft, setDraft] = useState('')
  const card = node.data.character!
  const related = [...cards, ...places].filter(c => c.id !== node.id && !card.relations.some(r => r.target === c.id))

  function change(fromId: string, toId: string, value: string | null, create = false) {
    mutate(doc => {
      const from = doc.nodes.find(n => n.id === fromId)
      if (from?.type !== 'entity' || !from.data.character) return doc
      const character = from.data.character
      const previous = character.relations
      const exists = previous.some(r => r.target === toId)
      let relations
      if (create) {
        const to = doc.nodes.find(n => n.id === toId)
        if (!value || exists || previous.length >= 100 ||
            !(to?.type === 'entity' && to.data.character || to?.type === 'level' && to.data.location && !to.data.tilemap)) return doc
        relations = [...previous, { target: toId, label: value }]
      } else {
        if (!exists) return doc
        relations = value === null ? previous.filter(r => r.target !== toId) : previous.map(r => r.target === toId ? { ...r, label: value } : r)
      }
      return { ...doc, nodes: doc.nodes.map(n => n === from ? { ...from, data: { ...from.data, character: { ...character, relations } } } : n) }
    })
  }

  function add(event: FormEvent) {
    event.preventDefault()
    if (!label.trim() || !related.some(c => c.id === target)) return
    change(node.id, target, label.trim(), true)
    setTarget('')
    setLabel('')
  }

  return <section className="cv-cast-connection-editor" aria-label={node.name + '的关系明细'}>
    <h3>{node.name}的关系 <small>{edges.length} 条</small></h3>
    {edges.length === 0 ? <p className="cv-design-hint">这个角色还没有关系连线。</p> :
      <ul className="cv-cast-links">
        {edges.map(edge => <li key={edge.from.id + ':' + edge.to.id} data-tone={edge.tone}>
          <div className="cv-cast-direction"><strong>{edge.from.name}</strong><ArrowRight size={13} aria-label="指向" /><strong>{edge.to.name}</strong></div>
          {renaming?.from.id === edge.from.id && renaming.to.id === edge.to.id ? <form onSubmit={event => {
            event.preventDefault()
            if (!draft.trim()) return
            change(edge.from.id, edge.to.id, draft.trim())
            setRenaming(null)
          }}>
            <input autoFocus aria-label="新的关系名称" maxLength={40} list={suggestions} value={draft} onChange={event => setDraft(event.target.value)} />
            <button className="btn" disabled={!draft.trim()}>保存</button>
            <button className="btn" type="button" onClick={() => setRenaming(null)}>取消</button>
          </form> : <>
            <span className="cv-cast-link-label">{edge.label}</span>
            <div className="cv-cast-link-actions">
              <button className="icon-btn" aria-label={'修改关系：' + edge.label} title="修改关系名称" onClick={() => { setDraft(edge.label); setRenaming(edge) }}><Pencil size={14} /></button>
              <button className="icon-btn" aria-label={'移除关系：' + edge.from.name + '到' + edge.to.name} title="移除关系" onClick={() => change(edge.from.id, edge.to.id, null)}><Trash2 size={14} /></button>
            </div>
          </>}
        </li>)}
      </ul>}
    {!!related.length && card.relations.length < 100 && <form className="cv-cast-add-link" onSubmit={add}>
      <label>关系对象<select value={target} onChange={event => setTarget(event.target.value)}>
        <option value="">选择角色或地点</option>
        {(['entity', 'level'] as const).map(type => {
          const group = related.filter(c => c.type === type)
          return group.length > 0 && <optgroup key={type} label={type === 'entity' ? '角色' : '地图地点'}>
            {group.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </optgroup>
        })}
      </select></label>
      <label>关系名称<input placeholder="如：搭档、父亲、宿敌" maxLength={40} list={suggestions} value={label} onChange={event => setLabel(event.target.value)} /></label>
      <button className="btn" disabled={!related.some(c => c.id === target) || !label.trim()}>添加关系</button>
    </form>}
    {cards.length === 1 && !places.length && <p className="cv-design-hint">添加另一个角色或地图地点即可建立关系。</p>}
    <datalist id={suggestions}>{RELATION_SUGGESTIONS.map(value => <option key={value} value={value} />)}</datalist>
  </section>
}
