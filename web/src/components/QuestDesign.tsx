import { useState } from 'react'
import { Plus } from 'lucide-react'
import type { CanvasNode, CanvasQuest } from '../types'
import { questLanes, type DesignDoc, type DesignEditor } from '../canvas-design'
import DesignGames from './DesignGames'
import Modal from './Modal'
import './canvas-design.css'

type Rule = Extract<CanvasNode, { type: 'rule' }>
export default function QuestDesign({
  doc,
  add,
  mutate,
  assist,
  initialId,
  close
}: {
  doc: DesignDoc
  initialId?: string
  add: (lane: CanvasQuest['lane']) => CanvasNode
  mutate: DesignEditor
  assist: (id: string) => void
  close: () => void
}) {
  const quests = doc.nodes.filter((n): n is Rule => n.type === 'rule' && !!n.data.quest)
  const [selected, select] = useState(initialId ?? ''),
    [target, setTarget] = useState('')
  const node = quests.find((n) => n.id === selected) ?? quests[0],
    quest = node?.data.quest
  function choose(id: string) {
    select(id)
    setTarget('')
  }
  function edit(fn: (n: Rule) => Rule, key?: string) {
    mutate(
      (d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === node.id && n.type === 'rule' ? fn(n) : n)) }),
      key && node.id + ':' + key
    )
  }
  const destinations = quest ? quests.filter((n) => n.id !== node.id && !quest.next.includes(n.id)) : []
  return (
    <Modal title="剧情任务线" wide onClose={close} className="cv-design-dialog">
      <div className="cv-quest-lanes">
        {(Object.keys(questLanes) as CanvasQuest['lane'][]).map((lane) => (
          <section key={lane}>
            <header>
              <strong>{questLanes[lane]}</strong>
              <button
                className="icon-btn"
                aria-label={'新建' + questLanes[lane] + '任务'}
                onClick={() => choose(add(lane).id)}
              >
                <Plus size={16} />
              </button>
            </header>
            {quests
              .filter((n) => n.data.quest?.lane === lane)
              .map((n) => (
                <button
                  className="cv-design-card"
                  key={n.id}
                  aria-pressed={n.id === node?.id}
                  onClick={() => choose(n.id)}
                >
                  {n.name}
                  {!!n.data.quest?.next.length && (
                    <small>
                      →{' '}
                      {n.data.quest.next
                        .map((id) => quests.find((q) => q.id === id)?.name)
                        .filter(Boolean)
                        .join('、')}
                    </small>
                  )}
                </button>
              ))}
          </section>
        ))}
      </div>
      {node && quest && (
        <section className="cv-design-fields" key={node.id}>
          <label>
            任务名称
            <input
              key={node.name}
              defaultValue={node.name}
              maxLength={40}
              onBlur={(e) => {
                const name = e.target.value.trim() || node.name
                e.target.value = name
                if (name !== node.name) edit((n) => ({ ...n, name }))
              }}
            />
          </label>
          <label>
            任务线
            <select
              value={quest.lane}
              onChange={(e) => {
                const lane = e.target.value as CanvasQuest['lane']
                edit((n) => ({ ...n, data: { ...n.data, quest: { ...quest, lane } } }))
              }}
            >
              {Object.entries(questLanes).map(([v, text]) => (
                <option key={v} value={v}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label>
            触发条件
            <textarea
              maxLength={600}
              value={node.data.when}
              readOnly={!!node.data.structure}
              onChange={(e) => edit((n) => ({ ...n, data: { ...n.data, when: e.target.value } }), 'when')}
            />
          </label>
          <label>
            任务结果
            <textarea
              maxLength={1200}
              value={node.data.then}
              readOnly={!!node.data.structure}
              onChange={(e) => edit((n) => ({ ...n, data: { ...n.data, then: e.target.value } }), 'then')}
            />
          </label>
          <button className="btn" onClick={() => assist(node.id)}>
            请 AI 修改
          </button>
          <h3>后续任务</h3>
          {quest.next.map((id) => (
            <div key={id} className="cv-design-link">
              <button onClick={() => choose(id)}>{quests.find((n) => n.id === id)?.name ?? id}</button>
              <button
                aria-label="移除后续任务"
                onClick={() =>
                  edit((n) => ({
                    ...n,
                    data: { ...n.data, quest: { ...quest, next: quest.next.filter((v) => v !== id) } }
                  }))
                }
              >
                移除
              </button>
            </div>
          ))}
          <div className="cv-design-actions">
            <select aria-label="后续任务" value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">选择后续任务</option>
              {destinations.map((n) => (
                <option value={n.id} key={n.id}>
                  {n.name}
                </option>
              ))}
            </select>
            <button
              className="btn"
              disabled={!destinations.some((n) => n.id === target) || quest.next.length >= 100}
              onClick={() => {
                edit((n) => ({ ...n, data: { ...n.data, quest: { ...quest, next: [...quest.next, target] } } }))
                setTarget('')
              }}
            >
              连接后续任务
            </button>
          </div>
          <DesignGames doc={doc} id={node.id} mutate={mutate} />
        </section>
      )}
    </Modal>
  )
}
