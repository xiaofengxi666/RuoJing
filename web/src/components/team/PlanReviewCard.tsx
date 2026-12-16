import { useEffect, useMemo, useState } from 'react'
import { Check, ClipboardList, LoaderCircle, PenLine, Target, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { roleName, useMeta } from '../../meta'
import type { PlanProposal, Run, TuningContract } from '../../types'
import { ruleSummary } from '../../acceptance'
import { expectedState, replayInput } from '../../tuning-impact'
import { buildBlueprintFromPlan } from '../../canvas-blueprint'
import BlueprintPreview from '../canvas/BlueprintPreview'
import { ComposerChip, type PlusEntry } from './ComposerPlusMenu'
import { ResourceLink } from '../shared/Resource'
import './plan-review.css'

const GOAL_KEY = 'ruojing.goalMode'

/** 「目标模式（追求目标）」偏好：与计划模式互斥，按浏览器记住。 */
export function useGoalModePreference(): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState(() => {
    try { return localStorage.getItem(GOAL_KEY) === '1' } catch { return false }
  })
  const update = (next: boolean) => {
    setValue(next)
    try {
      localStorage.setItem(GOAL_KEY, next ? '1' : '0')
    } catch { /* 存储受限时只在本页生效 */ }
  }
  return [value, update]
}

/** 「+」菜单里的计划/目标模式开关（互斥，仅专家团协作可用），以及输入框里对应的标签。 */
export function useRunModeMenu(teamMode: boolean, disabled?: boolean, tuningReview = false) {
  const [reviewPreference, setReviewPlan] = useState(false)
  const [goalPreference, setGoalMode] = useGoalModePreference()
  const reviewPlan = tuningReview || reviewPreference
  const goalMode = !tuningReview && goalPreference
  disabled = disabled || tuningReview
  const plan = (on: boolean) => { setReviewPlan(on); if (on) setGoalMode(false) }
  const goal = (on: boolean) => { setGoalMode(on); if (on) setReviewPlan(false) }
  const unavailable = teamMode ? undefined : '仅自动安排或专家团协作可用'
  const entries: PlusEntry[] = [
    { kind: 'toggle', id: 'plan', label: '计划模式', icon: ClipboardList, checked: teamMode && reviewPlan, disabled: disabled || !teamMode, onChange: plan,
      description: unavailable ?? '制作人拟好计划先给你确认，再开始制作' },
    { kind: 'toggle', id: 'goal', label: '目标模式', icon: Target, checked: teamMode && goalMode, disabled: disabled || !teamMode, onChange: goal,
      description: unavailable ?? '以目标为导向持续修复，直到验收全部达成' },
  ]
  const chips = teamMode && <>
    {reviewPlan && <ComposerChip icon={ClipboardList} label="计划" disabled={disabled} onRemove={() => plan(false)}/>}
    {goalMode && <ComposerChip icon={Target} label="目标" disabled={disabled} onRemove={() => goal(false)}/>}
  </>
  return { entries, chips, reviewPlan: teamMode && reviewPlan && !goalMode, goalMode: teamMode && goalMode }
}

type PlanReviewCardProps = {
  run: Run
  proposal: PlanProposal
  initialFeedback?: string
  onDecided: () => void
  onCancel: () => void
  cancelling: boolean
}

function FrozenScope({ contract }: { contract: TuningContract }) {
  const { roles } = useMeta()
  const p = contract.parameter
  const files = Object.entries(contract.owners)
  return <details className="tuning-scope">
    <summary>文件分工与接口 · {files.length} 个文件 · {contract.bindings.length} 处静态接口</summary>
    {files.map(([path, owner]) => <p key={path}>{roleName(roles, owner)} · <code>{path}</code></p>)}
    <p>{p.id} · 范围 {p.min} – {p.max} {p.unit} · 步长 {p.step}</p>
    {contract.bindings.map(([path, kind, name, fields], index) => <p key={index}>
      {kind === 'event' ? '事件' : kind === 'rule' ? '规则' : '监听'} · {name}
      {fields === null ? '（动态载荷待实测）' : fields.length > 0 && '（' + fields.map(f => f ?? '动态字段').join('、') + '）'}
      {' · '}{path}</p>)}
    <p><strong>批准时的执行顺序</strong></p>
    {contract.graph.map(task => <p key={task.id}>{task.tuning_gate ? '系统' : roleName(roles, task.role)} · {task.title}
      {task.depends_on.length > 0 && ' ← ' + task.depends_on.map(id => contract.graph.find(t => t.id === id)?.title ?? id).join('、')}</p>)}
    <small>契约 {contract.digest.slice(0, 12)} · 验收清单 {contract.acceptance_hash.slice(0, 12)}</small>
  </details>
}

