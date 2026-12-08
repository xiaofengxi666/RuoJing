import { useConfirm } from '../shared/ConfirmDialog'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Trash2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import type { CapabilityCatalogItem, EngineId, Skill, TeamFields, TeamProfile } from '../../types'
import { engineShort, engineerFor } from '../../ui'
import { TeamCapabilityPicker } from '../ecosystem/CapabilityBindings'
import Modal from '../shared/Modal'
import { Failure, Field, Toggle, useUnsaved } from '../settings/controls'
import '../ecosystem/capabilities.css'

const isBrowserEngine = (engine: string) => engine === 'web' || engine === 'dsl'
const requiredRoles = (engine: string) => ['producer', engineerFor(engine), ...(isBrowserEngine(engine) ? ['playtester'] : []), 'qa']
export const blankTeam = (engine: EngineId = 'web'): TeamFields => ({ name: '', description: '', engine, instructions: '', members: ['producer', 'sound_designer', ...requiredRoles(engine).filter(role => role !== 'producer')].map(role => ({ role, instructions: '' })), skill_ids: [], capabilities: [], enabled: true })
const fields = (item: TeamFields): TeamFields => ({ name: item.name, description: item.description, engine: item.engine, instructions: item.instructions, members: [...item.members.map(member => ({ ...member })), ...(isBrowserEngine(item.engine) && !item.members.some(m => m.role === 'playtester') ? [{ role: 'playtester', instructions: '' }] : [])], skill_ids: [...item.skill_ids], capabilities: [...(item.capabilities ?? [])], enabled: item.enabled })

type Props = { initial: TeamFields; item?: TeamProfile; lockEngine?: boolean; useAfterSave?: boolean; onClose: () => void; onSaved: (team: TeamProfile) => void; onDeleted?: (team: TeamProfile) => void }

