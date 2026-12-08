import { useMemo } from 'react'
import { TASK_STATUS_LABEL, RUN_STATUS_LABEL } from '../../feed'
import { pendingQuestion } from '../../character-studio'
import type { Run, Task } from '../../types'

const phaseNames = { plan: '制作人规划', review: '计划确认', tasks: '任务执行', summary: '交付总结' }

function dependencyLevels(tasks: Task[]) {
  const byId = new Map(tasks.map(task => [task.id, task]))
  const depths = new Map<string, number>()
  const groups: Task[][] = []
  const depth = (task: Task): number => {
    const known = depths.get(task.id)
    if (known !== undefined) return known
    depths.set(task.id, 0)
    let level = 0
    for (const id of task.depends_on) {
      const parent = byId.get(id)
      if (parent) level = Math.max(level, depth(parent) + 1)
    }
    depths.set(task.id, level)
    return level
  }
  for (const task of tasks) (groups[depth(task)] ??= []).push(task)
  return { byId, groups }
}

function satisfied(task?: Task) {
  return task?.status === 'completed' || (task?.status === 'skipped' && task.optional
    && task.termination_reason === 'capability_unavailable' && !!task.requires_capabilities?.length && !!task.fallback)
}

type Props = { run: Run; selected: string | null; onSelect: (id: string) => void }

export default function RunGraph({ run, selected, onSelect }: Props) {
  const { byId, groups } = useMemo(() => dependencyLevels(run.tasks), [run.tasks])
  const active = run.tasks.filter(task => !task.superseded)
  const budget = run.token_budget
  const used = budget?.used ?? (run.usage && (run.usage.prompt_tokens ?? 0) + (run.usage.completion_tokens ?? 0))
  const remaining = active.filter(task => task.status === 'pending')
  const blocked = remaining.filter(task => task.depends_on.some(id => !satisfied(byId.get(id))))
  const working = active.filter(task => task.status === 'running')
  const waiting = active.filter(task => task.status === 'waiting_for_user')
  const ready = remaining.length - blocked.length
  const status = RUN_STATUS_LABEL[run.status]
  return <section className="run-graph" aria-label="专家运行图">
    <header><strong>专家运行图</strong>
      <span>{run.phase ? phaseNames[run.phase] + ' · ' : ''}{status}</span>
    </header>
    {!!active.length && <div className="run-graph-counts">
      <span>{working.length} 运行中</span><span>{waiting.length} 待回答</span>
      <span>{blocked.length} 等上游</span><span>{ready} 依赖已满足</span>
    </div>}
    {run.status === 'interrupted' && <p className="run-graph-pause">{run.error || '等待恢复运行'}</p>}
    {used != null && <div className="run-graph-budget">
      <span>本次运行已用 {used.toLocaleString()} Tokens</span>
      {budget?.limit != null && <span> · {budget.limit ? '总上限 ' + budget.limit.toLocaleString() : '未设总上限'}</span>}
      {!!budget?.reserved && <span> · 请求中预留 {budget.reserved.toLocaleString()}</span>}
      {!!budget?.estimated_tokens && <span> · 含估算用量</span>}
    </div>}
    {!!groups.length && <div className="run-graph-layers" tabIndex={0} aria-label="按依赖层级排列的任务">
      {groups.map((tasks, index) => <section key={index} className="run-graph-layer">
        <h4>{index === 0 ? '起始任务' : '依赖层 ' + index}</h4>
        {tasks.map(task => {
          const upstream = task.depends_on.filter(id => !satisfied(byId.get(id)))
          const stage = budget?.stages?.[task.peer_review_budget_stage ?? task.id]
          const question = task.waiting_calls?.[0]
          const label = task.superseded ? '已替代' : task.status !== 'pending' ? TASK_STATUS_LABEL[task.status]
            : upstream.length ? '等上游' : run.status === 'interrupted' ? '等运行恢复' : '待调度'
          return <button type="button" key={task.id} className={'run-graph-node status-' + task.status}
            aria-pressed={selected === task.id} onClick={() => onSelect(task.id)}>
            <strong>{task.title}</strong><span>{label}</span>
            {!!task.depends_on.length && <small>依赖 {task.depends_on.map(id => {
              const parent = byId.get(id)
              return parent && task.status === 'pending' && !satisfied(parent)
                ? parent.title + '（' + TASK_STATUS_LABEL[parent.status] + '）' : parent?.title ?? id
            }).join('、')}</small>}
            {question && <small>{pendingQuestion(question.arguments)?.question}</small>}
            {!!task.error && ['skipped', 'failed', 'incomplete'].includes(task.status) && <small>{task.error}</small>}
            {stage ? <small>阶段预算 {stage.used.toLocaleString()} / {stage.limit.toLocaleString()} Tokens
              {stage.reserved > 0 && ' · 预留 ' + stage.reserved.toLocaleString()}
              {stage.blocked && ' · 等待提高额度'}</small>
              : !!task.max_stage_tokens && <small>阶段上限 {task.max_stage_tokens.toLocaleString()} Tokens</small>}
          </button>
        })}
      </section>)}
    </div>}
  </section>
}
