import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Network, Pencil, Plus, Search, Sparkles, UsersRound } from 'lucide-react'
import { newId } from '../../canvas'
import { characterRoles, characterTagline, roleOf, type DesignDoc, type DesignEditor } from '../../canvas-design'
import type { CanvasCharacter, CanvasCharacterRole, CanvasNode } from '../../types'
import CharacterRelations from '../models/CharacterRelations'
import { Portrait } from './RelationGraph'
import './canvas-design.css'
import './character-design.css'

type Entity = Extract<CanvasNode, { type: 'entity' }>
type CastView = 'characters' | 'relations'

export default function CharacterDesign({
  doc, add, mutate, assist, view, onView, openPlace, initialId
}: {
  doc: DesignDoc
  add: () => CanvasNode
  mutate: DesignEditor
  assist: (id: string) => void
  view: CastView
  onView: (view: CastView) => void
  openPlace: (id: string) => void
  initialId?: string
}) {
  const entities = doc.nodes.filter((n): n is Entity => n.type === 'entity')
  const cards = entities.filter((n) => n.data.character)
  const candidates = entities.filter((n) => !n.data.character)
  const images = doc.nodes.filter((n) => n.type === 'image')
  const [profileOpen, setProfileOpen] = useState(Boolean(initialId))
  const [selected, select] = useState(initialId ?? '')
  const [editing, setEditing] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<CanvasCharacterRole | ''>('')
  const node = cards.find((n) => n.id === selected) ?? cards[0]
  const card = node?.data.character
  const heading = useRef<HTMLHeadingElement>(null)
  const currentView = view === 'relations' ? 'relations' : profileOpen && card ? 'profile' : 'gallery'
  const previousView = useRef(currentView)
  useEffect(() => {
    if (previousView.current !== currentView) heading.current?.focus()
    previousView.current = currentView
  }, [currentView])

  function openProfile(id: string, edit = false) {
    select(id)
    setEditing(edit)
    setProfileOpen(true)
    onView('characters')
  }

  function activate(id: string) {
    mutate((d) => {
      const portrait = d.edges.find((e) => e.to === id && e.kind !== 'dependency' && images.some((i) => i.id === e.from))?.from ?? null
      const character: CanvasCharacter = { role: 'supporting', identity: '', personality: '', motivation: '', portrait, relations: [] }
      return { ...d, nodes: d.nodes.map((n) => n.id === id && n.type === 'entity' && !n.data.character ? { ...n, data: { ...n.data, character } } : n) }
    })
    openProfile(id, true)
  }

  function edit(patch: Partial<CanvasCharacter>, key?: string) {
    if (!node) return
    mutate((d) => {
      const current = d.nodes.find((n) => n.id === node.id)
      if (current?.type !== 'entity' || !current.data.character) return d
      let edges = d.edges
      const portrait = current.data.character.portrait
      if ('portrait' in patch && portrait && patch.portrait !== portrait)
        edges = edges.filter((e) => !(e.from === portrait && e.to === node.id && e.kind !== 'dependency'))
      if (patch.portrait && !edges.some((e) => e.from === patch.portrait && e.to === node.id && e.kind !== 'dependency'))
        edges = [...edges, { id: newId('e'), from: patch.portrait, to: node.id, kind: 'influence' }]
      return { ...d, edges, nodes: d.nodes.map((n) => n === current ? { ...current, data: { ...current.data, character: { ...current.data.character!, ...patch } } } : n) }
    }, key && node.id + ':' + key)
  }

  const search = query.trim().toLocaleLowerCase()
  const counts = (Object.keys(characterRoles) as CanvasCharacterRole[])
    .map(role => [role, cards.filter(n => roleOf(n.data.character!) === role).length] as const)
    .filter(([, count]) => count)
  const visible = cards.filter((n) => {
    const c = n.data.character!
    return (!filter || roleOf(c) === filter) && [n.name, c.identity, c.personality, c.motivation, n.data.description]
      .some(value => (value ?? '').toLocaleLowerCase().includes(search))
  })
  return (
      <div className="cv-cast-workspace">
        {currentView === 'gallery' && <section className="cv-cast-gallery">
          <header className="cv-cast-toolbar">
            <h2 ref={heading} tabIndex={-1}>角色卡册 <small>{cards.length} 位</small></h2>
            <div className="cv-cast-controls">
              {candidates.length > 0 && <select aria-label="从画布添加角色" value="" onChange={e => activate(e.target.value)}>
                <option value="" disabled>从画布添加</option>
                {candidates.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
              </select>}
              <button className="btn primary" onClick={() => openProfile(add().id, true)}><Plus size={15} />新建角色</button>
            </div>
          </header>
          {cards.length > 0 && <>
            <div className="cv-cast-filters">
              <label className="cv-cast-search">
                <Search size={15} aria-hidden="true" />
                <input type="search" aria-label="搜索角色设定" placeholder="搜索名字、身份、性格或目标" value={query} onChange={e => setQuery(e.target.value)} />
              </label>
              <div className="cv-role-filter" role="group" aria-label="按定位筛选">
                <button aria-pressed={!filter} onClick={() => setFilter('')}>全部</button>
                {counts.map(([role, count]) => <button key={role} data-role={role} aria-pressed={filter === role} onClick={() => setFilter(filter === role ? '' : role)}>
                  {characterRoles[role]} {count}
                </button>)}
              </div>
            </div>
            <div className="cv-cast-cards" aria-label="角色卡">
              {visible.map(n => {
                const c = n.data.character!
                const role = roleOf(c)
                const fields = [
                  ['身份', c.identity],
                  ['性格', c.personality],
                  ['目标', c.motivation],
                  ['立绘', c.portrait],
                ] as const
                const missing = fields.filter(([, value]) => typeof value === 'string' ? !value.trim() : !value).map(([label]) => label)
                const completed = fields.length - missing.length
                const relationCount = c.relations?.length ?? 0
                return <button key={n.id} className="cv-cast-card" data-role={role} aria-label={`查看角色档案：${n.name}，设定完成 ${completed}/4，关系 ${relationCount} 条`} onClick={() => openProfile(n.id)}>
                  <div className="cv-cast-cover"><Portrait id={c.portrait} name={n.name} /></div>
                  <div className="cv-cast-card-body">
                    <span className="cv-cast-card-heading"><strong>{n.name}</strong><span className="cv-role-badge">{characterRoles[role]}</span></span>
                    <small className="cv-cast-card-tagline">{characterTagline(c, n.data.description) || '尚未填写身份'}</small>
                    <span className="cv-cast-card-progress" role="progressbar" aria-label="角色设定完整度" aria-valuemin={0} aria-valuemax={4} aria-valuenow={completed}>
                      <span style={{ width: `${completed * 25}%` }} />
                    </span>
                    <span className="cv-cast-card-meta">
                      <span>{missing.length ? `待补 ${missing.join('、')}` : '设定齐备'}</span>
                      <span><Network size={12} aria-hidden="true" />{relationCount}</span>
                    </span>
                  </div>
                </button>
              })}
            </div>
          </>}
          {visible.length === 0 && <div className="cv-cast-empty" role="status">
            <UsersRound size={30} />
            <strong>{cards.length ? '没有匹配的角色' : '卡册里还没有角色'}</strong>
            {cards.length
              ? <button className="btn" onClick={() => { setQuery(''); setFilter('') }}>清除筛选</button>
              : <p>新建角色，或将画布上的角色与道具加入卡册。</p>}
          </div>}
        </section>}

        {currentView === 'profile' && node && card && <section className="cv-cast-dossier cv-design-fields" key={node.id}>
          <div className="cv-cast-toolbar">
            <button className="btn" onClick={() => setProfileOpen(false)}><ArrowLeft size={15} />返回卡册</button>
            <div className="cv-cast-controls">
              <button className="btn" onClick={() => assist(node.id)}><Sparkles size={15} />请 AI 修改</button>
              <button className="btn" onClick={() => setEditing(!editing)}>{editing ? <Check size={15} /> : <Pencil size={15} />}{editing ? '完成编辑' : '编辑档案'}</button>
            </div>
          </div>
          <article className="cv-cast-profile" data-role={roleOf(card)} aria-label={node.name + '的角色档案'}>
            <div className="cv-cast-profile-art"><Portrait id={card.portrait} name={node.name} /></div>
            <div className="cv-cast-profile-body">
              <span className="cv-role-badge">{characterRoles[roleOf(card)]}</span>
              <h2 ref={heading} tabIndex={-1}>{node.name}</h2>
              {editing ? <div className="cv-cast-edit">
                <label>角色名称<input maxLength={40} defaultValue={node.name} key={node.name} onBlur={e => {
                  const name = e.target.value.trim() || node.name
                  e.target.value = name
                  if (name !== node.name) mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, name } : n) }))
                }} /></label>
                <label>定位<select value={roleOf(card)} onChange={e => edit({ role: e.target.value as CanvasCharacterRole })}>
                  {Object.entries(characterRoles).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
                </select></label>
                <label>身份<input maxLength={240} placeholder="如：云海港的领航员" value={card.identity} onChange={e => edit({ identity: e.target.value }, 'identity')} /></label>
                <label>性格<input maxLength={240} placeholder="如：乐观、从不认输" value={card.personality ?? ''} onChange={e => edit({ personality: e.target.value }, 'personality')} /></label>
                <label className="cv-cast-wide">目标<textarea aria-label="动机" maxLength={600} placeholder="角色最想达成什么？" value={card.motivation} onChange={e => edit({ motivation: e.target.value }, 'motivation')} /></label>
                <label className="cv-cast-wide">立绘<select value={card.portrait ?? ''} onChange={e => edit({ portrait: e.target.value || null })}>
                  <option value="">选择画布图片</option>
                  {images.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
                </select></label>
              </div> : <dl>
                {[['身份', card.identity], ['性格', card.personality], ['目标', card.motivation]].map(([term, value]) =>
                  <div key={term}><dt>{term}</dt><dd data-empty={!value?.trim() || undefined}>{value?.trim() || '未填写'}</dd></div>
                )}
              </dl>}
              <button className="cv-cast-open-graph" onClick={() => { setProfileOpen(false); onView('relations') }}><Network size={15} />查看角色关系<ArrowRight size={15} /></button>
            </div>
          </article>
        </section>}

        {currentView === 'relations' && node && <section className="cv-cast-relations">
          <header className="cv-cast-toolbar">
            <h2 ref={heading} tabIndex={-1}>角色关系网</h2>
            <div className="cv-cast-controls">
              <select aria-label="关系网中心角色" value={node.id} onChange={e => select(e.target.value)}>
                {cards.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
              </select>
              <button className="btn" onClick={() => openProfile(node.id)}>查看档案<ArrowRight size={15} /></button>
            </div>
          </header>
          <CharacterRelations cards={cards} places={doc.nodes.filter((n): n is Extract<CanvasNode, {type: 'level'}> => n.type === 'level' && !!n.data.location && !n.data.tilemap)}
            node={node} select={select} openPlace={openPlace} mutate={mutate} />
        </section>}
        {currentView === 'relations' && !node && <div className="cv-cast-empty">
          <Network size={30} /><strong>还没有可连线的角色</strong>
          <button className="btn" onClick={() => onView('characters')}>前往角色卡册</button>
        </div>}
      </div>
  )
}
