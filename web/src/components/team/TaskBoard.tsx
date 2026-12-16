import { useState } from 'react'
import { Check, ChevronDown, Circle, CircleAlert, CircleDot, History, LoaderCircle, RotateCcw } from 'lucide-react'
import { TASK_STATUS_LABEL } from '../../feed'
import { taskProgress } from '../../progress'
import { subagentContextText, subagentReceiptText } from '../../subagent-evidence'
import { roleColor, roleOf, useMeta } from '../../meta'
import type { ExecutionPlan, Task, SteeringInput } from '../../types'
import ExperienceDetails from '../project/ExperienceDetails'
import { ResourceLink } from '../shared/Resource'
import TaskDiffPanel from './TaskDiffPanel'
import './execution-plan.css'

type Props = {
  runId?: string
  feedbackEnabled?: boolean
  decisions?: SteeringInput[]
  projectRevision?: string | null
  tasks: Task[]
  selected: string | null
  onSelect: (taskId: string) => void
  onOpenRunLog?: (taskId: string) => void
  planning: boolean
}

const TASK_TONE: Record<string, string> = { running: 'busy', waiting_for_user: 'warn', completed: 'good', incomplete: 'warn', failed: 'bad', cancelled: 'warn' }
const REVIEW_SOURCE_LABEL = { qa: '验收', experience: '试玩验收', peer_review: '源码互评' }
const REVIEW_DECISION_LABEL = { passed: '通过', failed: '未通过', unverified: '尚未验证', not_applicable: '不适用' }
const REVIEW_SEVERITY_LABEL: Record<string, string> = { minor: '轻微', major: '重要', blocker: '阻断', unrated: '未分级' }

const EXECUTION_STEP_STATUS = {
  pending: [Circle, '待办'], in_progress: [CircleDot, '进行中'], completed: [Check, '已完成'],
  blocked: [CircleAlert, '阻塞'], stale: [RotateCcw, '待复验'],
} as const

function ExecutionChecklist({ plan, projectRevision }: { plan: ExecutionPlan; projectRevision?: string | null }) {
  return <section className="execution-plan" aria-label="执行计划" onClick={event => event.stopPropagation()}>
    <strong>执行计划</strong>
    {plan.reason && <p className="muted small">{plan.reason}</p>}
    <ol>
      {plan.steps.map(step => {
        const stale = !!projectRevision && step.evidence.some(item => item.revision !== projectRevision)
        const status = stale && step.status === 'completed' ? 'stale' : step.status
        const [Icon, label] = EXECUTION_STEP_STATUS[status]
        return <li key={step.id} data-status={status}>
          <Icon aria-hidden="true" size={14}/>
          <div>
            <span>{step.title}</span>
            {step.evidence.length > 0 && <span className="execution-plan-evidence muted small">
              {step.evidence.map(item => {
                const report = typeof item.report_url === 'string' && /^\/files\/[\w-]+\/runtime\/playtests\/pt_[0-9a-f]{32}\/report\.json$/.test(item.report_url)
                return report
                  ? <ResourceLink key={item.ref} href={item.report_url + '?download=true'} title={item.revision}>{item.label}</ResourceLink>
                  : <span key={item.ref} title={item.revision}>{item.label}</span>
              })}
            </span>}
          </div>
          <small className="execution-plan-status">{label}</small>
        </li>
      })}
    </ol>
  </section>
}

