import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { workspaceHref } from '../../workspace-routes'
import type { DoctorScope, DoctorSettings, DoctorTask, ProjectDoctorReport, TeamProfile } from '../../types'

const tasks: Record<DoctorTask, string> = { auto: '按项目选择', playtest: '浏览器试玩', blender: 'Blender 建模', engine: '项目引擎' }
const statuses = { ok: '就绪', warn: '待核对', fail: '缺少条件' }
const destinations = { llm: '模型设置', engines: '引擎设置', extensions: 'MCP 服务' }
const browserEngines = new Set(['web', 'dsl'])

/** 按创作面板的执行方式检查：单智能体、指定专家、默认/自定义专家团或画布节点，与实际运行选同一个模型。 */
export default function ProjectDoctor({ pid, engine, onConfigure }: { pid: string; engine: string; onConfigure: (tab: DoctorSettings) => void }) {
  const { roles } = useMeta()
  const [task, setTask] = useState<DoctorTask>('auto')
  const [scope, setScope] = useState<DoctorScope>('expert')
  const [role, setRole] = useState('')
  const [teamId, setTeamId] = useState('')
  const [teams, setTeams] = useState<TeamProfile[]>([])
  const [report, setReport] = useState<ProjectDoctorReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (scope !== 'team') return
    let active = true
    api.teams().then(items => { if (active) setTeams(items.filter(item => item.enabled && item.engine === engine)) })
      .catch(e => { if (active) setError(errMsg(e)) })
    return () => { active = false }
  }, [scope, engine])
  const experts = roles.filter(item => !['producer', 'agent'].includes(item.id)
    && (!item.engines?.length || item.engines.includes(engine))
    && (item.id !== 'playtester' || browserEngines.has(engine)))
  const reset = () => { setReport(null); setError('') }
  const check = async () => {
    setBusy(true)
    setError('')
    setReport(null)
    try {
      setReport(await api.projectDoctor(pid, task, scope, {
        role: scope === 'expert' && role ? role : undefined, teamId: scope === 'team' && teamId ? teamId : undefined }))
    }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <section className="workspace-card" aria-label="任务环境检查"><h3>任务环境检查</h3>
    <label>制作任务 <select value={task} disabled={busy} onChange={e => {
      setTask(e.target.value as DoctorTask); reset()
    }}>{Object.entries(tasks).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>{' '}
    <label>执行方式 <select value={scope} disabled={busy} onChange={event => {
      setScope(event.target.value as DoctorScope); reset()
    }}><option value="agent">单智能体</option><option value="expert">项目专家</option><option value="canvas">画布节点</option><option value="team">专家团</option></select></label>{' '}
    {scope === 'expert' && <><label>专家 <select value={role} disabled={busy} onChange={event => { setRole(event.target.value); reset() }}>
      <option value="">按任务自动（工程师或建模师）</option>
      {experts.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>{' '}</>}
    {scope === 'team' && <><label>专家团 <select value={teamId} disabled={busy} onChange={event => { setTeamId(event.target.value); reset() }}>
      <option value="">默认专家团（按项目勾选的专家）</option>
      {teams.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>{' '}</>}
    <button type="button" disabled={busy} onClick={check}>{busy ? '检查中…' : '检查环境'}</button>
    {error && <p className="workspace-error" role="alert">{error}</p>}
    {report && <div aria-live="polite"><h4>{tasks[report.task]} · {statuses[report.status]}</h4>
      <ul>{report.checks.map(item => <li key={item.id}><strong>{item.name} · {statuses[item.status]}</strong>
        <p>{item.detail} {item.status !== 'ok' && (item.id === 'bridge'
          ? <a className="text-button" href={workspaceHref({ kind: 'extensions', section: 'builtins' })}>内置扩展</a>
          : <button type="button" onClick={() => onConfigure(item.settings)}>{destinations[item.settings]}</button>)}</p>
      </li>)}</ul></div>}
  </section>
}
