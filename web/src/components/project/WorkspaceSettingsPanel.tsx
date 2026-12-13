import { useCallback, useEffect, useRef, useState } from 'react'
import { Clock3, FileText, FolderLock, Gauge, Plus, RefreshCw, Sparkles } from 'lucide-react'
import { api, errMsg } from '../../api'
import { formatCosts } from '../../costs'
import { useEvents, type Subscribe } from '../../events'
import { useMeta } from '../../meta'
import type { CapabilityCatalogItem, Project, Skill, SkillFields, UsageBucket, WorkspaceContext, WorkspacePolicy, WorkspaceSchedule, WorkspaceSkillFields, WorkspaceUsage } from '../../types'
import { CapabilityBadges, SkillCapabilityPicker } from '../ecosystem/CapabilityBindings'
import './workspace-settings.css'
import SkillVersions from '../ecosystem/SkillVersions'
import SkillCandidates from '../ecosystem/SkillCandidates'
import FailurePatterns from '../ecosystem/FailurePatterns'
import ProjectDoctor from './ProjectDoctor'
import GameHealth from './GameHealth'
import WorkspacePresets from './WorkspacePresets'
import { notifyProjectSkillsChanged } from '../team/useComposerSkills'
import type { DoctorSettings } from '../../types'

const policies: { key: keyof WorkspacePolicy; title: string; description: string }[] = [
  { key: 'shared_skills', title: '共享技能库', description: '自动参考「我的扩展」中启用的自定义技能与插件技能。内置制作规范始终可用。' },
  { key: 'shared_memory', title: '个人长期偏好', description: '引用设置中心的全局偏好；本项目历史记忆始终单独保存。' },
  { key: 'shared_knowledge', title: '公共知识资料', description: '检索未绑定项目的已发布资料；其他项目的专属资料始终不可用。' },
  { key: 'shared_mcps', title: 'MCP 扩展工具', description: '允许专家发现并调用「我的扩展」中已启用的 MCP 服务。' },
]
const blankSkill = (): SkillFields => ({ name: '', description: '', instructions: '', roles: [], engines: [], enabled: true, activation: 'on_demand', capabilities: [] })
const statusLabel: Record<string, string> = { scheduled: '待执行', queued: '排队中', planning: '规划中', running: '执行中', completed: '已完成', failed: '失败', incomplete: '未完成', cancelled: '已取消', interrupted: '等待恢复', awaiting_approval: '等待确认', blocked: '需要处理' }
const purposeLabel: Record<string, string> = {
  skill_distill: '技能提炼', skill_evaluation: '技能 A/B 评测', template_draft: '模板说明整理',
  effect_recommend: 'AI 特效筛选', effect_remix: 'AI 特效二次创作',
}
const channelLabel: Record<string, string> = { web: '网页', cli: 'CLI', mcp: 'MCP', im: 'IM', automation: '常驻任务' }
const tokens = (b: UsageBucket) => `${b.prompt_tokens.toLocaleString()} / ${b.completion_tokens.toLocaleString()}${b.unknown_calls ? `（${b.unknown_calls} 次未知）` : ''}`
// 服务商未报告缓存命中时显示 —，不当作 0%。
const cacheRate = (b: UsageBucket) => b.cache_covered_prompt_tokens
  ? (b.cached_tokens / b.cache_covered_prompt_tokens).toLocaleString('zh-CN', { style: 'percent', maximumFractionDigits: 1 }) : '—'
const attempts = (b: UsageBucket) => b.network_attempts == null || (b.calls > 0 && b.unknown_attempt_calls === b.calls)
  ? '—' : `${b.network_attempts}${b.unknown_attempt_calls ? `（另有 ${b.unknown_attempt_calls} 次调用未知）` : ''}`
// 开启显式缓存后写入的 Token 按更高单价计费，与命中率一起看才能判断是否划算。
const cacheCell = (b: UsageBucket) => cacheRate(b)
  + (b.prompt_tokens && b.cache_covered_prompt_tokens != null ? `（覆盖 ${b.cache_covered_prompt_tokens.toLocaleString()}/${b.prompt_tokens.toLocaleString()} 输入）` : '')
  + (b.cache_creation_tokens ? `（写入 ${b.cache_creation_tokens.toLocaleString()}）` : '')
