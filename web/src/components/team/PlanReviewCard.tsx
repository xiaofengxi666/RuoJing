import { useEffect, useMemo, useState } from 'react'
import { Check, ClipboardList, LoaderCircle, PenLine, Target, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { roleName, useMeta } from '../../meta'
import type { PlanProposal, Run } from '../../types'
import { ruleSummary } from '../../acceptance'
import { buildBlueprintFromPlan } from '../../canvas-blueprint'
import BlueprintPreview from '../canvas/BlueprintPreview'
import { ComposerChip, type PlusEntry } from './ComposerPlusMenu'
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
export function useRunModeMenu(teamMode: boolean, disabled?: boolean) {
  const [reviewPlan, setReviewPlan] = useState(false)
  const [goalMode, setGoalMode] = useGoalModePreference()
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

  const decide = async () => {
    setSending(true)
    setError('')
    try {
      await api.decidePlan(run.id, { action: revising ? 'revise' : 'approve', feedback: feedback.trim(), answers })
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
      <p className="plan-note">系统还会自动安排体验打磨、试玩与最终 QA。</p>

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
