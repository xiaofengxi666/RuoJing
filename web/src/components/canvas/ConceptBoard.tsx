import { useState } from 'react'
import { newId } from '../../canvas'
import { mediaNodeForAsset } from '../../canvas-generation'
import type { DesignDoc, DesignEditor } from '../../canvas-design'
import type { Asset, CanvasNode } from '../../types'
import { ResourceImage } from '../shared/Resource'
import { useMedia } from './useCanvasMedia'

function imageSources(doc: DesignDoc, asset: Asset) {
  return doc.nodes.filter((n) => n.type === 'image' && n.data.asset_id === asset.id)
}
export default function ConceptBoard({ doc, mutate }: { doc: DesignDoc; mutate: DesignEditor }) {
  const media = useMedia()
  const images = (media?.assets ?? []).filter((a) => a.kind === 'image')
  const [selected, select] = useState('')
  const asset = images.find((a) => a.id === selected) ?? images[0]
  const targets = doc.nodes.filter((n) => n.type === 'level' || (n.type === 'entity' && !!n.data.character))
  const sources = new Set(asset ? imageSources(doc, asset).map((n) => n.id) : [])
  const linkedCount = targets.filter((n) => doc.edges.some((e) => sources.has(e.from) && e.to === n.id && e.kind !== 'dependency')).length
  function link(target: CanvasNode, checked: boolean) {
    if (!asset) return
    mutate((d) => {
      const nodes = imageSources(d, asset)
      const ids = new Set(nodes.map((n) => n.id))
      const matches = (e: DesignDoc['edges'][number]) =>
        ids.has(e.from) && e.to === target.id && e.kind !== 'dependency'
      if (!checked) return { ...d, edges: d.edges.filter((e) => !matches(e)) }
      if (d.edges.some(matches)) return d
      const source = nodes[0] ?? mediaNodeForAsset(asset, target.x - 340, target.y)
      if (!source) return d
      return {
        ...d,
        nodes: nodes.length ? d.nodes : [...d.nodes, { ...source, layout_group: target.layout_group }],
        edges: [...d.edges, { id: newId('e'), from: source.id, to: target.id, kind: 'influence' }]
      }
    })
  }
  if (!asset) return <p className="cv-concept-empty">{media?.loadError || '项目中暂无图片'}</p>
  return (
    <div className="cv-concept-layout">
      <figure className="cv-concept-preview-panel">
        <div className="cv-concept-preview-stage">
          <ResourceImage src={asset.url} alt={asset.name} className="cv-concept-preview" />
        </div>
        <figcaption><strong>{asset.name}</strong><small>已关联 {linkedCount} 项</small></figcaption>
      </figure>
      <aside className="cv-concept-gallery" aria-label="项目图片">
        {images.map((a) => (
          <button
            key={a.id}
            className="cv-concept-tile"
            aria-pressed={a.id === asset.id}
            onClick={() => select(a.id)}
          >
            <ResourceImage src={a.url} alt="" loading="lazy" />
            <span>{a.name}</span>
          </button>
        ))}
      </aside>
      <aside className="cv-concept-links" aria-label="关联角色与场景">
        <header><strong>关联角色与场景</strong><small>{linkedCount} / {targets.length}</small></header>
        {!targets.length && <p>暂无角色或场景</p>}
        <div className="cv-concept-link-list">
          {targets.map((n) => (
            <label className="cv-quest-game" key={n.id}>
              <input
                type="checkbox"
                checked={doc.edges.some((e) => sources.has(e.from) && e.to === n.id && e.kind !== 'dependency')}
                onChange={(e) => link(n, e.target.checked)}
              />
              {n.type === 'level' ? '场景' : '角色'} · {n.name}
            </label>
          ))}
        </div>
      </aside>
    </div>
  )
}
