import { useConfirm } from '../shared/ConfirmDialog'
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import {
  Boxes,
  BrainCircuit,
  Archive,
  Code2,
  Ellipsis,
  ExternalLink,
  FolderOpen,
  FolderLock,
  Download,
  PenLine,
  Gamepad2,
  History,
  LoaderCircle,
  Layers,
  Play,
  Store,
  Upload,
  Trash2,
  Users,
  Workflow,
} from 'lucide-react'
import { api, errMsg, saveDownload } from '../../api'
import { emptyDoc } from '../../canvas'
import { hasDesignEdits, readDrafts } from '../../canvas-reliability'
import { mergeExtraction } from '../../canvas-workbench'
import { hasWebDelivery } from '../../publishing'
import { ResourceLink } from '../shared/Resource'
import { useEvents, type Subscribe } from '../../events'
import { reduceRun } from '../../feed'
import { useMeta } from '../../meta'
import { projectStatus } from '../../progress'
import { ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES, type Project, type ProjectChatSelection, type Run } from '../../types'
import { engineIcon, engineName, fmtRelative, useToast, type Tab } from '../../ui'
import type { ChatNavigation } from '../team/ConversationBar'
import TeamPanel from '../team/TeamPanel'
import AssetsPanel from './AssetsPanel'
import WorkspacePanel from './WorkspacePanel'
import PlayPanel, { type PlayAction } from './PlayPanel'
import GameMindPanel from './GameMindPanel'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import ProjectDetailsDialog from './ProjectDetailsDialog'
import CommercePanel from './CommercePanel'
import HistoryPanel from './HistoryPanel'
import WorkspaceSettingsPanel from './WorkspaceSettingsPanel'
import UndoRunButton from './UndoRunButton'
import PublishDialog from './PublishDialog'
import TemplateDialog from '../home/TemplateDialog'
import VerificationPanel from './VerificationPanel'
import '../home/creation-workbench.css'
import '../shared/directory-field.css'
import type { IterationDraft } from '../../types'
import type { CapabilitySettings, DoctorSettings } from '../../types'
import PublishPlatformDialog from './PublishPlatformDialog'
import { releasePlatformPrompt, type GameReleasePlatform } from '../../platform-publishing'

const TABS: { id: Tab; label: string; icon: typeof Users }[] = [
  { id: 'team', label: '创作', icon: Users },
  { id: 'gamemind', label: 'GameMind', icon: BrainCircuit },
  { id: 'assets', label: '资产库', icon: Boxes },
  { id: 'workspace', label: '工程', icon: Code2 },
  { id: 'play', label: '试玩', icon: Gamepad2 },
  { id: 'history', label: '版本历史', icon: History },
  { id: 'context', label: '工作空间', icon: FolderLock },
  { id: 'commerce', label: '商业化', icon: Store },
]

type Props = {
  project: Project
  compactActions: boolean
  chatNavigation: ChatNavigation
  /** 本项目的事件连接，由 App 持有 */
  events: { subscribe: Subscribe; connected: boolean }
  tab: Tab
  chatFocused: boolean
  onChatFocusChange: (focused: boolean) => void
  initialRunId?: string
  onChatSelected: (chat: ProjectChatSelection) => void
  onOpenRun: (runId?: string) => void
  initialDraft?: string
  onInitialDraftConsumed?: () => void
  onTab: (tab: Tab) => void
  source?: SourceLocation
  onOpenSource: (source: SourceLocation) => void
  onOpenCanvas: (nodeId?: string) => void
  onOpenComponents: () => void
  onPublishToCommunity: (projectId: string, scope: 'full' | 'trial') => void
  onForked: (project: Project, tab?: 'history' | 'play') => void
  onProjectUpdated: (p: Project) => void
  onError: (message: string) => void
  onDeleted: () => void
  onConfigure: (tab: DoctorSettings | CapabilitySettings | 'knowledge') => void
}