export default function TeamEditorDialog({ initial, item, lockEngine, useAfterSave, onClose, onSaved, onDeleted }: Props) {
  const confirm = useConfirm()
  const { roles, engines } = useMeta()
  const [form, setForm] = useState(() => fields(initial))
  const baseline = useRef(JSON.stringify(item ? fields(item) : blankTeam(initial.engine)))
  const [skills, setSkills] = useState<Skill[]>([])
  const [capCatalog, setCapCatalog] = useState<CapabilityCatalogItem[] | null>(null)
  const [skillsError, setSkillsError] = useState('')
  const [retry, setRetry] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const dirty = JSON.stringify(form) !== baseline.current
  useUnsaved(dirty, true)

  useEffect(() => {
    let active = true
    setSkillsError('')
    api.skills().then(items => { if (active) setSkills(items) }).catch(e => { if (active) setSkillsError(errMsg(e)) })
    api.capabilityStatus().then(data => { if (active && data.summary) setCapCatalog(data.summary) }).catch(() => { /* Optional live status. */ })
    return () => { active = false }
  }, [retry])

  const change = (patch: Partial<TeamFields>) => setForm(current => ({ ...current, ...patch }))
  const close = async () => { if (!pending.current && (!dirty || await confirm('有尚未保存的专家团修改，确定放弃吗？'))) onClose() }
  const save = async () => {
    if (pending.current) return
    pending.current = true
    setBusy(true); setError('')
    try { onSaved(await api.saveTeam(form, item)) }
    catch (e) { setError(errMsg(e)) }
    finally { pending.current = false; setBusy(false) }
  }
  const remove = async () => {
    if (!item || pending.current || !await confirm(`删除「${item.name}」？历史任务会保留当时的团队配置。`)) return
    pending.current = true
    setBusy(true); setError('')
    try { await api.deleteTeam(item); onDeleted?.(item) }
    catch (e) { setError(errMsg(e)) }
    finally { pending.current = false; setBusy(false) }
  }
  const chooseEngine = (engine: EngineId) => change({ engine, members: [...form.members.filter(member => member.role !== 'playtester').map(member => member.role === engineerFor(form.engine) ? { ...member, role: engineerFor(engine) } : member), ...(engine === 'web' ? [{ role: 'playtester', instructions: '' }] : [])], skill_ids: [] })
  // 技能包默认不启用，未启用的不列出，以免淹没已启用的方法。
  const eligibleSkills = skills.filter(skill => (!skill.pack || skill.enabled || form.skill_ids.includes(skill.id)) && (!skill.engines.length || skill.engines.includes(form.engine)) && (!skill.roles.length || form.members.some(member => skill.roles.includes(member.role))))

  return createPortal(<Modal wide title={item ? '编辑专家团' : '创建专家团'} onClose={close} footer={<>
    {item && onDeleted && <button type="button" className="btn danger" disabled={busy} onClick={() => void remove()}><Trash2 size={14}/>删除</button>}
    <span className="grow"/><button type="button" className="btn" disabled={busy} onClick={close}>取消</button>
    <button type="button" className="btn primary" disabled={busy || !dirty || !form.name.trim() || !form.description.trim()} onClick={() => void save()}>{busy ? '保存中…' : useAfterSave && form.enabled ? '保存并使用' : '保存专家团'}</button>
  </>}>
    {error && <Failure error={error}/>}
    <fieldset className="pref-fieldset" disabled={busy}>
      <div className="pref-form-grid"><Field label="团队名称"><input maxLength={80} value={form.name} placeholder="例如：我的独立游戏工作室" onChange={e => change({ name: e.target.value })}/></Field><Field label="游戏引擎" hint={lockEngine ? '与当前创作使用相同的引擎。' : undefined}><select disabled={lockEngine} value={form.engine} onChange={e => chooseEngine(e.target.value as EngineId)}>{(engines.length ? engines : ['web', 'dsl', 'godot', 'aot', 'wechat', 'android', 'cocos', 'unity', 'unreal'].map(id => ({ id, name: engineShort(id) }))).map(engine => <option key={engine.id} value={engine.id}>{engine.name}</option>)}</select></Field></div>
      <Field label="团队简介"><input maxLength={300} value={form.description} placeholder="这支团队擅长解决什么问题？" onChange={e => change({ description: e.target.value })}/></Field>
      <Field label="融合外部 API 能力" hint="配置团队默认联动的外部生成服务；例如勾选 AI 图像生成并加入原画师即可直接生图。">
        <TeamCapabilityPicker
          value={form.capabilities ?? []}
          onChange={capabilities => change({ capabilities })}
          catalog={capCatalog}
          memberRoles={form.members.map(member => member.role)}
          availableRoles={roles.filter(role => !role.engines?.length || role.engines.includes(form.engine))}
          onAddRoles={roleIds => change({ members: [...form.members, ...roleIds.filter(id => !form.members.some(m => m.role === id)).map(role => ({ role, instructions: '' }))] })}
          disabled={busy}
        />
      </Field>
      <Field label="协作说明" hint="写下工作顺序、沟通要求和交付标准。"><textarea rows={4} maxLength={8000} value={form.instructions} onChange={e => change({ instructions: e.target.value })}/></Field>
      <Field label="团队成员" hint="制作人统筹，工程师实现；Web / DSL 游戏由体验官实际试玩，QA 最终验收。"><div className="team-member-editor">{roles.filter(role => !role.engines?.length || role.engines.includes(form.engine)).map(role => {
        const member = form.members.find(member => member.role === role.id)
        const required = requiredRoles(form.engine).includes(role.id)
        return <div className={member ? 'selected' : ''} key={role.id}><label><input type="checkbox" checked={!!member} disabled={required} onChange={e => change({ members: e.target.checked ? [...form.members, { role: role.id, instructions: '' }] : form.members.filter(member => member.role !== role.id), skill_ids: [] })}/><strong>{role.name}</strong><small>{required ? '固定成员' : role.description}</small></label>{member && <textarea aria-label={`${role.name}的补充指令`} rows={2} maxLength={3000} placeholder="补充这位专家在团队中的职责与工作习惯…" value={member.instructions} onChange={e => change({ members: form.members.map(entry => entry.role === role.id ? { ...entry, instructions: e.target.value } : entry) })}/>}</div>
      })}</div></Field>
      {skillsError && <Failure error={skillsError} retry={() => setRetry(value => value + 1)}/>}
      <Field label="绑定 Skill" hint="不绑定时自动匹配适用 Skill；绑定后优先使用这些方法。"><div className="pref-checks">{eligibleSkills.map(skill => <label key={skill.id}><input type="checkbox" checked={form.skill_ids.includes(skill.id)} disabled={!skill.enabled && !form.skill_ids.includes(skill.id)} onChange={e => change({ skill_ids: e.target.checked ? [...form.skill_ids, skill.id] : form.skill_ids.filter(id => id !== skill.id) })}/>{skill.name}{!skill.enabled && '（已停用）'}</label>)}{form.skill_ids.filter(id => !eligibleSkills.some(skill => skill.id === id)).map(id => <label key={id}><input type="checkbox" checked onChange={() => change({ skill_ids: form.skill_ids.filter(entry => entry !== id) })}/>已失效的 Skill（取消勾选以移除）</label>)}</div></Field>
      <Toggle label="启用这个专家团" checked={form.enabled} onChange={enabled => change({ enabled })}/>
    </fieldset>
  </Modal>, document.body)
}
