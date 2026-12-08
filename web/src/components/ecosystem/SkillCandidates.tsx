import { useCallback, useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Project, SkillCandidate, SkillEvaluationReport } from '../../types'
import SkillEvaluationDetails from './SkillEvaluationDetails'

const labels: Record<SkillCandidate['status'], string> = { draft: '待评测', evaluating: '评测中', interrupted: '评测已中断', failed: '评测失败', evaluated: '评测结束', published: '已人工发布' }

export default function SkillCandidates({ project, revision, onPublished }: { project: Project; revision: number; onPublished: () => void }) {
  const [items, setItems] = useState<SkillCandidate[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [report, setReport] = useState<SkillEvaluationReport | null>(null)
  const [limits, setLimits] = useState({ repeat: 1, max_requests: 12, max_run_tokens: 80000, timeout: 180 })
  const refresh = useCallback(async () => { setItems(await api.skillCandidates(project.id)) }, [project.id])
  useEffect(() => {
    let alive = true
    const load = () => api.skillCandidates(project.id).then(rows => { if (alive) setItems(rows) }).catch(e => { if (alive) setError(errMsg(e)) })
    void load()
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') void load() }, 5000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [project.id, revision])
  const act = async (action: () => Promise<unknown>) => {
    setBusy(true); setError('')
    try { await action(); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  if (!items.length && !error) return null
  const running = items.some(item => item.status === 'evaluating')
  const supported = project.engine === 'web' || project.engine === 'godot'
  const scope = items[0]?.evaluation_scope
  const validLimits = Number.isInteger(limits.repeat) && limits.repeat >= 1 && limits.repeat <= 3
    && Number.isInteger(limits.max_requests) && limits.max_requests >= 2 && limits.max_requests <= 40
    && Number.isInteger(limits.max_run_tokens) && limits.max_run_tokens >= 10000 && limits.max_run_tokens <= 1000000
    && Number.isInteger(limits.timeout) && limits.timeout >= 30 && limits.timeout <= 600
  return <section className="workspace-card" aria-label="技能候选与评测">
    <h3>候选技能与发布</h3>
    {scope && <p className="muted">{`基线和候选分别在独立的 ${project.engine === 'godot' ? 'Godot' : 'Web'} 工程上完成 ${scope.development.length} 道开发题和 ${scope.holdout.length} 道留出题。通过后可确认发布。`}</p>}
    {!supported && <p className="muted">当前可为 Web 和 Godot 项目执行独立评测。</p>}
    <div className="workspace-form">
      <label>每组重复次数<input type="number" min={1} max={3} value={limits.repeat} onChange={e => setLimits({ ...limits, repeat: Number(e.target.value) })}/></label>
      <label>每次任务请求上限<input type="number" min={2} max={40} value={limits.max_requests} onChange={e => setLimits({ ...limits, max_requests: Number(e.target.value) })}/></label>
      <label>每次任务 Token 上限<input type="number" min={10000} max={1000000} value={limits.max_run_tokens} onChange={e => setLimits({ ...limits, max_run_tokens: Number(e.target.value) })}/></label>
      <label>每次任务时限（秒）<input type="number" min={30} max={600} value={limits.timeout} onChange={e => setLimits({ ...limits, timeout: Number(e.target.value) })}/></label>
    </div>
    {scope && <p>开始评测将调用已配置的模型，最多 {2 * (scope.development.length + scope.holdout.length) * limits.repeat * limits.max_requests} 次请求。Token 为估算准入上限，实际费用按服务商计费。</p>}
    {error && <p role="alert" className="workspace-error">{error}</p>}
    <div className="workspace-items">{items.map(item => <article key={item.id}>
      <strong>{item.skill.name} · {labels[item.status]}</strong>
      {item.gate?.delivery_effect && <p><strong>预算内完整交付 · {item.gate.delivery_effect.verdict}</strong></p>}
      <p>{item.baseline ? `对照现有 v${item.baseline.version}` : '对照未安装此技能'} · {item.id}</p>
      <details><summary>查看候选方法</summary><pre style={{ whiteSpace: 'pre-wrap' }}>{item.skill.instructions}</pre></details>
      {item.source_evidence && <details><summary>历史失败来源 · {item.source_evidence.run_count} 次运行</summary>
        <p>这些观察用于提出方法，不等于根因已确认；有效性以实际评测为准。</p>
        {item.source_evidence.evidence.map((fact, index) => <p key={`${fact.run_id}-${index}`} style={{ overflowWrap: 'anywhere' }}>{fact.run_id} / {fact.task_id || '运行'}：{fact.detail}</p>)}
      </details>}
      {item.gate && <p>{item.gate.eligible ? '达到发布门槛；这不代表在其他任务上有效。' : item.gate.reasons.join('；')}</p>}
      {item.gate?.metrics && <div className="workspace-usage-table"><table><thead><tr><th>组别</th><th>任务通过</th><th>模型请求</th><th>Token</th></tr></thead><tbody>
        {Object.entries(item.gate.metrics).map(([arm, row]) => <tr key={arm}><td>{arm === 'baseline' ? '基线' : '候选'}</td><td>{row.successes}/{row.attempts}</td><td>{row.model_requests ?? '未知'}</td><td>{row.total_tokens ?? '未知'}</td></tr>)}
      </tbody></table></div>}
      <div className="workspace-actions">
        {item.can_resume && <button disabled={busy || running || !supported} title="沿用本轮的模型和额度，校验并跳过已完成题组" onClick={() => void act(() => api.resumeSkillCandidate(project.id, item))}>继续本轮</button>}
        {item.status !== 'published' && <button disabled={busy || running || !validLimits || !supported} onClick={() => void act(() => api.evaluateSkillCandidate(project.id, item, limits))}>开始真实 A/B</button>}
        {!!item.evaluations.length && <button disabled={busy} onClick={() => void act(async () => { setReport(await api.skillCandidateReport(project.id, item.id)) })}>查看评测报告</button>}
        {item.status === 'evaluated' && <button disabled={busy || !item.gate?.eligible} onClick={() => void act(async () => { await api.publishSkillCandidate(project.id, item); onPublished() })}>确认发布到本项目</button>}
      </div>
    </article>)}</div>
    {report && <SkillEvaluationDetails report={report}/>}
  </section>
}
