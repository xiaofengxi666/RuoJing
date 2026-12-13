import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, ChevronDown, ChevronUp, ListChecks, LoaderCircle } from 'lucide-react'
import { api, errMsg } from '../../api'
import { canvasCheckKey, canvasProblems, currentCanvasTasks, type CanvasProblem } from '../../canvas-diagnostics'
import { RUN_STATUS_LABEL, TASK_STATUS_LABEL } from '../../feed'
import type { CanvasDoc, Run } from '../../types'

type Props = {
  pid: string; doc: CanvasDoc; sourceState: string; runs: Run[]; running: boolean
  flush: () => Promise<{ revision: string | null }>
  locate: (id: string, field?: string) => void
  locateEdge: (id: string) => void
  retry: (ids: string[]) => void
  openRun: (runId?: string) => void
  checkRequest?: number
  onChecking?: (busy: boolean) => void
}

export default function CanvasDiagnostics(p: Props) {
  const [open, setOpen] = useState(false), [tab, setTab] = useState<'issues' | 'execution'>('issues')
  const [busy, setBusy] = useState(false)
  const checking = useRef(false)
  const [result, setResult] = useState<{ key: string; source: string; issues: CanvasProblem[]; complete: boolean } | null>(null)
  const key = canvasCheckKey(p.doc)
  // Positions, viewport and folding do not change these diagnostics.
  const local = useMemo(() => canvasProblems(p.doc, false), [key])
  const stale = result && (result.key !== key || result.source !== p.sourceState)
  const tasks = p.runs.flatMap(run => currentCanvasTasks(run, p.doc).map(task => ({ run, task })))
  const failures: CanvasProblem[] = tasks.filter(({ task }) => ['failed', 'incomplete'].includes(task.status)).map(({ run, task }) => ({
    id: `${run.id}:${task.id}`, severity: 'error', message: `${task.title}：${task.error || TASK_STATUS_LABEL[task.status]}`,
    nodeId: task.canvas_node_ids?.find(id => p.doc.nodes.some(n => n.id === id)),
  }))
  const issues = [...local, ...(result && !stale ? result.issues : []), ...failures]
    .sort((a, b) => a.severity === b.severity ? 0 : a.severity === 'error' ? -1 : 1)
  async function check() {
    if (checking.current) return
    checking.current = true; p.onChecking?.(true)
    setOpen(true); setTab('issues'); setBusy(true)
    // Graph traversal belongs to the explicit check, not every field keystroke.
    const issues: CanvasProblem[] = canvasProblems(p.doc).filter(issue => issue.edgeId)
    let complete = true
    try {
      const saved = await p.flush()
      const replies = await Promise.allSettled([
        api.compileCanvas(p.pid, p.doc.nodes.filter(n => n.type !== 'note').map(n => n.id), saved.revision),
        api.canvasBindings(p.pid, saved.revision),
      ])
      const [plan, bindings] = replies
      if (plan.status === 'fulfilled') plan.value.warnings.forEach((message, index) => issues.push({
        id: `compile:${index}`, severity: 'warning', message,
        nodeId: p.doc.nodes.find(n => message.includes(`「${n.name}」`))?.id,
      }))
      if (bindings.status === 'fulfilled') for (const item of bindings.value.items) {
        const node = p.doc.nodes.find(n => n.id === item.node_id)
        const field = node && 'items' in node.data ? node.data.items.find(i => i.id === item.item_id) : undefined
        // An unbound value intentionally goes to an expert; it is not a broken binding.
        if (!item.ok && field?.binding) issues.push({ id: `binding:${item.node_id}:${item.item_id}`, severity: 'error',
          nodeId: item.node_id, message: `${node!.name} / ${field.label}：${item.error}`, field: `${field.label}源码文件` })
      }
      replies.forEach((reply, index) => {
        if (reply.status === 'rejected') {
          complete = false
          issues.push({ id: `request:${index}`, severity: 'error', message: `${index ? '源码绑定检查' : '任务编译'}未完成：${errMsg(reply.reason)}` })
        }
      })
    } catch (error) {
      complete = false
      issues.push({ id: 'save', severity: 'error', message: `检查未完成：${errMsg(error)}` })
    } finally {
      setResult({ key, source: p.sourceState, issues, complete }); setBusy(false); checking.current = false; p.onChecking?.(false)
    }
  }
  // Only an explicit toolbar request starts a check; edits merely invalidate its result.
  useEffect(() => { if (p.checkRequest) void check() }, [p.checkRequest])
  return <section className={'cv-diagnostics cv-ui' + (open ? ' open' : '')} aria-label="画布问题与执行">
    <div className="cv-diagnostics-head">
      <button className="cv-diagnostics-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={14} /> : <ChevronUp size={14} />}问题与执行{issues.length > 0 && <b>{issues.length}</b>}
      </button>
      <span className="cv-diagnostics-state">{busy ? '正在检查…' : stale ? '内容已变化，需重新检查' : result?.complete ? '已检查任务与源码绑定' : '任务与源码绑定尚未完成检查'}</span>
      <button className="cv-check-canvas" disabled={busy || !p.doc.nodes.some(n => n.type !== 'note')} onClick={() => void check()}>
        {busy ? <LoaderCircle className="spin" size={14} /> : <ListChecks size={14} />}检查画布
      </button>
    </div>
    {open && <>
      <div className="cv-diagnostics-tabs" role="tablist" aria-label="诊断内容">
        <button role="tab" aria-selected={tab === 'issues'} onClick={() => setTab('issues')}>问题 {issues.length}</button>
        <button role="tab" aria-selected={tab === 'execution'} onClick={() => setTab('execution')}>执行 {tasks.length}</button>
      </div>
      <div className="cv-diagnostics-body" role="tabpanel">
        {tab === 'issues' ? issues.length ? issues.map(issue => <button className={`cv-problem ${issue.severity}`} key={issue.id}
          disabled={!issue.nodeId && !issue.edgeId} onClick={() => issue.edgeId ? p.locateEdge(issue.edgeId) : issue.nodeId && p.locate(issue.nodeId, issue.field)}>
          <AlertCircle size={14} /><span>{issue.message}</span><small>{issue.nodeId || issue.edgeId ? '定位' : '检查结果'}</small>
        </button>) : <p className="cv-hint">{result?.complete && !stale ? '本轮检查未发现问题；试玩验收请查看节点详情中的证据。' : '未发现本地规则问题。点击「检查画布」核对任务编译和源码绑定。'}</p>
          : !p.runs.length ? <p className="cv-hint">同步后在这里查看实际任务状态。历史文件差异与试玩证据可在节点详情查看。</p>
            : p.runs.map(run => <div className="cv-execution-run" key={run.id}>
              <div className="cv-execution-title"><strong>运行记录 · {RUN_STATUS_LABEL[run.status]}</strong><button onClick={() => p.openRun(run.id)}>打开制作记录</button></div>
              {currentCanvasTasks(run, p.doc).map(task => {
                const ids = task.canvas_node_ids?.filter(id => p.doc.nodes.some(n => n.id === id)) ?? []
                const elapsed = task.started_at && task.finished_at ? Math.max(0, Math.round((Date.parse(task.finished_at) - Date.parse(task.started_at)) / 1000)) : null
                return <article className={`cv-execution-task ${task.status}`} key={task.id}>
                  <div><strong>{task.title}</strong><span>{run.status === 'interrupted' && task.status === 'running' ? '已暂停' : TASK_STATUS_LABEL[task.status]}</span></div>
                  <small>{task.role}{elapsed != null && Number.isFinite(elapsed) ? ` · ${elapsed} 秒` : ''}</small>
                  <div className="cv-execution-links">{ids.map(id => <button key={id} onClick={() => p.locate(id)}>{p.doc.nodes.find(n => n.id === id)?.name}</button>)}</div>
                  {task.error && <p className="cv-workbench-error">{task.error}</p>}
                  {!!task.artifacts?.length && <p className="cv-hint">产物：{task.artifacts.join('、')}</p>}
                  {ids.length > 0 && ['failed', 'incomplete'].includes(task.status) && <button disabled={p.running} onClick={() => p.retry(ids)}>重跑关联节点</button>}
                </article>
              })}
            </div>)}
      </div>
    </>}
  </section>
}
