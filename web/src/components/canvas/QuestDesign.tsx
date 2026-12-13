import { useState } from 'react'
import { MapPin, Search, TriangleAlert } from 'lucide-react'
import { dialogueTemplateName } from '../../canvas-dialogue'
import type { CanvasNode, CanvasQuest, CanvasQuestStatus } from '../../types'
import {
  linkQuest,
  questBoard,
  questIssues,
  questLanes,
  questPlaces,
  questStatuses,
  questStatusOf,
  type DesignDoc,
  type DesignEditor
} from '../../canvas-design'
import DesignGames from './DesignGames'
import QuestFlow from './QuestFlow'
import './canvas-design.css'

type Rule = Extract<CanvasNode, { type: 'rule' }>
type Level = Extract<CanvasNode, { type: 'level' }>
export default function QuestDesign({
  doc,
  add,
  mutate,
  assist,
  addDialogue,
  initialId,
  openPlace
}: {
  doc: DesignDoc
  initialId?: string
  add: (lane: CanvasQuest['lane']) => CanvasNode
  mutate: DesignEditor
  assist: (id: string) => void
  addDialogue: () => void
  openPlace: (id: string) => void
}) {
  const quests = doc.nodes.filter((n): n is Rule => n.type === 'rule' && !!n.data.quest)
  const levels = doc.nodes.filter((n): n is Level => n.type === 'level')
  const [selected, select] = useState(initialId ?? ''),
    [target, setTarget] = useState(''),
    [fresh, setFresh] = useState('')
  const node = quests.find((n) => n.id === selected) ?? quests[0],
    quest = node?.data.quest
  const board = questBoard(quests)
  const issues = questIssues(quests, board)
  const places = questPlaces(levels)
  const [query, setQuery] = useState('')
  const [onlyIssues, setOnlyIssues] = useState(false)
  const [filterStatus, setFilterStatus] = useState('')
  const flagged = new Set(issues.map(i => i.id))
  const term = query.trim().toLocaleLowerCase()
  const searching = Boolean(term || onlyIssues || filterStatus)
  const matches = quests.filter(q => (!onlyIssues || flagged.has(q.id))
    && (!filterStatus || questStatusOf(q.data.quest!) === filterStatus)
    && (!term || [q.name, q.data.when, q.data.then, ...(places.get(q.id) ?? [])].some(v => v.toLocaleLowerCase().includes(term))))
  const byId = new Map(quests.map((q) => [q.id, q]))
  function choose(id: string) {
    select(id)
    setTarget('')
    setFresh('')
  }
  function create(lane: CanvasQuest['lane'], after?: string) {
    const created = add(lane)
    // 新建与接线是两步撤销：先撤掉连线，再撤掉新任务。
    if (after) mutate((d) => linkQuest(d, after, created.id))
    choose(created.id)
    setFresh(created.id)
  }
  function edit(fn: (n: Rule) => Rule, key?: string) {
    mutate(
      (d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === node.id && n.type === 'rule' ? fn(n) : n)) }),
      key && node.id + ':' + key
    )
  }
  const destinations = quest ? quests.filter((n) => n.id !== node.id && !quest.next.includes(n.id)) : []
  const tally = (Object.keys(questStatuses) as CanvasQuestStatus[]).map(
    (s) => [s, quests.filter((q) => questStatusOf(q.data.quest!) === s).length] as const
  )
  const previous = node ? (board.previous.get(node.id) ?? []).flatMap((id) => byId.get(id) ?? []) : []
  const ownIssues = node ? issues.filter((i) => i.id === node.id) : []
  return (
    <div className="design-quests">
      <div className="design-toolbar">
        {!!quests.length && <>
          <label className="design-search"><Search size={15} /><input value={query} onChange={e => setQuery(e.target.value)}
            aria-label="搜索任务或地点" placeholder="搜索任务、条件或地点" /></label>
          <select aria-label="筛选制作进度" value={filterStatus} onChange={e => setFilterStatus(e.target.value)}>
            <option value="">全部进度 · {quests.length}</option>
            {tally.map(([s, n]) => <option key={s} value={s}>{questStatuses[s]} · {n}</option>)}
          </select>
          <button className="btn" aria-pressed={onlyIssues} onClick={() => setOnlyIssues(!onlyIssues)}>
            <TriangleAlert size={14} />待完善 · {flagged.size}
          </button>
        </>}
        <button className="btn" onClick={addDialogue}>添加{dialogueTemplateName}</button>
      </div>
      {searching && <section className="design-quest-results" aria-label="任务查找结果">
        <span role="status">{matches.length ? '匹配 ' + matches.length + ' 个任务' : '没有匹配的任务'}</span>
        {matches.map(q => <button className="cv-quest-chip" key={q.id} aria-pressed={q.id === node?.id}
          onClick={() => choose(q.id)}>{q.name}</button>)}
        <button className="design-inline" onClick={() => { setQuery(''); setOnlyIssues(false); setFilterStatus('') }}>清除筛选</button>
      </section>}
      <QuestFlow
        quests={quests}
        board={board}
        selected={node?.id}
        fresh={fresh}
        places={places}
        flagged={flagged}
        matches={searching ? new Set(matches.map(q => q.id)) : undefined}
        onSelect={choose}
        onAdd={(lane) => create(lane)}
        onLink={(from, to) => {
          mutate((d) => linkQuest(d, from, to))
          choose(from)
        }}
        onAddAfter={(from, lane) => create(lane, from)}
      />
      <p className="cv-design-hint cv-quest-tip">{quests.length ? '拖动卡片圆点到另一任务可连接后续，拖到泳道空白处可新建分支。' : '点击泳道里的加号，创建第一个剧情任务。'}</p>
      {node && quest && (
        <section className="cv-design-fields design-quest-editor" key={node.id} aria-label="任务详情">
          <label className="design-quest-name">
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
          <div className="cv-design-actions design-quest-statuses">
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
              制作进度
              <select
                value={questStatusOf(quest)}
                onChange={(e) => {
                  const status = e.target.value as CanvasQuestStatus
                  edit((n) => ({ ...n, data: { ...n.data, quest: { ...quest, status } } }))
                }}
              >
                {Object.entries(questStatuses).map(([v, text]) => (
                  <option key={v} value={v}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!!ownIssues.length && (
            <ul className="cv-quest-issues" aria-label="待完善">
              {ownIssues.map((i) => (
                <li key={i.text}>{i.text}</li>
              ))}
            </ul>
          )}
          <label className="design-quest-condition">
            触发条件
            <textarea
              maxLength={600}
              placeholder="玩家满足什么条件时开启，如：持有一把钥匙"
              value={node.data.when}
              readOnly={!!node.data.structure}
              onChange={(e) => edit((n) => ({ ...n, data: { ...n.data, when: e.target.value } }), 'when')}
            />
          </label>
          <label className="design-quest-result">
            任务结果
            <textarea
              maxLength={1200}
              placeholder="完成后发生什么、获得什么奖励"
              value={node.data.then}
              readOnly={!!node.data.structure}
              onChange={(e) => edit((n) => ({ ...n, data: { ...n.data, then: e.target.value } }), 'then')}
            />
          </label>
          <div className="design-quest-places"><MapPin size={15} /><span>发生地点</span>
            {places.get(node.id)?.length
              ? levels.filter(level => level.data.location?.quest_id === node.id).map(level =>
                <button className="cv-quest-chip" key={level.id} onClick={() => openPlace(level.id)}>{level.name}</button>)
              : <span className="cv-design-hint">可在地图设计中关联地点</span>}
          </div>
          <button className="btn" onClick={() => assist(node.id)}>
            请 AI 修改
          </button>
          {!!previous.length && (
            <>
              <h3>前置任务</h3>
              <div className="cv-quest-prev">
                {previous.map((p) => (
                  <button key={p.id} className="cv-quest-chip" onClick={() => choose(p.id)}>
                    {p.name}
                  </button>
                ))}
              </div>
            </>
          )}
          <h3>后续任务</h3>
          {quest.next.map((id) => (
            <div key={id} className="cv-design-link">
              <button onClick={() => choose(id)}>{byId.get(id)?.name ?? id}</button>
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
                  {questLanes[n.data.quest!.lane]} · {n.name}
                </option>
              ))}
            </select>
            <button
              className="btn"
              disabled={!destinations.some((n) => n.id === target) || quest.next.length >= 100}
              onClick={() => {
                mutate((d) => linkQuest(d, node.id, target))
                setTarget('')
              }}
            >
              连接后续任务
            </button>
          </div>
          <DesignGames doc={doc} id={node.id} mutate={mutate} />
        </section>
      )}
    </div>
  )
}
