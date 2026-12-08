import { memo, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, LoaderCircle, Play, RotateCw, Square, Workflow } from 'lucide-react'
import { errMsg } from '../../api'
import { workflowBusy } from '../../canvas-media-store'
import type { CanvasWorkflow, CanvasWorkflowPreview, CanvasWorkflowTiming } from '../../types'
import Modal from '../shared/Modal'
import { useMediaProgress } from './useCanvasMedia'
import './canvas-workflows.css'

const STATUS = { queued: '排队中', running: '执行中', cancelling: '正在停止', completed: '已完成', failed: '部分未完成', interrupted: '已暂停', cancelled: '已停止' }
const STEP = { pending: '待生成', running: '生成中', completed: '已完成', failed: '失败', blocked: '上游未完成', interrupted: '结果待确认', cancelled: '未提交，已停止', incomplete: '文本未完成' }
type Draft = { plan: CanvasWorkflowPreview; ids: string[]; scope: string; requestId: string }

function elapsed(start: string | null, end: string | null, liveNow: number | null) {
  if (!start) return '未开始'
  const ms = (end ? Date.parse(end) : liveNow ?? NaN) - Date.parse(start)
  if (!Number.isFinite(ms)) return '未记录'
  if (ms <= 0) return '0 秒'
  if (ms < 1000) return `${ms} 毫秒`
  if (ms < 60000) return `${Math.floor(ms / 100) / 10} 秒`
  return `${Math.floor(ms / 60000)} 分 ${Math.floor(ms / 1000) % 60} 秒`
}

function PhaseTimes({ timing, liveNow = null }: { timing: CanvasWorkflowTiming; liveNow?: number | null }) {
  const { queued_at, ready_at, started_at, finished_at } = timing
  return <dl className="cv-workflow-times">
    <div><dt>等上游</dt><dd>{elapsed(queued_at, ready_at ?? finished_at, liveNow)}</dd></div>
    <div><dt>等名额</dt><dd>{elapsed(ready_at, started_at ?? finished_at, liveNow)}</dd></div>
    <div title="从本地派发到任务结束，包含服务通道等待与结果保存"><dt>生成</dt><dd>{elapsed(started_at, finished_at, liveNow)}</dd></div>
  </dl>
}

function WorkflowNodeProgress({ workflow, completedIds }: { workflow: CanvasWorkflow; completedIds: Set<string> }) {
  const busy = workflowBusy(workflow)
  const showNodes = busy || completedIds.size < workflow.nodes.length
  const [expanded, setExpanded] = useState(showNodes)
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    if (!busy || !expanded) return
    setClock(Date.now())
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [busy, expanded])

  return <details open={showNodes} onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>查看节点进度</summary>
    {expanded && <ol>{workflow.nodes.map(node => {
      const timings = node.timings ?? []
      const latest = timings.at(-1)
      let label = STEP[node.status]
      if (node.status === 'pending' && (workflow.status === 'queued' || workflow.status === 'running')) {
        const ready = latest ? !!latest.ready_at : node.depends_on.every(id => completedIds.has(id))
        label = ready ? '等待名额' : '等待上游'
      }
      return <li key={node.node_id} data-workflow-node={node.node_id}>
        <div><strong>{node.name}</strong><span className={node.status}>{label}</span></div>
        {latest ? <>
          {workflow.attempt > 1 && <small className="cv-workflow-attempt">
            {latest.attempt < workflow.attempt ? `沿用第 ${latest.attempt} 次结果` : `第 ${latest.attempt} 次执行`}
          </small>}
          <PhaseTimes timing={latest} liveNow={busy && latest.outcome === null ? clock : null} />
          {timings.length > 1 && <details className="cv-workflow-attempts"><summary>此前 {timings.length - 1} 次记录</summary>
            {timings.slice(0, -1).map(timing => <section key={timing.attempt}>
              <small>第 {timing.attempt} 次执行{timing.outcome && ` · ${timing.outcome === 'interrupted' ? '已中断' : STEP[timing.outcome]}`}</small>
              <PhaseTimes timing={timing} />
            </section>)}
          </details>}
        </> : <small className="cv-workflow-attempt">未记录耗时</small>}
        {node.error && <p>{node.error}</p>}
      </li>
    })}</ol>}
  </details>
}

