import type { RunContext, SkillLoad } from '../../types'
import { fmtTime } from '../../api'

export default function RunContextDetails({ context, loads = [] }: { context?: RunContext; loads?: SkillLoad[] }) {
  if (!context) return null
  const catalog = context.skill_catalog ?? []
  const loadedIds = new Set(loads.map(item => item.skill_id))
  const skillCount = `${context.skills.length} 个 Skill` + (catalog.length ? ` · 按需加载 ${loadedIds.size}/${catalog.length}` : '')
  return <details className="run-context"><summary>本次参考 · {skillCount} · {context.memories.length} 条记忆 · {context.knowledge.length} 条知识</summary><div className="run-context-body"><p>在 {fmtTime(context.captured_at)} 保存的参考内容，后续修改不影响本次任务。</p>
    {context.team && <div><h4>专家团 · {context.team.name} · v{context.team.version}</h4><p>{context.team.description}</p><pre>{context.team.instructions}</pre>{context.team.members.map(member => <details key={member.role}><summary>{member.role}</summary><pre>{member.instructions || '使用默认职责'}</pre></details>)}</div>}
    {!!context.skills.length && <div><h4>Skill 技能</h4>{context.skills.map(skill => <details key={skill.id}><summary>{skill.name} · v{skill.version}</summary><pre>{skill.instructions}</pre></details>)}</div>}
    {!!catalog.length && <div><h4>Skill 目录 · 专家按需加载</h4>{catalog.map(skill => {
      const who = [...new Set(loads.filter(item => item.skill_id === skill.id).map(item => item.role))]
      return <details key={skill.id}><summary>{skill.name} · v{skill.version} · {who.length ? `已加载（${who.join('、')}）` : '未加载'}</summary><pre>{skill.instructions}</pre></details>
    })}</div>}
    {!!context.memories.length && <div><h4>长期记忆</h4>{context.memories.map(item => <p key={item.id}>{item.text}</p>)}</div>}
    {!!context.knowledge.length && <div><h4>引用的知识</h4>{context.knowledge.map(item => <details key={item.id}><summary>{item.title} · v{item.version}{item.truncated ? ' · 节选' : ''}</summary><p>来源：{item.source}</p><pre>{item.content}</pre></details>)}</div>}
    {!!(context.omitted_knowledge || context.omitted_skills) && <p>受上下文长度限制，另有 {context.omitted_skills} 个 Skill 和 {context.omitted_knowledge} 条知识未加入本次任务。</p>}
  </div></details>
}
