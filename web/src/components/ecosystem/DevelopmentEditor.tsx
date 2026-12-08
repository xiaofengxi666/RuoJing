import { useState } from 'react'
import { Plus, Search, Trash2, X } from 'lucide-react'
import { changeExpertEngine, renamePluginSkill } from '../../development'
import type { DevelopmentArtifact, DevelopmentCatalog, DevelopmentCanvas, DevelopmentKind, DevelopmentPlugin } from '../../development'
import type { EngineId, SkillFields, TeamFields } from '../../types'
import { SkillCapabilityPicker, TeamCapabilityPicker } from './CapabilityBindings'
import { Field, Toggle } from '../settings/controls'

const toggle = (values: string[], value: string, checked: boolean) => checked ? [...values, value] : values.filter(item => item !== value)
const blankSkill = (): SkillFields => ({ name: '新技能', description: '', instructions: '', roles: [], engines: [], enabled: true, activation: 'on_demand', capabilities: [] })

function IdentityFields({ value, onChange }: { value: { name: string; description: string }; onChange: (value: { name: string; description: string }) => void }) {
  return <><Field label="名称"><input maxLength={80} value={value.name} placeholder="起一个容易找到、能说明用途的名字" onChange={event => onChange({ ...value, name: event.target.value })}/></Field>
    <Field label="用途简介"><textarea maxLength={300} rows={2} value={value.description} placeholder="描述它能解决什么问题，适合在什么时候使用。" onChange={event => onChange({ ...value, description: event.target.value })}/></Field></>
}

function SkillEditor({ value, onChange, catalog, plugin = false }: { value: SkillFields; onChange: (value: SkillFields) => void; catalog: DevelopmentCatalog; plugin?: boolean }) {
  return <div className="development-fields">
    <IdentityFields value={value} onChange={patch => onChange({ ...value, ...patch })}/>
    <Field label="工作方法" hint="写清使用场景、执行步骤、检查方式和预期产物。"><textarea rows={10} maxLength={8000} value={value.instructions} onChange={event => onChange({ ...value, instructions: event.target.value })}/></Field>
    <Field label="融合外部 API 能力" hint="声明此 Skill 可调用的抽象生成能力（不绑定厂商或密钥）；运行时按设置状态自动调用或降级。">
      <SkillCapabilityPicker
        value={value.capabilities ?? []}
        onChange={capabilities => onChange({ ...value, capabilities })}
        catalog={catalog.capabilities}
        selectedRoles={value.roles}
        availableRoles={catalog.roles}
        onAddRoles={roleIds => onChange({ ...value, roles: [...new Set([...value.roles, ...roleIds])] })}
      />
    </Field>
    <Field label="适用专家" hint="留空表示所有专家均可使用。"><div className="development-checks">{catalog.roles.map(role => <label key={role.id}><input type="checkbox" checked={value.roles.includes(role.id)} onChange={event => onChange({ ...value, roles: toggle(value.roles, role.id, event.target.checked) })}/>{role.name}</label>)}</div></Field>
    <Field label="适用引擎" hint="留空表示适用于所有引擎，最多指定五项。"><div className="development-checks">{catalog.engines.map(engine => <label key={engine.id}><input type="checkbox" checked={value.engines.includes(engine.id)} disabled={value.engines.length >= 5 && !value.engines.includes(engine.id)} onChange={event => onChange({ ...value, engines: toggle(value.engines, engine.id, event.target.checked) })}/>{engine.name}</label>)}</div></Field>
    {!plugin && <Field label="加载方式"><select value={value.activation} onChange={event => onChange({ ...value, activation: event.target.value as SkillFields['activation'] })}><option value="on_demand">按需加载</option><option value="always">常驻</option></select></Field>}
    <Toggle label="安装后启用此 Skill" checked={value.enabled} onChange={enabled => onChange({ ...value, enabled })}/>
  </div>
}

