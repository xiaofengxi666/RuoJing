import { useState } from 'react'
import { ChevronDown, ChevronRight, CornerDownRight, LoaderCircle } from 'lucide-react'
import { TASK_STATUS_LABEL } from '../feed'
import { roleColor, roleOf, useMeta } from '../meta'
import type { Task } from '../types'
import ExperienceDetails from './ExperienceDetails'

type Props = {
  tasks: Task[]
  selected: string | null
  onSelect: (taskId: string) => void
  planning: boolean
}

const TASK_TONE: Record<string, string> = { running: 'busy', completed: 'good', incomplete: 'warn', failed: 'bad', cancelled: 'warn' }

export default function TaskBoard({ tasks, selected, onSelect, planning }: Props) {
  const { roles } = useMeta()
  const [expanded, setExpanded] = useState<Set<string>>(new Set())

  if (tasks.length === 0) {
    return (
      <section className="board">
        <div className="board-empty">
          {planning ? (
            <>
              <LoaderCircle size={16} className="spin" /> 制作人正在拆解需求、规划任务…
            </>
          ) : (
            '暂无任务'
          )}
        </div>
      </section>
    )
  }

  // Group by role, ordered by the role list (unknown roles last).
  const order = (id: string) => {
    const i = roles.findIndex((r) => r.id === id)
    return i < 0 ? 999 : i
  }
  const groups = new Map<string, Task[]>()
  for (const t of tasks) groups.set(t.role, [...(groups.get(t.role) ?? []), t])
  const roleIds = [...groups.keys()].sort((a, b) => order(a) - order(b))

  const byId = new Map(tasks.map((t) => [t.id, t]))
  const active = tasks.filter((t) => !t.superseded)
  const done = active.filter((t) => t.status === 'completed').length

  const toggle = (id: string) =>
    setExpanded((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })

  return (
    <section className="board">
      <div className="board-heading">
        <strong>任务看板</strong>
        <span className="muted small">
          {done} / {active.length} 完成 · 点击任务筛选动态
        </span>
        <div className="progress">
          <div style={{ width: `${active.length ? (done / active.length) * 100 : 0}%` }} />
        </div>
      </div>
      {roleIds.map((rid) => {
        const role = roleOf(roles, rid)
        return (
          <div key={rid} className="role-group" style={{ ['--role' as string]: roleColor(roles, rid) }}>
            <div className="role-group-head">
              <span className="role-dot" />
              <strong>{role?.name ?? rid}</strong>
              {role?.title && <small>{role.title}</small>}
            </div>
            <div className="task-cards">
              {groups.get(rid)!.map((t) => {
                const open = expanded.has(t.id)
                return (
                  <div
                    key={t.id}
                    className={'task-card status-' + t.status + (t.superseded ? ' superseded' : '') + (selected === t.id ? ' selected' : '')}
                    onClick={() => onSelect(t.id)}
                    title="点击筛选该任务的动态"
                  >
                    <div className="task-card-head">
                      <button
                        className="icon-button tiny"
                        onClick={(e) => {
                          e.stopPropagation()
                          toggle(t.id)
                        }}
                        aria-label={open ? '收起' : '展开详情'}
                        title={open ? '收起' : '展开详情'}
                      >
                        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      </button>
                      <span className="task-title">{t.title}</span>
                      <span className={'status-chip ' + (TASK_TONE[t.status] ?? '')}>
                        {t.status === 'running' ? <LoaderCircle size={11} className="spin" /> : <i />}
                        {TASK_STATUS_LABEL[t.status] ?? t.status}
                      </span>
                      {t.superseded && <span className="status-chip" title="制作人已安排补救任务替代此任务"><i />已替代</span>}
                      {t.experience && <span className={'status-chip ' + (t.experience.passed ? 'good' : 'warn')}>{t.experience.passed ? '体验通过' : '体验待修复'}</span>}
                    </div>
                    {t.depends_on.length > 0 && (
                      <div className="task-deps">
                        <CornerDownRight size={12} />
                        依赖
                        {t.depends_on.map((d) => {
                          const dep = byId.get(d)
                          return (
                            <span
                              key={d}
                              className={'dep-chip ' + (TASK_TONE[dep?.status ?? ''] ?? '')}
                              title={dep ? TASK_STATUS_LABEL[dep.status] : d}
                            >
                              {dep?.title ?? d}
                            </span>
                          )
                        })}
                      </div>
                    )}
                    {open && (
                      <div className="task-detail" onClick={(e) => e.stopPropagation()}>
                        {t.instructions && (
                          <>
                            <span className="section-eyebrow">说明</span>
                            <p>{t.instructions}</p>
                          </>
                        )}
                        {t.result && (
                          <>
                            <span className="section-eyebrow">结果</span>
                            <p>{t.result}</p>
                          </>
                        )}
                        {t.error && <p className="job-error">{t.error}</p>}
                        <ExperienceDetails report={t.experience} attempts={t.playtests}/>
                        {t.diagnostics && <p className="muted small">执行 {t.steps ?? 0} 步 · 模型重试 {t.diagnostics.model_retries} 次 · 历史整理 {t.diagnostics.context_compactions} 次 · 超限恢复 {t.diagnostics.context_overflow_retries ?? 0} 次</p>}
                        {t.artifacts.length > 0 && (
                          <>
                            <span className="section-eyebrow">产出</span>
                            <ul className="artifact-list">
                              {t.artifacts.map((a) => (
                                <li key={a}>{a}</li>
                              ))}
                            </ul>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </section>
  )
}