export function TuningProgress({ run }: { run: Run }) {
  const { roles } = useMeta()
  const contract = run.tuning_contract
  if (!contract) return null
  const receipt = run.tuning_publication
  const rows = run.tuning_checks ?? []
  const latest = rows.at(-1)
  const current = latest && latest.task_id === run.tuning_gate_id ? latest : undefined
  const stopped = ['incomplete', 'failed', 'cancelled'].includes(run.status)
  const status = receipt ? receipt.sync === 'completed' ? '已发布并同步' : '已发布，待同步'
    : stopped ? '未发布' : current?.status === 'passed' ? '集成通过，等待验收'
    : current?.status === 'unverified' ? '集成未验证' : current ? '集成未通过' : latest ? '修复中，等待重新集成' : '等待集成'
  return <section className="plan-impact tuning-progress" aria-label="调参执行记录">
    <strong>{contract.parameter.name} {contract.parameter.value} → {contract.target} {contract.parameter.unit}</strong>
    <p role="status">{status} · {contract.baseline_count ? contract.baseline_count + ' 条必测路线' : '需实际输入试玩'}</p>
    {stopped && run.error && <p className="tuning-block">{run.error}</p>}
    <FrozenScope contract={contract} />
    {rows.map(row => <details key={row.task_id}>
      <summary>{row.round ? '修复 ' + row.round + ' 轮后' : '首次集成'} · {row.status === 'passed' ? '通过' : row.status === 'failed' ? '未通过' : '未验证'} · {row.changed.length} 个文件</summary>
      {row.issues.map((issue, i) => <p key={i}>{issue.owner === 'human' ? '需人工核对' : roleName(roles, issue.owner)} · {issue.detail}</p>)}
      {row.changed.length > 0 && <p>{row.changed.join('、')}</p>}
      {Object.entries(row.baseline_results ?? (row === current ? run.baseline_results : undefined) ?? {}).map(([id, result]) =>
        <p key={id}>{run.project_baselines?.find(item => item.id === id)?.scenario.name ?? id} · 回归
          {result.status === 'passed' ? '通过' : result.status === 'failed' ? '未通过' : '未验证'}
          {result.report_url && <> · <ResourceLink href={result.report_url} target="_blank" rel="noreferrer">查看原始报告</ResourceLink></>}</p>)}
      {row.manifest && <small>候选清单 {row.manifest.slice(0, 12)} · 工程 {row.revision?.slice(0, 12)}</small>}
    </details>)}
    {receipt && <small>正式版本 {receipt.version_id} · {receipt.revision.slice(0, 12)}</small>}
  </section>
}

