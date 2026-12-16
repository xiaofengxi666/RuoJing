import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, Blocks, CheckCircle2, ChevronRight, Code2, Package, PanelLeft, Store, Users, WandSparkles, X } from 'lucide-react'
import { API_BASE, api, errMsg, type CloudModelStatus } from './api'
import { MetaContext, modelConnectionReady, type LlmInfo, type Meta } from './meta'
import type { Engine, Project, ProjectChatSelection, Providers, Role, Settings } from './types'
import { useProjectEvents } from './events'
import { draftStore } from './drafts'
import { computerUseRequest } from './intent'
import { TAB_LABEL, ToastContext, nameFromPrompt, type Tab } from './ui'
import Rail from './components/shell/Rail'
import Sidebar from './components/shell/Sidebar'
import ProjectsPage from './components/project/ProjectsPage'
import UpdatesPage from './components/settings/UpdatesPage'
import GuidePage from './components/shell/GuidePage'
import NewProjectDialog from './components/project/NewProjectDialog'
import HomePage, { HOME_DRAFT_KEY, type CreationRequest } from './components/home/HomePage'
import { uploadAttachments } from './components/team/ComposerAttachments'
import CommunityPage from './components/community/CommunityPage'
import ModelSelector from './components/shell/ModelSelector'
import TaskInbox from './components/team/TaskInbox'
import FloatingPet from './components/shell/FloatingPet'
import CapabilityPage from './components/ecosystem/CapabilityPage'
import type { EffectFamily } from './pixel-effects'
import { continueCreation, creationRequestKey, readCreations, removeCreation, saveCreation, type CreationAttempt } from './creation-recovery'
import type { SourceLocation } from './components/canvas/RuntimeEntityTrace'
import { ecosystemArea, LAST_PROJECT_KEY, libraryView } from './workspace-routes'
import { useWorkspaceRouter, WorkspaceGuards } from './useWorkspaceRouter'
import { isUnbuiltDraft } from './canvas-blueprint'
import './components/home/creation-recovery.css'

const PixelEffectsPage = lazy(() => import('./components/effects/PixelEffectsPage'))
const GameEffectsPage = lazy(() => import('./components/effects/GameEffectsPage'))
const EffectArenaPage = lazy(() => import('./components/effects/EffectArenaPage'))
const DevelopmentPage = lazy(() => import('./components/ecosystem/DevelopmentPage'))
const FirstRunSetup = lazy(() => import('./components/shell/FirstRunSetup'))
const ProjectView = lazy(() => import('./components/project/ProjectView'))
const SettingsPage = lazy(() => import('./components/settings/SettingsPage'))
const CanvasPage = lazy(() => import('./components/canvas/CanvasPage'))
const GameComponentsPage = lazy(() => import('./components/project/GameComponentsPage'))
const TemplatesPage = lazy(() => import('./components/templates/TemplatesPage'))
const AssetsHubPage = lazy(() => import('./components/assets/AssetsHubPage'))

