import { useEffect, useRef, useState } from 'react'
import { Check, ChevronDown, CircleDashed, Flag, RefreshCw, TriangleAlert } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { ExperienceProgress } from '../../types'
import { DECISION_LABELS } from '../../iteration'
import { goalDraft, goalSnapshot, retireGoalCopy, selectedLocks, type CopiedGoal } from '../../experience-goal'
import './experience-goal.css'

type Props = {
  pid: string; revision: string; signalKey: string; disabled: boolean; canPlay: boolean
  question: string; draft: string; onUse: (text: string) => void; onRecord: () => void; onFeedback: () => void
}

const statuses = {
  empty: '尚未设置', pending: '待复测', review: '待真人确认', adjust: '需要调整', stopped: '已停止', confirmed: '本版已确认',
}
const checks = {
  pending: '待复测', stale: '旧版', changed: '需重选', passed: '已通过', failed: '未通过', unverified: '待核实',
}
type Action = 'save' | 'archive' | 'replay' | 'use'

export default function ExperienceGoalPanel({ pid, revision, signalKey, disabled, canPlay, question, draft, onUse,
  onRecord, onFeedback }: Props) {
  const [progress, setProgress] = useState<ExperienceProgress>()
  const [loading, setLoading] = useState(true)
  const [action, setAction] = useState<Action>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)
  const [expanded, setExpanded] = useState(false)
  const [editSnapshot, setEditSnapshot] = useState('')
  const editing = !!editSnapshot
  const conflict = editing && editSnapshot !== progress?.snapshot
  const copy = useRef<CopiedGoal | undefined>(undefined)
  const [archiving, setArchiving] = useState(false)
  const [text, setText] = useState('')
  const [ids, setIds] = useState<string[]>([])
  const current = useRef<AbortController | null>(null)
  const draftRef = useRef(draft)
  draftRef.current = draft

  useEffect(() => {
    if (disabled) return
    const request = new AbortController()
    current.current = request
    setLoading(true); setAction(undefined); setError(''); setNotice(''); setArchiving(false)
    void api.goalProgress(pid, request.signal).then(data => {
      if (!request.signal.aborted) setProgress(data)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
      .finally(() => { if (!request.signal.aborted) setLoading(false) })
    return () => current.current?.abort()
  }, [pid, signalKey, revision, disabled, reload])

  useEffect(() => {
    if (!progress || !copy.current) return
    const revised = retireGoalCopy(copy.current, progress, draft)
    if (revised !== draft) onUse(revised)
    if (draft !== copy.current.after || revised !== draft) copy.current = undefined
  }, [draft, progress, onUse])

  const goal = progress?.goal
  const changed = progress && progress.revision !== revision
  const busy = disabled || loading || !!action || !!changed || !progress
  const passed = progress?.checks.filter(row => row.status === 'passed').length ?? 0
  const replaced = progress?.checks.some(row => row.status === 'changed')
  const stopped = progress?.status === 'stopped'

  function edit() {
    if (!progress) return
    setError(''); setNotice(''); setArchiving(false); setExpanded(true)
    setText(goal?.question ?? question ?? '')
    setIds(selectedLocks(progress))
    setEditSnapshot(progress.snapshot)
  }

  async function perform(command: Action) {
    if (busy || !progress || (command === 'save' && conflict)) return
    current.current?.abort()
    const request = new AbortController()
    current.current = request
    setAction(command); setError(''); setNotice('')
    try {
      const stamp = goalSnapshot(progress)
      const result = command === 'save'
        ? await api.updateGoal(pid, { ...stamp, question: text.trim(), baseline_ids: ids }, request.signal)
        : command === 'use'
          ? await api.goalProgress(pid, request.signal)
          : await api.goalAction(pid, command, stamp, request.signal)
      if (request.signal.aborted) return
      setProgress(result); setEditSnapshot(''); setArchiving(false)
      if (command === 'use') {
        if (result.snapshot !== progress.snapshot || draftRef.current !== draft) {
          setError('目标、反馈或本轮文字有变化，请核对后再带入。')
          return
        }
        const merged = goalDraft(result, draft)
        if (!merged) {
          setError('目标已停止或本轮文字不足以容纳目标，请核对目标并缩短文字。')
          return
        }
        if (result.goal && merged !== draft) copy.current = { id: result.goal.id, before: draft, after: merged }
        onUse(merged)
        setNotice('已写入下方「本轮目标与约束」，可以继续编辑。')
      } else {
        setNotice(command === 'archive' ? '已结束跟踪，保留历史记录。'
          : command === 'save' ? '体验目标已保存。' : '已核对本版复测记录。')
      }
    } catch (reason) {
      if (!request.signal.aborted) setError(errMsg(reason))
    } finally {
      if (!request.signal.aborted) setAction(undefined)
    }
  }

  return <section className="experience-goal" aria-label="跨版本体验目标">
    <div className="goal-line">
      <button className="goal-toggle" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <Flag size={15}/><strong>跨版本体验目标</strong>
        <span>{loading ? '核对中…' : changed ? '请刷新概览' : !progress ? '暂不可用' : statuses[progress.status]}</span>
        {goal && !expanded && !loading && !changed && <span className="goal-title">{goal.question}</span>}
        <ChevronDown size={15}/>
      </button>
      {!goal && !editing && <button className="text-button" type="button" onClick={edit} disabled={busy}>设置目标</button>}
    </div>
    {error && <p role="alert">{error} <button type="button" className="text-button" disabled={disabled || !!action}
      onClick={() => setReload(v => v + 1)}>重新核对</button></p>}
    {expanded && progress && !changed && !loading && <div className="goal-detail">
      {editing ? <form onSubmit={e => { e.preventDefault(); void perform('save') }}>
        <fieldset disabled={busy}>
          <label className="goal-field">希望在每个版本验证什么
            <textarea required minLength={2} maxLength={600} rows={2} value={text} onChange={e => setText(e.target.value)}
              placeholder="例如，第一次玩的用户能否自己发现投递目标，并在失败后立即重试？"/>
          </label>
          <div className="goal-actions">
            {question && question !== text && <button type="button" className="text-button" onClick={() => setText(question)}>采用本轮验证问题</button>}
            {!!draft.trim() && draft.trim().length <= 600 && draft.trim() !== text &&
              <button type="button" className="text-button" onClick={() => setText(draft.trim())}>采用本轮目标</button>}
          </div>
          {conflict && <div role="alert">工程、目标、反馈或体验锁已更新。已保留你输入的文字，请核对后重新选择体验锁。
            {goal && <p>当前保存的问题为「{goal.question}」</p>}
            <button type="button" className="text-button" onClick={() => {
              setIds([]); setEditSnapshot(progress.snapshot)
            }}>按最新记录重新选择</button>
          </div>}
          <strong>关联体验锁 <small>选填，最多 6 条</small></strong>
          <div className="goal-locks">{progress.options.map(lock => <label key={lock.id}>
            <input type="checkbox" checked={ids.includes(lock.id)} disabled={conflict || (!ids.includes(lock.id) && ids.length >= 6)}
              onChange={e => setIds(e.target.checked ? [...ids, lock.id] : ids.filter(id => id !== lock.id))}/>
            <span>{lock.name}</span><small>{lock.device === 'mobile' ? '手机' : '桌面'} · 第 {lock.revision} 版</small>
          </label>)}</div>
          {!progress.options.length && <p>还没有体验锁。可先跟踪真人反馈，稍后从试玩中录制并锁定操作。</p>}
          {goal && <p>更换问题或体验锁将结束原目标，原有结果保留为历史记录。请重新确认被替换的体验锁。</p>}
          <div className="goal-actions">
            <button type="submit" className="primary small" disabled={conflict || text.trim().length < 2}>{action === 'save' ? '保存中…' : '保存体验目标'}</button>
            <button type="button" className="text-button" onClick={() => setEditSnapshot('')}>取消</button>
          </div>
        </fieldset>
      </form> : goal ? <>
        <p className="goal-full">{goal.question}</p>
        <div className="goal-results">
          <div><strong>{goal.locks.length ? '体验锁 · ' + passed + ' / ' + goal.locks.length + ' 通过' : '仅跟踪真人反馈'}</strong>
            {goal.locks.map(lock => {
              const row = progress.checks.find(c => c.id === lock.id)
              if (!row) return null
              const Icon = row.status === 'passed' ? Check : row.status === 'failed' ? TriangleAlert : CircleDashed
              return <div className="goal-check" key={lock.id} data-status={row.status}>
                <Icon size={15}/><div><strong>{lock.device === 'mobile' ? '手机' : '桌面'} · {lock.name}</strong>
                  <p>{(row.status === 'failed' || row.status === 'unverified') && <>{checks[row.status]}{row.first_failure != null &&
                    ' · 首次失败在第 ' + (row.first_failure + 1) + ' 步'}　</>}{row.detail || checks[row.status]}</p>
                </div>
              </div>
            })}
          </div>
          <div><strong>真人试玩</strong>
            {progress.human ? <p>{DECISION_LABELS[progress.human.decision]} · {progress.human.reason}</p>
              : <p>本版还没有关联目标的真人反馈。试玩后勾选关联，再记录决定。</p>}
            <small>工程 {revision.slice(0, 10)}　自动检查只验证操作与断言。</small>
          </div>
        </div>
        {archiving ? <div className="goal-actions">
          <span>结束后会保留记录，不会删除体验锁。</span>
          <button type="button" className="secondary small" disabled={busy} onClick={() => void perform('archive')}>确认结束</button>
          <button type="button" className="text-button" disabled={busy} onClick={() => setArchiving(false)}>取消</button>
        </div> : <div className="goal-actions">
          {!stopped && !!goal.locks.length && <button type="button" className="secondary small" disabled={busy || replaced || !canPlay}
            onClick={() => void perform('replay')}><RefreshCw size={13}/>{action === 'replay' ? '正在复测…' : '复测所选体验锁'}</button>}
          {!stopped && canPlay && <button type="button" className="text-button" disabled={busy} onClick={onFeedback}>记录真人试玩</button>}
          {!stopped && !goal.locks.length && canPlay && <button type="button" className="text-button" disabled={busy} onClick={onRecord}>录制体验锁</button>}
          {!stopped && <button type="button" className="text-button" disabled={busy} onClick={() => void perform('use')}>带入本轮目标</button>}
          <button type="button" className="text-button" disabled={busy} onClick={edit}>{stopped ? '设置新目标' : '编辑目标'}</button>
          <button type="button" className="text-button" disabled={busy} onClick={() => setArchiving(true)}>结束跟踪</button>
        </div>}
      </> : <p>从本轮验证问题或自定义问题开始，改版后复测同一组体验锁。真人决定由你单独关联。</p>}
      {notice && <p role="status">{notice}</p>}
      {!editing && progress.history.length > 0 && <details>
        <summary>最近结束的目标</summary>
        {progress.history.map(item => <p key={item.id}>{new Date(item.ended_at).toLocaleDateString()} · {item.question}</p>)}
      </details>}
    </div>}
  </section>
}