export default function ProjectView({ project, chatNavigation, compactActions: compact, events, tab, chatFocused, onChatFocusChange, initialRunId, onChatSelected, onOpenRun, initialDraft, onInitialDraftConsumed, onTab,
  source, onOpenSource, onOpenCanvas, onOpenComponents, onPublishToCommunity, onProjectUpdated, onForked, onError, onDeleted, onConfigure }: Props) {
  const compactActions = compact && tab !== 'team'
  const confirm = useConfirm()
  const { engines } = useMeta()
  const notify = useToast()
  const { subscribe, connected } = events
  const [latest, setLatest] = useState<Run | null>(null)
  const [editing, setEditing] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [publishingToPlatform, setPublishingToPlatform] = useState(false)
  const [savingTemplate, setSavingTemplate] = useState(false)
  const [versionTick, setVersionTick] = useState(0)
  const [playAction, setPlayAction] = useState<PlayAction>()
  useEffect(() => { if (tab === 'play') setPlayAction(undefined) }, [tab])
  const [downloading, setDownloading] = useState<'source' | 'creator' | null>(null)
  const latestRef = useRef<Run | null>(null)
  const latestRequest = useRef(0)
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
  const [draft, setDraft] = useState(initialDraft ?? '')
  const [iterationDraft, setIterationDraft] = useState<IterationDraft | null>(null)
  const clearDraft = useCallback(() => { setDraft(''); setIterationDraft(null); onInitialDraftConsumed?.() }, [onInitialDraftConsumed])
  const nextIteration = useCallback((value: IterationDraft) => { setDraft(''); setIterationDraft(value); onTab('team') }, [onTab])
  const askFix = useCallback((text: string) => {
    setIterationDraft(null)
    setDraft(text)
    onTab('team')
  }, [onTab])
  const preparePlatformRelease = useCallback((platform: GameReleasePlatform) => {
    setPublishingToPlatform(false)
    setIterationDraft(null)
    setDraft(releasePlatformPrompt(platform))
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
    const ticket = ++latestRequest.current
    try {
      const page = await api.runsPage(project.id, null, 1)
      const run = page.items[0] ? await api.run(page.items[0].id) : null
      if (ticket === latestRequest.current) setLatest(run)
    } catch {
      /* the team tab reports run errors */
    }
  }, [project.id])

  useEffect(() => {
    loadLatest()
    // 事件连接在离开项目页期间一直开着，回来时不会再收到 connection.restored，这里补上那次项目信息刷新。
    if (connected) refreshProject()
    return () => { latestRequest.current++ }
  }, [loadLatest])

  async function syncProducedGame() {
    const result = await api.productionCanvas(project.id)
    if (!result || readDrafts(localStorage, project.id).some(hasDesignEdits)) return
    const saved = await api.canvas(project.id)
    if (saved.doc?.game_source_revision === result.source_revision) return
    const merged = mergeExtraction(saved.doc ?? emptyDoc(), result, {}, project.description ?? '')
    if (!merged.conflicts.length && merged.doc.nodes.length <= 400 && merged.doc.edges.length <= 1200) {
      await api.saveCanvas(project.id, merged.doc, saved.revision, result.source_revision)
    }
  }

  useEvents(subscribe, (ev) => {
    if (ev.type === 'project.version' && ev.data.kind === 'run_end' && ev.data.run_status === 'completed'
        && ev.data.purpose !== 'verification') {
      void syncProducedGame().catch(() => {}) // Opening the canvas retries and shows any outstanding error.
    }
    if (['file.updated', 'project.version', 'project.restored'].includes(ev.type)
      || (tab === 'gamemind' && ['asset.created', 'project.memory', 'connection.restored'].includes(ev.type))) setVersionTick(value => value + 1)
    if (ev.type === 'connection.restored') { loadLatest(); refreshProject() }
    if (['project.updated', 'project.restored', 'project.version'].includes(ev.type)) refreshProject()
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
    if (!await confirm(message)) return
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

  const download = async (kind: 'source' | 'creator') => {
    if (downloading) return
    setDownloading(kind)
    try {
      const blob = kind === 'creator' ? await api.exportCreatorProject(project.id) : await api.downloadProject(project.id)
      saveDownload(blob, `${project.name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')}-${kind}.zip`)
      notify(kind === 'creator' ? '已导出创作归档，可在另一台电脑的「我的项目」恢复' : '工程源码已打包下载')
    } catch (e) { onError(errMsg(e)) }
    finally { setDownloading(null) }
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

  const status = projectStatus(latest, project)
  const active = latest ? ACTIVE_RUN_STATUSES.includes(latest.status) : false
  // 其他标签页不再展示完整进度，专家团标签上的圆点提示正在制作或等待处理。
  const teamSignal = status.tone === 'busy' || status.tone === 'warn' ? status : null
  const EngineIcon = engineIcon(project.engine)
  const folderAction = window.ruojing?.openPath ? '打开文件夹' : '复制路径'
  const verification = (actions?: HTMLDivElement | null) => hasWebDelivery(project) && <VerificationPanel
    project={project} latest={latest} subscribe={subscribe} active={active} actions={actions}
    compact={tab === 'team'} onBuilt={refreshProject} signal={`${latest?.id}:${latest?.status}:${versionTick}`} onAskFix={askFix}
    onRun={id => { onOpenRun(id); void loadLatest() }}/>

  const header = (
    <header className="project-header">
      <div className="project-heading">
        <span className="project-avatar" aria-hidden="true"><EngineIcon size={22} strokeWidth={1.6} /></span>
        <div className="project-heading-text">
          <div className="title-line">
            <h1 title={project.name}>{project.name}</h1>
            <span className="version-tag">{project.dimension.toUpperCase()}</span>
            <span className={'status-chip ' + status.tone}>
              <i />
              {status.label}
            </span>
          </div>
          {project.description && <p className="project-lede" title={project.description}>{project.description}</p>}
          <div className="project-meta">
            <span>{engineName(engines, project.engine)}</span>
            <i />
            <span title={`创建于 ${fmtRelative(project.created_at)}`}>更新于 {fmtRelative(project.updated_at)}</span>
            {project.directory && <>
              <i />
              <span className="project-directory" title={project.directory}><FolderOpen size={13} aria-hidden="true" /><span>{project.directory}</span></span>
            </>}
          </div>
        </div>
      </div>
      <div className="header-actions">
        {compactActions && <button type="button" className="secondary project-more" popoverTarget="project-management" aria-label="更多项目操作" title="更多项目操作"><Ellipsis size={18} /></button>}
        <div className="action-group" id="project-management" popover={compactActions ? 'auto' : undefined} role="group" aria-label="项目操作"
          onClick={event => {
            if (event.currentTarget.matches(':popover-open') && (event.target as Element).closest('button')) event.currentTarget.hidePopover()
          }}>
          <button onClick={() => setEditing(true)} title="编辑资料"><PenLine size={15}/><span className="action-label">编辑资料</span></button>
          <button onClick={() => setSavingTemplate(true)} title="保存为模板"><Layers size={15}/><span className="action-label">保存为模板</span></button>
          {project.directory && <button onClick={openDirectory} title={`${folderAction}：${project.directory}`}><FolderOpen size={15}/><span className="action-label">{folderAction}</span></button>}
          <button onClick={() => void download('source')} disabled={!!downloading} title="下载工程源码">
            {downloading === 'source' ? <LoaderCircle size={15} className="spin"/> : <Download size={15}/>}<span className="action-label">下载源码</span>
          </button>
          <button onClick={() => void download('creator')} disabled={!!downloading || active} title="导出源码、项目设置、素材与版本历史，在另一台电脑继续创作">
            {downloading === 'creator' ? <LoaderCircle size={15} className="spin"/> : <Archive size={15}/>}<span className="action-label">导出创作归档</span>
          </button>
          <span className="action-divider" aria-hidden="true" />
          <button className="icon-only danger-hover" aria-label={project.workspace_path ? '移除项目' : '删除项目'} title={project.workspace_path ? '移除项目（保留源码）' : '删除项目'} onClick={remove}>
            <Trash2 size={16} />{(compactActions || tab === 'team') && (project.workspace_path ? '移除项目' : '删除项目')}
          </button>
        </div>
        <button type="button" className="secondary project-canvas" title="打开创作画布" onClick={() => onOpenCanvas()}><Workflow size={15} />画布</button>
        {hasWebDelivery(project) ? <button className="secondary" onClick={() => setPublishing(true)}><Upload size={15}/>发布作品</button>
          : <button type="button" className={project.preview_url ? 'secondary' : 'primary'} disabled={active} onClick={() => setPublishingToPlatform(true)}>
            <Store size={15}/>发布到平台
          </button>}
        {project.preview_url && (
          <ResourceLink className="primary project-play" href={project.preview_url} target="_blank" rel="noreferrer" onClick={() => notify('已在新窗口打开试玩')}>
            <Play size={15} />
            <span><span className="project-play-prefix">新窗口</span>试玩</span>
            <ExternalLink size={13} />
          </ResourceLink>
        )}
      </div>
    </header>
  )
  const toolbar = (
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
            {id === 'team' && teamSignal && <>
              <span className={'tab-signal ' + teamSignal.tone} aria-hidden="true" />
              <span className="sr-only">（{teamSignal.label}）</span>
            </>}
          </button>
        ))}
      </div>
      <span className={'live-state' + (connected ? ' online' : '')} title={connected ? '实时连接正常' : '实时连接断开，正在重连…'}>
        <i />
        {connected ? '实时同步' : '重连中…'}
      </span>
    </div>
  )

  return (
    <div className={'project-page' + (tab === 'team' ? ' is-team' : '')}>
      {tab === 'team' ? (
        <div className="chat-project-menu" id="chat-project-menu" popover="auto" aria-label="项目工具"
          onClick={event => {
            if ((event.target as Element).closest('button, a')) event.currentTarget.hidePopover()
          }}>
          {toolbar}
          {header}
        </div>
      ) : header}
      {editing && <ProjectDetailsDialog project={project} onClose={() => setEditing(false)} onSaved={(updated) => {
        onProjectUpdated(updated); setEditing(false); notify('项目资料已保存')
      }}/>}
      {publishingToPlatform && <PublishPlatformDialog active={active} onClose={() => setPublishingToPlatform(false)} onSelect={preparePlatformRelease}/>}
      {publishing && (
        <PublishDialog
          project={project}
          active={active}
          onClose={() => setPublishing(false)}
          onCommerce={() => { setPublishing(false); onTab('commerce') }}
          onCommunity={scope => { setPublishing(false); onPublishToCommunity(project.id, scope) }}
        />
      )}
      {savingTemplate && <TemplateDialog project={project} onClose={() => setSavingTemplate(false)} onSaved={template => {
        setSavingTemplate(false); notify(`「${template.name}」已保存，可在首页「我的创作模板」中使用。`)
      }}/>}

      {tab !== 'team' && toolbar}
      {tab !== 'team' && tab !== 'gamemind' && verification()}
      <div className="tab-body" id="project-view-panel" role="tabpanel" aria-labelledby={`project-tab-${tab}`}>
        {tab === 'team' && <>
          <TeamPanel workspace={{ ...chatNavigation, compact, connected,
            controls: <>
              <button type="button" className="primary chat-play" onClick={() => onTab('play')}><Play size={15}/>试玩</button>
              <button type="button" className="icon-button project-more" popoverTarget="chat-project-menu" aria-label="更多项目操作" title="画布、工程、版本与项目操作"><Ellipsis size={19}/></button>
            </>,
            verification: (runId, actions) => (
              <div className="creation-toolbar">
                {verification(runId === latest?.id ? actions : null)}
                <UndoRunButton pid={project.id} active={active} onRestored={refreshProject} onHistory={() => onTab('history')}/>
              </div>
            ),
          }} project={project} subscribe={subscribe} onChatSelected={onChatSelected}
            chatFocused={chatFocused} onChatFocusChange={onChatFocusChange}
            initialRunId={initialRunId} onOpenRun={onOpenRun}
            onOpenTab={onTab} onConfigure={onConfigure} draft={draft} iterationDraft={iterationDraft} onDraftConsumed={clearDraft}/>
        </>}
        {tab === 'gamemind' && <GameMindPanel project={project} active={active} versionSignal={`${latest?.id}:${latest?.status}:${versionTick}`}
          onOpenTab={onTab} onCanvas={onOpenCanvas} onKnowledge={() => onConfigure('knowledge')} onOpenSource={onOpenSource} onRefresh={refreshProject}
          onAskFix={askFix} onIterationDraft={nextIteration} onPrototype={child => onForked(child, 'play')}
          onPlay={action => { setPlayAction(action); onTab('play') }} />}
        {tab === 'assets' && <AssetsPanel project={project} subscribe={subscribe} onOpenComponents={onOpenComponents} />}
        {tab === 'workspace' && <WorkspacePanel project={project} subscribe={subscribe} onBuilt={refreshProject} onPlay={() => onTab('play')} source={source} />}
        {tab === 'play' && <PlayPanel project={project} initialAction={playAction} active={active} versionSignal={`${latest?.id}:${latest?.status}:${versionTick}`} onRefresh={refreshProject} onOpenTab={onTab}
          onAskFix={askFix} onIterationDraft={nextIteration} onOpenCanvasNode={onOpenCanvas} onOpenSource={onOpenSource}
          onPrototype={child => onForked(child, 'play')} />}
        {tab === 'commerce' && <CommercePanel key={project.id} project={project} active={active} />}
        {tab === 'history' && <HistoryPanel key={project.id} project={project} subscribe={subscribe} onRestored={refreshProject} onForked={onForked} />}
        {tab === 'context' && <WorkspaceSettingsPanel key={project.id} project={project} subscribe={subscribe} onHistory={() => onTab('history')} onRuns={() => onTab('team')}
          onOpenRun={onOpenRun} onAskFix={askFix} onConfigure={onConfigure} onPlay={project.preview_url ? () => onTab('play') : undefined}/>}
      </div>
    </div>
  )
}
