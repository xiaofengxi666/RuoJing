import { useCallback, useEffect, useRef, useState } from 'react'
import { API_BASE, api, errMsg } from '../../api'
import type { FeedbackTarget, IterationDraft, IterationFeedback, Project } from '../../types'
import { DECISION_LABELS } from '../../iteration'
import { blankPlaytestDraft, draftKey, isPlaytestDraft, type PlaytestDraft } from '../../drafts'
import { useDraft } from '../../useDraft'
import { ValidationBriefSummary } from '../home/ValidationBriefEditor'
import './iteration.css'

type Form = PlaytestDraft

export default function IterationPanel({ project, revision, onDraft, readOnly = false, filterRevision, initiallyOpen = false, onCollapse }: {
  project: Project; revision?: string; onDraft?: (draft: IterationDraft) => void; readOnly?: boolean; filterRevision?: string; initiallyOpen?: boolean; onCollapse?: () => void
}) {
  const [items, setItems] = useState<IterationFeedback[]>([])
  const [currentRevision, setCurrentRevision] = useState('')
  const [target, setTarget] = useState<FeedbackTarget | null>()
  const [linked, setLinked] = useState('')
  const formDraft = useDraft(!readOnly && revision ? draftKey(API_BASE || window.location.origin, project.id, 'playtest', revision) : null,
    blankPlaytestDraft, isPlaytestDraft)
  const form = formDraft.value
  const setForm = formDraft.setValue
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const request = useRef<{ payload: string; id: string } | null>(null)
  const refresh = useCallback(async () => {
    const result = await api.iterations(project.id)
    setItems(result.items); setCurrentRevision(result.current_revision); setLoaded(true)
    setTarget(result.experience_goal); setLinked(''); setConfirmed(false)
  }, [project.id])
  useEffect(() => { let live = true
    api.iterations(project.id).then(result => { if (live) {
      setItems(result.items); setCurrentRevision(result.current_revision); setLoaded(true)
      setTarget(result.experience_goal); setLinked('')
    } })
      .catch(e => { if (live) setError(errMsg(e)) })
    return () => { live = false }
  }, [project.id, revision, filterRevision])
  useEffect(() => { setConfirmed(false); setLinked(''); request.current = null }, [revision])
  const update = <K extends keyof Form>(key: K, value: Form[K]) => { setForm(prev => ({ ...prev, [key]: value })); setNotice('') }
  const stale = !!revision && !!currentRevision && revision !== currentRevision
  const windgate = project.template_source?.id === 'tpl_00000000100d'
  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy || !confirmed || !revision || stale || !formDraft.ready) return
    const payload = { ...form, ...(target && linked === target.token ? { experience_goal_token: linked } : {}),
      reviewer: form.reviewer.trim(), observations: form.observations.trim(), reason: form.reason.trim(),
      highlights: form.highlights.trim(), next_change: form.decision === 'stop' ? '' : form.next_change.trim(), expected_revision: revision, confirmed: true as const }
    const serialized = JSON.stringify(payload)
    const submittedDraft = formDraft.capture()
    if (request.current?.payload !== serialized) request.current = { payload: serialized, id: crypto.randomUUID() }
    setBusy(true); setError(''); setNotice('')
    try {
      const saved = await api.addIteration(project.id, { ...payload, request_id: request.current.id })
      const stopped = saved.decision === 'stop' && saved.experience_goal_id
      setItems(prev => [saved, ...prev.filter(item => item.id !== saved.id).map(item =>
        stopped && item.experience_goal_id === stopped ? { ...item, stale: true } : item)])
      setNotice(saved.memory_warning || '反馈与决定已保存。生成草稿后仍可编辑，发送才开始制作。')
      if (formDraft.clearIfUnchanged(submittedDraft)) setForm({ ...blankPlaytestDraft(), reviewer: form.reviewer, player: form.player })
      if (stopped) setTarget(null)
      setLinked(''); setConfirmed(false); request.current = null
    } catch (e) { setError(errMsg(e)); void refresh().catch(() => {}) }
    finally { setBusy(false) }
  }
  const draft = async (id: string) => {
    if (busy) return
    setBusy(true); setError('')
    try { onDraft?.(await api.iterationDraft(project.id, id)) }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  const visibleItems = filterRevision ? items.filter(item => item.revision === filterRevision) : items
  return <details className="iteration-panel" open={readOnly || initiallyOpen}>
    <summary onClick={onCollapse ? event => { event.preventDefault(); onCollapse() } : undefined}>{readOnly ? '真人试玩与迭代决定' : '记录真人试玩与下一轮决定'}{loaded ? ' · ' + visibleItems.length + ' 条记录' : ''}</summary>
    <p>记录观察，再决定保留、调整或停止。反馈独立于工程与自动试玩验收，不会把未通过项改为通过。</p>
    {!readOnly && <>
      <ValidationBriefSummary stage={project.creation_stage} brief={project.validation_brief}/>
      {stale && <p role="alert">工程已变化，请点击试玩区“重新加载”，再次试玩后提交。</p>}
      {!revision && <p role="status">等待当前工程试玩准备完成。</p>}
      {revision && !formDraft.ready && <p role="status">正在恢复此版本的试玩草稿…</p>}
      {formDraft.warning && <p role="status" className="editor-notice">{formDraft.warning}</p>}
      <form onSubmit={save}>
        <fieldset className="iteration-fields" disabled={busy || !loaded || !revision || stale || !formDraft.ready}>
          <div className="iteration-grid">
            <label>记录人（自行填写）<input name="reviewer" required maxLength={80} value={form.reviewer} onChange={e => update('reviewer', e.target.value)} placeholder="姓名或昵称"/></label>
            <label>谁进行了试玩<select name="player" value={form.player} onChange={e => update('player', e.target.value as Form['player'])}><option value="self">我自己</option><option value="other">其他玩家，我记录观察</option></select></label>
            <label>玩家是否理解目标和操作<select name="understanding" value={form.understanding} onChange={e => update('understanding', e.target.value as Form['understanding'])}><option value="unknown">尚未判断</option><option value="yes">无需解释即可理解</option><option value="with_help">需要解释或帮助</option><option value="no">仍不理解</option></select></label>
            <label>是否主动重玩<select name="replay" value={form.replay} onChange={e => update('replay', e.target.value as Form['replay'])}><option value="unknown">未观察到</option><option value="yes">是</option><option value="no">否</option></select></label>
          </div>
          {windgate && <div className="iteration-first-play" id="windgate-first-play">
            <strong>首次试玩 · 第二次开闸前</strong>
            <p>问玩家「你觉得这次开闸后会发生什么？你是怎么判断的？」等玩家自己决定何时开闸。</p>
            <p>记下玩家原话、开闸时实际开启的风机、是否给过提示及其时机、开闸后看到的结果。玩家沉默或中途退出时，照实记录。</p>
          </div>}
          <label>观察到什么<textarea name="observations" rows={windgate ? 4 : 2} required minLength={2} maxLength={2000}
            aria-describedby={windgate ? 'windgate-first-play' : undefined} value={form.observations} onChange={e => update('observations', e.target.value)}
            placeholder={windgate ? '玩家原话\n实际部署\n给过的提示\n观察到的结果' : '卡住、失败或退出的具体位置，以及玩家的反应'}/></label>
          <label>值得保留的瞬间<textarea name="highlights" rows={2} maxLength={1000} value={form.highlights} onChange={e => update('highlights', e.target.value)}/></label>
          <label>本轮决定<select name="decision" value={form.decision} onChange={e => update('decision', e.target.value as Form['decision'])}>{Object.entries(DECISION_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          <label>决定的理由<textarea name="reason" required minLength={2} rows={2} maxLength={1000} value={form.reason} onChange={e => update('reason', e.target.value)}/></label>
          {form.decision !== 'stop' && <label>下一轮具体修改{form.decision === 'keep' ? '（可选）' : ''}<textarea name="next_change" required={form.decision === 'adjust'} minLength={2} rows={2} maxLength={1000} value={form.next_change} onChange={e => update('next_change', e.target.value)} placeholder="只写下一轮最值得验证的修改"/></label>}
          {target && <label className="iteration-confirm"><input name="experience_goal" type="checkbox"
            checked={linked === target.token} onChange={e => { setLinked(e.target.checked ? target.token : ''); setConfirmed(false) }}/>
            将本次决定关联到跨版本目标「{target.question}」{form.decision === 'stop' && '，停止跟踪此方向'}</label>}
          <label className="iteration-confirm"><input name="confirmed" type="checkbox" required checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>我确认以上来自对本次加载版本的真实试玩，决定由我作出。</label>
          <small>对应工程：{revision?.slice(0, 12)}。记录人由填写者声明；系统不推断玩家身份或趣味性。</small>
          <div className="iteration-actions"><button type="submit" className="primary" disabled={!confirmed}>{busy ? '保存中…' : '保存试玩反馈与决定'}</button></div>
        </fieldset>
      </form>
    </>}
    {error && <p className="job-error" role="alert">{error} <button className="text-button" disabled={busy} onClick={() => void refresh().then(() => setError('')).catch(e => setError(errMsg(e)))}>刷新记录</button></p>}
    {notice && <p role="status">{notice}</p>}
    <div className="iteration-records">{visibleItems.map(item => <details className="iteration-record" key={item.id}>
      <summary><strong>{DECISION_LABELS[item.decision]}</strong><span>{item.reviewer} · {new Date(item.created_at).toLocaleString()}</span><span>{item.stale && item.revision === currentRevision ? '原体验目标 · 已失效' : item.revision === currentRevision ? '当前工程版本' : '历史版本 · 需重新试玩'}</span></summary>
      {item.experience_goal_question && <p>关联目标「{item.experience_goal_question}」</p>}
      <p>来源：{item.id} · 工程 {item.revision.slice(0, 12)}</p>
      <p>试玩者：{item.player === 'self' ? '记录人自己' : '其他玩家'}；目标理解：{{ yes: '无需解释', with_help: '需要帮助', no: '仍不理解', unknown: '未判断' }[item.understanding]}；主动重玩：{{ yes: '是', no: '否', unknown: '未观察到' }[item.replay]}</p>
      <ValidationBriefSummary stage={item.creation_stage} brief={item.validation_brief}/>
      <p>观察：{item.observations}</p>{item.highlights && <p>值得保留：{item.highlights}</p>}<p>决定理由：{item.reason}</p>
      {item.next_change && <p>下一轮修改：{item.next_change}</p>}
      {onDraft && item.decision !== 'stop' && item.next_change.length >= 2 && <button type="button" className="secondary" disabled={busy || item.stale || item.revision !== currentRevision} onClick={() => void draft(item.id)}>生成下一轮任务草稿</button>}
    </details>)}{loaded && !visibleItems.length && <p className="muted">还没有真人试玩记录。</p>}</div>
  </details>
}