export default function TaskBoard({ tasks, selected, onSelect, onOpenRunLog, planning, runId, feedbackEnabled = false, decisions, projectRevision }: Props) {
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

  const byId = new Map(tasks.map((t) => [t.id, t]))
  const { done, total } = taskProgress(tasks)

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
          {done} / {total} 完成 · 点击任务筛选动态
        </span>
        <div className="progress">
          <div style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
        </div>
      </div>
      {/* 按制作人规划的顺序平铺，每行标出负责的专家 */}
      <ol className="task-list">
        {tasks.map((t) => {
          const open = expanded.has(t.id)
          const role = roleOf(roles, t.role)
          const roleLabel = role?.name ?? t.role
          return (
            <li
              key={t.id}
              className={'task-card status-' + t.status + (t.superseded ? ' superseded' : '') + (selected === t.id ? ' selected' : '')}
              style={{ ['--role' as string]: roleColor(roles, t.role) }}
              onClick={() => onSelect(t.id)}
              title="点击筛选该任务的动态"
            >
              <div className="task-card-head">
                <span className="role-avatar small" aria-hidden="true">{roleLabel.slice(0, 1)}</span>
                <span className="task-main">
                  <span className="task-title">{t.title}</span>
                  <span className="task-sub">
                    <span className="task-role" title={role?.title}>{roleLabel}</span>
                    {t.depends_on.length > 0 && (
                      <span className="task-deps">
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
                      </span>
                    )}
                  </span>
                </span>
                <span className="task-chips">
                  {!!t.changes?.length && <span className="status-chip" title="该任务改动过的文件">{t.changes.length} 个文件</span>}
                  {!!t.subagents?.length && <span className="status-chip" title="展开查看子代理的进度和结果">{t.subagents.length} 个子代理</span>}
                  {t.experience && <span className={'status-chip ' + (t.experience.passed ? 'good' : 'warn')}>{t.experience.passed ? '体验通过' : '体验待修复'}</span>}
                  {t.peer_review_report && <span className={'status-chip ' + (t.peer_review_report.passed ? 'good' : 'warn')}>
                    {t.peer_review_report.not_applicable ? '无匹配复核产出' : t.peer_review_report.passed ? '互评通过' : '互评待修复'}
                  </span>}
                  {runId && onOpenRunLog && (
                    <button
                      type="button"
                      className="status-chip run-log-chip"
                      onClick={(e) => {
                        e.stopPropagation()
                        onOpenRunLog(t.id)
                      }}
                      title="打开本次运行的完整记录"
                    >
                      <History size={11} />
                      运行记录
                    </button>
                  )}
                  {t.superseded ? <span className="status-chip" title="后续任务已接替此项工作，展开可查看原始状态和记录"><i />已替代</span> : <span className={'status-chip ' + (TASK_TONE[t.status] ?? '')}>
                    {t.status === 'running' ? <LoaderCircle size={11} className="spin" /> : <i />}
                    {TASK_STATUS_LABEL[t.status] ?? t.status}
                  </span>}
                </span>
                <button
                  className={'icon-button tiny task-toggle' + (open ? ' open' : '')}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggle(t.id)
                  }}
                  aria-expanded={open}
                  aria-label={open ? '收起' : '展开详情'}
                  title={open ? '收起' : '展开详情'}
                >
                  <ChevronDown size={14} />
                </button>
              </div>
              {t.execution_plan && <ExecutionChecklist plan={t.execution_plan} projectRevision={projectRevision}/>}
              {open && (
                <div className="task-detail" onClick={(e) => e.stopPropagation()}>
                  {t.superseded && <p className="muted small">原任务状态 · {TASK_STATUS_LABEL[t.status] ?? t.status}</p>}
                  {!!t.owned_files?.length && <p className="muted small">负责文件 · {t.owned_files.join('、')}</p>}
                  {!!t.deferred_issues?.length && (
                    <p className="muted small">本轮聚焦修复，以下 {t.deferred_issues.length} 项留待下轮：{t.deferred_issues.join('；')}</p>
                  )}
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
                  {!!t.subagents?.length && <section aria-label="子代理任务">
                    <span className="section-eyebrow">只读子代理</span>
                    {t.subagents.map(child => {
                      const receipts = subagentReceiptText(child.receipt_verdict)
                      return <details key={child.id}>
                        <summary>{child.title} · {TASK_STATUS_LABEL[child.status]}</summary>
                        <p className="muted small">{subagentContextText(child)}</p>
                        <p>{child.instructions}</p>
                        {child.result && <p>{child.result}</p>}
                        {receipts && <p className="muted small">{receipts}</p>}
                        <p className="muted small">{child.steps} 步 · {(child.usage.prompt_tokens ?? 0) + (child.usage.completion_tokens ?? 0)} Tokens</p>
                      </details>
                    })}
                  </section>}
                  {!!t.review_results?.length && <section aria-label="统一评审结果">
                    <span className="section-eyebrow">评审与证据</span>
                    {t.review_results.map(review => {
                      const refs = [...new Map(review.evidence_refs.map(ref =>
                        [`${ref.path ?? ref.evidence_id ?? ref.kind}:${ref.revision ?? ''}`, ref])).values()]
                      return <div key={review.id}>
                        <span className={'status-chip ' + (review.decision === 'passed' ? 'good' : review.decision === 'failed' ? 'bad' : 'warn')}>
                          {REVIEW_SOURCE_LABEL[review.source]} · {REVIEW_DECISION_LABEL[review.decision]}
                        </span>
                        <p>{review.summary}</p>
                        {!!review.findings.length && <ul>{review.findings.map(finding =>
                          <li key={finding.id}>[{REVIEW_SEVERITY_LABEL[finding.severity] ?? finding.severity}] {finding.path}
                            {finding.line ? `:${finding.line}` : ''}：{finding.detail}</li>)}</ul>}
                        {!!refs.length && <p className="muted small">证据引用：{refs.map(ref =>
                          `${ref.path ?? ref.evidence_id ?? ref.kind}${ref.revision ? ` @ ${ref.revision.slice(0, 12)}` : ''}`).join('、')}</p>}
                      </div>
                    })}
                  </section>}
                  {t.peer_review_report && <section aria-label="专家交叉复核报告">
                    <span className="section-eyebrow">互评范围</span>
                    {t.peer_review_report.focus && <p>关注点：{t.peer_review_report.focus}</p>}
                    {!t.review_results?.some(review => review.source === 'peer_review') && <>
                      {t.peer_review_report.reason === 'no_matching_source_files'
                        ? <p>没有匹配的源码产出，未开展评审。</p>
                        : t.peer_review_report.summary && <p>{t.peer_review_report.summary}</p>}
                      {!!t.peer_review_report.issues?.length && <ul>{t.peer_review_report.issues.map((issue, index) =>
                        <li key={index}>[{REVIEW_SEVERITY_LABEL[issue.severity] ?? issue.severity}] {issue.path}
                          {issue.line ? `:${issue.line}` : ''}：{issue.detail}</li>)}</ul>}
                    </>}
                    {!!Object.keys(t.peer_review_report.files ?? {}).length && <p className="muted small">已核对源码：
                      {Object.entries(t.peer_review_report.files ?? {}).map(([path, revision]) => `${path} @ ${revision.slice(0, 12)}`).join('、')}。
                      互评不能替代实际运行与试玩。</p>}
                    {t.peer_review_report.limitations?.map((item, index) => <p key={index} className="muted small">未验证：{item}</p>)}
                  </section>}
                  <ExperienceDetails report={t.experience} attempts={t.playtests} comparisons={t.strategy_comparisons} runId={runId}
                    feedbackEnabled={feedbackEnabled} decisions={decisions}
                    earlier={tasks.slice(0, tasks.indexOf(t)).flatMap(item => item.experience?.evidence ?? [])}/>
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
                  {!!t.changes?.length && (
                    <>
                      <span className="section-eyebrow">文件变更</span>
                      <ul className="artifact-list change-list">
                        {t.changes.map((change) => (
                          <li key={change.path} className={change.deleted ? 'change-deleted' : ''}>
                            <span>{change.deleted ? 'D' : 'M'} {change.path}</span>
                            {change.edits > 1 && <span className="muted"> · {change.edits} 次</span>}
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  {runId && <TaskDiffPanel key={`${runId}:${t.id}`} runId={runId} taskId={t.id}/>}
                </div>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
