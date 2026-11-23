import { useState } from 'react'
import { Anchor, MapPin } from 'lucide-react'
import type { CanvasDraftNode, CanvasNode, CanvasLocation, CanvasTilemap } from '../types'
import { questLanes, questRoute, questStatuses, questStatusOf, type DesignDoc, type DesignEditor, type QuestLane } from '../canvas-design'
import { createHarborMap, createTilemap, resizeTilemap } from '../canvas-tilemap'
import ConceptBoard from './ConceptBoard'
import DesignGames from './DesignGames'
import RecipeDesign from './RecipeDesign'
import TilemapEditor, { type MapProjection } from './TilemapEditor'
import './canvas-design.css'

export type WorldDesignTab = '地图设计' | '合成配方' | '概念图板'
type Props = {
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  openQuest: (id: string) => void
  tab: WorldDesignTab
  initialId?: string
}
export default function WorldDesign(props: Props) {
  const { tab } = props
  return (
    tab === '地图设计' ? (
      <MapDesign key={props.initialId} {...props} />
    ) : tab === '合成配方' ? (
      <RecipeDesign {...props} />
    ) : (
      <ConceptBoard {...props} />
    )
  )
}

const MAP_SIZES: [number, number][] = [[24, 16], [32, 20], [48, 30]]

