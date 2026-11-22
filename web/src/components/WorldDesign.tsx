import { useState } from 'react'
import { MapPin } from 'lucide-react'
import type { CanvasDraftNode, CanvasNode, CanvasLocation } from '../types'
import type { DesignDoc, DesignEditor } from '../canvas-design'
import ConceptBoard from './ConceptBoard'
import DesignGames from './DesignGames'
import RecipeDesign from './RecipeDesign'
import Modal from './Modal'
import './canvas-design.css'

type Props = {
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  openQuest: (id: string) => void
  close: () => void
}
export default function WorldDesign(props: Props) {
  const [tab, setTab] = useState('地图标注')
  return (
    <Modal title="世界设计" wide onClose={props.close} className="cv-design-dialog">
      <nav className="cv-world-tabs" aria-label="世界设计工具">
        {['地图标注', '合成配方', '概念图板'].map((t) => (
          <button className="cv-design-card" key={t} aria-pressed={t === tab} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>
      {tab === '地图标注' ? (
        <MapDesign {...props} />
      ) : tab === '合成配方' ? (
        <RecipeDesign {...props} />
      ) : (
        <ConceptBoard {...props} />
      )}
    </Modal>
  )
}

function MapDesign({ doc, mutate, add, openQuest }: Props) {
  const levels = doc.nodes.filter((n) => n.type === 'level')
  const quests = doc.nodes.filter((n) => n.type === 'rule' && n.data.quest)
  const [selected, select] = useState('')
  const level = levels.find((n) => n.id === selected) ?? levels[0]
  const marker = level?.data.location
  function place(patch: Partial<CanvasLocation>) {
    if (!level) return
    mutate((d) => ({
      ...d,
      nodes: d.nodes.map((n) =>
        n.id === level.id && n.type === 'level'
          ? { ...n, data: { ...n.data, location: { x: 50, y: 50, quest_id: null, ...n.data.location, ...patch } } }
          : n
      )
    }))
  }
  return (
    <section className="cv-design-fields">
      <div className="cv-design-actions">
        <label>
          地点
          <select aria-label="地点" value={level?.id ?? ''} onChange={(e) => select(e.target.value)}>
            {!levels.length && <option value="">暂无地点</option>}
            {levels.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name}
              </option>
            ))}
          </select>
        </label>
        <button
          className="btn"
          onClick={() =>
            select(
              add({
                type: 'level',
                name: '新地点',
                data: { items: [], description: '', location: { x: 50, y: 50, quest_id: null } }
              }).id
            )
          }
        >
          新建地点
        </button>
      </div>
      <div
        className="cv-world-map"
        aria-label="地点地图"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          place({
            x: Math.round((100 * (e.clientX - r.left)) / r.width),
            y: Math.round((100 * (e.clientY - r.top)) / r.height)
          })
        }}
      >
        {levels.map((n) => {
          const loc = n.data.location
          return (
            loc && (
              <button
                key={n.id}
                className="cv-map-pin"
                style={{ left: loc.x + '%', top: loc.y + '%' }}
                title={n.name}
                aria-label={'地图标记：' + n.name}
                aria-pressed={n.id === level?.id}
                onClick={(e) => {
                  e.stopPropagation()
                  select(n.id)
                  if (loc.quest_id && quests.some((q) => q.id === loc.quest_id)) openQuest(loc.quest_id)
                }}
              >
                <MapPin size={20} />
                <span>{n.name}</span>
              </button>
            )
          )
        })}
      </div>
      {level && (
        <>
          <label>
            地点名称
            <input
              key={level.id + level.name}
              maxLength={40}
              defaultValue={level.name}
              onBlur={(e) => {
                const name = e.target.value.trim() || level.name
                e.target.value = name
                if (name !== level.name)
                  mutate((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === level.id ? { ...n, name } : n)) }))
              }}
            />
          </label>
          {!marker ? (
            <button className="btn" onClick={() => place({ x: 50, y: 50 })}>
              在地图上标注
            </button>
          ) : (
            <>
              <div className="cv-design-actions">
                {(['x', 'y'] as const).map((axis) => (
                  <label key={axis}>
                    {axis === 'x' ? '横向位置' : '纵向位置'}
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={marker[axis]}
                      onChange={(e) => place({ [axis]: Number(e.target.value) })}
                    />
                  </label>
                ))}
              </div>
              <label>
                关联任务
                <select
                  value={marker.quest_id ?? ''}
                  onChange={(e) => place({ quest_id: e.target.value || null })}
                >
                  <option value="">无关联任务</option>
                  {quests.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="cv-design-actions">
                {marker.quest_id && (
                  <button className="btn" onClick={() => openQuest(marker.quest_id!)}>
                    打开关联任务
                  </button>
                )}
                <button
                  className="btn"
                  onClick={() =>
                    mutate((d) => ({
                      ...d,
                      nodes: d.nodes.map((n) => {
                        if (n.id !== level.id || n.type !== 'level') return n
                        const { location, ...data } = n.data
                        return { ...n, data }
                      })
                    }))
                  }
                >
                  移除地图标记
                </button>
              </div>
            </>
          )}
          <DesignGames doc={doc} id={level.id} mutate={mutate} />
        </>
      )}
    </section>
  )
}