const UsageTable = ({ rows, first }: { rows: [string, UsageBucket][]; first: string }) => <div className="workspace-usage-table"><table>
  <thead><tr><th>{first}</th><th>模型调用</th><th>网络尝试</th><th>失败</th><th>已报告输入 / 输出 Token</th><th>缓存命中</th><th>估算费用</th><th>调用耗时</th></tr></thead>
  <tbody>{rows.map(([name, b]) => <tr key={name}><td>{name}</td><td>{b.calls}</td><td>{attempts(b)}</td><td>{b.failed}</td><td>{tokens(b)}</td><td>{cacheCell(b)}</td><td>{formatCosts(b.costs)}</td><td>{(b.elapsed_ms / 1000).toFixed(1)} 秒</td></tr>)}</tbody>
</table></div>
const localTime = () => {
  const date = new Date(Date.now() + 15 * 60000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export default function WorkspaceSettingsPanel({ project, subscribe, onHistory, onRuns, onConfigure, onOpenRun, onAskFix, onPlay }: {
  onConfigure: (tab: DoctorSettings) => void
  onOpenRun: (id: string) => void; onAskFix: (text: string) => void; onPlay?: () => void
  project: Project; subscribe: Subscribe; onHistory: () => void; onRuns: () => void
}) {
  const { roles, engines } = useMeta()
  const [workspace, setWorkspace] = useState<WorkspaceContext | null>(null)
  const [presetTarget, setPresetTarget] = useState<{ id: string } | null>(null)
  const [capCatalog, setCapCatalog] = useState<CapabilityCatalogItem[] | null>(null)
  const [jobs, setJobs] = useState<WorkspaceSchedule[]>([])
  const [reports, setReports] = useState<Awaited<ReturnType<typeof api.workspaceReports>>>({ directory: '', items: [] })
  const [report, setReport] = useState<{ name: string; content: string } | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [skill, setSkill] = useState<WorkspaceSkillFields | Skill | null>(null)
  const [draftNote, setDraftNote] = useState('')
  const [asCandidate, setAsCandidate] = useState(false)
  const [usage, setUsage] = useState<WorkspaceUsage | null>(null)
  const [distillRun, setDistillRun] = useState('')
  const [showSchedule, setShowSchedule] = useState(false)
  const [name, setName] = useState('')
  const [prompt, setPrompt] = useState('')
  const [startAt, setStartAt] = useState(localTime)
  const [interval, setInterval] = useState(0)
  const [count, setCount] = useState(3)
  const [review, setReview] = useState(false)
  const mounted = useRef(true)
  const generation = useRef(0)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; generation.current++ } }, [])
  const refresh = useCallback(async () => {
    const request = ++generation.current
    try {
      const [context, schedules, landed, spent] = await Promise.all([api.workspaceContext(project.id), api.workspaceSchedules(project.id), api.workspaceReports(project.id), api.workspaceUsage(project.id)])
      if (mounted.current && request === generation.current) { setWorkspace(context); setJobs(schedules); setReports(landed); setUsage(spent) }
      api.capabilityStatus().then(data => { if (mounted.current && data.summary) setCapCatalog(data.summary) }).catch(() => { /* Optional live status. */ })
    } catch (e) { if (mounted.current && request === generation.current) setError(errMsg(e)) }
  }, [project.id])
  useEffect(() => { refresh() }, [refresh])
  useEvents(subscribe, event => {
    if (['workspace.schedule', 'workspace.report', 'connection.restored', 'run.status'].includes(event.type)) refresh()
  })
  const act = async (action: () => Promise<unknown>, message: string, after?: () => void) => {
    if (busy) return
    setBusy(true); setError(''); setNotice('')
    try { await action(); if (mounted.current) { setNotice(message); after?.() }; await refresh() }
    catch (e) { if (mounted.current) setError(errMsg(e)); await refresh() }
    finally { if (mounted.current) setBusy(false) }
  }

  const openReport = async (name: string) => {
    if (report?.name === name) { setReport(null); return }
    setError('')
    try { const result = await api.workspaceReport(project.id, name); if (mounted.current) setReport({ name, content: result.content }) }
    catch (e) { if (mounted.current) setError(errMsg(e)) }
  }

  const completed = usage?.runs.filter(run => run.status === 'completed').slice(0, 20) ?? []
  const distill = () => act(async () => {
    const result = await api.distillSkill(project.id, distillRun || completed[0].run_id)
    if (!mounted.current) return
    if (result.draft) {
      setSkill({ engines: [], enabled: true, ...result.draft, source_run_id: result.source_run_id })
      setAsCandidate(true)
      setDraftNote(`草稿提炼自 ${result.source_run_id}：${result.reason}。保存候选后执行评测，由你确认发布。`)
    } else setDraftNote(`没有生成草稿：${result.reason}`)
  }, '技能提炼已完成。')

  return <section className="workspace-settings" aria-label="项目工作空间">
    <header className="panel-toolbar"><FolderLock size={20}/><strong>项目工作空间</strong><span className="grow"/>
      <button onClick={refresh} disabled={busy}><RefreshCw size={14}/>刷新</button></header>
    <p className="muted">「{project.name}」的文件、记忆、专属技能与常驻任务在此独立沉淀。多个项目可同时制作，同一项目的制作按顺序执行。</p>
    {error && <p className="workspace-error" role="alert">{error}</p>}
    {notice && <p className="workspace-notice" role="status">{notice}</p>}
    <GameHealth pid={project.id} workspace={workspace} subscribe={subscribe} onOpenRun={onOpenRun} onAskFix={onAskFix} onPlay={onPlay}
      onViewPreset={id => setPresetTarget({ id })}/>
    <ProjectDoctor pid={project.id} engine={project.engine} onConfigure={onConfigure}/>
    {!workspace ? <p>正在读取工作空间…</p> : <>
      <section className="workspace-card"><h3>资料边界</h3>
        {workspace.legacy && <p className="muted">这是升级前的项目，保留原有共享行为。关闭以下选项即可收紧本项目的资料范围。</p>}
        <p className="muted">共享设置影响新任务。手动选定的共享技能仅供当次任务使用；已开始的任务保留当时的内容快照。</p>
        <div className="workspace-policies">{policies.map(policy => <label key={policy.key}>
          <input type="checkbox" checked={workspace.policy[policy.key]} disabled={busy}
            onChange={() => act(() => api.updateWorkspace(project.id, { ...workspace.policy, [policy.key]: !workspace.policy[policy.key] }, workspace.version), '资料边界已保存，将用于新任务。')}/>
          <span><strong>{policy.title}</strong><small>{policy.description}</small></span>
        </label>)}</div>
        <div className="workspace-dream"><label>
          <input type="checkbox" checked={workspace.auto_dream ?? true} disabled={busy}
            onChange={() => act(() => api.updateWorkspace(project.id, workspace.policy, workspace.version, { auto_dream: !(workspace.auto_dream ?? true) }), 'Dream 记忆整理设置已保存。')}/>
          <span><strong>Dream 记忆整理</strong><small>项目空闲 10 分钟后自动合并重复记忆，不调用模型；每次整理都可在白盒记忆中一键回滚。</small></span>
        </label></div>
        <button className="text-button" onClick={onHistory}>查看与修订白盒记忆 →</button>
      </section>
      <WorkspacePresets key={project.id} workspace={workspace} engine={engines.find(item => item.id === project.engine)?.id} roles={roles} busy={busy}
        target={presetTarget} onClearTarget={() => setPresetTarget(null)} onChange={(next, preset) => {
        void act(() => api.updateWorkspace(project.id, workspace.policy, workspace.version, { skill_presets: next }),
          `${preset.title}设置已保存，将用于本项目的新任务。`, () => notifyProjectSkillsChanged(project.id))
      }}/>
      <section className="workspace-card"><div className="panel-toolbar"><h3>项目专属技能 · {workspace.skills.length}</h3><span className="grow"/>
        <button onClick={() => { setSkill(blankSkill()); setAsCandidate(false) }} disabled={busy}><Plus size={14}/>新建专属技能</button></div>
        <p className="muted">仅供本项目使用，可将反复验证有效的制作方法整理在这里。编辑技能不会改写历史任务。</p>
        {!!completed.length && <div className="workspace-distill">
          <label>从已完成的制作沉淀<select value={distillRun || completed[0].run_id} disabled={busy} onChange={e => setDistillRun(e.target.value)}>
            {completed.map(run => <option key={run.run_id} value={run.run_id}>{new Date(run.created_at).toLocaleString()} · {run.prompt.slice(0, 40)}</option>)}</select></label>
          <button disabled={busy} onClick={distill}><Sparkles size={14}/>提炼技能草稿</button>
          <small>调用一次总结模型生成草稿，保存为候选后需评测与人工发布；用量计入本项目。</small>
        </div>}
        {draftNote && <p className="workspace-notice" role="status">{draftNote}</p>}
        {skill && <form className="workspace-form" aria-label="专属技能编辑" onSubmit={event => {
          event.preventDefault()
          act(() => asCandidate ? api.createSkillCandidate(project.id, skill, 'id' in skill ? skill : undefined)
            : 'id' in skill ? api.editWorkspaceSkill(project.id, skill) : api.createWorkspaceSkill(project.id, skill),
            asCandidate ? '候选已保存，尚未生效。' : '项目专属技能已保存。', () => { setSkill(null); setDraftNote('') })
        }}>
          <label>技能名称<input value={skill.name} required maxLength={80} onChange={e => setSkill({ ...skill, name: e.target.value })}/></label>
          <label>适用场景<input value={skill.description} required maxLength={300} onChange={e => setSkill({ ...skill, description: e.target.value })}/></label>
          <label>制作方法<textarea value={skill.instructions} required maxLength={8000} rows={5} onChange={e => setSkill({ ...skill, instructions: e.target.value })}/></label>
          <div className="workspace-capability-field">
            <span>融合外部 API 能力（可选）</span>
            <SkillCapabilityPicker
              value={skill.capabilities ?? []}
              onChange={capabilities => setSkill({ ...skill, capabilities })}
              catalog={capCatalog}
              selectedRoles={skill.roles}
              availableRoles={roles}
              onAddRoles={roleIds => setSkill({ ...skill, roles: [...new Set([...skill.roles, ...roleIds])] })}
              disabled={busy}
            />
          </div>
          <label>使用方式<select value={skill.activation} onChange={e => setSkill({ ...skill, activation: e.target.value as SkillFields['activation'] })}><option value="on_demand">专家按需加载</option><option value="always">每次任务参考</option></select></label>
          <label className="workspace-checkbox"><input type="checkbox" checked={asCandidate} onChange={e => setAsCandidate(e.target.checked)}/>保存为候选，评测后再发布</label>
          <div className="workspace-actions"><button className="primary" disabled={busy} type="submit">{asCandidate ? '保存候选' : '保存手工技能'}</button><button type="button" disabled={busy} onClick={() => { setSkill(null); setDraftNote('') }}>取消</button></div>
        </form>}
        {!workspace.skills.length && !skill && <p className="muted">还没有专属技能。可以从本项目的验收方法、美术规范或实现约定开始。</p>}
        <div className="workspace-items">{workspace.skills.map(item => <article key={item.id}>
          <strong>{item.name} <small>v{item.version} · {item.enabled ? item.activation === 'always' ? '每次参考' : '按需加载' : '已停用'}</small></strong>
          <p>{item.description}</p>{!!item.capabilities?.length && <CapabilityBadges capabilities={item.capabilities} catalog={capCatalog}/>}{item.source_run_id && <small className="muted">沉淀自运行 {item.source_run_id}</small>}<details><summary>查看制作方法</summary><pre>{item.instructions}</pre></details>
          <SkillVersions item={item} pid={project.id} onRestored={() => void refresh()}/>
          <div className="workspace-actions"><button disabled={busy} onClick={() => { setSkill(item); setAsCandidate(false) }}>编辑</button>
            <button disabled={busy} onClick={() => { setSkill(item); setAsCandidate(true) }}>创建改进候选</button>
            <button disabled={busy} onClick={() => act(() => api.editWorkspaceSkill(project.id, { ...item, enabled: !item.enabled }), '技能状态已保存。')}>{item.enabled ? '停用' : '启用'}</button>
            <button disabled={busy} onClick={() => act(() => api.deleteWorkspaceSkill(project.id, item), '专属技能已移除。')}>移除</button></div>
        </article>)}</div>
      </section>
      <FailurePatterns key={project.id} project={project} revision={workspace.version} subscribe={subscribe} onCreated={() => void refresh()}/>
      <SkillCandidates project={project} revision={workspace.version} onPublished={() => void refresh()}/>
      <section className="workspace-card"><div className="panel-toolbar"><Clock3 size={18}/><h3>Always-on 常驻任务</h3><span className="grow"/>
        <button disabled={busy} onClick={() => setShowSchedule(!showSchedule)}><Plus size={14}/>安排任务</button></div>
        <p className="muted">核心服务保持运行时按时执行，关闭网页后仍会继续。服务重启会恢复记录；错过的周期合并为一次执行。失败或需要确认时暂停后续派发。</p>
        {workspace.scheduler?.error && <p className="workspace-error" role="alert">{workspace.scheduler.error}</p>}
        {workspace.scheduler && !workspace.scheduler.running && !workspace.scheduler.error && <p role="status">调度器尚未启动</p>}
        {showSchedule && <form className="workspace-form" aria-label="安排常驻任务" onSubmit={event => {
          event.preventDefault()
          const date = new Date(startAt)
          if (!Number.isFinite(date.getTime())) { setError('请填写有效的本地执行时间'); return }
          act(() => api.createSchedule(project.id, { name, task: { prompt, mode: 'auto', review_plan: review }, start_at: date.toISOString(), interval_seconds: interval, max_runs: interval ? count : 1 }),
            '常驻任务已安排。', () => { setShowSchedule(false); setName(''); setPrompt('') })
        }}>
          <label>任务名称<input required maxLength={80} value={name} onChange={e => setName(e.target.value)}/></label>
          <label>执行要求<textarea required minLength={2} maxLength={8000} rows={3} value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="例如：检查项目现有关卡的回归问题，修复后重新验收"/></label>
          <div className="workspace-columns"><label>首次执行（本地时间）<input required type="datetime-local" value={startAt} onChange={e => setStartAt(e.target.value)}/></label>
            <label>重复周期<select value={interval} onChange={e => setInterval(Number(e.target.value))}><option value={0}>仅一次</option><option value={3600}>每小时</option><option value={86400}>每天</option><option value={604800}>每周</option></select></label>
            {!!interval && <label>最多执行次数<input type="number" min={1} max={1000} required value={count} onChange={e => setCount(Number(e.target.value))}/></label>}</div>
          <label className="workspace-checkbox"><input type="checkbox" checked={review} onChange={e => setReview(e.target.checked)}/>每次先确认计划（届时暂停等待确认）</label>
          <div className="workspace-actions"><button className="primary" disabled={busy} type="submit">保存并启用</button><button type="button" disabled={busy} onClick={() => setShowSchedule(false)}>取消</button><small>执行使用已配置的模型与制作预算。</small></div>
        </form>}
        {!jobs.length && <p className="muted">暂无常驻任务。安排一次验收或周期维护，让项目持续推进。</p>}
        <div className="workspace-items">{jobs.map(job => <article key={job.id}>
          <strong>{job.name} <small>{job.enabled ? '已启用' : '已暂停'} · {statusLabel[job.last_status] || job.last_status}</small></strong>
          <p>{job.task.prompt}</p><small>已派发 {job.run_count} / {job.max_runs} 次{job.enabled && job.run_count < job.max_runs ? ` · 下次 ${new Date(job.next_run_at).toLocaleString()}` : ''}</small>
          {job.last_error && <p className="workspace-error">{job.last_error}</p>}
          <div className="workspace-actions"><button disabled={busy || (!job.enabled && job.run_count >= job.max_runs)} onClick={() => act(() => api.toggleSchedule(project.id, job), job.enabled ? '已暂停后续派发，当前运行会继续。' : '已恢复后续派发。')}>{job.enabled ? '暂停' : '恢复'}</button>
            {job.last_run_id && <button onClick={onRuns}>查看制作记录</button>}
            {!job.active_run_id && <button disabled={busy} onClick={() => act(() => api.deleteSchedule(project.id, job), '常驻任务已移除。')}>移除</button>}</div>
          {!!job.history.length && <details><summary>执行记录</summary>{[...job.history].reverse().map(record => <p key={record.run_id}><small>{new Date(record.at).toLocaleString()} · {statusLabel[record.status] || record.status} · {record.run_id}</small>
            {record.report && <button className="text-button" onClick={() => openReport(record.report!)}>查看汇报</button>}</p>)}</details>}
        </article>)}</div>
        <div className="workspace-reports" aria-label="成果汇报">
          <h4><FileText size={14}/> 成果汇报 · {reports.items.length}</h4>
          {!!reports.pending?.length && <p role="status">{reports.pending.length} 份汇报尚未生成，结果已保存，后台会自动重试。</p>}
          <p className="muted">每次常驻运行结束或暂停时，整理结果、验收、工程改动与模型用量，保存为 Markdown 文件。{reports.directory && <><br/><small>保存位置：{reports.directory}</small></>}</p>
          {!reports.items.length && <p className="muted">暂无汇报。常驻任务执行后会在这里出现。</p>}
          <div className="workspace-items">{reports.items.slice(0, 10).map(item => <article key={item.name}>
            <strong>{item.schedule_name} <small>第 {item.occurrence} 次 · {statusLabel[item.status] || item.status} · {new Date(item.created_at).toLocaleString()}</small></strong>
            <div className="workspace-actions"><button onClick={() => openReport(item.name)} aria-expanded={report?.name === item.name}>{report?.name === item.name ? '收起汇报' : '查看汇报'}</button>
              <button onClick={onRuns}>查看制作记录</button></div>
            {report?.name === item.name && <pre className="workspace-report" tabIndex={0}>{report.content}</pre>}
          </article>)}</div>
          {report && !reports.items.slice(0, 10).some(item => item.name === report.name) && <pre className="workspace-report" tabIndex={0}>{report.content}</pre>}
        </div>
      </section>
      <section className="workspace-card" aria-label="用量与成本"><div className="panel-toolbar"><Gauge size={18}/><h3>用量与成本</h3></div>
        <p className="muted">费用按每次请求保存的单价及缓存用量估算，各币种分别汇总；缺失用量或单价的调用不按零计算。单价在设置 → 大语言模型中填写，修改只影响新请求。统计包含已记录的专家与工具视觉请求，不含未报告用量的内部重试、图片及 3D 资产生成等外部费用。估算仅供参考，以服务商账单为准；它不会限制支出。</p>
        {!usage ? <p>正在读取用量…</p> : <>
          <p><strong>估算费用</strong> {formatCosts(usage.totals.costs)}</p>
          <p><strong>合计</strong> {usage.run_count} 次运行 · 模型调用 {usage.totals.calls} · 网络尝试 {attempts(usage.totals)} · 已报告输入 / 输出 {tokens(usage.totals)} Token · 缓存命中 {cacheCell(usage.totals)}{usage.legacy_runs ? ` · ${usage.legacy_runs} 次旧运行只有合计用量` : ''}</p>
          {!!Object.keys(usage.models).length && <UsageTable first="模型" rows={Object.entries(usage.models).sort((a, b) => b[1].prompt_tokens + b[1].completion_tokens - a[1].prompt_tokens - a[1].completion_tokens)}/>}
          {!usage.runs.length && <p className="muted">暂无运行。制作开始后会在这里按任务列出用量。</p>}
          <div className="workspace-items">{usage.runs.slice(0, 10).map(run => <details key={run.run_id} className="workspace-usage-run">
            <summary><strong>{run.prompt.slice(0, 60) || run.run_id}</strong> <small>{new Date(run.created_at).toLocaleString()} · {channelLabel[run.channel] || run.channel} · {statusLabel[run.status] || run.status} · 模型调用 {run.calls} · 网络尝试 {attempts(run)} · {run.legacy_usage ? `${run.legacy_usage.prompt_tokens} / ${run.legacy_usage.completion_tokens}` : tokens(run)} Token</small></summary>
            <p className="muted">估算费用：{formatCosts(run.costs)}</p>
            {run.tasks.length ? <UsageTable first="任务" rows={run.tasks.map(task => [task.label, task] as [string, UsageBucket])}/> : <p className="muted">这次运行没有逐次调用记录。</p>}
            {Object.keys(run.models).length > 1 && <UsageTable first="模型" rows={Object.entries(run.models)}/>}
          </details>)}</div>
          {!!usage.extra.length && <details className="workspace-usage-run"><summary>运行之外的调用 · {usage.extra.length} 次</summary>
            {usage.extra.map(entry => <p key={entry.at}><small>{new Date(entry.at).toLocaleString()} · {purposeLabel[entry.purpose] || entry.purpose} · {entry.model} · {entry.status === 'completed' ? `${entry.prompt_tokens ?? '未知'} / ${entry.completion_tokens ?? '未知'} Token` : '失败'}{entry.run_id ? ` · 来源 ${entry.run_id}` : ''}</small></p>)}
          </details>}
        </>}
      </section>
    </>}
  </section>
}
