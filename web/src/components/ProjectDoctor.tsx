import { useState } from 'react'
import { api, errMsg } from '../api'
import type { DoctorScope, DoctorSettings, DoctorTask, ProjectDoctorReport } from '../types'

const tasks: Record<DoctorTask, string> = { auto: '按项目选择', playtest: '浏览器试玩', blender: 'Blender 建模', engine: '项目引擎' }
const statuses = { ok: '就绪', warn: '待核对', fail: '缺少条件' }
const destinations = { llm: '模型设置', engines: '引擎设置', extensions: '扩展中心' }

export default function ProjectDoctor({ pid, onConfigure }: { pid: string; onConfigure: (tab: DoctorSettings) => void }) {
  const [task, setTask] = useState<DoctorTask>('auto')
  const [scope, setScope] = useState<DoctorScope>('expert')
  const [report, setReport] = useState<ProjectDoctorReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const check = async () => {
    setBusy(true)
    setError('')
    setReport(null)
    try { setReport(await api.projectDoctor(pid, task, scope)) }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <section className="workspace-card" aria-label="任务环境检查"><h3>任务环境检查</h3>
    <label>制作任务 <select value={task} disabled={busy} onChange={e => {
      setTask(e.target.value as DoctorTask); setReport(null); setError('')
    }}>{Object.entries(tasks).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>{' '}
    <label>执行方式 <select value={scope} disabled={busy} onChange={event => {
      setScope(event.target.value as DoctorScope); setReport(null); setError('')
    }}><option value="expert">项目专家</option><option value="canvas">画布节点</option><option value="team">专家团</option></select></label>{' '}
    <button type="button" disabled={busy} onClick={check}>{busy ? '检查中…' : '检查环境'}</button>
    {error && <p className="workspace-error" role="alert">{error}</p>}
    {report && <div aria-live="polite"><h4>{tasks[report.task]} · {statuses[report.status]}</h4>
      <ul>{report.checks.map(item => <li key={item.id}><strong>{item.name} · {statuses[item.status]}</strong>
        <p>{item.detail} {item.status !== 'ok' && <button type="button" onClick={() => onConfigure(item.settings)}>{destinations[item.settings]}</button>}</p>
      </li>)}</ul></div>}
  </section>
}
