import { Blocks, RefreshCw, X } from 'lucide-react'
import type { Role, SkillInputValues } from '../../types'
import { engineerFor } from '../../ui'
import { prepareSkillInputs, selectSkill } from '../../skill-inputs'
import { CapabilityBadges } from '../ecosystem/CapabilityBindings'
import type { PlusEntry } from './ComposerPlusMenu'
import SkillParameterFields from '../ecosystem/SkillParameterFields'
import { useComposerSkills } from './useComposerSkills'

export function useChatSkill(projectId: string, engine: string, role: Role | undefined,
  draft: SkillInputValues | undefined, change: (draft?: SkillInputValues) => void, disabled: boolean) {
  const catalog = useComposerSkills(projectId)
  const roleId = role?.engines?.length && !role.engines.includes(engine) ? engineerFor(engine) : role?.id
  const eligible = catalog.skills?.filter(skill => skill.enabled && (!skill.engines.length || skill.engines.includes(engine))
    && (!roleId || !skill.roles.length || skill.roles.includes(roleId))) ?? []
  const skill = eligible.find(item => item.id === draft?.skill_id)
  const prepared = prepareSkillInputs(skill, draft)
  const issue = !draft ? '' : catalog.loading ? '正在读取所选技能…' : catalog.error || (!skill
    ? '所选技能已不可用或不适用于当前专家，请重新选择。' : prepared.error)
  const entry: PlusEntry = {
    kind: 'submenu', id: 'skills', label: '技能', icon: Blocks, value: skill?.name ?? '自动匹配', searchPlaceholder: '搜索技能名称或描述…',
    groups: [{ options: [
      { id: 'auto', label: '自动匹配', checked: !draft, onSelect: () => change() },
      ...(catalog.loading || catalog.error ? [] : eligible.map(item => ({
        id: item.id, label: item.name, description: item.description, checked: item.id === draft?.skill_id,
        onSelect: () => change(item.id === draft?.skill_id && item.version === draft.version ? draft : selectSkill(item)),
      }))),
    ] }],
    note: catalog.error || (catalog.loading ? '正在读取技能…' : undefined),
    actions: catalog.error ? [{ label: '重新加载技能', icon: RefreshCw, onClick: catalog.reload }] : undefined,
  }
  const fields = draft && <>
    <div className="composer-skill"><span className="skill-tag"><Blocks size={14}/>{skill?.name ?? draft.skill_id}
      <button type="button" disabled={disabled} aria-label="移除所选技能" onClick={() => change()}><X size={12}/></button>
    </span></div>
    {!!skill?.capabilities?.length && <CapabilityBadges capabilities={skill.capabilities}/>}
    {issue && <p className="home-skill-issue" role="status">{issue}</p>}
    {skill && <SkillParameterFields skill={skill} draft={draft} disabled={disabled} onChange={change}/>}
  </>
  return { entry, fields, issue, skill, skill_ids: prepared.skill_ids, skill_inputs: prepared.skill_inputs }
}
