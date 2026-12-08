import type { Skill, SkillInputValues } from '../../types'
import './skill-parameters.css'

export default function SkillParameterFields({ skill, draft, disabled, onChange }: {
  skill: Skill; draft: SkillInputValues; disabled: boolean; onChange: (draft: SkillInputValues) => void
}) {
  if (!skill.parameters?.length || draft.version !== skill.version || draft.skill_id !== skill.id) return null
  const set = (key: string, value: string) => onChange({ ...draft, values: { ...draft.values, [key]: value } })
  return <fieldset className="skill-parameters" disabled={disabled}>
    <legend>技能参数（选填） · v{draft.version}</legend>
    {skill.parameters.map(field => <label key={field.key}><span>{field.label}</span>
      {field.options?.length ? <select name={field.key} value={draft.values[field.key] ?? ''} onChange={e => set(field.key, e.target.value)}>
        <option value="">未指定</option>{field.options.map(value => <option key={value}>{value}</option>)}
      </select> : <input name={field.key} type="text" maxLength={1000} value={draft.values[field.key] ?? ''} onChange={e => set(field.key, e.target.value)}/>}
    </label>)}
  </fieldset>
}
