import { ChevronLeft, ChevronRight } from 'lucide-react'
import {
  designProgress,
  questLanes,
  questStatuses,
  questStatusOf,
  type DesignDoc,
  type DesignEditor,
  type QuestLane,
  type RoadmapTodo
} from '../canvas-design'
import type { CanvasNode, CanvasQuestStatus } from '../types'
import './canvas-design.css'

type Rule = Extract<CanvasNode, { type: 'rule' }>

interface RoadmapProps {
  doc: DesignDoc
  mutate: DesignEditor
  openQuest: (id: string) => void
  openCharacters: (id: string) => void
  openWorld: (id: string) => void
}

const STATUSES = Object.keys(questStatuses) as CanvasQuestStatus[]
const LANES = Object.keys(questLanes) as QuestLane[]
const AREAS: Record<RoadmapTodo['area'], string> = { quest: '任务', character: '角色', place: '地点' }
const pct = (v: number | null) => (v === null ? '—' : Math.round(v * 100) + '%')

function Meter({ label, value, detail }: { label: string; value: number | null; detail: string }) {
  return (
    <div className="cv-roadmap-metric">
      <span>{label}</span>
      <strong>{pct(value)}</strong>
      <div className="cv-roadmap-bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={value === null ? undefined : Math.round(value * 100)}>
        <i style={{ width: pct(value === null ? 0 : value) }} />
      </div>
      <small>{detail}</small>
    </div>
  )
}

/** 开发路线图：整体完成度、各任务线实装进度、按制作进度分栏的任务看板与待办清单。 */
export default function RoadmapDesign({ doc, mutate, openQuest, openCharacters, openWorld }: RoadmapProps) {
  const progress = designProgress(doc)
  const quests = doc.nodes.filter((n): n is Rule => n.type === 'rule' && !!n.data.quest)
  function move(q: Rule, step: -1 | 1) {
    const next = STATUSES[STATUSES.indexOf(questStatusOf(q.data.quest!)) + step]
    if (!next) return
    mutate(
      (d) => ({
        ...d,
        nodes: d.nodes.map((n) =>
          n.id === q.id && n.type === 'rule' && n.data.quest
            ? { ...n, data: { ...n.data, quest: { ...n.data.quest, status: next } } }
            : n
        )
      })
    )
  }
  const openTodo = (t: RoadmapTodo) => (t.area === 'quest' ? openQuest(t.id) : t.area === 'character' ? openCharacters(t.id) : openWorld(t.id))
  const empty = progress.percent === null
  return (
    <>
      {empty ? (
        <p>还没有角色卡、剧情任务或地图地点。在「角色与关系」「剧情任务线」「世界设计」里添加后，这里会统计开发进度。</p>
      ) : (
        <div className="cv-roadmap">
          <section className="cv-roadmap-summary" aria-label="总体进度">
            <div className="cv-roadmap-total">
              <span>总体进度</span>
              <strong>{progress.percent}%</strong>
              <small>
                {progress.quests.total} 个任务 · {progress.characters.total} 个角色 · {progress.places.total} 个地点 · {progress.maps} 张地图 · {progress.recipes} 个配方
              </small>
            </div>
            <Meter label="任务实装" value={progress.questScore}
              detail={`已实装 ${progress.quests.byStatus.implemented} · 编写中 ${progress.quests.byStatus.writing} · 草案 ${progress.quests.byStatus.draft}`} />
            <Meter label="角色完整度" value={progress.characterScore} detail={`${progress.characters.complete}/${progress.characters.total} 个角色已填全`} />
            <Meter label="地点关联" value={progress.placeScore} detail={`${progress.places.linked}/${progress.places.total} 个地点已关联任务`} />
          </section>
          {!!progress.quests.total && (
            <section className="cv-roadmap-lanes" aria-label="任务线进度">
              {LANES.map((lane) => {
                const { total, implemented } = progress.quests.byLane[lane]
                return (
                  <div key={lane} className="cv-roadmap-lane" data-lane={lane}>
                    <strong className="cv-lane-pill" data-lane={lane}>{questLanes[lane]}</strong>
                    <div className="cv-roadmap-bar"><i style={{ width: total ? (100 * implemented) / total + '%' : 0 }} /></div>
                    <small>{total ? `${implemented}/${total}` : '暂无'}</small>
                  </div>
                )
              })}
            </section>
          )}
          {!!quests.length && (
            <section className="cv-roadmap-board" aria-label="任务看板">
              {STATUSES.map((status, index) => {
                const column = quests.filter((q) => questStatusOf(q.data.quest!) === status)
                return (
                  <div key={status} className="cv-roadmap-column" data-status={status}>
                    <header>
                      <span className="cv-status-badge" data-status={status}>{questStatuses[status]}</span>
                      <small>{column.length}</small>
                    </header>
                    {column.map((q) => (
                      <div key={q.id} className="cv-roadmap-card" data-lane={q.data.quest!.lane}>
                        <button type="button" className="cv-roadmap-open" onClick={() => openQuest(q.id)} title="打开任务">
                          <small>{questLanes[q.data.quest!.lane]}</small>
                          {q.name}
                        </button>
                        <div className="cv-roadmap-move">
                          <button type="button" aria-label={'退回' + (STATUSES[index - 1] ? questStatuses[STATUSES[index - 1]] : '') + '：' + q.name}
                            disabled={!index} onClick={() => move(q, -1)}><ChevronLeft size={14} /></button>
                          <button type="button" aria-label={'推进到' + (STATUSES[index + 1] ? questStatuses[STATUSES[index + 1]] : '') + '：' + q.name}
                            disabled={index === STATUSES.length - 1} onClick={() => move(q, 1)}><ChevronRight size={14} /></button>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              })}
            </section>
          )}
          <section aria-label="待办">
            <h3>待办 {progress.todo.length ? `· ${progress.todo.length}` : ''}</h3>
            {progress.todo.length ? (
              <ul className="cv-roadmap-todo">
                {progress.todo.slice(0, 60).map((t, i) => (
                  <li key={t.id + ':' + i}>
                    <button type="button" onClick={() => openTodo(t)}>
                      <span className="cv-roadmap-area">{AREAS[t.area]}</span>
                      <strong>{t.name}</strong>
                      <span>{t.text}</span>
                    </button>
                  </li>
                ))}
                {progress.todo.length > 60 && <li className="cv-design-hint">另有 {progress.todo.length - 60} 项未显示</li>}
              </ul>
            ) : (
              <p className="cv-design-hint">设计内容都已填写完整。</p>
            )}
          </section>
        </div>
      )}
    </>
  )
}
