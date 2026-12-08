import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, Check, Copy, Pencil, Plus, Search, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import type { CapabilityCatalogItem, TeamFields, TeamProfile } from '../../types'
import { engineShort } from '../../ui'
import { CapabilityBadges } from './CapabilityBindings'
import type { CapabilitySection } from './CapabilityPage'
import TeamEditorDialog, { blankTeam as blank } from '../team/TeamEditorDialog'
import { Failure, Loading } from '../settings/controls'

const templates: (TeamFields & { tag: string })[] = [
  { ...blank(), tag: '系统与数值', name: '资源经营小组', description: '推演保守路线和投资路线，验证玩家何时能做出第一次取舍。', members: ['producer', 'systems_designer', 'ux_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '数值策划对照两条可玩的资源账本，交互设计师据此定义价格、确认和余额不足反馈；工程接入后从相同初始库存试玩两条路线。' },
  { ...blank(), tag: '探索叙事', name: '分支关卡小组', description: '在同一张地图上安排地标、选择、错路恢复和合流后的回响。', members: ['producer', 'level_designer', 'narrative_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先对齐共用场景与选择点。关卡设计师交尺度和路线，叙事设计师交选择条件和可见后果，各自维护独立文件。工程接入后分别从选择前走到合流处，复核错路也能返回。' },
  { ...blank(), tag: '轻量原型', name: '网页游戏小队', description: '从玩法、音效制作到实际试玩与可玩原型。', members: ['producer', 'designer', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先明确核心循环，由音效师制作音频模块、工程师接入玩法反馈与静音控制。完成后由体验官实际试玩桌面与手机版本，修复问题后再交 QA 验收。' },
  { ...blank('godot'), tag: '2D 制作', name: '像素冒险工作室', description: '为 Godot 2D 游戏组合策划、美术、音效、程序与验收。', members: ['producer', 'designer', 'artist', 'sound_designer', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '统一像素网格与视觉风格。音效师负责声音反馈和混音约定，工程师接入玩法。先完成角色移动和关卡循环，再补齐美术、音效与异常场景。' },
  { ...blank('godot'), tag: '3D 探索', name: '三维世界创作组', description: '让关卡设计、建模、音效和工程实现顺畅衔接。', members: ['producer', 'designer', 'modeler', 'sound_designer', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先用灰盒验证比例、角色控制和镜头，再替换模型资产。音效师制作环境与交互声音，工程师接入。每次导入后检查比例、碰撞、音频生命周期与运行表现。' },
  { ...blank(), tag: '动作手感', name: '动作打击工坊', description: '为横版动作与平台跳跃打磨手感、特效与打击反馈。', members: ['producer', 'designer', 'artist', 'motion_designer', 'vfx_engineer', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '策划在 GDD 写清界面与交互规格和动作清单。动作设计师交付手感参数与帧数据，特效工程师和音效师按命中时机制作反馈，工程师统一接入。体验官对照规格检查手机热区、安全区与首屏引导，手感留给人工确认。' },
  { ...blank(), tag: '系统架构', name: '系统架构工坊', description: '先设计开发架构、模块接口与 Mermaid 架构图，再协同实现复杂系统。', members: ['producer', 'designer', 'architect', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '策划先完成 GDD，架构设计师据此编写 ARCHITECTURE.md，绘制模块依赖图与状态流转图，明确文件职责边界与跨角色接口契约。音效师与工程师按架构约定并行开发，最后经体验官实际试玩与 QA 验收。' },
]

type Editor = { form: TeamFields; item?: TeamProfile }

export default function ExpertLibrary({ section, onUse }: { section: Exclude<CapabilitySection, 'market'>; onUse: (team: TeamProfile) => void }) {
  const { roles } = useMeta()
  const [teams, setTeams] = useState<TeamProfile[] | null>(null)
  const [capCatalog, setCapCatalog] = useState<CapabilityCatalogItem[] | null>(null)
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState<Editor | null>(() => section === 'create' ? { form: blank() } : null)
  const load = useCallback(() => {
    setError('')
    api.teams().then(setTeams).catch(e => setError(errMsg(e)))
    api.capabilityStatus().then(data => { if (data.summary) setCapCatalog(data.summary) }).catch(() => { /* Optional live status. */ })
  }, [])
  useEffect(load, [load])
  const open = (form: TeamFields, item?: TeamProfile) => { setError(''); setEditor({ form, item }) }
  const visible = teams?.filter(item => `${item.name} ${item.description}`.toLowerCase().includes(query.trim().toLowerCase()))

  return <div className="capability-content">
    {section === 'square' ? <>
      <div className="capability-section-head"><div><h2>团队模板</h2><p>选择一套分工，再调整成员和协作要求。</p></div></div>
      <div className="capability-grid team-template-grid">{templates.map(template => <article className="capability-card" key={template.name}>
        <span className="pref-tag">{template.tag}</span>
        <h3>{template.name}</h3>
        <p>{template.description}</p>
        <div className="skill-roles">{template.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div>
        <button className="btn" onClick={() => open(template)}><Copy size={14}/>以此创建</button>
      </article>)}</div>
      <div className="capability-section-head"><div><h2>专家角色</h2><p>组建团队时选择成员，并为每位专家补充专属指令。</p></div></div>
      {!roles.length ? <p className="pref-hint">正在读取专家角色，请确认核心服务已连接。</p> : <div className="capability-grid expert-role-grid">{roles.map(role => <article className="capability-card" key={role.id}><span className="expert-role-symbol" style={{ color: role.color }}><Users size={21}/></span><h3>{role.name}</h3><p>{role.description}</p><small>{role.engines?.length ? role.engines.map(engineShort).join(' · ') : '适用所有引擎'}</small></article>)}</div>}
    </> : <>
      <div className="pref-callout"><Users size={22}/><div><strong>组建你的专属专家团</strong><p>选成员、写分工、绑定 Skill；保存后可在创作时直接调用。</p></div></div>
      <div className="library-toolbar"><label className="pref-search"><Search size={16}/><input aria-label="搜索专家团" placeholder="搜索我的专家团…" value={query} onChange={e => setQuery(e.target.value)}/></label><button className="btn primary" onClick={() => open(blank())}><Plus size={15}/>新建专家团</button></div>
      {!teams && !error && <Loading/>}
      <div className="capability-grid">{visible?.map(item => <article className="capability-card" key={item.id}><div className="capability-card-meta"><span className="pref-tag">{engineShort(item.engine)}</span><small>{item.enabled ? '已启用' : '已停用'}</small></div><h3>{item.name}</h3><p>{item.description}</p><div className="skill-roles">{item.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div>{!!item.capabilities?.length && <CapabilityBadges capabilities={item.capabilities} catalog={capCatalog}/>}<div className="capability-card-actions"><button className="btn small" onClick={() => open(item, item)}><Pencil size={14}/>编辑</button><button className="btn small" aria-label={`复制 ${item.name}`} onClick={() => open({ ...item, name: `${item.name.slice(0, 72)} · 副本` })}><Copy size={14}/></button><button className="btn small primary" disabled={!item.enabled} onClick={() => onUse(item)}>使用<ArrowUpRight size={14}/></button></div></article>)}</div>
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