/** 计划确认卡：展示制作人的计划与关键问题，批准后才开始制作。 */
export default function PlanReviewCard({ run, proposal, initialFeedback = '', onDecided, onCancel, cancelling }: PlanReviewCardProps) {
  const { roles } = useMeta()
  const skillNames = new Map([...(run.context?.skills ?? []), ...(run.context?.skill_catalog ?? [])]
    .map(skill => [skill.id, skill.name]))
  const recommended = useMemo(
    () => Object.fromEntries(proposal.questions.map((q) => [q.id, q.recommended])),
    [proposal],
  )
  const [answers, setAnswers] = useState<Record<string, number>>(recommended)
  const [feedback, setFeedback] = useState(initialFeedback)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')

  // 新一版计划到达时重置选择，保留尚未发送的意见。
  useEffect(() => { setAnswers(recommended); setError('') }, [recommended])
  useEffect(() => { if (initialFeedback) setFeedback(initialFeedback) }, [initialFeedback])

  const blueprint = useMemo(() => buildBlueprintFromPlan(run.prompt.slice(0, 24) || '当前方案', proposal), [run.prompt, proposal])
  const changed = proposal.questions.some((q) => answers[q.id] !== q.recommended)
  const revising = changed || !!feedback.trim()
  const canRevise = proposal.round < proposal.max_rounds
  const blocked = revising && !canRevise
  const impact = proposal.tuning_impact
  const contract = proposal.tuning_contract

  const decide = async () => {
    setSending(true)
    setError('')
    try {
      await api.decidePlan(run.id, { action: revising ? 'revise' : 'approve', feedback: feedback.trim(), answers,
        review_hash: proposal.review_hash })
      setFeedback('')
      onDecided()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setSending(false)
    }
  }

  return (
    <section className="plan-review" aria-labelledby={`plan-review-${run.id}`}>
      <header>
        <ClipboardList size={18} />
        <strong id={`plan-review-${run.id}`}>请确认制作计划</strong>
        <span className="plan-round">第 {proposal.round} 版{canRevise ? '' : ' · 已达修改上限'}</span>
      </header>
      <p className="plan-summary">{proposal.summary}</p>
      {impact && <section className="plan-impact">
        <strong>调参预查 · {impact.parameter.name} {impact.parameter.value} → {impact.proposed} {impact.parameter.unit}</strong>
        <p>拟改 1 份配表 · {impact.read_count} 处读取 · 关联 {impact.affected_count} / {impact.baseline_count} 条体验锁</p>
        {impact.checks.some(c => c.threshold_changed) && <b>跨过判定阈值，可能与体验锁冲突。批准计划会保留原有验收要求。</b>}
        <details><summary>核对读取位置和复测步骤 · {impact.warnings.length} 项待核对</summary>
          {impact.reads.map((r, index) => <p key={index}>{r.path}:{r.line}:{r.column}
            {r.comparison && ` · ${r.comparison.expression} · ${r.comparison.before ? '真' : '假'} → ${r.comparison.after ? '真' : '假'}`}
            {r.fields.length > 0 && ' · ' + r.fields.join('、')}</p>)}
          {impact.checks.map(c => <p key={c.baseline_id + ':' + c.step}>「{c.name}」第 {c.step} 步 · {replayInput(c)} · {expectedState(c)}</p>)}
          {impact.warnings.map(w => <p key={w}>{w}</p>)}
          <small>快照 {impact.snapshot.slice(0, 10)} · 画布关系 {impact.design_count} 条 · 关联决定 {impact.decision_count} 条</small>
          {(impact.reads.length < impact.read_count || impact.checks.length < impact.check_count) &&
            <p>仅展示前 12 处读取和前 12 个步骤，仍需复测全部适用路线。</p>}
        </details>
        {contract && <div className="tuning-freeze">
          <strong>批准后锁定 {contract.parameter.id} = {contract.target} {contract.parameter.unit}</strong>
          <p>仅按下列分工改动，其他参数保持不变。先在副本集成，{contract.baseline_count
            ? '再试玩并回归全部 ' + contract.baseline_count + ' 条体验锁。'
            : '再由体验官或 QA 实际输入试玩。'}未通过时保留正式版。</p>
          {contract.unavailable && <b>{contract.unavailable}，当前无法完成集成，请补齐后重做预查。</b>}
          <FrozenScope contract={contract} />
        </div>}
      </section>}
      <details className="plan-acceptance">
        <summary>蓝图预演 · 主循环与关键界面草图（生成代码前先对齐结构）</summary>
        <div style={{ marginTop: 10 }}>
          <BlueprintPreview compact blueprint={blueprint} />
        </div>
      </details>

      <ol className="plan-tasks">
        {proposal.tasks.map((task) => (
          <li key={task.id}>
            <span className="plan-role">{roleName(roles, task.role)}</span>
            <span className="plan-task-title">{task.title}</span>
            {!!task.skill_ids?.length && <small>技能 · {task.skill_ids.map(id => skillNames.get(id) ?? id).join('、')}</small>}
            {!!task.depends_on?.length && <small>在 {task.depends_on.map((id) => proposal.tasks.find((t) => t.id === id)?.title ?? id).join('、')} 之后</small>}
          </li>
        ))}
      </ol>
      <p className="plan-note">{contract ? '系统在各分工合流后校验契约。修复后须重新集成和验收。' : '系统还会自动安排体验打磨、试玩与最终 QA。'}</p>

      {proposal.acceptance && (
        <details className="plan-acceptance">
          <summary>验收清单 · {proposal.acceptance.criteria.length} 项</summary>
          <p>{proposal.acceptance.goal}</p>
          <ul>{proposal.acceptance.criteria.map((c) => <li key={c.id}>{c.description}
            {(c.path || c.expect) && <p>{c.required ? '必需' : '参考项'} · {ruleSummary(c)}</p>}</li>)}</ul>
        </details>
      )}

      {proposal.questions.map((q) => (
        <fieldset key={q.id} className="plan-question" disabled={sending}>
          <legend>{q.question}</legend>
          <div className="plan-options">
            {q.options.map((option, index) => (
              <label key={option} className={answers[q.id] === index ? 'selected' : ''}>
                <input type="radio" name={`${run.id}-${q.id}`} checked={answers[q.id] === index}
                  onChange={() => setAnswers((a) => ({ ...a, [q.id]: index }))} />
                <span>{option}</span>
                {index === q.recommended && <em>推荐</em>}
              </label>
            ))}
          </div>
          {q.reason && <small>{q.reason}</small>}
        </fieldset>
      ))}

      <label className="plan-feedback">
        <span><PenLine size={13} />修改意见（可选）</span>
        <textarea value={feedback} maxLength={2000} rows={2} disabled={sending || !canRevise}
          placeholder={canRevise ? '例如：不要 Boss 关，改成限时挑战；美术换成手绘风。' : '计划已修改多次，请批准当前计划或取消后重新描述需求。'}
          onChange={(e) => setFeedback(e.target.value)} />
      </label>

      {!!proposal.history.length && (
        <details className="plan-history">
          <summary>修改记录 · {proposal.history.length} 次</summary>
          {proposal.history.map((item) => <p key={item.round}><b>第 {item.round} 版</b>：{item.feedback}</p>)}
        </details>
      )}

      {error && <p role="alert" className="job-error">{error}</p>}
      <div className="plan-actions">
        <button type="button" className="secondary danger-hover" onClick={onCancel} disabled={sending || cancelling}>
          <X size={14} />{cancelling ? '正在取消…' : '取消'}
        </button>
        <button type="button" className="primary" onClick={() => void decide()} disabled={sending || blocked}>
          {sending ? <LoaderCircle size={15} className="spin" /> : revising ? <PenLine size={15} /> : <Check size={15} />}
          {revising ? '按意见重新规划' : '批准并开始制作'}
        </button>
      </div>
    </section>
  )
}