const SIDEBAR_KEY = 'ruojing.sidebarCollapsed'
const CREATION_SCOPE = API_BASE || window.location.origin
// 特效页按需加载，面包屑只取分类名，不在首屏引入特效渲染代码。
const EFFECT_FAMILY_LABEL: Record<EffectFamily | 'arena', string> = { pixel: '像素特效', '2d': '2D 特效', '3d': '3D 特效', own: '自制特效', arena: '特效训练场' }
const ECOSYSTEM_SECTIONS = [
  { id: 'market', label: '扩展市场', icon: Store, target: { kind: 'extensions' } },
  { id: 'installed', label: '我的扩展', icon: Blocks, target: { kind: 'extensions', section: 'manage' } },
  { id: 'experts', label: '专家团队', icon: Users, target: { kind: 'experts' } },
  { id: 'development', label: '生态开发', icon: Code2, target: { kind: 'development' } },
] as const
const ASSET_SECTIONS = [
  { kind: 'assets', label: '我的产物', icon: Package },
  { kind: 'effects', label: '游戏特效', icon: WandSparkles },
  { kind: 'components', label: '游戏组件', icon: Blocks },
] as const

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [rememberedPid, setRememberedPid] = useState<string | null>(() => localStorage.getItem(LAST_PROJECT_KEY))
  const [selectedChat, setSelectedChat] = useState<ProjectChatSelection | null>(null)
  const [chatList, setChatList] = useState<HTMLDivElement | null>(null)
  const [petProject, setPetProject] = useState<string | null>(null)
  const { view, navigate: setView, register } = useWorkspaceRouter()
  const routePid = view.kind === 'project' || view.kind === 'canvas' || view.kind === 'components' ? view.pid : undefined
  const selectedPid = routePid ?? rememberedPid
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(SIDEBAR_KEY) === '1')
  const [compact, setCompact] = useState(() => window.matchMedia('(max-width: 1100px)').matches)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const sidebarVisible = compact ? mobileNavOpen : !collapsed
  const [showNew, setShowNew] = useState<'create' | 'open' | null>(null)
  const [creating, setCreating] = useState(false)
  const creationBusy = useRef(false)
  const [pendingCreations, setPendingCreations] = useState<CreationAttempt[]>([])
  const pendingCreationsRef = useRef<CreationAttempt[]>([])
  const [recoveryReady, setRecoveryReady] = useState(false)
  const [templateDraft, setTemplateDraft] = useState<{ pid: string; text: string } | null>(null)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')
  const [quickDrawer, setQuickDrawer] = useState(false)
  const toastTimer = useRef<number | undefined>(undefined)

  useEffect(() => {
    const onShortcut = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === '\\' || e.code === 'Backslash')) {
        e.preventDefault()
        setQuickDrawer(open => !open)
      } else if (e.key === 'Escape' && quickDrawer) {
        setQuickDrawer(false)
      }
    }
    window.addEventListener('keydown', onShortcut)
    return () => window.removeEventListener('keydown', onShortcut)
  }, [quickDrawer])

  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (draftStore.writing) { event.preventDefault(); event.returnValue = '' }
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [])

  useEffect(() => {
    const media = window.matchMedia('(max-width: 1100px)')
    const update = () => { setCompact(media.matches); setMobileNavOpen(false) }
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  useEffect(() => { setMobileNavOpen(false) }, [view, selectedPid])

  useEffect(() => {
    if (!compact || !mobileNavOpen) return
    const previous = document.activeElement as HTMLElement | null
    const sidebar = document.getElementById('workspace-sidebar')
    const focusable = () => Array.from(sidebar?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input') ?? []).filter(el => el.getClientRects().length)
    focusable()[0]?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.activeElement?.closest('[role="dialog"]:not(#workspace-sidebar), [role="menu"]') || sidebar?.querySelector(':popover-open')) return
      if (e.key === 'Escape') setMobileNavOpen(false)
      if (e.key !== 'Tab') return
      const items = focusable()
      const first = items[0], last = items.at(-1)
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus() }
    }
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); previous?.focus() }
  }, [compact, mobileNavOpen])

  const [roles, setRoles] = useState<Role[]>([])
  const [engines, setEngines] = useState<Engine[]>([])
  const [providers, setProviders] = useState<Providers>({ image: [], video: [], model3d: [], tts: [] })
  const [cloudModel, setCloudModel] = useState<CloudModelStatus | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [onboardingRequired, setOnboardingRequired] = useState(false)
  const [showModelSetup, setShowModelSetup] = useState(false)
  const [changingModel, setChangingModel] = useState(false)
  const modelSavePending = useRef(false)
  const llm = useMemo<LlmInfo>(() => {
    if (cloudModel?.active) return { model: cloudModel.model ?? '', configured: !!cloudModel.signed_in }
    return settings ? { model: settings.llm.model, configured: modelConnectionReady(settings.llm) } : null
  }, [cloudModel, settings])

  const applySettings = useCallback((s: Settings) => {
    setSettings(s)
  }, [])

  const modelSetupRequired = !!(onboardingRequired || cloudModel?.enabled) && !!settings && llm?.configured === false
  const promptForModel = useCallback(() => {
    if (!modelSetupRequired) return false
    setShowModelSetup(true)
    return true
  }, [modelSetupRequired])

  const reloadMeta = useCallback(() => {
    api.roles().then(setRoles).catch(() => {})
    api.engines().then(setEngines).catch(() => {})
    api.providers().then(setProviders).catch(() => {})
    api
      .getSettings()
      .then(applySettings)
      .catch(() => {})
  }, [applySettings])

  useEffect(() => {
    if (!settings) return
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const apply = () => {
      document.documentElement.dataset.theme = settings.appearance.theme === 'system' ? (media.matches ? 'dark' : 'light') : settings.appearance.theme
      document.documentElement.dataset.reduceMotion = String(settings.appearance.reduce_motion)
    }
    apply(); media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [settings])

  const reloadProjects = useCallback(async () => {
    try {
      setProjects(await api.projects())
      setLoadError(null)
    } catch (e) {
      setLoadError(errMsg(e))
    } finally {
      setLoaded(true)
    }
  }, [])

  useEffect(() => {
    reloadMeta()
    reloadProjects()
    api.cloudModel().then(setCloudModel).catch(() => {})
    api.onboarding().then(result => setOnboardingRequired(result.required)).catch(() => {})
  }, [reloadMeta, reloadProjects])

  const project = projects.find((p) => p.id === selectedPid) ?? null
  const projectChat = !!project && view.kind === 'project' && view.tab === 'team'
  const chatFocused = projectChat && view.chatFocused === true
  useEffect(() => { setPetProject(null) }, [projectChat, selectedPid])
  const changeChatFocus = useCallback((focused: boolean) => {
    setView(current => current.kind === 'project' && current.tab === 'team'
      ? { ...current, chatFocused: focused } : current)
  }, [setView])
  // 当前项目的事件连接放在这里：离开项目页也保持，悬浮星灵才能继续播报进展。
  const events = useProjectEvents(project?.id ?? null)

  useEffect(() => {
    if (!loaded || loadError || !selectedPid) return
    if (project) {
      if (routePid) { setRememberedPid(routePid); localStorage.setItem(LAST_PROJECT_KEY, routePid) }
      return
    }
    if (rememberedPid === selectedPid) { setRememberedPid(null); localStorage.removeItem(LAST_PROJECT_KEY) }
    if (view.kind === 'project') setView({ kind: 'projects' }, true)
    if (view.kind === 'canvas' && routePid) setView({ kind: 'canvas' }, true)
    if (view.kind === 'components' && routePid) setView({ kind: 'components' }, true)
  }, [loaded, loadError, selectedPid, project, routePid, rememberedPid, view.kind, setView])

  const notify = useCallback((text: string) => {
    setToast(text)
    window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(''), 3200)
  }, [])

  useEffect(() => {
    let live = true
    readCreations(CREATION_SCOPE).then(attempts => {
      if (!live) return
      const restored = attempts.map(attempt => ({ ...attempt, error: attempt.error || '上次提交尚未确认，可以继续原请求。' }))
      pendingCreationsRef.current = restored
      setPendingCreations(restored)
    }).catch(e => { if (live) setError('读取暂存的制作任务失败：' + errMsg(e)) })
      .finally(() => { if (live) setRecoveryReady(true) })
    return () => { live = false }
  }, [])

  const rememberCreation = useCallback(async (attempt: CreationAttempt) => {
    const next = [attempt, ...pendingCreationsRef.current.filter(item => item.id !== attempt.id)]
    pendingCreationsRef.current = next; setPendingCreations(next)
    try { await saveCreation(CREATION_SCOPE, attempt) }
    catch { notify('制作请求暂存在当前窗口；浏览器存储不可用，刷新前请完成重试。') }
  }, [notify])

  const dismissCreation = async (id: string) => {
    try {
      await removeCreation(CREATION_SCOPE, id)
      const next = pendingCreationsRef.current.filter(item => item.id !== id)
      pendingCreationsRef.current = next; setPendingCreations(next)
    } catch (e) { setError('关闭暂存任务失败：' + errMsg(e)) }
  }

  const changeModel = useCallback(async (model: string, effort?: Settings['llm']['reasoning_effort']) => {
    if (!settings) return
    if (cloudModel?.active ? model === cloudModel.model :
        model === settings.llm.model && (effort === undefined || effort === settings.llm.reasoning_effort)) return
    if (modelSavePending.current) throw new Error('模型正在切换，请稍后重试')
    modelSavePending.current = true
    setChangingModel(true)
    setError('')
    try {
      if (cloudModel?.active) {
        const status = await api.selectCloudModel(model)
        setCloudModel(status)
        notify(`已切换到 ${status.offers?.find(offer => offer.model === model)?.label || model}`)
        return
      }
      const saved = await api.putSettings({ llm: { model, ...(effort === undefined ? {} : { reasoning_effort: effort }) } })
      applySettings(saved)
      // Reasoning changes keep the picker open and show their confirmation inside it.
      if (effort === undefined) notify(`已切换到 ${saved.llm.model}`)
    } catch (e) {
      throw new Error('切换模型失败：' + errMsg(e))
    } finally {
      modelSavePending.current = false
      setChangingModel(false)
    }
  }, [settings, cloudModel, applySettings, notify])

  const toggleSidebar = (v: boolean) => {
    setCollapsed(v)
    localStorage.setItem(SIDEBAR_KEY, v ? '1' : '0')
  }

  const openProject = (pid: string, tab?: Tab, runId?: string) => {
    setView((v) => ({ kind: 'project', pid, tab: tab ?? (v.kind === 'project' ? v.tab : 'team'), runId }))
  }

  const openSource = (pid: string, source: SourceLocation) => {
    setView({ kind: 'project', pid, tab: 'workspace', source })
  }
  const openCanvas = useCallback((pid: string, replace = false, runId?: string) => setView({ kind: 'canvas', pid, runId }, replace), [setView])

  const openTask = (pid: string, runId?: string) => openProject(pid, runId ? 'team' : 'context', runId)

  const updateProject = useCallback((p: Project) => {
    setProjects((ps) => ps.map((x) => (x.id === p.id ? p : x)))
  }, [])

  const executeCreation = async (attempt: CreationAttempt) => {
    if (creationBusy.current) return
    creationBusy.current = true
    setCreating(true)
    setError('')
    try {
      const result = await continueCreation(attempt, {
        save: rememberCreation,
        createProject: (req, requestId) => {
          const idea = computerUseRequest(req.prompt)?.task ?? req.prompt
          return api.createProject({ name: nameFromPrompt(idea), engine: req.engine,
            dimension: req.dimension, quality: req.quality, creation_stage: req.creation_stage,
            validation_brief: req.validation_brief, description: idea.slice(0, 4000), request_id: requestId })
        },
        projectCreated: p => { setProjects(ps => [p, ...ps.filter(x => x.id !== p.id)]) },
        upload: async (pid, item, requestId) => (await uploadAttachments(pid, [item], undefined, requestId))[0],
        run: (pid, body, requestId) => api.createRun(pid, body, requestId),
      })
      await removeCreation(CREATION_SCOPE, attempt.id).catch(() => notify('任务已启动，暂存记录清理失败；继续原请求会打开同一任务。'))
      const next = pendingCreationsRef.current.filter(item => item.id !== attempt.id)
      pendingCreationsRef.current = next; setPendingCreations(next)
      if (localStorage.getItem(HOME_DRAFT_KEY)?.trim() === attempt.request.prompt.trim()) localStorage.removeItem(HOME_DRAFT_KEY)
      setProjects(ps => [result.project, ...ps.filter(p => p.id !== result.project.id)])
      openCanvas(result.project.id, false, result.run.id)
      notify('制作任务已启动，可在项目中查看进度。')
    } catch (e) {
      const latest = pendingCreationsRef.current.find(item => item.id === attempt.id) ?? attempt
      await rememberCreation({ ...latest, error: (latest.project ? '项目已保留，制作任务提交失败：' : '创建项目失败：') + errMsg(e) })
      if (latest.project) openProject(latest.project.id, 'team')
    } finally {
      setCreating(false)
      creationBusy.current = false
    }
  }

  /** Repeating the same failed home request continues its saved project and uploaded attachments. */
  const startCreation = (request: CreationRequest) => {
    if ((request.runtime ?? 'native') === 'native' && promptForModel()) return
    const key = creationRequestKey(request)
    const attempt = pendingCreationsRef.current.find(item => creationRequestKey(item.request) === key)
      ?? { version: 1 as const, id: crypto.randomUUID(), request, uploaded: {}, error: '' }
    return executeCreation(attempt)
  }

  const blender = providers.model3d.some((p) => p.id === 'parametric' && p.configured)
  const meta = useMemo<Meta>(
    () => ({ roles, engines, providers, llm, cloudModel, setCloudModel, settings, changingModel, changeModel, blender, reloadMeta, modelSetupRequired, promptForModel }),
    [roles, engines, providers, llm, cloudModel, settings, changingModel, changeModel, blender, reloadMeta, modelSetupRequired, promptForModel],
  )

  const openGameEffects = () => setView({ kind: 'effects' })
  const openEffectFamily = (category: EffectFamily | 'arena') => setView({ kind: 'effects', category })
  const openPixelEffects = () => openEffectFamily('pixel')
  const openAssetsHub = () => setView({ kind: 'assets' })
  const openTemplates = () => setView({ kind: 'templates' })
  const assetSection = ASSET_SECTIONS.find(section => section.kind === view.kind)
  const ecosystemSection = ECOSYSTEM_SECTIONS.find(section => section.id === ecosystemArea(view))
  const openEcosystem = () => setView({ kind: 'extensions' })

  const crumbs = () => {
    if (view.kind === 'home') return null
    if (view.kind === 'templates') {
      return <>
        <button onClick={() => setView({ kind: 'home' })}>创作首页</button>
        <ChevronRight size={12} />
        <span>模板库</span>
      </>
    }
    if (view.kind === 'assets') {
      return <>
        <button onClick={() => setView({ kind: 'home' })}>创作首页</button>
        <ChevronRight size={12} />
        <span>我的产物与资产</span>
      </>
    }
    if (view.kind === 'effects') {
      return <>
        <button onClick={() => setView({ kind: 'home' })}>创作首页</button>
        <ChevronRight size={12} />
        <button onClick={openAssetsHub}>资产与产物</button>
        <ChevronRight size={12} />
        {view.category ? <>
          <button onClick={openGameEffects}>游戏特效</button>
          <ChevronRight size={12} /><span>{EFFECT_FAMILY_LABEL[view.category]}</span>
        </> : <span>游戏特效</span>}
      </>
    }
    if (view.kind === 'project' && project) {
      return (
        <>
          <button onClick={() => setView({ kind: 'projects' })}>我的项目</button>
          <ChevronRight size={12} />
          <button onClick={() => openProject(project.id, 'team')}>{project.name}</button>
          <ChevronRight size={12} />
          <span>{TAB_LABEL[view.tab]}</span>
        </>
      )
    }
    if (view.kind === 'projects' || view.kind === 'project') {
      return (
        <>
          <button onClick={() => setView({ kind: 'home' })}>创作首页</button>
          <ChevronRight size={12} />
          <span>我的项目</span>
        </>
      )
    }
    return (
      <>
        <button onClick={() => setView({ kind: 'home' })}>创作首页</button>
        <ChevronRight size={12} />
        {ecosystemSection ? <>
          <button onClick={openEcosystem}>生态与扩展</button>
          <ChevronRight size={12} />
          <span>{ecosystemSection.label}</span>
        </> : <span>{view.kind === 'settings' ? '设置' : view.kind === 'updates' ? '应用更新' : view.kind === 'community' ? '社区' : view.kind === 'canvas' ? '创作画布' : view.kind === 'components' ? '游戏组件' : '使用指南'}</span>}
      </>
    )
  }

  const sidebarToggle = (!sidebarVisible || compact) && view.kind !== 'canvas' && (
    <button className="icon-button sidebar-toggle" aria-label={sidebarVisible ? '收起侧栏' : '展开侧栏'} title={sidebarVisible ? '收起侧栏' : '展开侧栏'} aria-controls="workspace-sidebar" aria-expanded={sidebarVisible} onClick={() => compact ? setMobileNavOpen(open => !open) : toggleSidebar(false)}>
      <PanelLeft size={18} />
    </button>
  )
  const rail = <Rail
            view={view}
            onHome={() => setView({ kind: 'home' })}
            onProjects={() => setView({ kind: 'projects' })}
            onTemplates={openTemplates}
            onAssets={openAssetsHub}
            onSettings={() => setView({ kind: 'settings' })}
            onCommunity={() => setView({ kind: 'community' })}
            onCanvas={() => setView({ kind: 'canvas' })}
            assetsActive={!!assetSection}
            ecosystemActive={!!ecosystemSection}
            onEcosystem={openEcosystem}
          />
  const guide = <button className={'pill guide-pill' + (view.kind === 'guide' ? ' active' : '')}
    onClick={() => setView({ kind: 'guide' })}>使用指南</button>
  const model = view.kind !== 'settings' && view.kind !== 'updates' && <ModelSelector key={view.kind} compact={projectChat} disabled={creating} onSettings={() => setView({ kind: 'settings', tab: 'llm' })} />
  return (
    <WorkspaceGuards.Provider value={register}>
    <MetaContext.Provider value={meta}>
      <ToastContext.Provider value={notify}>
        <div className={'app-shell' + (view.kind === 'canvas' ? ' canvas-mode' : '') + (!sidebarVisible ? ' sidebar-collapsed' : '') + (compact && mobileNavOpen ? ' sidebar-open' : '') + (projectChat ? ' chat-workspace' : '') + (chatFocused ? ' is-chat-focused' : '')}>
          {!projectChat && rail}
          {compact && mobileNavOpen && <button className="sidebar-backdrop" tabIndex={-1} aria-label="关闭项目导航" onClick={() => setMobileNavOpen(false)} />}
          <Sidebar
            chat={projectChat ? {
              listRef: setChatList, menu: <>{rail}{guide}</>, model,
              onHome: () => setView({ kind: 'home' }),
              petOpen: petProject === project.id,
              onPet: () => { setMobileNavOpen(false); setPetProject(current => current === project.id ? null : project.id) },
            } : undefined}
            modal={compact && mobileNavOpen}
            projects={projects}
            loaded={loaded}
            selected={view.kind === 'project' ? project : null}
            loadError={loadError}
            projectTab={view.kind === 'project' ? view.tab : 'team'}
            onOpen={openProject}
            onProjects={() => setView({ kind: 'projects' })}
            onNew={() => { setMobileNavOpen(false); setShowNew('create') }}
            onCollapse={() => compact ? setMobileNavOpen(false) : toggleSidebar(true)}
            onRetry={() => {
              reloadMeta()
              reloadProjects()
            }}
          />
          <main className={'main-workspace' + (view.kind === 'home' ? ' is-home' : view.kind === 'canvas' ? ' is-canvas' : '')}>
            {!projectChat && <div className="main-top">
              <div className="main-top-left">
                {sidebarToggle}
                {view.kind === 'home' && <span className="workspace-location">创作空间 <span>/</span> 灵感首页</span>}
                <div className="breadcrumb">{crumbs()}</div>
              </div>
              <div className="top-pills">
                <TaskInbox onOpen={openTask} />
                {guide}
                {model}
              </div>
            </div>}

            {error && (
              <div className="error-banner" role="alert">
                <AlertCircle size={16} />
                <span>{error}</span>
                <button className="icon-button" aria-label="关闭错误提示" onClick={() => setError('')}>
                  <X size={16} />
                </button>
              </div>
            )}

            {pendingCreations.some(attempt => attempt.error) && <div className="creation-recoveries" aria-label="待继续的制作任务">
              {pendingCreations.filter(attempt => attempt.error).map(attempt => <section key={attempt.id} className="creation-recovery" role="status">
                <div><strong>制作待继续 · {attempt.project?.name ?? nameFromPrompt(attempt.request.prompt)}</strong><p>{attempt.error}</p></div>
                <button className="btn primary" disabled={creating || !recoveryReady} onClick={() => void executeCreation(attempt)}>重试原任务</button>
                <button className="btn" disabled={creating} onClick={() => void dismissCreation(attempt.id)}>关闭此请求</button>
              </section>)}
            </div>}

            {assetSection && (
              <nav className="ecosystem-nav" aria-label="资产与产物导航">
                {ASSET_SECTIONS.map(({ kind, label, icon: Icon }) => (
                  <button key={kind} aria-current={assetSection.kind === kind ? 'page' : undefined}
                    onClick={() => { if (view.kind !== kind) setView({ kind }) }}><Icon size={15} aria-hidden="true" />{label}</button>
                ))}
              </nav>
            )}

            {ecosystemSection && (
              <nav className="ecosystem-nav is-ecosystem" aria-label="生态与扩展导航">
                {ECOSYSTEM_SECTIONS.map(({ id, label, icon: Icon, target }) => (
                  <button key={id} aria-current={ecosystemSection.id === id ? 'page' : undefined}
                    onClick={() => { if (ecosystemSection.id !== id) setView(target) }}><Icon size={15} aria-hidden="true" />{label}</button>
                ))}
              </nav>
            )}

            {view.kind === 'settings' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开设置…</div>}>
                <SettingsPage tab={view.tab ?? 'overview'} onTab={tab => setView({ kind: 'settings', tab })}
                  onUpdates={() => setView({ kind: 'updates' })} onSaved={reloadMeta} />
              </Suspense>
            ) : view.kind === 'updates' ? (
              <UpdatesPage />
            ) : view.kind === 'guide' ? (
              <GuidePage onStart={() => setView({ kind: 'home' })} onSkills={() => setView(libraryView('skill'))}
                onSettings={(tab) => setView({ kind: 'settings', tab })} />
            ) : view.kind === 'community' ? (
              <CommunityPage projects={projects} onOpenProject={openProject} initialProjectId={view.projectId} initialScope={view.scope} />
            ) : view.kind === 'canvas' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开规则画布…</div>}>
                <CanvasPage projects={projects} loaded={loaded} initialPid={selectedPid} routePid={view.pid} initialNode={view.nodeId}
                  initialRunId={view.runId} subscribe={events.subscribe} onChatSelected={setSelectedChat}
                  onOpenProject={openProject} onOpenSource={openSource} onSelectProject={openCanvas}
                  onOpenConversation={(pid, runId) => openCanvas(pid, false, runId)}
                  onConfigure={tab => setView(tab === 'extensions' ? { kind: 'extensions', section: 'connections' } : { kind: 'settings', tab })}
                  onOpenComponents={pid => setView({ kind: 'components', pid })} onProjectCreated={p => {
                  setProjects(ps => [p, ...ps.filter(x => x.id !== p.id)])
                  openCanvas(p.id)
                  notify(`已${p.source === 'existing' ? '打开' : '创建'}项目「${p.name}」，可以开始编排画布`)
                }} />
              </Suspense>
            ) : view.kind === 'components' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开游戏组件…</div>}>
                <GameComponentsPage projects={projects} initialPid={selectedPid}
                  onOpenCanvas={openCanvas}
                  onStartAgent={(pid, prompt) => { setTemplateDraft({ pid, text: prompt }); openProject(pid, 'team') }} />
              </Suspense>
            ) : view.kind === 'templates' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开模板库…</div>}>
                <TemplatesPage
                  busy={creating || changingModel || !recoveryReady}
                  onCreated={(p, prompt) => {
                    setProjects((ps) => [p, ...ps.filter((x) => x.id !== p.id)])
                    setTemplateDraft(prompt ? { pid: p.id, text: prompt } : null)
                    openProject(p.id, prompt || p.engine !== 'web' ? 'team' : 'play')
                  }}
                />
              </Suspense>
            ) : view.kind === 'assets' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开我的产物与资产…</div>}>
                <AssetsHubPage
                  projects={projects}
                  onOpenProjectAssets={pid => openProject(pid, 'assets')}
                  onOpenEffects={openGameEffects}
                  onCreate={() => setShowNew('create')}
                />
              </Suspense>
            ) : view.kind === 'effects' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开游戏特效…</div>}>
                {view.category === 'arena'
                  ? <EffectArenaPage onBack={openGameEffects} onOpenEffects={() => openEffectFamily('3d')} />
                  : view.category
                  ? <PixelEffectsPage key={view.category} family={view.category} projects={projects} initialPid={selectedPid} onBack={openGameEffects} onArena={() => openEffectFamily('arena')} onOpenAssets={pid => openProject(pid, 'assets')} onCreate={() => setShowNew('create')} />
                  : <GameEffectsPage onOpen={openEffectFamily} onArena={() => openEffectFamily('arena')} />}
              </Suspense>
            ) : view.kind === 'development' ? (
              <Suspense fallback={<div className="page-loading muted">正在打开生态开发…</div>}>
                <DevelopmentPage key={view.resource ?? 'all'} initialKind={view.resource}
                  onSettings={tab => setView(tab === 'extensions' ? { kind: 'extensions', section: 'connections' } : { kind: 'settings', tab })}
                  onProjectsChanged={() => { void reloadProjects() }}
                  onLibrary={kind => setView(libraryView(kind))}
                  onOpenProject={(pid, runId) => { void reloadProjects().then(() => openProject(pid, 'team', runId)) }}/>
              </Suspense>
            ) : view.kind === 'experts' || view.kind === 'extensions' ? (
              <CapabilityPage key={view.kind} view={view} onNavigate={setView}
                onUseSkill={(prompt, skill, expert, engine) => {
                  const draft = localStorage.getItem(HOME_DRAFT_KEY)?.trim()
                  if (prompt) localStorage.setItem(HOME_DRAFT_KEY, draft ? `${draft}\n${prompt}` : prompt)
                  setView({ kind: 'home', skill, expert, engine })
                }}
                onUseTeam={team => setView({ kind: 'home', team })} onEffects={openPixelEffects} onDevelop={resource => setView({ kind: 'development', resource })}/>
            ) : view.kind === 'project' && project ? (
              <Suspense fallback={<div className="page-loading muted">正在打开项目…</div>}>
                <ProjectView
                  key={project.id}
                  project={project}
                  compactActions={compact}
                  chatNavigation={{ chatList, sidebarToggle, inbox: <TaskInbox onOpen={openTask} />, closeSidebar: () => setMobileNavOpen(false) }}
                  tab={view.tab}
                  events={events}
                  chatFocused={chatFocused}
                  onChatFocusChange={changeChatFocus}
                  initialRunId={view.runId}
                  source={view.source}
                  onOpenSource={source => openSource(project.id, source)}
                  onOpenCanvas={nodeId => setView({ kind: 'canvas', pid: project.id, nodeId })}
                  onOpenComponents={() => setView({ kind: 'components', pid: project.id })}
                  onChatSelected={setSelectedChat}
                  onOpenRun={rid => setView(current => current.kind === 'project' && (current.tab !== 'team' || current.runId !== rid)
                    ? { kind: 'project', tab: 'team', pid: current.pid, runId: rid, chatFocused: current.chatFocused } : current)}
                  initialDraft={templateDraft?.pid === project.id ? templateDraft.text : undefined}
                  onInitialDraftConsumed={() => setTemplateDraft(null)}
                  onTab={(tab) => setView({ kind: 'project', pid: project.id, tab })}
                  onPublishToCommunity={(projectId, scope) => setView({ kind: 'community', projectId, scope })}
                  onConfigure={tab => setView(tab === 'extensions' ? { kind: 'extensions', section: 'connections' } : { kind: 'settings', tab })}
                  onForked={(child, tab = 'history') => {
                    setProjects(items => [child, ...items.filter(p => p.id !== child.id)])
                    openProject(child.id, tab)
                  }}
                  onProjectUpdated={updateProject}
                  onError={setError}
                  onDeleted={async () => {
                    localStorage.removeItem(LAST_PROJECT_KEY)
                    setRememberedPid(null)
                    setView({ kind: 'projects' }, true)
                    notify('项目已从列表移除')
                    await reloadProjects()
                  }}
                />
              </Suspense>
            ) : view.kind === 'project' && !loaded ? (
              <div className="page-loading muted">正在读取项目…</div>
            ) : view.kind === 'projects' || view.kind === 'project' ? (
              <ProjectsPage
                projects={projects}
                loaded={loaded}
                loadError={loadError}
                onOpen={openProject}
                onCanvas={openCanvas}
                onNew={() => setShowNew('create')}
                onImport={() => setShowNew('open')}
                onRestored={p => {
                  setProjects(items => [p, ...items.filter(item => item.id !== p.id)])
                  setLoadError(null)
                  openProject(p.id, 'team')
                  notify('已恢复创作归档')
                }}
                onCreate={() => setView({ kind: 'home' })}
                onRetry={reloadProjects}
              />
            ) : (
              <HomePage
                initialTeam={view.kind === 'home' ? view.team : undefined}
                initialSkill={view.kind === 'home' ? view.skill : undefined}
                initialExpert={view.kind === 'home' ? view.expert : undefined}
                initialEngine={view.kind === 'home' ? view.engine : undefined}
                projects={projects}
                busy={creating || changingModel || !recoveryReady}
                onStart={startCreation}
                onOpenProject={(pid) => openProject(pid, 'team')}
                onProjects={() => setView({ kind: 'projects' })}
                onTemplates={openTemplates}
                onNewProject={() => setShowNew('create')}
                onSettings={tab => setView(tab === 'extensions' ? { kind: 'extensions', section: 'connections' } : { kind: 'settings', tab })}
                onSkills={() => setView(libraryView('skill'))}
                onExampleCreated={(p, prompt) => {
                  setProjects((ps) => [p, ...ps.filter((x) => x.id !== p.id)])
                  setTemplateDraft(prompt ? { pid: p.id, text: prompt } : null)
                  openProject(p.id, prompt || p.engine !== 'web' ? 'team' : 'play')
                }}
              />
            )}

            {view.kind !== 'canvas' && !projectChat && <footer className="workspace-footer">内容由 AI 生成，仅供参考 · 若境 RUOJING 让游戏创意，成为现实</footer>}
          </main>
        </div>

        {showNew && (
          <NewProjectDialog
            initialMode={showNew}
            onClose={() => setShowNew(null)}
            onCreated={(p) => {
              setShowNew(null)
              setProjects((ps) => [p, ...ps.filter((x) => x.id !== p.id)])
              openProject(p.id, 'team')
              notify(`已${p.source === 'existing' ? '打开' : '创建'}项目「${p.name}」`)
            }}
          />
        )}

        {showModelSetup && settings && <Suspense fallback={<div className="page-loading muted" role="status">正在打开模型设置…</div>}>
          <FirstRunSetup settings={settings} onSettingsSaved={applySettings} onClose={() => setShowModelSetup(false)}
            onComplete={() => { setOnboardingRequired(false); setShowModelSetup(false) }} />
        </Suspense>}

        <FloatingPet subscribe={events.subscribe} hidden={chatFocused || (projectChat && petProject !== project.id) || ['home', 'guide', 'projects', 'canvas', 'templates', 'assets', 'components', 'settings'].includes(view.kind) || (view.kind === 'project' && (view.tab === 'play' || view.tab === 'gamemind'))}
          onDismiss={projectChat ? () => setPetProject(null) : undefined}
          project={project} selectedChat={selectedChat}
          onOpenRun={(pid, rid) => openProject(pid, 'team', rid)}
          // 正看着专家团页时切到新任务；在别的页面不打断，进展由星灵播报
          onStarted={(pid, rid) => { if (view.kind === 'project' && view.tab === 'team') openProject(pid, 'team', rid) }}
          onIdea={text => {
            // 首页输入框从草稿恢复；已有草稿时接在后面，不覆盖
            const draft = localStorage.getItem(HOME_DRAFT_KEY)
            localStorage.setItem(HOME_DRAFT_KEY, draft?.trim() ? `${draft}\n${text}` : text)
            setView({ kind: 'home' })
          }} />

        {quickDrawer && (
          <div className="quick-drawer-backdrop" onClick={() => setQuickDrawer(false)}>
            <aside className="quick-drawer" role="dialog" aria-modal="true" aria-label="快速切换项目与会话" onClick={e => e.stopPropagation()}>
              <header>
                <strong>快速切换项目</strong>
                <small>Ctrl + \</small>
                <button className="icon-button tiny" aria-label="关闭抽屉" onClick={() => setQuickDrawer(false)}><X size={14} /></button>
              </header>
              <div className="quick-drawer-list">
                {[...projects].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map(p => (
                  <button key={p.id} type="button" className={'quick-drawer-item' + (project?.id === p.id ? ' active' : '')}
                    onClick={() => { setQuickDrawer(false); if (view.kind === 'canvas') setView({ kind: 'canvas', pid: p.id }); else openProject(p.id, 'team') }}>
                    <span>
                      <strong>{p.name}</strong>
                      <small>{p.engine.toUpperCase()} · {p.dimension.toUpperCase()}</small>
                    </span>
                    {isUnbuiltDraft(p) && <em className="draft-badge">未建成</em>}
                  </button>
                ))}
                {!projects.length && <p className="muted small">暂无项目，去首页创建第一个游戏吧。</p>}
              </div>
              <footer>
                <button type="button" className="secondary small" onClick={() => { setQuickDrawer(false); setView({ kind: 'home' }) }}>回到首页</button>
                <button type="button" className="secondary small" onClick={() => { setQuickDrawer(false); setShowNew('create') }}>新建项目</button>
              </footer>
            </aside>
          </div>
        )}

        {toast && (
          <div className="toast" role="status">
            <CheckCircle2 size={16} />
            {toast}
          </div>
        )}
      </ToastContext.Provider>
    </MetaContext.Provider>
    </WorkspaceGuards.Provider>
  )
}

