import { useState } from 'react'
import { FileInput, Package, Plus, Search, SlidersHorizontal } from 'lucide-react'
import type { DesignDoc, DesignEditor } from '../../canvas-design'
import type { CanvasDraftNode, CanvasNode } from '../../types'
import { Items } from './CanvasNodes'
import DesignGames from './DesignGames'

type Entry = Extract<CanvasNode, { type: 'entity' | 'params' }>

export default function ItemDesign({ doc, mutate, add, importItems }: {
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  importItems: () => void
}) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const entries = doc.nodes.filter((n): n is Entry => n.type === 'params' || (n.type === 'entity' && !n.data.character))
  const search = query.trim().toLocaleLowerCase()
  const matches = entries.filter(n => [n.name, ...n.data.items.map(i => i.label)].some(s => s.toLocaleLowerCase().includes(search)))
  const entry = matches.find(n => n.id === selected) ?? matches[0]
  function update(change: (n: Entry) => Entry, key?: string) {
    if (!entry) return
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === entry.id && (n.type === 'params' || n.type === 'entity') ? change(n) : n) }),
      key && entry.id + ':' + key)
  }
  return <div className="design-inventory">
    <div className="design-toolbar">
      <label className="design-search"><Search size={15} /><input aria-label="搜索物品或属性" value={query} placeholder="搜索物品或属性" onChange={e => setQuery(e.target.value)} /></label>
      <button className="btn" onClick={importItems}><FileInput size={15} />从文档导入</button>
      <button className="btn primary" onClick={() => {
        const node = add({ type: 'entity', name: '新物品', data: { items: [], description: '' } })
        setQuery('')
        setSelected(node.id)
      }}><Plus size={15} />新建物品</button>
    </div>
    {entry ? <div className="design-inventory-split">
      <div className="design-entry-list" role="group" aria-label="物品和数值表">
        {matches.map(n => {
          const Icon = n.type === 'entity' ? Package : SlidersHorizontal
          return <button type="button" key={n.id} aria-pressed={n.id === entry.id} onClick={() => setSelected(n.id)}>
            <Icon size={19} /><span><strong>{n.name}</strong><small>{n.type === 'entity' ? '物品' : '数值表'} · {n.data.items.length} 项属性</small></span>
          </button>
        })}
      </div>
      <section className="cv-design-fields design-entry-form" key={entry.id}>
        <label>名称<input key={entry.name} defaultValue={entry.name} maxLength={40} onBlur={e => {
          const name = e.target.value.trim() || entry.name
          e.target.value = name
          if (name !== entry.name) update(n => ({ ...n, name }))
        }} /></label>
        {entry.type === 'entity' && <label>物品说明<textarea maxLength={1200} value={entry.data.description}
          onChange={e => update(n => n.type === 'entity' ? { ...n, data: { ...n.data, description: e.target.value } } : n, 'description')} /></label>}
        <h3>属性</h3>
        <Items items={entry.data.items} before={entry.synced?.items}
          set={items => update(n => ({ ...n, data: { ...n.data, items } }) as Entry)} />
        <DesignGames doc={doc} id={entry.id} mutate={mutate} />
      </section>
    </div> : <p className="design-empty">{entries.length ? '没有匹配的物品或属性。' : '物品库还是空的。新建物品，或导入已有的 Excel 物品表。'}</p>}
  </div>
}
