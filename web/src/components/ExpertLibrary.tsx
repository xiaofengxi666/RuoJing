import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, Check, Copy, Pencil, Plus, Search, Trash2, Users } from 'lucide-react'
import { api, errMsg } from '../api'
import { useMeta } from '../meta'
import type { EngineId, Skill, TeamFields, TeamProfile } from '../types'
import { engineShort } from '../ui'
import type { CapabilitySection } from './CapabilityPage'
import Modal from './Modal'
import { Failure, Field, Loading, Toggle, useUnsaved } from './settings/controls'

const engineerFor = (engine: string) => engine === 'web' ? 'web_engineer' : engine === 'godot' ? 'godot_engineer' : 'engine_engineer'
const blank = (engine: EngineId = 'web'): TeamFields => ({ name: '', description: '', engine, instructions: '', members: ['producer', engineerFor(engine), 'qa'].map(role => ({ role, instructions: '' })), skill_ids: [], enabled: true })
const fields = (item: TeamFields): TeamFields => ({ name: item.name, description: item.description, engine: item.engine, instructions: item.instructions, members: item.members.map(member => ({ ...member })), skill_ids: [...item.skill_ids], enabled: item.enabled })
const templates: (TeamFields & { tag: string })[] = [
  { ...blank(), tag: '轻量原型', name: '网页游戏小队', description: '从玩法验证到浏览器里的可玩原型。', members: ['producer', 'designer', 'web_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先明确核心循环，优先交付一个可以游玩和重开的最小版本，再逐步完善表现。' },
  { ...blank('godot'), tag: '2D 制作', name: '像素冒险工作室', description: '为 Godot 2D 游戏组合策划、美术、程序与验收。', members: ['producer', 'designer', 'artist', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '统一像素网格与视觉风格。先完成角色移动和关卡循环，再补齐美术、音效与异常场景。' },
  { ...blank('godot'), tag: '3D 探索', name: '三维世界创作组', description: '让关卡设计、建模和工程实现顺畅衔接。', members: ['producer', 'designer', 'modeler', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先用灰盒验证比例、角色控制和镜头，再替换模型资产。每次导入后检查比例、碰撞与运行表现。' },
]

type Editor = { form: TeamFields; initial: string; item?: TeamProfile }
const draft = (form: TeamFields, item?: TeamProfile): Editor => ({ form: fields(form), item, initial: JSON.stringify(item ? fields(item) : blank(form.engine)) })

export default function ExpertLibrary({ section, onUse }: { section: CapabilitySection; onUse: (team: TeamProfile) => void }) {
  const { roles, engines } = useMeta()
  const [teams, setTeams] = useState<TeamProfile[] | null>(null)
  const [skills, setSkills] = useState<Skill[]>([])
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [editor, setEditor] = useState<Editor | null>(() => section === 'create' ? draft(blank()) : null)
  const dirty = !!editor && JSON.stringify(editor.form) !== editor.initial
  useUnsaved(dirty, true)
  const load = useCallback(() => {
    setError('')
    Promise.all([api.teams(), api.skills()]).then(([items, methods]) => { setTeams(items); setSkills(methods) }).catch(e => setError(errMsg(e)))
  }, [])
  useEffect(load, [load])
  const change = (patch: Partial<TeamFields>) => setEditor(current => current ? { ...current, form: { ...current.form, ...patch } } : current)
  const close = () => { if (!busy && (!dirty || window.confirm('有尚未保存的专家团修改，确定放弃吗？'))) { setEditor(null); setError('') } }
  const open = (form: TeamFields, item?: TeamProfile) => { setError(''); setEditor(draft(form, item)) }
  const save = async () => {
    if (!editor) return
    setBusy(true); setError('')
    try {
      const saved = await api.saveTeam(editor.form, editor.item)
      setTeams(items => [saved, ...(items ?? []).filter(item => item.id !== saved.id)])
      setEditor(null); setNotice('专家团已保存，可从首页或项目中选择使用。')
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const remove = async (item: TeamProfile) => {
    if (!window.confirm(`删除「${item.name}」？历史任务会保留当时的团队配置。`)) return
    setBusy(true); setError('')
    try { await api.deleteTeam(item); setTeams(items => items?.filter(entry => entry.id !== item.id) ?? []); setEditor(null) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const chooseEngine = (engine: EngineId) => {
    if (!editor) return
    const currentEngineer = engineerFor(editor.form.engine)
    change({ engine, members: editor.form.members.map(member => member.role === currentEngineer ? { ...member, role: engineerFor(engine) } : member), skill_ids: [] })
  }
  const visible = teams?.filter(item => `${item.name} ${item.description}`.toLowerCase().includes(query.trim().toLowerCase()))
  const form = editor?.form
  const eligibleSkills = form ? skills.filter(skill => (!skill.engines.length || skill.engines.includes(form.engine)) && (!skill.roles.length || form.members.some(member => skill.roles.includes(member.role)))) : []

  return <div className="capability-content">
    {section === 'square' ? <>
      <div className="capability-section-head"><div><h2>找到你的理想搭档</h2><p>从内置专家和团队模板开始，复制后写下你的分工与要求。</p></div><span className="pref-tag">内置精选</span></div>
      <div className="capability-grid">{templates.map(template => <article className="capability-card" key={template.name}><span className="pref-tag">{template.tag}</span><h3>{template.name}</h3><p>{template.description}</p><div className="skill-roles">{template.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div><button className="btn" onClick={() => open(template)}><Copy size={14}/>以此创建</button></article>)}</div>
      <div className="capability-section-head"><div><h2>专家角色</h2><p>组建团队时选择成员，并为每位专家补充专属指令。</p></div></div>
      {!roles.length ? <p className="pref-hint">正在读取专家角色，请确认核心服务已连接。</p> : <div className="capability-grid expert-role-grid">{roles.map(role => <article className="capability-card" key={role.id}><span className="expert-role-symbol" style={{ color: role.color }}><Users size={21}/></span><h3>{role.name}</h3><p>{role.description}</p><small>{role.engines?.length ? role.engines.map(engineShort).join(' · ') : '适用所有引擎'}</small></article>)}</div>}
    </> : <>
      <div className="pref-callout"><Users size={22}/><div><strong>组建你的专属专家团</strong><p>选成员、写分工、绑定 Skill；保存后可在创作时直接调用。</p></div></div>
      <div className="library-toolbar"><label className="pref-search"><Search size={16}/><input aria-label="搜索专家团" placeholder="搜索我的专家团…" value={query} onChange={e => setQuery(e.target.value)}/></label><button className="btn primary" onClick={() => open(blank())}><Plus size={15}/>新建专家团</button></div>
      {!teams && !error && <Loading/>}
      <div className="capability-grid">{visible?.map(item => <article className="capability-card" key={item.id}><div className="capability-card-meta"><span className="pref-tag">{engineShort(item.engine)}</span><small>{item.enabled ? '已启用' : '已停用'}</small></div><h3>{item.name}</h3><p>{item.description}</p><div className="skill-roles">{item.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div><div className="capability-card-actions"><button className="btn small" onClick={() => open(item, item)}><Pencil size={14}/>编辑</button><button className="btn small" aria-label={`复制 ${item.name}`} onClick={() => open({ ...item, name: `${item.name.slice(0, 72)} · 副本` })}><Copy size={14}/></button><button className="btn small primary" disabled={!item.enabled} onClick={() => onUse(item)}>使用<ArrowUpRight size={14}/></button></div></article>)}</div>
      {teams && !visible?.length && <div className="pref-empty"><Users size={32}/><strong>{query ? '没有匹配的专家团' : '第一支专家团，从你的分工开始'}</strong><p>{query ? '试试其他名称或描述。' : '你可以新建，也可以去专家广场复制一套团队模板。'}</p></div>}
    </>}
    {notice && <p className="pref-success" role="status"><Check size={15}/>{notice}</p>}
    {error && !editor && <Failure error={error} retry={load}/>}
    {editor && form && <Modal wide title={editor.item ? '编辑专家团' : '创建专家团'} onClose={close} footer={<>{editor.item && <button className="btn danger" disabled={busy} onClick={() => void remove(editor.item!)}><Trash2 size={14}/>删除</button>}<span className="grow"/><button className="btn" disabled={busy} onClick={close}>取消</button><button className="btn primary" disabled={busy || !dirty || !form.name.trim() || !form.description.trim()} onClick={() => void save()}>{busy ? '保存中…' : '保存专家团'}</button></>}>
      {error && <Failure error={error}/>}
      <fieldset className="pref-fieldset" disabled={busy}>
        <div className="pref-form-grid"><Field label="团队名称"><input maxLength={80} value={form.name} placeholder="例如：我的独立游戏工作室" onChange={e => change({ name: e.target.value })}/></Field><Field label="游戏引擎"><select value={form.engine} onChange={e => chooseEngine(e.target.value as EngineId)}>{(engines.length ? engines : ['web', 'godot', 'cocos', 'unity', 'unreal'].map(id => ({ id, name: engineShort(id) }))).map(engine => <option key={engine.id} value={engine.id}>{engine.name}</option>)}</select></Field></div>
        <Field label="团队简介"><input maxLength={300} value={form.description} placeholder="这支团队擅长解决什么问题？" onChange={e => change({ description: e.target.value })}/></Field>
        <Field label="协作说明" hint="写下工作顺序、沟通要求和交付标准。"><textarea rows={4} maxLength={8000} value={form.instructions} onChange={e => change({ instructions: e.target.value })}/></Field>
        <Field label="团队成员" hint="制作人负责统筹，工程师负责实现，QA 负责最终验收；其余成员按需加入。"><div className="team-member-editor">{roles.filter(role => !role.engines?.length || role.engines.includes(form.engine)).map(role => {
          const member = form.members.find(member => member.role === role.id)
          const required = ['producer', 'qa', engineerFor(form.engine)].includes(role.id)
          return <div className={member ? 'selected' : ''} key={role.id}><label><input type="checkbox" checked={!!member} disabled={required} onChange={e => change({ members: e.target.checked ? [...form.members, { role: role.id, instructions: '' }] : form.members.filter(member => member.role !== role.id), skill_ids: [] })}/><strong>{role.name}</strong><small>{required ? '固定成员' : role.description}</small></label>{member && <textarea aria-label={`${role.name}的补充指令`} rows={2} maxLength={3000} placeholder="补充这位专家在团队中的职责与工作习惯…" value={member.instructions} onChange={e => change({ members: form.members.map(item => item.role === role.id ? { ...item, instructions: e.target.value } : item) })}/>}</div>
        })}</div></Field>
        <Field label="绑定 Skill" hint="不绑定时自动匹配适用 Skill；绑定后优先使用这些方法。"><div className="pref-checks">{eligibleSkills.map(skill => <label key={skill.id}><input type="checkbox" checked={form.skill_ids.includes(skill.id)} disabled={!skill.enabled && !form.skill_ids.includes(skill.id)} onChange={e => change({ skill_ids: e.target.checked ? [...form.skill_ids, skill.id] : form.skill_ids.filter(id => id !== skill.id) })}/>{skill.name}{!skill.enabled && '（已停用）'}</label>)}{form.skill_ids.filter(id => !eligibleSkills.some(skill => skill.id === id)).map(id => <label key={id}><input type="checkbox" checked onChange={() => change({ skill_ids: form.skill_ids.filter(item => item !== id) })}/>已失效的 Skill（取消勾选以移除）</label>)}</div></Field>
        <Toggle label="启用这个专家团" checked={form.enabled} onChange={enabled => change({ enabled })}/>
      </fieldset>
    </Modal>}
  </div>
}
