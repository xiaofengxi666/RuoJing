import type { KnowledgeRead, Run, RunContext, Skill, SkillLoad } from '../../types'
import { fmtTime } from '../../api'
import { roleName, useMeta } from '../../meta'
import { canvasDeliveries } from '../../run-efficiency'

const canvasMode = { assigned: '画布指定', matched: '任务匹配', overview: '岗位概览' }

function presetSource(skill: Skill) {
  return (skill.project_presets?.length ? ' · 项目组合' : '') + (skill.team_presets?.length ? ' · 团队组合' : '')
}

export default function RunContextDetails({ context, tasks = [], loads = [], reads = [], wikiSearches = [], calls = {} }: {
  tasks?: Run['tasks']
  context?: RunContext; loads?: SkillLoad[]; reads?: KnowledgeRead[]; wikiSearches?: Run['game_wiki_searches']; calls?: Run['session_model_calls']
}) {
  const { roles } = useMeta()
  if (!context) return null
  const catalog = context.skill_catalog ?? []
  const shelf = context.knowledge_catalog ?? []
  const index = context.knowledge_index ?? []
  const canvas = canvasDeliveries(context.canvas_graph, calls)
  const scoped = Object.entries(context.task_rules ?? {}).flatMap(([id, scope]) => {
    const task = tasks.find(t => t.id === id)
    const items = [...scope.knowledge, ...scope.knowledge_catalog, ...scope.knowledge_index]
    return items.length ? [{ id, task, scope, items }] : []
  })
  const loadedIds = new Set(loads.map(item => item.skill_id))
  const recipients = new Map<string, Set<string>>()
  for (const call of Object.values(calls).flat()) {
    if (call.status !== 'completed') continue
    for (const item of call.skill_inputs ?? []) {
      const key = `${item.skill_id}@${item.version}`
      const names = recipients.get(key) ?? new Set<string>()
      names.add(roleName(roles, call.role))
      recipients.set(key, names)
    }
  }
  const delivery = (id: string, version: number) => {
    const names = recipients.get(`${id}@${version}`)
    return names ? `正文已进入请求（${[...names].join('、')}）` : '暂无正文请求记录'
  }
  const readIds = new Set(reads.map(item => item.knowledge_id))
  const skillCount = `${context.skills.length} 个 Skill` + (catalog.length ? ` · 按需加载 ${loadedIds.size}/${catalog.length}` : '')
  const noKnowledge = context.game_wiki_enabled ? '本地知识已关闭' : '本次未启用知识库'
  const knowledgeCount = context.knowledge_enabled === false ? noKnowledge : `${context.knowledge.length} 条知识` + (shelf.length + index.length ? ` · 按需查阅 ${readIds.size}/${shelf.length + index.length}` : '')
  return <details className="run-context"><summary>本次参考 · {skillCount} · {context.memories.length} 条记忆 · {knowledgeCount}{canvas.length > 0 && ` · 画布目录 ${canvas.length} 个会话`}</summary><div className="run-context-body"><p>在 {fmtTime(context.captured_at)} 保存的参考内容，后续修改不影响本次任务。</p>
    {canvas.length > 0 && <div>
      <h4>规则画布 · 哪些节点发给了专家</h4>
      <p>按会话展示已进入模型请求的首份目录，不含后续按需查阅。字符数仅指目录长度。</p>
      {canvas.map(item => <details key={item.session}>
        <summary>{roleName(roles, item.role)}{item.session.startsWith('subagent:') && ' · 只读子代理'} · {canvasMode[item.mode]} · 目录 {item.primary.length + item.related.length} 个节点 · {item.chars} 字符</summary>
        {item.taskId && <p>任务：{tasks.find(task => task.id === item.taskId)?.title ?? item.taskId}</p>}
        <p>{canvasMode[item.mode]}：{item.primary.join('、') || '仅游戏目标'}</p>
        {!!item.related.length && <p>关联节点：{item.related.join('、')}</p>}
        {item.impact && <>
          {!!item.impact.links.length && <p>可能影响：{item.impact.links.map(link => `${link.source} → ${link.target}（${link.reason}）`).join('；')}</p>}
          {!!item.impact.checks.length && <>
            <p>建议复验 · 仅为设计推断，不是验收结果</p>
            <ul>{item.impact.checks.map((row, index) => <li key={index}>
              {row.target}：{row.check}{row.criterion_id && `（原验收项：${row.criterion_id}）`}
            </li>)}</ul>
          </>}
          {item.impact.truncated && <p>仅列出部分影响或建议，可按节点查阅画布。</p>}
        </>}
      </details>)}
    </div>}
    {context.game_wiki_enabled !== undefined && <p>云端 Wiki · {context.game_wiki_enabled
      ? context.game_wiki_revision || context.game_wiki_error || '等待获取版本'
      : '已关闭'}</p>}
    {wikiSearches.map(search => <details key={search.id}>
      <summary>{roleName(roles, search.role)} · {search.platform} {search.version} · {search.query} · {search.sources.length} 条结果</summary>
      {search.sources.length > 0 && <ul>{search.sources.map((source, i) => <li key={i}>
        <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a> · <a href={source.index_url} target="_blank" rel="noreferrer">查看固定索引</a>
      </li>)}</ul>}
    </details>)}
    {context.conversation && <div><h4>聊天上下文 · {context.conversation.title}</h4>
      <p>选入 {context.conversation.source_run_ids.length} / {context.conversation.total_turns} 轮历史
        {context.conversation.inherited_from && ` · 继承「${context.conversation.inherited_from}」的摘要`}
        {context.conversation.truncated && ' · 部分内容按长度节选'}。
        完整记录可在对应聊天的运行记录中查看。</p>
      <details><summary>查看本轮保存的历史上下文</summary><pre>{context.conversation.text || '这是本聊天的第一轮，尚无历史对话。'}</pre></details>
    </div>}
    {context.workspace && <p>工作空间 {context.workspace.project_id} · 配置 v{context.workspace.version} · 已共享：{([
      ['shared_skills', '技能'], ['shared_memory', '个人偏好'], ['shared_knowledge', '知识'], ['shared_mcps', 'MCP'],
    ] as const).filter(([key]) => context.workspace!.policy[key]).map(([, label]) => label).join('、') || '仅本项目资料'}</p>}
    {!!context.project_memories?.length && <div><h4>本项目记忆 · {context.project_memories.length} 条</h4>{context.project_memories.map(item => <details key={item.id}><summary>修订 {item.revision ?? 1}{item.stale ? ' · 待核对' : ''}{item.may_recur ? ' · 可能复发' : ''} · {item.text.slice(0, 60)}</summary><p>{item.text}</p><small>来源：{item.run_id} / {item.task_id || item.source}</small></details>)}</div>}
    {context.team && <div><h4>专家团 · {context.team.name} · v{context.team.version}</h4><p>{context.team.description}</p><pre>{context.team.instructions}</pre>{context.team.members.map(member => <details key={member.role}><summary>{member.role}</summary><pre>{member.instructions || '使用默认职责'}</pre></details>)}</div>}
    {!!context.skills.length && <div><h4>预先选入的 Skill</h4>{context.skills.map(skill => <details key={skill.id}><summary>{skill.name} · v{skill.version}{presetSource(skill)} · {delivery(skill.id, skill.version)}</summary>
      {skill.input_values && <dl>{Object.entries(skill.input_values).map(([key, value]) => <div key={key}>
        <dt>{skill.parameters?.find(field => field.key === key)?.label ?? key}</dt><dd>{value}</dd>
      </div>)}</dl>}<pre>{skill.instructions}</pre></details>)}</div>}
    {!!catalog.length && <div><h4>Skill 目录 · 专家按需加载</h4>{catalog.map(skill => {
      const who = [...new Set(loads.filter(item => item.skill_id === skill.id).map(item => roleName(roles, item.role)))]
      return <details key={skill.id}><summary>{skill.name} · v{skill.version}{presetSource(skill)} · {who.length ? `工具已加载（${who.join('、')}） · ${delivery(skill.id, skill.version)}` : '未加载'}</summary><pre>{skill.instructions}</pre></details>
    })}</div>}
    {!!context.memories.length && <div><h4>长期记忆</h4>{context.memories.map(item => <p key={item.id}>{item.text}</p>)}</div>}
    {!!scoped.length && <div><h4>任务目录规则</h4>{scoped.map(({ id, task, scope, items }) =>
      <section key={id}><h5>{task ? task.title + ' · ' + roleName(roles, task.role) : id}</h5>
        {items.map(item => <details key={item.id}><summary>{item.title} · {item.source_revision?.slice(0, 12)} · {scope.knowledge.some(k => k.id === item.id) ? '随任务提供' : '按需可读'}</summary>
          <p>{item.source}</p>{'content' in item && <pre>{item.content}</pre>}</details>)}</section>)}</div>}
    {!!context.knowledge.length && <div><h4>引用的知识</h4>{context.knowledge.map(item => <details key={item.id}><summary>{item.title} · {item.source_revision?.slice(0, 12) ?? `v${item.version}`}{item.truncated ? ' · 节选' : ''}</summary><p>来源：{item.source}</p><pre>{item.content}</pre></details>)}</div>}
    {!!shelf.length && <div><h4>知识目录 · 专家按需查阅</h4>{shelf.map(item => {
      const mine = reads.filter(read => read.knowledge_id === item.id)
      const who = [...new Set(mine.map(read => roleName(roles, read.role)))]
      return <details key={item.id}><summary>{item.title} · {item.source_revision?.slice(0, 12) ?? `v${item.version}`}{item.project_id ? ' · 本项目' : ''} · {who.length ? `已查阅（${who.join('、')}）· ${mine.reduce((sum, read) => sum + read.chars, 0)} 字` : '未查阅'}</summary><p>来源：{item.source} · 摘要：{item.digest}</p><pre>{item.content}</pre></details>
    })}</div>}
    {!!index.length && <div><h4>扩展知识索引 · {index.length} 条可按需检索</h4>{index.filter(item => readIds.has(item.id)).map(item => <details key={item.id}><summary>{item.title} · v{item.version} · 已查阅</summary><p>来源：{item.source} · 摘要：{item.digest}</p><p>{reads.filter(read => read.knowledge_id === item.id).map(read => `${roleName(roles, read.role)}：字符 ${read.ranges.map(range => range.join('–')).join('、')}`).join('；')}</p></details>)}<p>正文按固定版本保存，检索命中后读取；未读取的内容不会加入模型上下文。</p></div>}
    {!!(context.omitted_skills || (!context.knowledge_index && context.omitted_knowledge)) && <p>受上下文长度限制，另有 {context.omitted_skills} 个 Skill 和 {context.knowledge_index ? 0 : context.omitted_knowledge} 条知识未加入本次任务。</p>}
  </div></details>
}