function ExpertEditor({ value, onChange, catalog }: { value: TeamFields; onChange: (value: TeamFields) => void; catalog: DevelopmentCatalog }) {
  const [skillQuery, setSkillQuery] = useState('')
  const engineer = value.engine === 'web' ? 'web_engineer' : value.engine === 'godot' ? 'godot_engineer' : value.engine === 'dsl' ? 'dsl_engineer' : 'engine_engineer'
  const required = ['producer', 'qa', engineer, ...((value.engine === 'web' || value.engine === 'dsl') ? ['playtester'] : [])]
  const roles = catalog.roles.filter(role => (!role.engines.length || role.engines.includes(value.engine)) &&
    (!['web_engineer', 'godot_engineer', 'dsl_engineer', 'engine_engineer'].includes(role.id) || role.id === engineer) && ((value.engine === 'web' || value.engine === 'dsl') || role.id !== 'playtester'))
  const skills = catalog.skills.filter(skill => (!skill.engines.length || skill.engines.includes(value.engine)) &&
    (!skill.roles.length || value.members.some(member => skill.roles.includes(member.role))))
  const matchingSkills = skills.filter(skill => `${skill.name} ${skill.description}`.toLocaleLowerCase().includes(skillQuery.trim().toLocaleLowerCase()))
  const addMembers = (roleIds: string[]) => {
    const existing = new Set(value.members.map(member => member.role))
    const next = [...value.members, ...roleIds.filter(id => !existing.has(id)).map(role => ({ role, instructions: '' }))]
    onChange({ ...value, members: next })
  }
  return <div className="development-fields">
    <IdentityFields value={value} onChange={patch => onChange({ ...value, ...patch })}/>
    <Field label="制作引擎" hint="切换引擎后请重新选择绑定的 Skill。"><select value={value.engine} onChange={event => onChange(changeExpertEngine(value, event.target.value as EngineId))}>{catalog.engines.map(engine => <option key={engine.id} value={engine.id}>{engine.name}</option>)}</select></Field>
    <Field label="融合外部 API 能力" hint="勾选团队协作中需要联动的外部生成服务；例如开启 AI 图像生成并加入原画师即可直接生图。">
      <TeamCapabilityPicker
        value={value.capabilities ?? []}
        onChange={capabilities => onChange({ ...value, capabilities })}
        catalog={catalog.capabilities}
        memberRoles={value.members.map(member => member.role)}
        availableRoles={roles}
        onAddRoles={addMembers}
      />
    </Field>
    <Field label="协作要求"><textarea rows={5} maxLength={8000} value={value.instructions} onChange={event => onChange({ ...value, instructions: event.target.value })}/></Field>
    <Field label="专家与分工" hint="制作人、对应引擎工程师和 QA 是必要成员；Web 还包括游戏体验官。"><div className="development-members">{roles.map(role => {
      const member = value.members.find(item => item.role === role.id)
      return <div key={role.id} className={member ? 'selected' : ''}><label><input type="checkbox" checked={!!member} disabled={required.includes(role.id)} onChange={event => {
        const members = event.target.checked ? [...value.members, { role: role.id, instructions: '' }] : value.members.filter(item => item.role !== role.id)
        const skill_ids = value.skill_ids.filter(id => { const skill = catalog.skills.find(s => s.id === id); return skill && (!skill.roles.length || members.some(m => skill.roles.includes(m.role))) })
        onChange({ ...value, members, skill_ids })
      }}/><strong>{role.name}</strong>{required.includes(role.id) && <small>必要成员</small>}</label>
      {member && <textarea aria-label={`${role.name}的分工`} rows={2} maxLength={3000} value={member.instructions} placeholder="为这位专家补充分工与交付要求" onChange={event => onChange({ ...value, members: value.members.map(item => item.role === role.id ? { ...item, instructions: event.target.value } : item) })}/>}</div>
    })}</div></Field>
    <Field label="绑定 Skill" hint={`已选择 ${value.skill_ids.length} 项，共 ${skills.length} 项适用技能。`}><div className="development-skill-picker">
      {skills.length > 0 && <div className="development-search"><Search size={14}/><input aria-label="搜索可绑定 Skill" value={skillQuery} placeholder="按名称或用途查找 Skill…" onChange={event => setSkillQuery(event.target.value)}/>{skillQuery && <button type="button" aria-label="清除 Skill 搜索" onClick={() => setSkillQuery('')}><X size={13}/></button>}</div>}
      <div className="development-skill-bindings">{matchingSkills.map(skill => <label key={skill.id}><input type="checkbox" checked={value.skill_ids.includes(skill.id)} onChange={event => onChange({ ...value, skill_ids: toggle(value.skill_ids, skill.id, event.target.checked) })}/><span>{skill.name}<small>{skill.description}</small></span></label>)}{!matchingSkills.length && <p className="pref-hint">{skills.length ? '没有匹配的 Skill，试试其他关键词。' : '暂无适用的已启用 Skill。'}</p>}</div>
    </div></Field>
    <Toggle label="安装后启用专家预设" checked={value.enabled} onChange={enabled => onChange({ ...value, enabled })}/>
  </div>
}

