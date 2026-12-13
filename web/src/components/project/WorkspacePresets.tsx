import { useEffect, useRef, useState } from 'react'
import { polishTeamFor } from '../../polish-teams'
import { filterPresets, presetMethods } from '../../skill-packs'
import type { EngineId, Role, SkillPreset, TeamFields, WorkspaceContext } from '../../types'
import TeamEditorDialog from '../team/TeamEditorDialog'

type Props = {
  workspace: WorkspaceContext
  engine?: EngineId
  roles: Role[]
  busy: boolean
  target: { id: string } | null
  onClearTarget: () => void
  onChange: (next: string[], preset: SkillPreset) => void
}

export default function WorkspacePresets({ workspace, engine, roles, busy, target, onClearTarget, onChange }: Props) {
  const [query, setQuery] = useState('')
  const [role, setRole] = useState('')
  const [group, setGroup] = useState('')
  const [editor, setEditor] = useState<TeamFields | null>(null)
  const [notice, setNotice] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const { skill_preset_options: options = [], skill_presets: selected = [], skill_catalog_limit: limit } = workspace
  const focused = options.find(item => item.available && item.id === target?.id)
  useEffect(() => {
    if (target) {
      heading.current?.focus({ preventScroll: true })
      heading.current?.scrollIntoView({ block: 'start' })
    }
  }, [target])
  if (!options.length) return null
  const names = new Map(roles.map(item => [item.id, item.name]))
  const selectable = new Set(options.flatMap(item => item.skills.flatMap(skill => skill.roles)))
  const groups = [...new Set(options.map(item => item.group))]
  const visible = focused ? [focused] : filterPresets(options, selected, group, role, query)
  const activeRole = focused ? '' : role
  const methods = presetMethods(options, selected)
  const clear = () => { setQuery(''); setGroup(''); setRole('') }
  return <section className="workspace-card workspace-preset-picker" aria-label="游戏技能组合">
    <div className="panel-toolbar"><h3 ref={heading} tabIndex={-1}>游戏技能组合</h3><span className="grow"/>
      <span className="muted" role="status">已选 {selected.length} 组 · {methods.size} 项不同技能</span></div>
    <p className="muted">只对本项目的新任务生效。自动匹配时按岗位提供技能，专家按需读取。取消组合不会停用其他组合或技能库已启用的技能。</p>
    {limit != null && methods.size > limit && <p className="workspace-error" role="status">已超过每次任务 {limit} 项的目录上限，将按岗位和任务相关度筛选。可减少组合以保留重点技能。</p>}
    {notice && <p className="workspace-notice" role="status">{notice}</p>}
    {focused ? <div className="workspace-actions"><strong>体检推荐 · {focused.title}</strong>
      <button type="button" className="text-button" onClick={onClearTarget}>返回原筛选</button>
    </div> : <><div className="workspace-preset-filters">
      <input type="search" aria-label="搜索游戏技能组合" placeholder="搜索组合、技能名称或编号" value={query} onChange={event => setQuery(event.target.value)}/>
      <select aria-label="按适用专家筛选组合" value={role} onChange={event => setRole(event.target.value)}>
        <option value="">全部适用专家</option>
        {roles.filter(item => selectable.has(item.id)).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </div>
    <div className="workspace-preset-tabs" role="group" aria-label="按用途筛选组合">
      {['', 'selected', ...groups].map(id => <button type="button" key={id} aria-pressed={group === id} onClick={() => setGroup(id)}>
        {id === 'selected' ? `已选 ${selected.length}` : id || '全部'}
      </button>)}
    </div></>}
    <div className="workspace-presets">{visible.map(preset => {
      const checked = selected.includes(preset.id)
      const matching = preset.skills.filter(skill => !activeRole || skill.roles.includes(activeRole))
      const team = engine && polishTeamFor(preset.id, engine, options)
      return <article key={focused ? 'focused:' + preset.id : preset.id} className={checked ? 'is-selected' : ''}>
        <label><input type="checkbox" aria-label={preset.title} checked={checked} disabled={busy || (!preset.available && !checked)}
          onChange={() => onChange(checked ? selected.filter(identity => identity !== preset.id) : [...selected, preset.id], preset)}/>
          <span><strong>{preset.title}</strong><small>{preset.available ? matching.map(skill => skill.name).join('、') : '当前引擎下不生效，请取消此组合。'}</small></span>
        </label>
        {preset.available && <details open={!!focused}>
          <summary>{activeRole ? `${names.get(activeRole)}适用 ${matching.length} 项 · ` : ''}查看全部 {preset.skills.length} 项技能与岗位</summary>
          <dl>{preset.skills.map(skill => <div key={skill.id}>
            <dt>{skill.name}</dt><dd>{skill.roles.map(identity => names.get(identity) ?? identity).join('、')}</dd>
          </div>)}</dl>
          {team && <div className="preset-team">
            <strong>团队模板 · {team.name}</strong><small>{team.description}</small>
            <button type="button" className="text-button" onClick={() => { setNotice(''); setEditor(team) }}>以此创建专家团</button>
            <small>沿用当前项目引擎。保存团队不会勾选项目组合或发起任务。</small>
          </div>}
        </details>}
      </article>
    })}</div>
    {!visible.length && <p className="muted">没有符合条件的组合。<button type="button" className="text-button" onClick={clear}>清除筛选</button></p>}
    {editor && <TeamEditorDialog initial={editor} lockEngine onClose={() => setEditor(null)} onSaved={saved => {
      setEditor(null); setNotice(`已保存「${saved.name}」，可在“我的专家团”中查看。未切换当前团队。`)
    }}/>}
  </section>
}