const CanvasWorkflowControls = memo(function CanvasWorkflowControls({ nodeIds, scopeLabel }: { nodeIds: string[]; scopeLabel: string }) {
  const media = useMediaProgress()
  const [open, setOpen] = useState(false), [checking, setChecking] = useState(false)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState(''), [operating, setOperating] = useState('')
  const [acknowledged, setAcknowledged] = useState<Record<string, boolean>>({})
  const checkToken = useRef(0)
  const workflows = media?.workflows ?? []
  const active = workflows.filter(workflowBusy)
  useEffect(() => {
    if (draft && workflows.some(workflow => workflow.id === `wf_${draft.requestId}`)) {
      // A polling acknowledgement also recovers a lost start response.
      setDraft(null); setError('')
    }
  }, [draft, workflows])
  if (!media) return null

  async function check(ids = nodeIds, scope = scopeLabel) {
    const token = ++checkToken.current
    setOpen(true); setChecking(true); setDraft(null); setError('')
    try {
      const plan = await media!.previewWorkflow(ids)
      if (token === checkToken.current) setDraft({ plan, ids, scope, requestId: crypto.randomUUID() })
    } catch (e) { if (token === checkToken.current) setError(errMsg(e)) }
    finally { if (token === checkToken.current) setChecking(false) }
  }
  async function start() {
    if (!draft || operating) return
    setOperating('start'); setError('')
    try { await media!.startWorkflow(draft.plan, draft.requestId); setDraft(null) }
    catch (e) { setError(errMsg(e)) }
    finally { setOperating('') }
  }
  async function change(workflow: CanvasWorkflow, action: 'cancel' | 'retry') {
    if (operating) return
    setOperating(workflow.id); setError('')
    try {
      if (action === 'cancel') await media!.cancelWorkflow(workflow.id)
      else { await media!.retryWorkflow(workflow.id, !!acknowledged[workflow.id]); setAcknowledged(previous => ({ ...previous, [workflow.id]: false })) }
    } catch (e) { setError(errMsg(e)) }
    finally { setOperating('') }
  }

  return <div className="cv-workflow-controls">
    <button className="cv-workflow-launch" disabled={!nodeIds.length || checking || !!operating} title={`批量生成${scopeLabel}中的 ${nodeIds.length} 个媒体节点`} onClick={() => void check()}><Workflow size={14} />批量生成{nodeIds.length ? ` · ${nodeIds.length}` : ''}</button>
    <button className="cv-workflow-progress" onClick={() => { ++checkToken.current; setChecking(false); setOpen(true); setDraft(null); setError('') }}>
      {active.length > 0 && <LoaderCircle size={13} className="spin" />}生成进度{active.length > 0 ? ` · ${active.length}` : ''}
    </button>
    {open && createPortal(<Modal title="批量生成工作流" className="cv-workflow-modal" wide onClose={() => { ++checkToken.current; setOpen(false); setChecking(false) }}>
      <p className="cv-workflow-intro">输入就绪的节点可并行生成。下游会等待本次选中的上游完成，未选中的上游沿用已有结果。运行期间可以继续编辑画布。</p>
      <p className="cv-workflow-cost">生成使用你配置的服务，可能产生费用。停止会阻止后续提交并结束本地等待，已提交的服务商任务仍可能运行或计费。</p>
      {checking && <p className="cv-workflow-checking" role="status"><LoaderCircle size={16} className="spin" />正在检查连线、输入与服务配置…</p>}
      {error && <p className="cv-workflow-error" role="alert">{error}</p>}
      {media.loadError && <p className="cv-workflow-error" role="status">{media.loadError}</p>}
      {draft && <section className="cv-workflow-preview">
        <h3>{draft.scope} · {draft.plan.nodes.length} 个生成节点</h3>
        {draft.plan.issues.length > 0 ? <ul className="cv-workflow-issues" role="alert">{draft.plan.issues.map((issue, index) => <li key={index}><strong>{issue.name}</strong>：{issue.message}</li>)}</ul>
          : <p className="cv-workflow-ready"><Check size={14} />输入与配置检查通过，依赖关系如下</p>}
        <ol className="cv-workflow-plan">{draft.plan.nodes.map(node => <li key={node.node_id}><strong>{node.name}</strong><small>{node.depends_on.length ? `等待 ${node.depends_on.map(id => draft.plan.nodes.find(item => item.node_id === id)?.name ?? id).join('、')}` : '使用当前提示词与已有参考'}</small></li>)}</ol>
        <div className="cv-workflow-buttons"><button onClick={() => void check(draft.ids, draft.scope)} disabled={!!operating}><RotateCw size={14} />重新检查</button><button className="primary" disabled={!draft.plan.valid || !!operating} onClick={() => void start()}>{operating === 'start' ? <LoaderCircle size={14} className="spin" /> : <Play size={14} />}确认生成 {draft.plan.nodes.length} 个节点</button></div>
      </section>}
      <div className="cv-workflow-history">
        <h3>执行记录</h3>
        {!workflows.length && <p className="cv-workflow-empty">还没有批量生成记录。选中媒体节点后，点击「批量生成」。</p>}
        {workflows.map(workflow => {
          const completedIds = new Set(workflow.nodes.filter(node => node.status === 'completed').map(node => node.node_id))
          const completed = completedIds.size
          const busy = workflowBusy(workflow)
          const unfinished = completed < workflow.nodes.length
          const requiresConfirmation = workflow.requires_retry_confirmation ?? workflow.uncertain
          return <article key={workflow.id} data-workflow={workflow.id} className="cv-workflow-run">
            <header><strong className={`cv-workflow-state ${workflow.status}`}>{STATUS[workflow.status]}</strong><span>{completed} / {workflow.nodes.length} 已完成</span><small>{new Date(workflow.created_at).toLocaleString()} · 第 {workflow.attempt} 次执行</small></header>
            <progress aria-label="工作流完成进度" max={workflow.nodes.length} value={completed} />
            <WorkflowNodeProgress workflow={workflow} completedIds={completedIds} />
            {workflow.error && <p className="cv-workflow-notice">{workflow.error}</p>}
            {!busy && unfinished && <p className="cv-workflow-retry-note">重试使用本次运行的输入与已完成结果。有完整回执的任务会接回原结果，其余未完成节点继续执行。若要使用后来修改的输入，请重新发起批量生成。</p>}
            {!busy && unfinished && requiresConfirmation && <label className="cv-workflow-ack"><input type="checkbox" checked={!!acknowledged[workflow.id]} onChange={e => setAcknowledged(previous => ({ ...previous, [workflow.id]: e.target.checked }))} />我已核对服务商任务，理解重试可能产生重复计费</label>}
            <div className="cv-workflow-buttons">{busy ? <button disabled={!!operating || workflow.status === 'cancelling'} onClick={() => void change(workflow, 'cancel')}><Square size={12} />{workflow.status === 'cancelling' ? '正在停止…' : '停止工作流'}</button>
              : unfinished && <button className="primary" disabled={!!operating || (requiresConfirmation && !acknowledged[workflow.id])} onClick={() => void change(workflow, 'retry')}>{operating === workflow.id ? <LoaderCircle size={14} className="spin" /> : <RotateCw size={14} />}重试未完成节点</button>}</div>
          </article>
        })}
      </div>
    </Modal>, document.body)}
  </div>
}, (a, b) => a.scopeLabel === b.scopeLabel && a.nodeIds.length === b.nodeIds.length && a.nodeIds.every((id, index) => id === b.nodeIds[index]))

export default CanvasWorkflowControls
