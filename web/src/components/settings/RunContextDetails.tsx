import type { RunContext } from '../../types'
import { fmtTime } from '../../api'

export default function RunContextDetails({ context }: { context?: RunContext }) {
  if (!context) return null
  return <details className="run-context"><summary>本次参考 · {context.skills.length} 个 Skill · {context.memories.length} 条记忆 · {context.knowledge.length} 条知识</summary><div className="run-context-body"><p>在 {fmtTime(context.captured_at)} 保存的参考内容，后续修改不影响本次任务。</p>
    {context.team && <div><h4>专家团 · {context.team.name} · v{context.team.version}</h4><p>{context.team.description}</p><pre>{context.team.instructions}</pre>{context.team.members.map(member => <details key={member.role}><summary>{member.role}</summary><pre>{member.instructions || '使用默认职责'}</pre></details>)}</div>}
    {!!context.skills.length && <div><h4>Skill 技能</h4>{context.skills.map(skill => <details key={skill.id}><summary>{skill.name} · v{skill.version}</summary><pre>{skill.instructions}</pre></details>)}</div>}
    {!!context.memories.length && <div><h4>长期记忆</h4>{context.memories.map(item => <p key={item.id}>{item.text}</p>)}</div>}
    {!!context.knowledge.length && <div><h4>引用的知识</h4>{context.knowledge.map(item => <details key={item.id}><summary>{item.title} · v{item.version}{item.truncated ? ' · 节选' : ''}</summary><p>来源：{item.source}</p><pre>{item.content}</pre></details>)}</div>}
    {!!(context.omitted_knowledge || context.omitted_skills) && <p>受上下文长度限制，另有 {context.omitted_skills} 个 Skill 和 {context.omitted_knowledge} 条知识未加入本次任务。</p>}
  </div></details>
}
