import { useState, type KeyboardEvent } from 'react'
import { Anchor, ArrowUpRight, LocateFixed, Map as MapIcon, MapPin, Plus, Route, X } from 'lucide-react'
import type { CanvasDraftNode, CanvasLocation, CanvasNode, CanvasTilemap } from '../../types'
import { questLanes, questRoute, questStatuses, questStatusOf, type DesignDoc, type DesignEditor, type QuestLane } from '../../canvas-design'
import { cellCenter, createHarborMap, createTilemap, pinCell, resizeTilemap } from '../../canvas-tilemap'
import DesignGames from './DesignGames'
import TilemapEditor, { type MapProjection, type MapTool } from './TilemapEditor'
import './canvas-design.css'

type Level = Extract<CanvasNode, { type: 'level' }>
type Props = {
  doc: DesignDoc
  mutate: DesignEditor
  add: (draft: CanvasDraftNode) => CanvasNode
  openQuest: (id: string) => void
  openCanvas: (id: string) => void
  initialId?: string
}

const MAP_SIZES = ['24×16', '32×20', '48×30']

export default function WorldDesign({ doc, mutate, add, openQuest, openCanvas, initialId }: Props) {
  const places = doc.nodes.filter((n): n is Level => n.type === 'level' && !n.data.tilemap)
  const maps = doc.nodes.filter((n): n is Level => n.type === 'level' && !!n.data.tilemap)
  const quests = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'rule' }> => n.type === 'rule' && !!n.data.quest)
  const initialPlace = places.find(n => n.id === initialId)
  const [mapId, setMapId] = useState(initialPlace?.data.location?.map_id ?? initialId)
  const [placeId, setPlaceId] = useState(initialId)
  const [inspect, setInspect] = useState<'map' | 'place'>(initialPlace || !maps.length ? 'place' : 'map')
  const [tool, setTool] = useState<MapTool>('pan')
  const [routeLane, setRouteLane] = useState<QuestLane | ''>('main')
  const map = maps.find(n => n.id === mapId) ?? maps[0]
  const levels = places.filter(n => !n.data.location?.map_id || n.data.location.map_id === map?.id)
  const level = levels.find(n => n.id === placeId) ?? levels[0]
  const tilemap = map?.data.tilemap
  const marker = level?.data.location
  const inspectingMap = !!map && inspect === 'map'
  const inspected = inspectingMap ? map : level
  const size = tilemap && `${tilemap.cols}×${tilemap.rows}`
  const marked = levels.filter(n => n.data.location)
  const questById = new Map(quests.map(q => [q.id, q]))
  const laneCounts: Record<QuestLane, number> = { main: 0, side: 0, hidden: 0 }
  for (const n of marked) {
    const lane = questById.get(n.data.location?.quest_id ?? '')?.data.quest?.lane
    if (lane) laneCounts[lane]++
  }
  const lanes = (Object.keys(questLanes) as QuestLane[]).filter(lane => laneCounts[lane] > 1)
  const visibleLane = routeLane && (lanes.includes(routeLane) ? routeLane : lanes[0])
  const route = visibleLane ? questRoute(quests, levels, visibleLane) : []

  function selectPlace(id: string, nextTool: 'pin' | 'pan' = 'pan') {
    setPlaceId(id)
    setInspect('place')
    setTool(nextTool)
  }
  function selectMap(id: string, nextTool: 'terrain' | 'pan' = 'pan') {
    setMapId(id)
    setInspect('map')
    setTool(nextTool)
  }
  function chooseTool(next: MapTool) {
    setTool(next)
    if (next !== 'pan') setInspect(next === 'pin' ? 'place' : 'map')
  }
  function place(id: string, patch: Partial<CanvasLocation>) {
    mutate(d => ({
      ...d,
      nodes: d.nodes.map(n => n.id === id && n.type === 'level' ? { ...n, data: { ...n.data, location: {
        x: 50, y: 50, quest_id: null, ...(!n.data.location && map && { map_id: map.id }), ...n.data.location, ...patch,
      } } } : n),
    }))
  }
  function changeTilemap(next: CanvasTilemap) {
    if (!map || next === tilemap) return
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === map.id && n.type === 'level' ? { ...n, data: { ...n.data, tilemap: next } } : n) }))
  }
  function addMap(harbor: boolean) {
    const node = add({
      type: 'level', name: harbor ? '潮汐港镇' : '世界地图',
      data: { items: [], description: '', tilemap: harbor ? createHarborMap() : createTilemap(32, 20) },
    })
    selectMap(node.id, harbor ? 'pan' : 'terrain')
  }
  function addPlace() {
    const node = add({ type: 'level', name: '新地点', data: {
      items: [], description: '', location: { x: 50, y: 50, quest_id: null, ...(map && { map_id: map.id }) },
    } })
    selectPlace(node.id, 'pin')
  }
  function nudgePin(e: KeyboardEvent<HTMLButtonElement>, node: Level) {
    const loc = node.data.location
    if (!loc || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return
    e.preventDefault()
    const dx = Number(e.key === 'ArrowRight') - Number(e.key === 'ArrowLeft')
    const dy = Number(e.key === 'ArrowDown') - Number(e.key === 'ArrowUp')
    const clamp = (v: number, max: number) => Math.max(0, Math.min(v, max))
    const cell = tilemap && pinCell(tilemap, loc)
    const point = tilemap && cell
      ? cellCenter(tilemap, clamp(cell.x + dx, tilemap.cols - 1), clamp(cell.y + dy, tilemap.rows - 1))
      : { x: clamp(loc.x + dx, 100), y: clamp(loc.y + dy, 100) }
    selectPlace(node.id)
    place(node.id, point)
  }
  function overlays(project: MapProjection) {
    const projected = route.map(p => ({ ...p, ...project(p) }))
    return <>
      {visibleLane && route.length > 1 && <svg className="cv-map-route" data-lane={visibleLane} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <polyline points={projected.map(p => `${p.x},${p.y}`).join(' ')} vectorEffect="non-scaling-stroke" />
        {projected.map(p => <circle key={p.id} cx={p.x} cy={p.y} r={0.9} vectorEffect="non-scaling-stroke" />)}
      </svg>}
      {marked.map(n => {
        const loc = n.data.location
        if (!loc) return null
        const pos = project(loc)
        const linked = questById.get(loc.quest_id ?? '')
        const lane = linked?.data.quest?.lane
        const status = linked?.data.quest && questStatusOf(linked.data.quest)
        const step = route.findIndex(p => p.id === n.id)
        return <button key={n.id} className="cv-map-pin" data-lane={lane} data-status={status}
          style={{ left: pos.x + '%', top: pos.y + '%' }}
          title={linked && lane && status ? `${n.name} · ${questLanes[lane]}「${linked.name}」· ${questStatuses[status]}` : n.name}
          aria-label={'地图标记：' + n.name} aria-pressed={!inspectingMap && level?.id === n.id}
          onKeyDown={e => nudgePin(e, n)} onClick={e => { e.stopPropagation(); selectPlace(n.id) }}>
          <MapPin size={14} />{step >= 0 && <b className="cv-map-step">{step + 1}</b>}<span>{n.name}</span>
        </button>
      })}
    </>
  }

  return <section className="world-editor">
    <header className="world-bar">
      <div className="world-map-heading">
        <span className="world-map-symbol"><MapIcon size={20} /></span>
        <div>
          {maps.length > 1 ? <select aria-label="地图" value={map.id} onChange={e => selectMap(e.target.value)}>
            {maps.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select> : <strong>{map?.name ?? '地点地图'}</strong>}
          <small>{tilemap && `${tilemap.cols} × ${tilemap.rows} 格 · `}{marked.length} 个标记</small>
        </div>
      </div>
      <div className="world-map-actions">
        {lanes.length > 0 && <label className="world-select-action">
          <Route size={15} /><select aria-label="剧情路线" value={visibleLane || ''} onChange={e => setRouteLane(e.target.value as QuestLane | '')}>
            <option value="">隐藏路线</option>
            {lanes.map(lane => <option key={lane} value={lane}>{questLanes[lane]}路线</option>)}
          </select>
        </label>}
        {map && <label className="world-select-action">
          <Plus size={15} /><select aria-label="新建地图" value="" onChange={e => addMap(e.target.value === 'harbor')}>
            <option value="" disabled>新建地图</option><option value="blank">空白地图</option><option value="harbor">港镇底图</option>
          </select>
        </label>}
      </div>
    </header>
    <div className="world-layout">
      {map && tilemap ? <TilemapEditor key={map.id} tilemap={tilemap} onChange={changeTilemap}
        place={level ? point => place(level.id, point) : undefined}
        placeName={level?.name} tool={tool} setTool={chooseTool} overlays={overlays} /> :
        <div className="world-base-stage">
          {!!levels.length && <div className="cv-world-map world-pin-sheet" aria-label="地点地图" onClick={e => {
            if (!level) return
            const rect = e.currentTarget.getBoundingClientRect()
            place(level.id, { x: Math.round(100 * (e.clientX - rect.left) / rect.width), y: Math.round(100 * (e.clientY - rect.top) / rect.height) })
          }}>{overlays(p => p)}</div>}
          <div className="world-map-setup">
            <span className="world-map-symbol"><MapIcon size={22} /></span>
            <strong>创建地形底图</strong>
            <p>从空白地形开始，或使用带码头、房间和林地的港镇。</p>
            <div><button className="btn primary" onClick={() => addMap(false)}><Plus size={15} />新建图块地图</button>
              <button className="btn" onClick={() => addMap(true)}><Anchor size={15} />使用港镇底图</button></div>
          </div>
        </div>}
      <aside className="world-inspector" aria-label="节点属性">
        <div className="world-inspector-switch" role="group" aria-label="检查对象">
          {map && <button aria-pressed={inspectingMap} onClick={() => { setInspect('map'); if (tool === 'pin') setTool('pan') }}><MapIcon size={15} />地图属性</button>}
          <button aria-pressed={!inspectingMap} onClick={() => { setInspect('place'); setTool('pan') }}><MapPin size={15} />地点属性</button>
        </div>
        <div className="world-properties">
          {!inspectingMap && <div className="world-place-picker">
            {levels.length > 0 && <label>地点<select aria-label="地点" value={level.id} onChange={e => selectPlace(e.target.value)}>
              {levels.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
            </select></label>}
            <button className="btn" onClick={addPlace} aria-label="新建地点" title="新建地点"><Plus size={15} />{!level && '新建地点'}</button>
          </div>}
          {inspected && <>
            <label>{inspectingMap ? '地图名称' : '地点名称'}
              <input key={inspected.id + inspected.name} maxLength={40} defaultValue={inspected.name}
                onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}
                onBlur={e => {
                  const name = e.target.value.trim() || inspected.name
                  e.target.value = name
                  if (name !== inspected.name) mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === inspected.id ? { ...n, name } : n) }))
                }} />
            </label>
            {inspectingMap && tilemap && size && <label>地图尺寸<select aria-label="地图尺寸" value={size} onChange={e => {
              const [cols, rows] = e.target.value.split('×').map(Number)
              changeTilemap(resizeTilemap(tilemap, cols, rows))
            }}>{(MAP_SIZES.includes(size) ? MAP_SIZES : [...MAP_SIZES, size]).map(s => <option key={s}>{s}</option>)}</select></label>}
            {!inspectingMap && level && (marker ? <>
              {maps.length > 0 && <label>地点所属地图<select value={marker.map_id ?? ''} onChange={e => {
                const owner = e.target.value || undefined
                place(level.id, { map_id: owner })
                if (owner) setMapId(owner)
              }}><option value="">共享地点（全部地图）</option>
                {maps.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>}
              <label>关联任务<select value={marker.quest_id ?? ''} onChange={e => place(level.id, { quest_id: e.target.value || null })}>
                <option value="">无关联任务</option>
                {quests.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
              </select></label>
              {marker.quest_id && <button className="world-inline-action" onClick={() => openQuest(marker.quest_id!)}>打开关联任务<ArrowUpRight size={14} /></button>}
              <button className="world-inline-action" onClick={() => mutate(d => ({ ...d, nodes: d.nodes.map(n => {
                if (n.id !== level.id || n.type !== 'level') return n
                const { location, ...data } = n.data
                return { ...n, data }
              }) }))}><X size={14} />移除地图标记</button>
            </> : <button className="btn" onClick={() => { place(level.id, { x: 50, y: 50 }); setTool('pin') }}><MapPin size={15} />在地图上标注</button>)}
            <DesignGames doc={doc} id={inspected.id} mutate={mutate} />
            <button className="btn world-locate" onClick={() => openCanvas(inspected.id)}><LocateFixed size={16} />在画布中定位</button>
          </>}
        </div>
      </aside>
    </div>
  </section>
}
