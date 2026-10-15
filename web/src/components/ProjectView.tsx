import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import {
  AlertCircle,
  ArrowDownToLine,
  Boxes,
  Check,
  CheckCheck,
  Code2,
  ExternalLink,
  FolderOpen,
  FolderLock,
  Download,
  PenLine,
  Gamepad2,
  History,
  LoaderCircle,
  Play,
  Sparkles,
  Store,
  Trash2,
  Users,
} from 'lucide-react'
import { api, errMsg } from '../api'
import { ResourceLink } from './Resource'
import { useEvents, useProjectEvents } from '../events'
import { byCreatedDesc, reduceRun } from '../feed'
import { useMeta } from '../meta'
import { ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES, type Project, type Run } from '../types'
import { engineIcon, engineName, fmtRelative, useToast, type Tab } from '../ui'
import TeamPanel from './TeamPanel'
import AssetsPanel from './AssetsPanel'
import WorkspacePanel from './WorkspacePanel'
import PlayPanel from './PlayPanel'
import ProjectDetailsDialog from './ProjectDetailsDialog'
import CommercePanel from './CommercePanel'
import HistoryPanel from './HistoryPanel'
import WorkspaceSettingsPanel from './WorkspaceSettingsPanel'
import './directory-field.css'

const TABS: { id: Tab; label: string; icon: typeof Users }[] = [
  { id: 'team', label: '专家团', icon: Users },
  { id: 'assets', label: '资产库', icon: Boxes },
  { id: 'workspace', label: '工程', icon: Code2 },
  { id: 'play', label: '试玩', icon: Gamepad2 },
  { id: 'history', label: '版本历史', icon: History },
  { id: 'context', label: '工作空间', icon: FolderLock },
  { id: 'commerce', label: '商业化', icon: Store },
]

const STEPS = ['描述需求', '制作人规划', '专家制作', 'QA 验收', '试玩发布']

type Progress = { title: string; desc: string; tone: 'idle' | 'busy' | 'done' | 'warn' | 'bad'; done: number; current: number }

/** Map the latest run onto the five-step production flow shown under the header. */
function progressOf(run: Run | null, project: Project): Progress {
  if (!run) {
    return {
      title: '描述你的游戏，专家团随时待命',
      desc: '在专家团页写下玩法与风格，制作人会拆解任务，调度策划、美术、程序与 QA 协作完成。',
      tone: 'idle',
      done: 0,
      current: 0,
    }
  }
  const total = run.tasks.length
  const finished = run.tasks.filter((t) => t.status === 'completed').length
  const running = run.tasks.filter((t) => t.status === 'running')
  const qaBusy = running.some((t) => t.role === 'qa')
  switch (run.status) {
    case 'queued':
    case 'planning':
      return { title: '制作人正在拆解需求、规划任务', desc: run.prompt, tone: 'busy', done: 1, current: 1 }
    case 'awaiting_approval':
      return { title: '计划已拟好，请在专家团页确认', desc: run.plan_proposal?.summary || run.prompt, tone: 'warn', done: 1, current: 1 }
    case 'running':
      return {
        title: `专家团制作中 · ${finished} / ${total} 个任务完成`,
        desc: running.length ? `正在进行：${running.map((t) => t.title).join('、')}` : run.plan_summary || run.prompt,
        tone: 'busy',
        done: qaBusy ? 3 : 2,
        current: qaBusy ? 3 : 2,
      }
    case 'completed':
      if (run.acceptance && run.acceptance.scope !== 'game') {
        return { title: '本轮制作完成', desc: run.summary || '本次修改已按清单验收，可查看成果与未验证项。', tone: 'done', done: 5, current: 5 }
      }
      return project.preview_url
        ? { title: '制作完成，可以试玩了', desc: run.summary || '最新版本已生成预览，打开试玩页体验。', tone: 'done', done: 5, current: 5 }
        : {
            title: '制作完成',
            desc: run.summary || '可在工程页运行或导出 Web 版本，生成试玩预览。',
            tone: 'done',
            done: 4,
            current: 4,
          }
    case 'incomplete': {
      const unfinishedWork = run.tasks.some((t) => t.role !== 'qa' && t.status !== 'completed')
      return {
        title: '本次制作未完成',
        desc: run.error || '仍有任务或验收未通过，请查看制作记录后继续完善。',
        tone: 'warn',
        done: unfinishedWork ? 2 : 3,
        current: unfinishedWork ? 2 : 3,
      }
    }
    case 'failed':
      return { title: '本次运行失败', desc: run.error || '查看实时动态了解失败原因，修改需求后重新开始。', tone: 'bad', done: 1, current: 2 }
    case 'interrupted':
      return { title: '本次运行等待恢复', desc: run.error || '在制作记录中继续本次运行。', tone: 'warn', done: 1, current: 2 }
    case 'cancelled':
      return { title: '本次运行已取消', desc: '已完成的任务产出会保留，可以继续给专家团布置任务。', tone: 'bad', done: 1, current: 2 }
  }
}

