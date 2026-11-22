import { useState } from 'react'
import { Plus, UserRound } from 'lucide-react'
import { newId } from '../canvas'
import type { DesignDoc, DesignEditor } from '../canvas-design'
import type { CanvasCharacter, CanvasNode } from '../types'
import { useMediaNode } from './useCanvasMedia'
import { ResourceImage } from './Resource'
import Modal from './Modal'
import './canvas-design.css'

type Entity = Extract<CanvasNode, { type: 'entity' }>
function Portrait({ id, name }: { id: string | null; name: string }) {
  const media = useMediaNode(id)
  return media?.asset ? (
    <ResourceImage src={media.asset.url} alt={name + '立绘'} />
  ) : (
    <UserRound aria-hidden="true" />
  )
}
export default function CharacterDesign({
  doc,
  add,
  mutate,
  assist,
  close
}: {
  doc: DesignDoc
  add: () => CanvasNode
  mutate: DesignEditor
  assist: (id: string) => void
  close: () => void
}) {
  const entities = doc.nodes.filter((n): n is Entity => n.type === 'entity')
  const cards = entities.filter((n) => n.data.character)
  const [selected, select] = useState('')
  const node = entities.find((n) => n.id === selected) ?? cards[0]
  const card = node?.data.character
  const [target, setTarget] = useState(''),
    [label, setLabel] = useState('')
  const images = doc.nodes.filter((n) => n.type === 'image')
  function choose(id: string) {
    select(id)
    setTarget('')
    setLabel('')
  }
  function activate(n: CanvasNode) {
    mutate((d) => {
      const portrait =
        d.edges.find((e) => e.to === n.id && e.kind !== 'dependency' && images.some((i) => i.id === e.from))
          ?.from ?? null
      const character = { identity: '', motivation: '', portrait, relations: [] }
      return {
        ...d,
        nodes: d.nodes.map((v) =>
          v.id === n.id && v.type === 'entity'
            ? { ...v, data: { ...v.data, character } }
            : v
        )
      }
    })
    choose(n.id)
  }
  function edit(patch: Partial<CanvasCharacter>, key?: string) {
    if (!node) return
    mutate(
      (d) => {
        let edges = d.edges
        if ('portrait' in patch && card?.portrait && patch.portrait !== card.portrait) {
          edges = edges.filter((e) => !(e.from === card.portrait && e.to === node.id && e.kind !== 'dependency'))
        }
        if (
          patch.portrait &&
          !edges.some((e) => e.from === patch.portrait && e.to === node.id && e.kind !== 'dependency')
        )
          edges = [...edges, { id: newId('e'), from: patch.portrait, to: node.id, kind: 'influence' }]
        return {
          ...d,
          edges,
          nodes: d.nodes.map((n) =>
            n.id === node.id && n.type === 'entity' && n.data.character
              ? { ...n, data: { ...n.data, character: { ...n.data.character, ...patch } } }
              : n
          )
        }
      },
      key && node.id + ':' + key
    )
  }
  const connections = cards.flatMap((from) =>
    from.data.character!.relations.flatMap((r) => {
      const to = cards.find((n) => n.id === r.target)
      return to && (from.id === node?.id || to.id === node?.id) ? [{ from, to, label: r.label }] : []
    })
  )
  const related = cards.filter((n) => n.id !== node?.id && !card?.relations.some((r) => r.target === n.id))
  return (
    <Modal title="角色与关系" wide onClose={close} className="cv-design-dialog">
      <div className="cv-design-layout">
        <aside className="cv-design-index">
          <button className="btn" onClick={() => choose(add().id)}>
            <Plus size={15} />
            新建角色
          </button>
          {entities.some((n) => !n.data.character) && (
            <label>
              从画布添加
              <select
                aria-label="从画布添加角色"
                value=""
                onChange={(e) => {
                  const n = entities.find((v) => v.id === e.target.value)
                  if (n) activate(n)
                }}
              >
                <option value="">选择已有角色 / 道具</option>
                {entities
                  .filter((n) => !n.data.character)
                  .map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {cards.map((n) => (
            <button
              className="cv-design-card"
              key={n.id}
              aria-pressed={node?.id === n.id}
              onClick={() => choose(n.id)}
            >
              <Portrait id={n.data.character!.portrait} name={n.name} />
              <span>{n.name}</span>
            </button>
          ))}
        </aside>
        {node && card ? (
          <section className="cv-design-fields" key={node.id}>
            <label>
              角色名称
              <input
                maxLength={40}
                defaultValue={node.name}
                key={node.name}
                onBlur={(e) => {
                  const name = e.target.value.trim() || node.name
                  e.target.value = name
                  if (name !== node.name)
                    mutate((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === node.id ? { ...n, name } : n)) }))
                }}
              />
            </label>
            <label>
              身份
              <input
                maxLength={240}
                value={card.identity}
                onChange={(e) => edit({ identity: e.target.value }, 'identity')}
              />
            </label>
            <label>
              动机
              <textarea
                maxLength={600}
                value={card.motivation}
                onChange={(e) => edit({ motivation: e.target.value }, 'motivation')}
              />
            </label>
            <label>
              立绘
              <select value={card.portrait ?? ''} onChange={(e) => edit({ portrait: e.target.value || null })}>
                <option value="">选择画布图片</option>
                {images.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
            </label>
            <button className="btn" onClick={() => assist(node.id)}>
              请 AI 修改
            </button>
            <h3>角色关系网</h3>
            {!!connections.length && (
              <div className="cv-design-network" aria-label={node.name + '的关系图'}>
                <div className="cv-design-person">
                  <Portrait id={card.portrait} name={node.name} />
                  <strong>{node.name}</strong>
                </div>
                <div className="cv-design-peers">
                  {connections.map(({ from, to, label }) => {
                    const outgoing = from.id === node.id,
                      peer = outgoing ? to : from
                    return (
                      <div className="cv-design-link" key={from.id + ':' + to.id}>
                        <span aria-label={from.name + '到' + to.name + '的关系'}>
                          {outgoing ? label + ' →' : '← ' + label}
                        </span>
                        <button className="cv-design-person" onClick={() => choose(peer.id)}>
                          <Portrait id={peer.data.character!.portrait} name={peer.name} />
                          {peer.name}
                        </button>
                        {outgoing && (
                          <button
                            aria-label={'移除与' + peer.name + '的关系'}
                            onClick={() => edit({ relations: card.relations.filter((r) => r.target !== peer.id) })}
                          >
                            移除
                          </button>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
            <div className="cv-design-actions">
              <select aria-label="关系角色" value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">选择角色</option>
                {related.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
              <input
                aria-label="关系名称"
                placeholder="关系名称"
                maxLength={40}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
              />
              <button
                className="btn"
                disabled={!related.some((n) => n.id === target) || !label.trim() || card.relations.length >= 100}
                onClick={() => {
                  edit({ relations: [...card.relations, { target, label: label.trim() }] })
                  setTarget('')
                  setLabel('')
                }}
              >
                添加关系
              </button>
            </div>
          </section>
        ) : (
          <p>新建角色，或将画布上的角色节点加入角色卡。</p>
        )}
      </div>
    </Modal>
  )
}
