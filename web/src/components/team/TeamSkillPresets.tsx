import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { SkillPreset, TeamFields } from '../../types'
import { filterPresets } from '../../skill-packs'
import { Failure, Field } from '../settings/controls'

type Props = { team: TeamFields; onChange: (ids: string[]) => void }

export default function TeamSkillPresets({ team, onChange }: Props) {
  const [options, setOptions] = useState<SkillPreset[]>()
  const [query, setQuery] = useState('')
  const [retry, setRetry] = useState(0)
  const [error, setError] = useState('')
  const selected = team.skill_presets ?? []
  useEffect(() => {
    let active = true
    setOptions(undefined)
    setError('')
    api.gameSkillPresets(team.engine).then(items => {
      if (active) setOptions(items)
    }).catch(reason => { if (active) setError(errMsg(reason)) })
    return () => { active = false }
  }, [team.engine, retry])

  const members = new Set(team.members.map(member => member.role))
  const visible = filterPresets(options ?? [], selected, '', '', query)
  const remove = (id: string) => onChange(selected.filter(identity => identity !== id))
  return <Field label="团队技能组合" hint="仅随本团队按需加载，不修改项目或全局开关。指定单项 Skill 后仍可查阅组合内的其他方法。">
    {error ? <Failure error={error} retry={() => setRetry(value => value + 1)}/> : !options ? <span>正在读取组合…</span> : <div>
      {selected.filter(id => !options.some(item => item.id === id)).map(id => <label key={id} className="team-preset-invalid">
        <input type="checkbox" checked onChange={() => remove(id)}/>{id} 不适用于当前引擎，请取消勾选
      </label>)}
      <details className="team-presets">
        <summary>选择组合 · 已选 {selected.length} 组</summary>
        <input type="search" placeholder="搜索组合或技能" aria-label="搜索团队技能组合" value={query} onChange={event => setQuery(event.target.value)}/>
        <div className="team-preset-list">{visible.map(item => {
          const checked = selected.includes(item.id)
          const applicable = item.skills.filter(skill => skill.roles.some(role => members.has(role)))
          return <label key={item.id}>
            <input type="checkbox" aria-label={item.title} checked={checked} disabled={!checked && !applicable.length}
              onChange={() => checked ? remove(item.id) : onChange([...selected, item.id])}/>
            <span>{item.title} · {applicable.length}/{item.skills.length} 项适用
              <small>{applicable.map(skill => skill.name).join('、') || '当前没有适用成员'}</small>
            </span>
          </label>
        })}{!visible.length && <span className="pref-hint">没有匹配的组合</span>}</div>
      </details>
      {!!selected.length && <div className="skill-roles">{options.filter(item => selected.includes(item.id)).map(item =>
        <span key={item.id}>{item.title}</span>)}</div>}
    </div>}
  </Field>
}