type Props = {
  project: Project
  tab: Tab
  onTab: (tab: Tab) => void
  onProjectUpdated: (p: Project) => void
  onError: (message: string) => void
  onDeleted: () => void
}

export default function ProjectView({ project, tab, onTab, onProjectUpdated, onError, onDeleted }: Props) {
  const { engines } = useMeta()
  const notify = useToast()
  const { subscribe, connected } = useProjectEvents(project.id)
  const [latest, setLatest] = useState<Run | null>(null)
  const [editing, setEditing] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const latestRef = useRef<Run | null>(null)
  const tabsRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const keepVisible = () => {
      const strip = tabsRef.current
      const selected = strip?.querySelector<HTMLButtonElement>('[aria-selected="true"]')
      if (!strip || !selected) return
      const outer = strip.getBoundingClientRect(), inner = selected.getBoundingClientRect()
      if (inner.left < outer.left) strip.scrollLeft -= outer.left - inner.left
      else if (inner.right > outer.right) strip.scrollLeft += inner.right - outer.right
    }
    keepVisible()
    const observer = new ResizeObserver(keepVisible)
    if (tabsRef.current) observer.observe(tabsRef.current)
    return () => observer.disconnect()
  }, [tab])
  // 试玩页“让专家修复”生成的文字，交给专家团页放进输入框。
  const [draft, setDraft] = useState('')
  const clearDraft = useCallback(() => setDraft(''), [])
  const askFix = useCallback((text: string) => {
    setDraft(text)
    onTab('team')
  }, [onTab])
  latestRef.current = latest

  const refreshProject = useCallback(async () => {
    try {
      onProjectUpdated(await api.project(project.id))
    } catch {
      /* ignore transient errors */
    }
  }, [project.id, onProjectUpdated])

  const loadLatest = useCallback(async () => {
    try {
      const runs = await api.runs(project.id)
      setLatest(runs.sort(byCreatedDesc)[0] ?? null)
    } catch {
      /* the team tab reports run errors */
    }
  }, [project.id])

  useEffect(() => {
    loadLatest()
  }, [loadLatest])

  useEvents(subscribe, (ev) => {
    if (ev.type === 'connection.restored') { loadLatest(); refreshProject() }
    if (ev.type === 'project.updated') refreshProject()
    // Runs and builds may change preview_url / updated_at.
    if (ev.type === 'run.status' && TERMINAL_RUN_STATUSES.includes(ev.data.status)) refreshProject()
    if (!ev.run_id) return
    if (latestRef.current?.id === ev.run_id) setLatest((r) => (r && r.id === ev.run_id ? reduceRun(r, ev) : r))
    else if (ev.type === 'run.status') loadLatest()
  })

  const remove = async () => {
    const message = project.workspace_path
      ? `确定移除项目「${project.name}」？自选文件夹中的源码会保留，若境中的运行记录、版本历史和未导入工程的资产将被删除。`
      : `确定删除项目「${project.name}」？该操作会删除全部工程文件与资产，无法恢复。`
    if (!confirm(message)) return
    try {
      await api.deleteProject(project.id)
      onDeleted()
    } catch (e) {
      onError('删除失败：' + errMsg(e))
    }
  }

  const openDirectory = async () => {
    if (!project.directory) return
    try {
      if (window.ruojing?.openPath) {
        const error = await window.ruojing.openPath(project.directory)
        if (error) throw new Error(error)
      } else {
        await navigator.clipboard.writeText(project.directory)
        notify('工程路径已复制')
      }
    } catch (e) { onError('无法打开或复制工程路径：' + errMsg(e)) }
  }

  const download = async () => {
    if (downloading) return
    setDownloading(true)
    try {
      const blob = await api.downloadProject(project.id)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${project.name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')}-source.zip`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      notify('工程源码已打包下载')
    } catch (e) { onError(errMsg(e)) }
    finally { setDownloading(false) }
  }

  const navigateTabs = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const next = event.key === 'ArrowRight' ? (index + 1) % TABS.length
      : event.key === 'ArrowLeft' ? (index - 1 + TABS.length) % TABS.length
      : event.key === 'Home' ? 0
      : event.key === 'End' ? TABS.length - 1
      : null
    if (next === null) return
    event.preventDefault()
    onTab(TABS[next].id)
    event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus()
  }

  const progress = progressOf(latest, project)
  const active = latest ? ACTIVE_RUN_STATUSES.includes(latest.status) : false
  const incomplete = latest?.status === 'incomplete'
  const EngineIcon = engineIcon(project.engine)
  const SummaryIcon = progress.tone === 'bad' || progress.tone === 'warn' ? AlertCircle : progress.tone === 'busy' ? LoaderCircle : progress.tone === 'done' ? CheckCheck : Sparkles

  return (
    <div className="project-page">
      <header className="project-header">
        <div className="project-heading">
          <span className="project-avatar" aria-hidden="true"><EngineIcon size={24} strokeWidth={1.6} /></span>
          <div className="project-heading-text">
            <div className="title-line">
              <h1>{project.name}</h1>
              <span className="version-tag">{project.dimension.toUpperCase()}</span>
              <span className={'status-chip ' + (active ? 'busy' : incomplete ? 'warn' : project.preview_url ? 'good' : '')}>
                <i />
                {active ? '制作中' : incomplete ? '未完成' : project.preview_url ? '可试玩' : latest ? '待继续' : '待开始'}
              </span>
            </div>
            {project.description && <p className="project-lede" title={project.description}>{project.description}</p>}
            <div className="project-meta">
              <span>{engineName(engines, project.engine)}</span>
              <i />
              <span>创建于 {fmtRelative(project.created_at)}</span>
              <i />
              <span>更新于 {fmtRelative(project.updated_at)}</span>
            </div>
            {project.directory && <span className="project-directory" title={project.directory}>工程位置：{project.directory}</span>}
          </div>
        </div>
        <div className="header-actions">
          {/* 次要操作收进按钮组，主操作（试玩）单独突出 */}
          <div className="action-group" role="group" aria-label="项目操作">
            <button onClick={() => setEditing(true)}><PenLine size={15}/>编辑资料</button>
            {project.directory && <button onClick={openDirectory}><FolderOpen size={15}/>{window.ruojing?.openPath ? '打开文件夹' : '复制路径'}</button>}
            <button onClick={download} disabled={downloading}>
              {downloading ? <LoaderCircle size={15} className="spin"/> : <Download size={15}/>}{downloading ? '打包中…' : '下载工程'}
            </button>
            <span className="action-divider" aria-hidden="true" />
            <button className="icon-only danger-hover" aria-label={project.workspace_path ? '移除项目' : '删除项目'} title={project.workspace_path ? '移除项目（保留源码）' : '删除项目'} onClick={remove}>
              <Trash2 size={16} />
            </button>
          </div>
          {project.preview_url && (
            <ResourceLink className="primary" href={project.preview_url} target="_blank" rel="noreferrer" onClick={() => notify('已在新窗口打开试玩')}>
              <Play size={15} />
              新窗口试玩
              <ExternalLink size={13} />
            </ResourceLink>
          )}
        </div>
      </header>
      {editing && <ProjectDetailsDialog project={project} onClose={() => setEditing(false)} onSaved={(updated) => {
        onProjectUpdated(updated); setEditing(false); notify('项目资料已保存')
      }}/>}

      <section className={'production-summary ' + progress.tone}>
        <div className="summary-main">
          <span className="summary-icon">
            <SummaryIcon size={19} className={progress.tone === 'busy' ? 'spin' : ''} />
          </span>
          <div aria-live="polite">
            <strong>{progress.title}</strong>
            <p>{progress.desc}</p>
          </div>
          <span className="summary-count">第 <b>{Math.min(progress.current + 1, STEPS.length)}</b> / {STEPS.length} 步</span>
          {tab !== 'team' && (
            <button className="text-button" onClick={() => onTab('team')}>
              查看制作过程
              <ArrowDownToLine size={14} />
            </button>
          )}
        </div>
        <ol className="workflow" aria-label="制作流程">
          {STEPS.map((label, i) => {
            const done = i < progress.done
            const current = !done && i === progress.current
            return (
              <li key={label} className={'step' + (done ? ' done' : current ? ' current' : '')} aria-current={current ? 'step' : undefined}>
                <i aria-hidden="true" />
                <span><b>{done ? <Check size={11} strokeWidth={3} /> : i + 1}</b>{i === STEPS.length - 1 && latest?.acceptance?.scope !== undefined && latest.acceptance.scope !== 'game' ? '查看成果' : label}</span>
              </li>
            )
          })}
        </ol>
      </section>

      <div className="project-toolbar">
        <div ref={tabsRef} className="project-tabs" role="tablist" aria-label="项目视图">
          {TABS.map(({ id, label, icon: Icon }, index) => (
            <button
              key={id}
              id={`project-tab-${id}`}
              role="tab"
              aria-selected={tab === id}
              aria-controls="project-view-panel"
              tabIndex={tab === id ? 0 : -1}
              className={tab === id ? 'active' : ''}
              onClick={() => onTab(id)}
              onKeyDown={(event) => navigateTabs(event, index)}
            >
              <Icon size={15} />
              {label}
            </button>
          ))}
        </div>
        <span className={'live-state' + (connected ? ' online' : '')} title={connected ? '实时连接正常' : '实时连接断开，正在重连…'}>
          <i />
          {connected ? '实时同步' : '重连中…'}
        </span>
      </div>

      <div className="tab-body" id="project-view-panel" role="tabpanel" aria-labelledby={`project-tab-${tab}`}>
        {tab === 'team' && <TeamPanel project={project} subscribe={subscribe} onOpenTab={onTab} draft={draft} onDraftConsumed={clearDraft} />}
        {tab === 'assets' && <AssetsPanel project={project} subscribe={subscribe} />}
        {tab === 'workspace' && <WorkspacePanel project={project} subscribe={subscribe} onBuilt={refreshProject} />}
        {tab === 'play' && <PlayPanel project={project} onRefresh={refreshProject} onOpenTab={onTab} onAskFix={askFix} />}
        {tab === 'commerce' && <CommercePanel key={project.id} project={project} active={active} />}
        {tab === 'history' && <HistoryPanel key={project.id} project={project} subscribe={subscribe} onRestored={refreshProject} />}
        {tab === 'context' && <WorkspaceSettingsPanel key={project.id} project={project} subscribe={subscribe} onHistory={() => onTab('history')} onRuns={() => onTab('team')}/>}
      </div>
    </div>
  )
}
