import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { useEvents, type Subscribe } from '../../events'
import type { FailureComparison, FailurePattern, FailurePatternsReport, Project, SkillEvaluationReport } from '../../types'
import SkillEvaluationDetails from './SkillEvaluationDetails'

export default function FailurePatterns({ project, revision, subscribe, onCreated }: {
  project: Project; revision: number; subscribe: Subscribe; onCreated: () => void
}) {
  const [report, setReport] = useState<FailurePatternsReport | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [evaluation, setEvaluation] = useState<{ project: string; pattern: string; report: SkillEvaluationReport } | null>(null)
  const alive = useRef(true)
  const sequence = useRef(0)
  useEffect(() => { alive.current = true; return () => { alive.current = false; sequence.current++ } }, [])
  const refresh = useCallback(async () => {
    const current = ++sequence.current
    setLoading(true)
    try {
      const result = await api.failurePatterns(project.id)
      if (alive.current && current === sequence.current) { setReport(result); setError('') }
    } catch (e) { if (alive.current && current === sequence.current) setError(errMsg(e)) }
    finally { if (alive.current && current === sequence.current) setLoading(false) }
  }, [project.id])
  useEffect(() => { void refresh() }, [refresh, revision])
  useEvents(subscribe, event => {
    if (event.type === 'connection.restored' || (event.type === 'run.status' && ['completed', 'failed', 'incomplete'].includes(event.data.status))) void refresh()
  })
  const create = async (pattern: FailurePattern) => {
    setBusy(pattern.id); setError(''); setNotice('')
    try {
      const candidate = await api.failureCandidate(project.id, pattern)
      if (alive.current) { setNotice(`已准备候选「${candidate.skill.name}」，请在下方查看方法与评测。`); onCreated() }
    } catch (e) { if (alive.current) setError(errMsg(e)) }
    finally { if (alive.current) setBusy(null) }
  }
  const readComparison = async (pattern: FailurePattern, entry: FailureComparison) => {
    setBusy(entry.evaluation_id); setError('')
    try {
      const detail = await api.skillCandidateReport(project.id, entry.candidate_id, entry.evaluation_id)
      if (alive.current) setEvaluation({ project: project.id, pattern: pattern.id, report: detail })
    } catch (e) { if (alive.current) setError(errMsg(e)) }
    finally { if (alive.current) setBusy(null) }
  }
  return <section className="workspace-card" aria-label="失败经验与改进候选">
    <div className="panel-toolbar"><h3>失败经验与改进候选</h3><span className="grow"/>
      <button disabled={loading || busy !== null} onClick={() => void refresh()}>{loading ? '读取中…' : '刷新记录'}</button></div>
    <p className="muted">从本项目最近 100 次已结束的运行中归纳问题。创建候选不调用模型，也不会立即用于制作；方法需经过评测和人工发布。</p>
    {error && <p role="alert" className="workspace-error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {report && !report.patterns.length && <p className="muted">已检查 {report.scanned_runs} 次运行，暂无可归纳的失败记录。</p>}
    {!!report?.omitted_runs && <p className="muted">另有 {report.omitted_runs} 次较早运行未纳入本次归纳。</p>}
    <div className="workspace-items">{report?.patterns.map(pattern => <article key={pattern.id}>
      <strong>{pattern.title} · {pattern.role || '未指定专家'}</strong>
      <p>{pattern.run_count} 次运行中记录 {pattern.occurrences} 条观察。相同类型不代表根因相同，也不代表问题尚未修复。</p>
      <details><summary>查看来源证据</summary>{pattern.evidence.map((fact, index) => <div key={`${fact.run_id}-${fact.task_id}-${index}`}>
        <p><code>{fact.run_id}</code> / {fact.task_id || '运行'} · {fact.source} · 运行状态 {fact.run_status}</p>
        <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{fact.detail}</p>
      </div>)}{!!pattern.evidence_omitted && <p>另有 {pattern.evidence_omitted} 条同类观察，完整记录仍在原运行中。</p>}</details>
      {!!pattern.comparisons?.length && <details><summary>已做过的对照（{pattern.comparisons.length}）</summary>
        {pattern.comparisons.map(entry => <p key={entry.evaluation_id}><button disabled={busy !== null}
          onClick={() => void readComparison(pattern, entry)}>{entry.candidate_name} · {entry.verdict ?? '查看报告'} · {entry.evaluation_id}</button></p>)}
        {evaluation?.project === project.id && evaluation.pattern === pattern.id && <SkillEvaluationDetails report={evaluation.report}/>}
      </details>}
      {pattern.draft ? <details><summary>查看建议方法</summary><p style={{ whiteSpace: 'pre-wrap' }}>{pattern.draft.instructions}</p></details>
        : <p className="muted">先检查相关配置或执行原因，此类问题暂不自动生成技能候选。</p>}
      <button disabled={busy !== null || !pattern.draft} onClick={() => void create(pattern)}>
        {busy === pattern.id ? '创建中…' : '创建待评测候选'}
      </button>
    </article>)}</div>
    {!!report?.omitted_patterns && <p className="muted">另有 {report.omitted_patterns} 类问题未在当前列表展示。</p>}
  </section>
}
