import { useCallback, useEffect, useRef, useState } from 'react'
import { History, RefreshCw, RotateCcw } from 'lucide-react'
import { api, errMsg } from '../api'
import { useEvents, type Subscribe } from '../events'
import type { Project, ProjectMemory, ProjectVersion, VersionDetail } from '../types'
import ExperienceDetails from './ExperienceDetails'
import AcceptanceDetails from './AcceptanceDetails'
import './history.css'

const kinds: Record<string, string> = { run_start: '运行前', run_end: '本轮产出', before_restore: '恢复前备份', restore: '恢复记录', example: '示例初始版本', canvas: '画布同步' }
const memoryKinds = { decision: '设计决定', rejected: '否定方案', failure: '历史问题', correction: '用户修正' }

export default function HistoryPanel({ project, subscribe, onRestored }: {
  project: Project; subscribe: Subscribe; onRestored: () => void
}) {
  const [versions, setVersions] = useState<ProjectVersion[]>([])
  const [memories, setMemories] = useState<ProjectMemory[]>([])
  const [memoryEnabled, setMemoryEnabled] = useState(true)
  const [revision, setRevision] = useState('')
  const [detail, setDetail] = useState<VersionDetail | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const selection = useRef(0)
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; selection.current++ } }, [])

  const refresh = useCallback(async () => {
    try {
      const [result, memory] = await Promise.all([api.versions(project.id), api.projectMemories(project.id)])
      if (!mounted.current) return
      setVersions(result.versions); setRevision(result.current_revision); setError('')
      setMemories(memory.items); setMemoryEnabled(memory.enabled)
    } catch (e) { if (mounted.current) setError(errMsg(e)) }
  }, [project.id])
  useEffect(() => { refresh() }, [refresh])
  useEvents(subscribe, ev => {
    if (['project.version', 'project.memory', 'project.restored', 'connection.restored', 'file.updated'].includes(ev.type)) {
      setConfirming(false); refresh()
    }
  })
  const view = async (id: string) => {
    const request = ++selection.current
    setLoading(true); setConfirming(false); setError(''); setDetail(null)
    try {
      const result = await api.version(project.id, id)
      if (request === selection.current) setDetail(result)
    } catch (e) { if (request === selection.current) setError(errMsg(e)) }
    finally { if (request === selection.current) setLoading(false) }
  }
  const restore = async () => {
    if (!detail || busy) return
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.restoreVersion(project.id, detail.id, revision)
      setNotice('已恢复工程，原状态已自动备份。可在恢复记录中查看差异。')
      setConfirming(false); await refresh(); await view(result.version.id); onRestored()
    } catch (e) { setError(errMsg(e)); setConfirming(false) }
    finally { setBusy(false) }
  }
  const toggleMemory = async (item: ProjectMemory) => {
    setBusy(true)
    try { await api.toggleProjectMemory(project.id, item.id, !item.enabled); await refresh() }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }

  return <section className="history-panel" aria-label="工程版本历史">
    <div className="panel-toolbar"><History size={18}/><strong>工程版本历史</strong><span className="grow"/>
      <button onClick={refresh} disabled={busy}><RefreshCw size={14}/>刷新版本</button></div>
    <p className="muted">每轮保存运行前后的工程，关联当轮验收与试玩记录。恢复前会自动备份当前状态。</p>
    {project.history_error && <p className="history-error" role="alert">上次恢复尚未完成：{project.history_error}</p>}
    {error && <p className="history-error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <details className="project-memories"><summary>项目记忆 · {memories.filter(m => m.enabled).length} 条启用{!memoryEnabled ? ' · 全局记忆已关闭' : ''}</summary>
      <p className="muted">自动保留设计决定、用户修正、否定方案与失败经验，后续任务按需引用。可以停用过时内容；已开始的运行保留当时引用的记录。</p>
      {!memories.length && <p className="muted">暂无项目记忆。专家记录决定或遇到问题后，会在本轮结束时沉淀。</p>}
      {[...memories].reverse().map(item => <article key={item.id} className="project-memory">
        <strong>{memoryKinds[item.kind]}{!item.enabled ? ' · 已停用' : ''}</strong><p>{item.text}</p>
        <small>{new Date(item.created_at).toLocaleString()} · 来源 {item.run_id}{item.task_id ? ` / ${item.task_id}` : ''}</small>
        <div>{item.version_id && <button className="text-button" disabled={busy} onClick={() => view(item.version_id!)}>查看来源版本</button>}
          <button className="text-button" disabled={busy} onClick={() => toggleMemory(item)}>{item.enabled ? '停用这条记忆' : '启用这条记忆'}</button></div>
      </article>)}
    </details>
    <div className="history-layout">
      <div className="version-list" aria-label="版本列表">
        {!versions.length && <p className="muted">暂无快照。下一轮运行时将自动开始记录。</p>}
        {versions.map(v => <button key={v.id} className={'version-card' + (detail?.id === v.id ? ' selected' : '')}
          disabled={busy} onClick={() => view(v.id)} aria-pressed={detail?.id === v.id}>
          <span><b>{kinds[v.kind] ?? v.kind}</b><small>{v.accepted ? '已验收' : '未验收'}{v.revision === revision ? ' · 当前内容' : ''}</small></span>
          <strong>{v.label}</strong><small>{new Date(v.created_at).toLocaleString()} · {v.file_count} 个文件</small>
          <span className="version-link">{v.kind === 'run_end' ? '查看本轮改动' : '查看快照差异'}</span>
        </button>)}
      </div>
      <div className="version-detail" aria-live="polite">
        {loading ? <p>正在读取差异…</p> : !detail ? <p className="muted">选择一个版本，查看工程改动与验收证据。</p> : <>
          <h3>{detail.label}</h3>
          <p className="muted">{detail.accepted ? '此快照通过了对应工程版本的验收。' : '此快照未标记为已验收。'} · {detail.changes.length} 个文件改动</p>
          <button className="secondary" disabled={busy || !revision || detail.revision === revision} onClick={() => setConfirming(true)}>
            <RotateCcw size={14}/>{detail.accepted ? '恢复到已验收版本' : '恢复此快照'}</button>
          {confirming && <div className="restore-confirm" role="group" aria-label="确认恢复工程">
            <p>将当前工程恢复为「{detail.label}」。原工程会保存为备份；引擎缓存和构建产物需要重新生成。</p>
            <button className="primary" disabled={busy} onClick={restore}>{busy ? '正在恢复…' : '备份并恢复'}</button>
            <button disabled={busy} onClick={() => setConfirming(false)}>取消</button>
          </div>}
          {detail.evidence.error && <p>{detail.evidence.error}</p>}
          {detail.evidence.summary && <details><summary>本轮交付说明</summary><p className="history-text">{detail.evidence.summary}</p></details>}
          <AcceptanceDetails contract={detail.evidence.acceptance} history={detail.evidence.acceptance_history}
            results={[...detail.evidence.tasks].reverse().find(t => t.qa?.acceptance_results)?.qa?.acceptance_results}/>
          {detail.evidence.tasks.map(t => <div key={t.id}>
            {t.qa && <p><b>{t.title} · {t.qa.passed ? 'QA 通过' : 'QA 未通过'}</b>：{t.qa.summary}</p>}
            <ExperienceDetails report={t.experience} attempts={t.playtests}/>
          </div>)}
          <div className="version-changes">{!detail.changes.length && <p className="muted">工程内容没有变化。</p>}
            {detail.changes.map(change => <details key={change.path} className="version-change">
              <summary><b>{({ added: '新增', deleted: '删除', modified: '修改' })[change.status]}</b> {change.path}</summary>
              <p className="muted">{change.before_size} → {change.after_size} 字节{change.binary ? ' · 二进制文件' : ''}</p>
              {change.diff && <pre tabIndex={0}>{change.diff}</pre>}
              {change.truncated && <p className="muted">差异过长，部分内容已省略；完整文件仍保存在快照中。</p>}
            </details>)}
          </div>
        </>}
      </div>
    </div>
  </section>
}