function PluginEditor({ value, onChange, catalog }: { value: DevelopmentPlugin; onChange: (value: DevelopmentPlugin) => void; catalog: DevelopmentCatalog }) {
  const changeCanvas = (index: number, patch: Partial<DevelopmentCanvas>) => onChange({ ...value, canvas: value.canvas.map((entry, i) => i === index ? { ...entry, ...patch } : entry) })
  const addSkill = () => {
    let index = value.skills.length + 1
    const names = new Set(value.skills.map(skill => skill.name.trim()))
    while (names.has(`新技能 ${index}`)) index++
    onChange({ ...value, skills: [...value.skills, { ...blankSkill(), name: `新技能 ${index}` }] })
  }
  return <div className="development-fields">
    <IdentityFields value={value} onChange={patch => onChange({ ...value, ...patch })}/>
    <Field label="插件版本"><input maxLength={40} value={value.version} onChange={event => onChange({ ...value, version: event.target.value })} placeholder="1.0.0"/></Field>
    <div className="development-section-label"><h3>包内 Skill <span>{value.skills.length}/20</span></h3><button type="button" className="btn small" disabled={value.skills.length >= 20} onClick={addSkill}><Plus size={14}/>添加 Skill</button></div>
    {value.skills.map((skill, index) => <details className="development-nested" key={index} open={value.skills.length === 1 ? true : undefined}><summary>{skill.name || `Skill ${index + 1}`}</summary>
      <SkillEditor value={skill} plugin catalog={catalog} onChange={next => onChange(renamePluginSkill(value, index, next))}/>
      <button type="button" className="btn small" disabled={value.skills.length <= 1} onClick={() => onChange({ ...value, skills: value.skills.filter((_, i) => i !== index), canvas: value.canvas.map(preset => ({ ...preset, skill_names: preset.skill_names.filter(name => name !== skill.name) })) })}><Trash2 size={13}/>移除此 Skill</button>
    </details>)}
    <div className="development-section-label"><h3>画布模板 <span>{value.canvas.length}/20</span></h3><button type="button" className="btn small" disabled={value.canvas.length >= 20} onClick={() => onChange({ ...value, canvas: [...value.canvas, { name: '新画布模板', description: '', kind: 'rule', role: null, skill_names: [], skill_ids: [], tools: [], model: null, group: null, data: { when: '', then: '', enabled: true } }] })}><Plus size={14}/>添加模板</button></div>
    {value.canvas.map((preset, index) => <details className="development-nested" key={index}><summary>{preset.name || `模板 ${index + 1}`}</summary><div className="development-fields">
      <Field label="模板名称"><input maxLength={60} value={preset.name} onChange={event => changeCanvas(index, { name: event.target.value })}/></Field>
      <Field label="模板说明"><textarea rows={2} maxLength={300} value={preset.description} onChange={event => changeCanvas(index, { description: event.target.value })}/></Field>
      <div className="pref-form-grid"><Field label="节点类型"><select value={preset.kind} onChange={event => { const kind = event.target.value as DevelopmentCanvas['kind']; changeCanvas(index, { kind, data: kind === 'rule' ? { when: '', then: '', enabled: true } : kind === 'params' ? { items: [] } : { description: preset.description, items: [] } }) }}><option value="rule">规则</option><option value="params">数值</option><option value="entity">角色</option><option value="level">关卡</option></select></Field>
      <Field label="负责专家"><select value={preset.role ?? ''} onChange={event => changeCanvas(index, { role: event.target.value || null })}><option value="">自动安排</option>{catalog.roles.map(role => <option value={role.id} key={role.id}>{role.name}</option>)}</select></Field></div>
      <Field label="引用包内 Skill"><div className="development-checks">{value.skills.map((skill, i) => <label key={i}><input type="checkbox" checked={preset.skill_names.includes(skill.name)} onChange={event => changeCanvas(index, { skill_names: toggle(preset.skill_names, skill.name, event.target.checked) })}/>{skill.name}</label>)}</div></Field>
      {preset.kind === 'rule' && !preset.data.structure && <><Field label="当什么发生时"><textarea rows={2} maxLength={600} value={String(preset.data.when ?? '')} onChange={event => changeCanvas(index, { data: { ...preset.data, when: event.target.value } })}/></Field><Field label="需要执行什么"><textarea rows={3} maxLength={1200} value={String(preset.data.then ?? '')} onChange={event => changeCanvas(index, { data: { ...preset.data, then: event.target.value } })}/></Field></>}
      <p className="pref-hint">节点默认数据、工具引用和其他字段可在完整 JSON 中编辑。</p>
      <button type="button" className="btn small" onClick={() => onChange({ ...value, canvas: value.canvas.filter((_, i) => i !== index) })}><Trash2 size={13}/>移除模板</button>
    </div></details>)}
  </div>
}

export default function DevelopmentEditor({ kind, artifact, onChange, catalog, disabled }: { kind: DevelopmentKind; artifact: DevelopmentArtifact; onChange: (artifact: DevelopmentArtifact) => void; catalog: DevelopmentCatalog; disabled: boolean }) {
  return <fieldset className="development-editor" disabled={disabled}>
    {kind === 'skill' ? <SkillEditor value={artifact as SkillFields} onChange={onChange} catalog={catalog}/> :
      kind === 'expert' ? <ExpertEditor value={artifact as TeamFields} onChange={onChange} catalog={catalog}/> :
      <PluginEditor value={artifact as DevelopmentPlugin} onChange={onChange} catalog={catalog}/>}
  </fieldset>
}