function MapDesign({ doc, mutate, add, openQuest, initialId }: Props) {
  const places = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'level' }> => n.type === 'level' && !n.data.tilemap)
  const maps = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'level' }> => n.type === 'level' && !!n.data.tilemap)
  const quests = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'rule' }> => n.type === 'rule' && !!n.data.quest)
  const [selected, select] = useState(initialId ?? '')
  const [mapId, setMapId] = useState(places.find(n => n.id === initialId)?.data.location?.map_id ?? initialId ?? '')
  const [routeLane, setRouteLane] = useState<QuestLane | ''>('main')
  const map = maps.find((n) => n.id === mapId) ?? maps[0]
  const levels = places.filter(n => !n.data.location?.map_id || n.data.location.map_id === map?.id)
  const level = levels.find((n) => n.id === selected) ?? levels[0]
  const tilemap = map?.data.tilemap
  const marker = level?.data.location
  function place(patch: Partial<CanvasLocation>) {
    if (!level) return
    mutate((d) => ({
      ...d,
      nodes: d.nodes.map((n) =>
        n.id === level.id && n.type === 'level'
          ? { ...n, data: { ...n.data, location: { x: 50, y: 50, quest_id: null, ...(!n.data.location && map && { map_id: map.id }), ...n.data.location, ...patch } } }
          : n
      )
    }))
  }
  function changeTilemap(next: CanvasTilemap) {
    if (!map || next === tilemap) return
    mutate((d) => ({
      ...d,
      nodes: d.nodes.map((n) => (n.id === map.id && n.type === 'level' ? { ...n, data: { ...n.data, tilemap: next } } : n))
    }))
  }
  // 剧情路线：按任务流程顺序连接关联了任务的地点，直观检查玩家的跑图动线。
  const route = routeLane ? questRoute(quests, levels, routeLane) : []
  function overlays(project: MapProjection) {
    const projectedRoute = route.map(p => ({ ...p, ...project(p) }))
    const routeLine = route.length > 1 && (
      <svg className="cv-map-route" data-lane={routeLane} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <polyline points={projectedRoute.map((p) => `${p.x},${p.y}`).join(' ')} vectorEffect="non-scaling-stroke" />
        {projectedRoute.map((p, i) => (
          <circle key={p.id + i} cx={p.x} cy={p.y} r={0.9} vectorEffect="non-scaling-stroke" />
        ))}
      </svg>
    )
    const pins = levels.map((n) => {
      const loc = n.data.location
      if (!loc) return null
      const position = project(loc)
      const linked = quests.find((q) => q.id === loc.quest_id)
      const lane = linked?.data.quest?.lane
      const step = route.findIndex((p) => p.id === n.id)
      return (
        <button
          key={n.id}
          className="cv-map-pin"
          data-lane={lane}
          data-status={linked ? questStatusOf(linked.data.quest!) : undefined}
          style={{ left: position.x + '%', top: position.y + '%' }}
          title={
            linked
              ? `${n.name} · ${questLanes[lane!]}「${linked.name}」· ${questStatuses[questStatusOf(linked.data.quest!)]}`
              : n.name
          }
          aria-label={'地图标记：' + n.name}
          aria-pressed={n.id === level?.id}
          onClick={(e) => {
            e.stopPropagation()
            select(n.id)
            if (loc.quest_id && quests.some((q) => q.id === loc.quest_id)) openQuest(loc.quest_id)
          }}
        >
          <MapPin size={20} />
          {step >= 0 && <b className="cv-map-step">{step + 1}</b>}
          <span>{n.name}</span>
        </button>
      )
    })
    return <>{routeLine}{pins}</>
  }
  function addMap(harbor: boolean) {
    setMapId(add({
      type: 'level', name: harbor ? '潮汐港镇' : '世界地图',
      data: { items: [], description: '', tilemap: harbor ? createHarborMap() : createTilemap(32, 20) },
    }).id)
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
                data: { items: [], description: '', location: { x: 50, y: 50, quest_id: null, ...(map && { map_id: map.id }) } }
              }).id
            )
          }
        >
          新建地点
        </button>
        {maps.length > 1 && (
          <label>
            地图
            <select aria-label="地图" value={map?.id ?? ''} onChange={(e) => setMapId(e.target.value)}>
              {maps.map((n) => (
                <option key={n.id} value={n.id}>
                  {n.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {map && tilemap && (
          <label>
            地图尺寸
            <select
              aria-label="地图尺寸"
              value={`${tilemap.cols}×${tilemap.rows}`}
              onChange={(e) => {
                const [cols, rows] = e.target.value.split('×').map(Number)
                changeTilemap(resizeTilemap(tilemap, cols, rows))
              }}
            >
              {MAP_SIZES.map(([c, r]) => (
                <option key={c} value={`${c}×${r}`}>
                  {c}×{r}
                </option>
              ))}
              {!MAP_SIZES.some(([c, r]) => c === tilemap.cols && r === tilemap.rows) && (
                <option value={`${tilemap.cols}×${tilemap.rows}`}>
                  {tilemap.cols}×{tilemap.rows}
                </option>
              )}
            </select>
          </label>
        )}
        <label>
          剧情路线
          <select
            aria-label="剧情路线"
            value={routeLane}
            onChange={(e) => setRouteLane(e.target.value as QuestLane | '')}
          >
            <option value="">不显示</option>
            {(Object.entries(questLanes) as [QuestLane, string][]).map(([v, text]) => (
              <option key={v} value={v}>
                {text}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!map && (
        <div className="cv-map-setup">
          <Anchor size={26} aria-hidden="true" />
          <div><strong>创建地形底图</strong><small>从空白画布开始，或使用含码头、房间与林地的港镇底图。</small></div>
          <button className="btn" onClick={() => addMap(false)}>新建图块地图</button>
          <button className="btn" onClick={() => addMap(true)}>使用港镇底图</button>
        </div>
      )}
      {map && tilemap ? (
        <TilemapEditor key={map.id} name={map.name} tilemap={tilemap} onChange={changeTilemap} place={level && place} overlays={overlays} />
      ) : (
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
          {overlays(point => point)}
        </div>
      )}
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
              {!!maps.length && (
                <label>地点所属地图
                  <select aria-label="地点所属地图" value={marker.map_id ?? ''} onChange={e => {
                    const owner = e.target.value || undefined
                    place({ map_id: owner })
                    if (owner) setMapId(owner)
                  }}>
                    <option value="">共享地点（全部地图）</option>
                    {maps.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </select>
                </label>
              )}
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
      {map && tilemap && (
        <section className="cv-tilemap-settings">
          <div className="cv-design-actions">
            <button className="btn" onClick={() => addMap(false)}>新建图块地图</button>
            <button className="btn" onClick={() => addMap(true)}>新建港镇地图</button>
          </div>
          <label>
            地图名称
            <input
              key={map.id + map.name}
              maxLength={40}
              defaultValue={map.name}
              onBlur={(e) => {
                const name = e.target.value.trim() || map.name
                e.target.value = name
                if (name !== map.name)
                  mutate((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === map.id ? { ...n, name } : n)) }))
              }}
            />
          </label>
          <DesignGames doc={doc} id={map.id} mutate={mutate} />
        </section>
      )}
    </section>
  )
}
