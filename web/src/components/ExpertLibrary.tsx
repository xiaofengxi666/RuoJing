import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, Check, Copy, Pencil, Plus, Search, Users } from 'lucide-react'
import { api, errMsg } from '../api'
import { useMeta } from '../meta'
import type { TeamFields, TeamProfile } from '../types'
import { engineShort } from '../ui'
import type { CapabilitySection } from './CapabilityPage'
import TeamEditorDialog, { blankTeam as blank } from './TeamEditorDialog'
import { Failure, Loading } from './settings/controls'

const templates: (TeamFields & { tag: string })[] = [
  { ...blank(), tag: '轻量原型', name: '网页游戏小队', description: '从玩法验证到实际试玩与可玩原型。', members: ['producer', 'designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先明确核心循环，完成实现后由体验官实际试玩桌面与手机版本，修复问题后再交 QA 验收。' },
  { ...blank('godot'), tag: '2D 制作', name: '像素冒险工作室', description: '为 Godot 2D 游戏组合策划、美术、程序与验收。', members: ['producer', 'designer', 'artist', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '统一像素网格与视觉风格。先完成角色移动和关卡循环，再补齐美术、音效与异常场景。' },
  { ...blank('godot'), tag: '3D 探索', name: '三维世界创作组', description: '让关卡设计、建模和工程实现顺畅衔接。', members: ['producer', 'designer', 'modeler', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先用灰盒验证比例、角色控制和镜头，再替换模型资产。每次导入后检查比例、碰撞与运行表现。' },
]

type Editor = { form: TeamFields; item?: TeamProfile }

export default function ExpertLibrary({ section, onUse }: { section: CapabilitySection; onUse: (team: TeamProfile) => void }) {
  const { roles } = useMeta()
  const [teams, setTeams] = useState<TeamProfile[] | null>(null)
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState<Editor | null>(() => section === 'create' ? { form: blank() } : null)
  const load = useCallback(() => {
    setError('')
    api.teams().then(setTeams).catch(e => setError(errMsg(e)))
  }, [])
  useEffect(load, [load])
  const open = (form: TeamFields, item?: TeamProfile) => { setError(''); setEditor({ form, item }) }
  const visible = teams?.filter(item => `${item.name} ${item.description}`.toLowerCase().includes(query.trim().toLowerCase()))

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
    {editor && <TeamEditorDialog initial={editor.form} item={editor.item} onClose={() => setEditor(null)} onSaved={saved => {
      setTeams(items => [saved, ...(items ?? []).filter(item => item.id !== saved.id)])
      setEditor(null); setNotice('专家团已保存，可从首页或项目中选择使用。')
    }} onDeleted={item => {
      setTeams(items => items?.filter(entry => entry.id !== item.id) ?? [])
      setEditor(null)
    }}/>}
  </div>
}
