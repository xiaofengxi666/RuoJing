import { useStore } from 'zustand'
import { COMPACT_KEY, MINIMAP_KEY, createCanvasDocumentStore, createCanvasViewStore, type CanvasDocument as Doc } from './canvas-stores'
import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import type { CSSProperties, DragEvent as ReactDragEvent, KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent } from 'react'
import {
  AlertCircle, Blocks, BookOpen, ChartNoAxesCombined, Check, ChevronsDownUp, ChevronsUpDown, CircleHelp, ClipboardPaste, Copy, CopyPlus, Download, FolderOpen, FolderPlus, Gamepad2, GitBranchPlus, Hand, Image as ImageIcon, ListChecks,
  ArrowUpRight, ChevronDown, Layers, Link2, LoaderCircle, Map as MapIcon, Maximize, Minus, MonitorPlay, MousePointer2, Network, PanelRight, Plus, Redo2, RefreshCw, Scan, Send, SlidersHorizontal, Sparkles,
  SquareDashedMousePointer, StickyNote, Trash2, Undo2, Upload, Wand2, Workflow, X,
} from 'lucide-react'
import { api, ApiError, errMsg, saveDownload } from '../../api'
import { useMeta } from '../../meta'
import { canvasGameInputs, canvasGameRequest } from '../../canvas-production'
import {
  BUTTON_STEP, CREATION_TYPES, NODE_SPECS, SIDE_DEFAULT, SIDE_WIDE, SNAP_PX, WHEEL_STEP, acknowledgeSync, alignRects, applyProposal, clampSide, connectionError, connectionNodeTypes, createNode, isGenerationNode,
  diffData, directChanges, edgePath, emptyDoc, estimateHeight, fitBounds, gridStep, hasItems, inputAnchor, insertOnEdge, intersects,
  editSourceKey, newId, nodeSummary, normalizeRect, organize, outputAnchor, pendingChanges, pendingCount, projectGameNode,
  rememberRemoved, restoreTuningValues, screenToWorld, snapMove, starterGraph, syncPrompt, unionRects, zoomAt,
} from '../../canvas'
import type { AlignMode, CanvasEditSource, CanvasEditSources, Diff, Guide, Rect, WrittenBindings } from '../../canvas'
import { canvasRunProgress, readDrafts, same, type MergeChoices, type MergeConflict, type SaveState } from '../../canvas-reliability'
import { useCanvasPersistence } from './useCanvasPersistence'
import { RUN_STATUS_LABEL } from '../../feed'
import { appendGraph, findCanvasNodes, mergeExtraction, refreshRuleReferences, viewportNodes } from '../../canvas-workbench'
import { buildExpertCursors, buildProcessTrail, expertLabelForNodeType, LEFT_DEFAULT, resolveLeftSplitDrag, type AssistCardProgress } from '../../canvas-blueprint'
import { canvasAIContext, edgeInView, moveRoutePoints, referenceEdges, relatedPath, routedPath, storyEdges, type GraphView, type PathDirection } from '../../canvas-graph'
import { remapRuntime, usesCanvasRuntime } from '../../canvas-rules'
import DesignWorkspace, { type DesignPage } from './DesignWorkspace'
import { dialogueTemplate } from '../../canvas-dialogue'
import { reconcilePortraits, remapDesign } from '../../canvas-design'
import CanvasInspector from './CanvasInspector'
import CanvasLibrary, { useCanvasTemplates } from './CanvasLibrary'
import CanvasAddMenu from './CanvasAddMenu'
import CanvasDiagnostics from './CanvasDiagnostics'
import { useCanvasExecution } from './useCanvasExecution'
import type { Subscribe } from '../../events'
import { canvasProblems, dependencyIsRunning } from '../../canvas-diagnostics'
import type {
  CanvasDoc, CanvasDraftNode, CanvasEdge, CanvasExtract, CanvasModelPolicy, CanvasNode, CanvasNodeData, CanvasNodeType, CanvasProposal, CanvasViewport,
  CapabilitySettings, Project, ProjectChatSelection, Run, RunMode,
} from '../../types'
import { engineShort, engineerFor, useToast, type Tab } from '../../ui'
import Modal from '../shared/Modal'
import { AlignGrid, FloatingMenu, MenuItems, Minimap, SelectionToolbar, ZoomMenu } from './CanvasMenus'
import type { MenuEntry } from './CanvasMenus'
import { NODE_GROUPS, NODE_ICONS, NodeCard, type CanvasNodeActions } from './CanvasNodes'
import { PreviewFullView, PreviewPane, useGameWatch } from './CanvasPreview'
import type { PreviewContext } from './CanvasPreview'
import type { SourceLocation } from './RuntimeEntityTrace'
import './canvas.css'
import './canvas-creation.css'
import { creationGraph, mediaNodeForAsset } from '../../canvas-generation'
import { CanvasMediaContext, CanvasMediaLoadStatus, useCanvasMedia } from './useCanvasMedia'
import SyncDialog, { DiffLine, PendingList, type RunOptions, type SyncOptions } from './CanvasSyncDialog'
import CanvasWorkflowControls from './CanvasWorkflowControls'
import ModelWorkbench from '../models/ModelWorkbench'
const BlockoutWorkbench = lazy(() => import('./BlockoutWorkbench'))
import NewProjectDialog from '../project/NewProjectDialog'
import GodotModelSlots from './GodotModelSlots'

const EffectWorkbench = lazy(() => import('../effects/EffectWorkbench'))
const PageWorkbench = lazy(() => import('./PageWorkbench'))
const CanvasPlaytestNode = lazy(() => import('./CanvasPlaytestNode'))
const CanvasConversationDrawer = lazy(() => import('./CanvasConversationDrawer'))

const PROJECT_KEY = 'ruojing.canvasProject'
const SIDE_KEY = 'ruojing.canvasSideWidth'
const LEFT_KEY = 'ruojing.canvasLeftWidth'
const EDIT_SOURCES_KEY = 'ruojing.canvasEditSources:'
const MIME = 'application/x-ruojing-node'
const SELECTION_PADDING = 20
const DETAIL_ZOOM = 0.55
const starterDescriptions: Partial<Record<CanvasNodeType, string>> = {
  image: '生成图像或导入参考图', text: '编写脚本与提示词', video: '从文字或首帧生成视频',
  model3d: '从文字或图片生成模型', audio: '制作配音、音效或音乐', effect: '编辑图层与动画',
}

const canvasStarters = [
  { icon: Gamepad2, label: '构思核心玩法', message: '帮我构思一个两分钟能玩完的小游戏，先列出目标、操作和胜负条件。' },
  { icon: Workflow, label: '规划素材工作流', message: '根据项目的玩法，列出需要的素材和制作顺序，说明画布节点应该如何连接。' },
  { icon: ListChecks, label: '检查游戏规则', message: '检查当前项目的玩法规则，找出缺失的条件和可能让玩家卡住的地方。' },
]

function fitCanvas(bounds: Rect | null, width: number, height: number, focused: boolean) {
  const left = width < 680 ? 66 : 96
  const top = width < 680 ? 54 : 80
  const bottom = focused && width < 1300 ? 140 : 80
  const fitted = fitBounds(bounds, { x: left, y: top, w: Math.max(1, width - left - 24), h: Math.max(1, height - top - bottom) })
  if (bounds && width < 680) fitted.x = Math.max(fitted.x, left - bounds.x * fitted.zoom)
  return fitted
}

type Props = {
  projects: Project[]
  loaded: boolean
  initialPid: string | null
  routePid?: string
  initialNode?: string
  initialRunId?: string
  subscribe: Subscribe
  onChatSelected: (chat: ProjectChatSelection) => void
  onOpenProject: (pid: string, tab?: Tab, runId?: string) => void
  onOpenConversation: (pid: string, runId?: string) => void
  onConfigure: (section: CapabilitySettings) => void
  onOpenSource: (pid: string, source: SourceLocation) => void
  onSelectProject: (pid: string, replace?: boolean) => void
  onOpenComponents: (pid: string) => void
  onProjectCreated: (project: Project) => void
}

/** 菜单「画布」：新建或选择项目，用节点编排创作与游戏规则。 */
export default function CanvasPage({ projects, loaded, initialPid, routePid, initialNode, initialRunId, subscribe, onChatSelected,
  onOpenProject, onOpenConversation, onConfigure, onOpenSource, onSelectProject, onOpenComponents, onProjectCreated }: Props) {
  const [rememberedPid] = useState(() => localStorage.getItem(PROJECT_KEY))
  const project = projects.find(p => p.id === initialPid) ?? projects.find(p => p.id === rememberedPid) ?? projects[0] ?? null
  const [showNew, setShowNew] = useState(false)
  const [state, setState] = useState<{ pid: string; doc: CanvasDoc; revision: string | null } | null>(null)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    if (loaded && project && !routePid) onSelectProject(project.id, true)
  }, [loaded, project?.id, routePid, onSelectProject])

  useEffect(() => {
    if (!project) return
    let live = true
    setState(null); setError('')
    localStorage.setItem(PROJECT_KEY, project.id)
    api.canvas(project.id)
      .then(async saved => {
        if (!live) return
        // A saved empty document can contain pending removals or reflect a deliberate edit.
        const webTemplate = project.engine === 'web' && !!project.template_source
        if (saved.doc === null && (project.description?.trim() || webTemplate) && !readDrafts(localStorage, project.id).length) {
          let doc: CanvasDoc = { ...emptyDoc(), nodes: [projectGameNode(project)] }
          const parameters = webTemplate
            ? await api.productionCanvas(project.id, { parameters_only: true }).catch(() => null) : null
          if (!live) return
          if (parameters) {
            // Only the parameter table is ready. Still request the full graph when the editor opens.
            doc = mergeExtraction(doc, { ...parameters, source_revision: undefined }, {}, project.description ?? '').doc
          }
          try {
            const { revision } = await api.saveCanvas(project.id, doc, null, parameters?.source_revision)
            saved = { doc, revision }
          } catch (error) {
            if (!(error instanceof ApiError && error.status === 409)) throw error
            // Another editor saved first. Open that document, including an intentionally empty one.
            saved = await api.canvas(project.id)
          }
        }
        if (live) setState({ pid: project.id, doc: saved.doc ?? emptyDoc(), revision: saved.revision })
      })
      .catch(e => { if (live) setError(errMsg(e)) })
    return () => { live = false }
  }, [project?.id, reload])

  if (!loaded) return <div className="page-loading muted">正在读取项目…</div>
  return (
    <>
    {!project ? (
      <section className="page cv-studio cv-page-empty">
        <div className="cv-project-welcome">
          <div className="cv-welcome-copy">
            <h1>创作画布</h1>
            <p>新建项目后，在画布上连接素材与玩法规则，制作并试玩你的游戏。</p>
            <button className="btn primary" onClick={() => setShowNew(true)}><FolderPlus size={16} />新建项目</button>
          </div>
          <div className="cv-welcome-graph" aria-hidden="true">
            <span className="cv-welcome-image"><ImageIcon size={18} />图片生成</span>
            <span className="cv-welcome-rule"><ListChecks size={18} />玩法规则</span>
            <span className="cv-welcome-game"><span><Gamepad2 size={22} />游戏</span></span>
          </div>
        </div>
      </section>
    ) : (
    <section className="cv-shell cv-studio">
      <div className="cv-top">
        <div className="cv-top-heading"><Workflow size={18} className="cv-top-icon" /><h1 className="cv-top-title">创作画布</h1></div>
        <label className="cv-project">
          <span className="sr-only">选择项目</span>
          <select value={project.id} onChange={e => onSelectProject(e.target.value)}>
            {projects.map(p => <option key={p.id} value={p.id}>{p.name} · {engineShort(p.engine)}</option>)}
          </select>
        </label>
        <div className="cv-top-spacer" />
        <button className="cv-top-button cv-new-project" title="新建项目" aria-label="新建项目" onClick={() => setShowNew(true)}><FolderPlus size={15} /><span>新建项目</span></button>
        <button className="cv-top-button cv-open-components" title="游戏组件" aria-label="游戏组件" onClick={() => onOpenComponents(project.id)}><Blocks size={15} /><span>游戏组件</span></button>
        <button className="cv-top-button cv-open-project" title="打开项目" aria-label="打开项目" onClick={() => onOpenProject(project.id, 'play')}><FolderOpen size={15} /><span>打开项目</span></button>
      </div>
      {error ? (
        <div className="cv-banner"><AlertCircle size={14} /><span>打开画布失败：{error}</span><button onClick={() => setReload(n => n + 1)}>重试</button>
          <button onClick={() => {
            const draft = readDrafts(localStorage, project.id)[0]
            if (draft) { setState({ pid: project.id, doc: draft.base, revision: draft.revision }); setError('') }
            else setError('本机没有可恢复的草稿，请联网后重试')
          }}>打开本地草稿</button></div>
      ) : state && state.pid === project.id ? (
        <CanvasEditor key={project.id + ':' + reload} project={project} initial={state.doc} revision={state.revision}
          initialNode={project.id === initialPid ? initialNode : undefined} initialRunId={project.id === initialPid ? initialRunId : undefined}
          subscribe={subscribe} onChatSelected={onChatSelected} onOpenProject={onOpenProject} onOpenConversation={onOpenConversation}
          onConfigure={onConfigure} onOpenSource={onOpenSource} />
      ) : (
        <div className="cv-loading"><LoaderCircle size={16} className="spin" />正在打开画布…</div>
      )}
    </section>
    )}
    {showNew && <NewProjectDialog onClose={() => setShowNew(false)} onCreated={p => {
      onProjectCreated(p)
      setShowNew(false)
    }} />}
    </>
  )
}

type Drag =
  | { kind: 'pan'; x: number; y: number; start: CanvasViewport; clearOnClick: boolean }
  | { kind: 'nodes'; x: number; y: number; origin: Record<string, { x: number; y: number }>; box: Rect; others: Rect[]; before: Doc; moved: boolean; clearOnClick: boolean }
  | { kind: 'connect'; from: string }
  | { kind: 'route'; edge: string; index: number; before: Doc }
  | { kind: 'frame'; id: string; x: number; y: number; width: number; height: number; before: Doc }
  | { kind: 'marquee'; x: number; y: number; additive: Set<string> }
type Menu = { sx: number; sy: number; wx: number; wy: number; from?: string; extend?: { ids: Set<string>; group: string | null } }
/** 右键菜单：空白处、节点（作用于当前选区）或连线。 */
type ContextMenu = { sx: number; sy: number; wx: number; wy: number; kind: 'pane' | 'node' | 'edge'; id?: string }

const editable = (target: EventTarget | null) => target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))
const QUICK = ['平衡数值，让难度曲线更平滑', '提高挑战性，但保持公平', '降低上手门槛，前 30 秒更友好', '让节奏更爽快、反馈更强', '检查规则漏洞并补全']
// 选中角色卡或剧情任务时，额外给出贴合设计文档的快捷指令。
const CHARACTER_QUICK = ['补全性格与动机，让人设更鲜明', '让身份和动机与主线任务呼应']
const QUEST_QUICK = ['让触发条件更具体、可验证', '补充任务奖励与后续悬念']
function quickInstructions(nodes: CanvasNode[]) {
  return [...(nodes.some(n => n.type === 'entity' && n.data.character) ? CHARACTER_QUICK : []), ...(nodes.some(n => n.type === 'rule' && n.data.quest) ? QUEST_QUICK : []), ...QUICK]
}
function followupInstructions(nodes: CanvasNode[]) {
  const character = nodes.find(n => n.type === 'entity' && n.data.character)
  if (character) return [
    `为「${character.name}」补充一个有辨识度的技能与冷却时间`,
    `让「${character.name}」和主线任务建立一条关系`,
    `检查「${character.name}」的属性是否符合当前难度`,
  ]
  const rule = nodes.find(n => n.type === 'rule')
  if (rule) return [
    `为「${rule.name}」补充触发边界与冷却`,
    `检查「${rule.name}」是否会重复触发或与其他规则冲突`,
    `让「${rule.name}」的反馈更清楚，但保持数值平衡`,
  ]
  const level = nodes.find(n => n.type === 'level')
  if (level) return [
    `调整「${level.name}」前 30 秒的难度节奏`,
    `为「${level.name}」补充一条可选路线和奖励`,
    `检查「${level.name}」与当前角色、规则是否匹配`,
  ]
  const target = nodes[0]
  if (target) return [
    `完善「${target.name}」的细节，并保持与玩法一致`,
    `为「${target.name}」补一个可验证的目标和反馈`,
    `检查「${target.name}」与关联节点是否一致`,
  ]
  return ['调整前 30 秒的难度节奏', '增加手机触屏虚拟摇杆', '为 Boss 设计二阶段变化']
}
function readCanvasEditSources(pid: string): CanvasEditSources {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(EDIT_SOURCES_KEY + encodeURIComponent(pid)) ?? '{}')
    if (!stored || typeof stored !== 'object' || Array.isArray(stored)) return {}
    return Object.fromEntries(Object.entries(stored).flatMap(([nodeId, fields]) => {
      if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return []
      const valid = Object.fromEntries(Object.entries(fields).filter((entry): entry is [string, CanvasEditSource] => entry[1] === 'user' || entry[1] === 'ai'))
      return Object.keys(valid).length ? [[nodeId, valid]] : []
    }))
  } catch { return {} }
}

type EditorProps = {
  project: Project
  initial: CanvasDoc
  revision: string | null
  initialNode?: string
  initialRunId?: string
  subscribe: Subscribe
  onChatSelected: (chat: ProjectChatSelection) => void
  onOpenProject: (pid: string, tab?: Tab, runId?: string) => void
  onOpenConversation: (pid: string, runId?: string) => void
  onConfigure: (section: CapabilitySettings) => void
  onOpenSource: (pid: string, source: SourceLocation) => void
}

function CanvasEditor({ project, initial, revision, initialNode, initialRunId, subscribe, onChatSelected,
  onOpenProject, onOpenConversation, onConfigure, onOpenSource }: EditorProps) {
  const arrowId = useId()
  const [showModelSlots, setShowModelSlots] = useState(false)
  const toast = useToast()
  const { settings } = useMeta()
  const gameStarting = useRef(false)
  const [documentStore] = useState(() => createCanvasDocumentStore(initial))
  const [viewStore] = useState(() => createCanvasViewStore(localStorage))
  const { doc, viewport, selection, selectedEdge, setDocState, setViewport, setSelection, setSelectedEdge } = useStore(documentStore)
  const { focusMode, sideVisibility, panel, libraryOpen, mobileLibrary, minimap, compact, query, filter, edgeKind,
    graphView, pathDirection, scope, setFocusMode, toggleFocusMode, openPanel, setPanel, setSideVisibility, setLibraryOpen,
    setMobileLibrary, setMinimap, setCompact, setQuery, setFilter, setEdgeKind, setGraphView, setPathDirection, setScope } = useStore(viewStore)
  const [tool, setTool] = useState<'select' | 'pan'>(() => window.matchMedia('(pointer: coarse)').matches ? 'pan' : 'select')
  const [menu, setMenu] = useState<Menu | null>(null)
  const [ctx, setCtx] = useState<ContextMenu | null>(null)
  const [zoomOpen, setZoomOpen] = useState(false)
  const [guides, setGuides] = useState<Guide[]>([])
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 })
  const lastFit = useRef<{ bounds: Rect | null; viewport: CanvasViewport } | null>(null)
  const [pendingLink, setPendingLink] = useState<{ from: string; x: number; y: number } | null>(null)
  const [linkTarget, setLinkTarget] = useState<string | null>(null)
  const [marquee, setMarquee] = useState<Rect | null>(null)
  const templateStore = useCanvasTemplates()
  const [assetName, setAssetName] = useState<string | null>(null)
  const [downloadingSelection, setDownloadingSelection] = useState(false)
  const [sizes, setSizes] = useState<Record<string, number>>({})
  const [spaceDown, setSpaceDown] = useState(false)
  const [help, setHelp] = useState(false)
  const [mobileCommands, setMobileCommands] = useState(() => window.matchMedia('(max-width: 760px)').matches)
  const [compactCommands, setCompactCommands] = useState(() => window.matchMedia('(max-width: 1100px)').matches)
  const [chatOpen, setChatOpen] = useState(true)
  const [mobileChatOpen, setMobileChatOpen] = useState(false)
  const [canvasCollapsed, setCanvasCollapsed] = useState(false)
  const [conversationOpen, setConversationOpen] = useState(!!initialRunId)
  const [conversationFocused, setConversationFocused] = useState(false)
  const [conversationRunId, setConversationRunId] = useState(initialRunId)
  const [leftPane, setLeftPane] = useState<'assistant' | 'library'>('assistant')
  useEffect(() => {
    if (!initialRunId) return
    setConversationRunId(initialRunId)
    setConversationOpen(true)
  }, [initialRunId])
  useEffect(() => {
    const mobile = window.matchMedia('(max-width: 760px)')
    const narrow = window.matchMedia('(max-width: 1100px)')
    const change = () => {
      setMobileCommands(mobile.matches)
      setCompactCommands(narrow.matches)
      if (mobile.matches) setCanvasCollapsed(false)
    }
    mobile.addEventListener('change', change)
    narrow.addEventListener('change', change)
    return () => {
      mobile.removeEventListener('change', change)
      narrow.removeEventListener('change', change)
    }
  }, [])
  const [checkRequest, setCheckRequest] = useState(0), [checking, setChecking] = useState(false)
  const [balanceRequest, setBalanceRequest] = useState(0)
  const [experienceRequest, setExperienceRequest] = useState(0)
  const drawerOpen = mobileCommands && (mobileChatOpen || mobileLibrary)
  const sideOpen = !focusMode && !canvasCollapsed && !drawerOpen
    && (sideVisibility === 'open' || (sideVisibility === 'auto' && !compactCommands && !!(doc.nodes.length || doc.removed.length)))
  const leftOpen = !focusMode && (mobileCommands ? drawerOpen : !(compactCommands && sideOpen) && (chatOpen || leftPane === 'library'))
  const assistantOpen = leftOpen && leftPane === 'assistant'
  const assistantToggle = useRef<HTMLButtonElement>(null)
  const instructionRef = useRef<HTMLTextAreaElement>(null)
  const rootViewport = useRef<CanvasViewport | null>(null)
  const edgeKindRef = useRef(edgeKind); edgeKindRef.current = edgeKind
  const [design, setDesign] = useState<{ page: DesignPage; id?: string } | null>(null)
  const [stageOpen, setStageOpen] = useState(false)
  const [workbenchId, setWorkbenchId] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const mediaInput = useRef<HTMLInputElement>(null)
  // 只按上下限恢复；窗口变窄时由 CSS 临时让位，不改写用户选的宽度。
  const [sideW, setSideW] = useState(() => clampSide(Number(localStorage.getItem(SIDE_KEY)) || SIDE_DEFAULT, Infinity))
  const [leftW, setLeftW] = useState(() => Math.max(220, Math.min(560, Number(localStorage.getItem(LEFT_KEY)) || LEFT_DEFAULT)))
  const [leftDragFade, setLeftDragFade] = useState(0)
  const [snapFullscreenHint, setSnapFullscreenHint] = useState(false)
  const [assistProgress, setAssistProgress] = useState<AssistCardProgress[]>([])
  const [processTrail, setProcessTrail] = useState('')
  const editorRef = useRef<HTMLDivElement>(null)
  const [resizing, setResizing] = useState(false)
  const [proposalChoices, setProposalChoices] = useState<MergeChoices>({})
  const [busy, setBusy] = useState<'' | 'extract' | 'assist' | 'run' | 'sync'>('')
  const [extraction, setExtraction] = useState<CanvasExtract | null>(null)
  const [production, setProduction] = useState<CanvasExtract | null>(null)
  const [readingProduction, setReadingProduction] = useState(false)
  const [extractChoices, setExtractChoices] = useState<MergeChoices>({})
  const [cleanDependencies, setCleanDependencies] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [instructionTargets, setInstructionTargets] = useState<string[]>([])
  const [instructionTargetsLocked, setInstructionTargetsLocked] = useState(false)
  const [editSources, setEditSources] = useState<CanvasEditSources>(() => readCanvasEditSources(project.id))
  const editSourcesRef = useRef(editSources)
  function updateEditSources(update: CanvasEditSources | ((current: CanvasEditSources) => CanvasEditSources)) {
    const next = typeof update === 'function' ? update(editSourcesRef.current) : update
    editSourcesRef.current = next
    setEditSources(next)
  }
  useEffect(() => {
    try { localStorage.setItem(EDIT_SOURCES_KEY + encodeURIComponent(project.id), JSON.stringify(editSources)) }
    catch { /* Canvas drafts remain editable if local provenance cannot be stored. */ }
  }, [editSources, project.id])
  const [projectReply, setProjectReply] = useState<{ question: string; answer: string } | null>(null)
  const [lastTuningSync, setLastTuningSync] = useState<{
    version: string
    fields: { nodeId: string; diff: Extract<Diff, { kind: 'value' }>; source: CanvasEditSource }[]
  } | null>(null)
  const lastAskedQuestion = useRef('')
  const [modelPolicy, setModelPolicy] = useState<CanvasModelPolicy>('balanced')
  const [proposal, setProposal] = useState<(CanvasProposal & { base: Record<string, CanvasNode> }) | null>(null)
  const [proposalSelection, setProposalSelection] = useState<Set<string>>(new Set())
  const [aiFailures, setAiFailures] = useState<{ id: string; name: string; instruction: string; error: string }[]>([])
  const [notice, setNotice] = useState<{ text: string; run?: boolean; extract?: boolean; retry?: string[] } | null>(null)
  const [nodeRun, setNodeRun] = useState<Record<string, string>>({})
  const [runSnapshots, setRunSnapshots] = useState<Record<string, Run>>({})
  const [executionRefresh, setExecutionRefresh] = useState({ version: 0, changedAt: 0 })
  const [, setTick] = useState(0)
  const stage = useRef<HTMLDivElement>(null)
  const side = useRef<HTMLElement>(null)
  const docRef = useRef(doc), viewRef = useRef(viewport), selRef = useRef(selection)
  docRef.current = doc; viewRef.current = viewport; selRef.current = selection
  const interactionFilter = useRef({ scope, query, filter, nodeRun })
  interactionFilter.current = { scope, query, filter, nodeRun }
  function interactionNodes() {
    const current = interactionFilter.current
    return findCanvasNodes(docRef.current.nodes.filter(n => !current.scope || n.layout_group === current.scope), current.query, current.filter, current.nodeRun)
  }
  function interactionGraph() {
    const nodes = interactionNodes(), ids = new Set(nodes.map(n => n.id))
    return { nodes, edges: docRef.current.edges.filter(e => ids.has(e.from) && ids.has(e.to)) }
  }
  function selectedInScope() {
    return new Set(interactionNodes().filter(n => selRef.current.has(n.id)).map(n => n.id))
  }
  const history = useRef<{
    past: { doc: Doc; sources: CanvasEditSources; key?: string; at: number }[]
    future: { doc: Doc; sources: CanvasEditSources }[]
  }>({ past: [], future: [] })
  const clipboard = useRef<Doc | null>(null)
  const drag = useRef<Drag | null>(null)
  const moveFrame = useRef<number | undefined>(undefined), pendingMove = useRef<PointerEvent | null>(null), dragDraftAt = useRef(0)
  const pointer = useRef({ x: 0, y: 0 })
  const observers = useRef(new Map<string, ResizeObserver>())
  const measurementRefs = useRef(new Map<string, (el: HTMLElement | null) => void>())

  const fullDoc = useCallback((): CanvasDoc => ({ version: 1, ...docRef.current, viewport: viewRef.current }), [])
  const isDragging = useCallback(() => drag.current !== null, [])
  const { saver, save, saveError, draftError, setDraftError, drafts, setDrafts, comparison, setComparison,
    mergeChoices, setMergeChoices, merging, merged, recovering, flushSave, compileSaved, compareRemote, exportDraft, acceptMerge } =
    useCanvasPersistence({
      pid: project.id, initial, revision, doc, viewport, readDocument: fullDoc, isDragging,
      onMerged: mergedDoc => {
        setDoc(mergedDoc, false)
        viewRef.current = mergedDoc.viewport ?? { x: 0, y: 0, zoom: 1 }
        setViewport(viewRef.current)
        history.current = { past: [], future: [] }
      },
      onMergeError: text => setNotice({ text }),
    })
  useEffect(() => { setProposalChoices({}) }, [doc])

  // --- 文档与撤销 ---------------------------------------------------------------------------------
  function remember(before: Doc, key?: string) {
    const h = history.current
    const last = h.past.at(-1)
    // 连续输入同一字段合并为一步撤销。
    if (key && last?.key === key && Date.now() - last.at < 1200) { last.at = Date.now(); return }
    h.past.push({ doc: before, sources: editSourcesRef.current, key, at: Date.now() })
    if (h.past.length > 120) h.past.shift()
    h.future = []
    setTick(t => t + 1)
  }
  function setDoc(next: Doc, persist = true) {
    if (next.nodes !== docRef.current.nodes) lastFit.current = null
    docRef.current = next; setDocState(next)
    if (persist && !recovering.current) saver.update({ version: 1, ...next, viewport: viewRef.current })
  }
  function mutate(fn: (d: Doc) => Doc, key?: string) {
    const before = docRef.current
    let next = fn(before)
    if (next === before) return
    next = reconcilePortraits(before, next)
    const refreshed = refreshRuleReferences(next.nodes)
    if (refreshed !== next.nodes) next = { ...next, nodes: refreshed }
    if (next.nodes.length > 400 || next.edges.length > 1200) { toast('画布最多支持 400 个节点、1200 条连线'); return }
    remember(before, key)
    setDoc(next)
  }
  function undo() {
    const h = history.current, last = h.past.pop()
    if (!last) return
    h.future.push({ doc: docRef.current, sources: editSourcesRef.current })
    setDoc({ ...last.doc, game_source_revision: docRef.current.game_source_revision })
    updateEditSources(last.sources)
    setTick(t => t + 1)
  }
  function redo() {
    const h = history.current, next = h.future.pop()
    if (!next) return
    h.past.push({ doc: docRef.current, sources: editSourcesRef.current, at: 0 })
    setDoc({ ...next.doc, game_source_revision: docRef.current.game_source_revision })
    updateEditSources(next.sources)
    setTick(t => t + 1)
  }
  const updateNode = useCallback((id: string, patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string, source: CanvasEditSource = 'user') => {
    const node = docRef.current.nodes.find(candidate => candidate.id === id)
    let nextSources: CanvasEditSources | null = null
    if (node) {
      const nextData = { ...node.data, ...patch } as CanvasNode['data']
      const changed = diffData(node.data, nextData).map(editSourceKey)
      const pending = (node.synced ? diffData(node.synced, nextData) : diffData(node.data, nextData)).map(editSourceKey)
      if (changed.length) nextSources = ((current: CanvasEditSources) => {
        const fields = { ...(current[id] ?? {}) }
        const pendingKeys = new Set(pending)
        for (const field of changed) {
          if (pendingKeys.has(field)) fields[field] = source
          else delete fields[field]
        }
        const next = { ...current }
        if (Object.keys(fields).length) next[id] = fields
        else delete next[id]
        return next
      })(editSourcesRef.current)
    }
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? { ...n, data: { ...n.data, ...patch } } as CanvasNode : n) }), key ? `${id}:${key}` : undefined)
    if (nextSources) updateEditSources(nextSources)
  }, [])
  const media = useCanvasMedia({ pid: project.id, doc: { version: 1, ...doc, viewport }, getDoc: fullDoc, set: updateNode, flush: flushSave, openWorkbench: setWorkbenchId, openTasks: openConversationRun })
  function editNode(id: string, fn: (node: CanvasNode) => CanvasNode) { mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? fn(n) : n) }), `inspect:${id}`) }
  const latestNodeActions = useRef<CanvasNodeActions>(null!)
  function collapseAssistant() {
    setCanvasCollapsed(false)
    if (mobileCommands) setMobileChatOpen(false)
    else setChatOpen(false)
    assistantToggle.current?.focus()
  }
  function openAssistant() {
    setLeftPane('assistant')
    setFocusMode(false)
    setMobileLibrary(false)
    if (compactCommands && !mobileCommands) setSideVisibility('auto')
    if (mobileCommands) setMobileChatOpen(true)
    else setChatOpen(true)
    requestAnimationFrame(() => instructionRef.current?.focus())
  }
  function attachNodeToAssistant(id: string, suggestedInstruction?: string) {
    setInstructionTargets(current => current.includes(id) ? current : [...current, id])
    setInstructionTargetsLocked(true)
    if (suggestedInstruction) setAssistantInstruction(suggestedInstruction)
    openAssistant()
  }
  function attachSelectionToAssistant() {
    setInstructionTargets(current => [...new Set([...current, ...aiNodes.map(node => node.id)])])
    setInstructionTargetsLocked(true)
    openAssistant()
  }
  function toggleAssistant() {
    if (assistantOpen) collapseAssistant()
    else openAssistant()
  }
  function showStructure() {
    setLeftPane('library')
    setFocusMode(false)
    if (compactCommands && !mobileCommands) setSideVisibility('auto')
    setChatOpen(false)
    setMobileChatOpen(false)
    setLibraryOpen(true)
    setMobileLibrary(mobileCommands)
  }
  function revealPanel(next = panel) {
    setCanvasCollapsed(false)
    setFocusMode(false)
    setMobileChatOpen(false)
    setMobileLibrary(false)
    openPanel(next)
  }
  latestNodeActions.current = {
    set: updateNode,
    rename: (id, name) => editNode(id, n => ({ ...n, name })),
    remove: id => removeNodes(new Set([id])),
    toggle: id => editNode(id, n => ({ ...n, collapsed: !n.collapsed })),
    inspect: id => { setSelection(new Set([id])); setSelectedEdge(null); revealPanel('inspect') },
    openMap: id => setDesign({ page: 'maps', id }),
    retry: id => void retryNodes([id]),
    makeGame: (id, download) => makeGame(id, download),
    openPlaytest: gameId => {
      const current = docRef.current
      const existing = current.edges.find(e => e.from === gameId && current.nodes.some(n => n.id === e.to && n.type === 'playtest'))
      if (existing) { setWorkbenchId(existing.to); return }
      if (current.nodes.length >= 400 || current.edges.length >= 1200) { toast('画布容量已满，请先整理节点或连线'); return }
      const game = current.nodes.find(n => n.id === gameId)!
      const test = createNode('playtest', game.x + NODE_SPECS.game.width + 80, game.y)
      test.layout_group = game.layout_group
      mutate(d => ({ ...d, nodes: [...d.nodes, test], edges: [...d.edges, { id: newId('e'), from: gameId, to: test.id, kind: 'influence' }] }))
      setSelection(new Set([test.id])); setSelectedEdge(null); setWorkbenchId(test.id)
    },
  }
  const nodeActions = useMemo<CanvasNodeActions>(() => ({
    set: (...args) => latestNodeActions.current.set(...args), rename: (...args) => latestNodeActions.current.rename(...args),
    remove: id => latestNodeActions.current.remove(id), toggle: id => latestNodeActions.current.toggle(id),
    inspect: id => latestNodeActions.current.inspect(id), retry: id => latestNodeActions.current.retry(id),
    openMap: id => latestNodeActions.current.openMap(id),
    makeGame: (id, download) => latestNodeActions.current.makeGame(id, download),
    openPlaytest: id => latestNodeActions.current.openPlaytest(id),
  }), [])
  function locateNode(id: string, field?: string, inspect = true) {
    const node = docRef.current.nodes.find(n => n.id === id)
    if (scope && node?.layout_group !== scope) setScope(null)
    setMobileLibrary(false)
    if (node?.layout_group && node.group_collapsed) mutate(d => ({ ...d, nodes: d.nodes.map(n => n.layout_group === node.layout_group ? { ...n, group_collapsed: false } : n) }))
    setQuery(''); setFilter('all'); setSelection(new Set([id])); setSelectedEdge(null)
    if (inspect) revealPanel('inspect')
    requestAnimationFrame(() => {
      fit(new Set([id]))
      if (field) {
        const el = side.current?.querySelector<HTMLElement>(`[aria-label="${CSS.escape(field)}"]`)
        el?.closest('details')?.setAttribute('open', '')
        el?.focus(); el?.scrollIntoView({ block: 'nearest' })
      }
    })
  }
  useEffect(() => {
    if (initialNode && docRef.current.nodes.some(node => node.id === initialNode)) locateNode(initialNode)
  }, [initialNode])
  function removeNodes(ids: Set<string>) {
    ids = new Set(interactionNodes().filter(n => ids.has(n.id)).map(n => n.id))
    if (!ids.size) return
    const retained = (id: string) => ids.has(id) ? undefined : id
    mutate(d => ({ ...d, nodes: d.nodes.filter(n => !ids.has(n.id)).map(n => remapDesign(n, retained)), edges: d.edges.filter(e => !ids.has(e.from) && !ids.has(e.to)),
      removed: rememberRemoved({ version: 1, ...d }, ids) }))
    setSelection(new Set())
  }
  function removeSelection() {
    if (selectedEdge) {
      if (interactionGraph().edges.some(e => e.id === selectedEdge)) mutate(d => ({ ...d, edges: d.edges.filter(e => e.id !== selectedEdge) }))
      setSelectedEdge(null); return
    }
    removeNodes(selRef.current)
  }
  function paste(source: Doc, at?: { x: number; y: number }) {
    if (!source.nodes.length) return
    const bounds = unionRects(source.nodes.map(rectOf))!
    const dx = at ? at.x - bounds.x : 40, dy = at ? at.y - bounds.y : 40
    const ids = new Map(source.nodes.map(n => [n.id, newId()]))
    // 副本是新节点：不带同步状态，也不占用原数值的源码位置。
    const nodes = source.nodes.map(n => {
      const copy = { ...structuredClone(n), id: ids.get(n.id)!, x: Math.round(n.x + dx), y: Math.round(n.y + dy), synced: null, source_key: null, evidence: null } as CanvasNode
      if (isGenerationNode(copy)) copy.data = { ...copy.data, job_id: null, applied_job_id: null }
      if (scope) { copy.layout_group = scope; copy.group_collapsed = false }
      if (hasItems(copy)) copy.data.items = copy.data.items.map(i => ({ ...i, binding: null }))
      remapRuntime(copy, ids, new Map())
      return remapDesign(copy, id => ids.get(id))
    })
    const edges = source.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({ ...e, id: newId('e'), from: ids.get(e.from)!, to: ids.get(e.to)!, ...(e.points ? { points: e.points.map(p => ({ x: p.x + dx, y: p.y + dy })) } : {}) }))
    mutate(d => ({ ...d, nodes: [...d.nodes, ...nodes], edges: [...d.edges, ...edges] }))
    setSelection(new Set(nodes.map(n => n.id)))
  }
  const copySelection = (): Doc => {
    const ids = selectedInScope(), d = docRef.current
    return { nodes: d.nodes.filter(n => ids.has(n.id)), edges: d.edges.filter(e => ids.has(e.from) && ids.has(e.to)), removed: [] }
  }

  // --- 几何 ---------------------------------------------------------------------------------------
  const rectOf = (n: CanvasNode): Rect => ({ x: n.x, y: n.y, w: n.frame?.width ?? NODE_SPECS[n.type].width, h: n.frame ? (n.collapsed ? 48 : n.frame.height) : sizes[n.id] || estimateHeight(n) })
  const stageRect = () => stage.current!.getBoundingClientRect()
  const local = (e: { clientX: number; clientY: number }) => { const r = stageRect(); return { x: e.clientX - r.left, y: e.clientY - r.top } }
  const measure = useCallback((id: string) => {
    if (!measurementRefs.current.has(id)) measurementRefs.current.set(id, (el: HTMLElement | null) => {
      observers.current.get(id)?.disconnect()
      observers.current.delete(id)
      if (!el) return
      const observer = new ResizeObserver(() => setSizes(s => s[id] === el.offsetHeight ? s : { ...s, [id]: el.offsetHeight }))
      observer.observe(el)
      observers.current.set(id, observer)
    })
    return measurementRefs.current.get(id)!
  }, [])
  useEffect(() => {
    const ids = new Set(doc.nodes.map(n => n.id))
    for (const id of measurementRefs.current.keys()) if (!ids.has(id)) measurementRefs.current.delete(id)
  }, [doc.nodes])
  function frameCanvas(bounds: Rect | null) {
    const { width, height } = stageRect()
    const fitted = fitCanvas(bounds, width, height, viewStore.getState().focusMode)
    lastFit.current = { bounds, viewport: fitted }
    setViewport(fitted)
  }
  function fit(ids?: Set<string>, nodes = interactionNodes()) {
    if (!stage.current) return
    const chosen = nodes.filter(n => !ids?.size || ids.has(n.id))
    const bounds = unionRects(chosen.map(rectOf))
    frameCanvas(bounds)
    if (chosen.length !== 1 || !bounds) return
    requestAnimationFrame(() => {
      const fit = lastFit.current
      if (!stage.current || fit?.bounds !== bounds || fit.viewport !== documentStore.getState().viewport || fit.viewport.zoom < DETAIL_ZOOM) return
      const card = stage.current.querySelector<HTMLElement>(`.cv-node[data-node="${CSS.escape(chosen[0].id)}"]`)
      if (card?.offsetHeight && card.offsetHeight !== bounds.h) frameCanvas({ ...bounds, h: card.offsetHeight })
    })
  }
  function enterGroup(name: string) {
    if (!scope) rootViewport.current = viewRef.current
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.layout_group === name ? { ...n, group_collapsed:false } : n) }))
    setScope(name); setQuery(''); setFilter('all'); setSelection(new Set()); setSelectedEdge(null)
    requestAnimationFrame(() => fit(undefined, docRef.current.nodes.filter(n => n.layout_group === name)))
  }
  function insertSubgraph(source: CanvasDoc) {
    const before = new Set(docRef.current.nodes.map(n => n.id))
    const r = stageRect()
    const next = appendGraph(fullDoc(), source, screenToWorld(viewRef.current, r.width / 2, r.height / 2))
    const added = new Set(next.nodes.filter(n => !before.has(n.id)).map(n => n.id))
    if (scope) next.nodes = next.nodes.map(n => added.has(n.id) ? { ...n, layout_group: scope, group_collapsed: false } : n)
    mutate(() => next)
    setSelection(added)
    requestAnimationFrame(() => fit())
  }
  function zoomBy(factor: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, v.zoom * factor, r.width / 2, r.height / 2))
  }
  function zoomTo(zoom: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, zoom, r.width / 2, r.height / 2))
  }

  // --- 整理与对齐 -----------------------------------------------------------------------------------
  function moveTo(pos: Record<string, { x: number; y: number }>, key?: string) {
    const allowed = new Set(interactionNodes().map(n => n.id))
    mutate(d => {
      let changed = false
      const nodes = d.nodes.map(n => {
        const p = pos[n.id]
        if (!allowed.has(n.id) || !p || (p.x === n.x && p.y === n.y)) return n
        changed = true
        return { ...n, x: p.x, y: p.y }
      })
      return changed ? { ...d, nodes } : d
    }, key)
  }
  function organizeAll() {
    const d = interactionGraph()
    if (d.nodes.length < 2) return
    moveTo(organize(d.nodes, d.edges, rectOf))
    requestAnimationFrame(() => fit())
  }
  function organizeSelection() {
    const selected = copySelection()
    if (selected.nodes.length > 1) moveTo(organize(selected.nodes, selected.edges, rectOf))
  }
  function align(mode: AlignMode) {
    const ids = selectedInScope()
    moveTo(alignRects(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => ({ id: n.id, rect: rectOf(n) })), mode))
  }
  function groupSelection(name: string) {
    const ids = selectedInScope()
    mutate(d => ({ ...d, nodes: d.nodes.map(n => ids.has(n.id) ? { ...n, layout_group: name || null, group_collapsed: false } : n) }))
  }
  function createSelectionGroup() {
    const names = new Set(docRef.current.nodes.map(n => n.layout_group))
    let index = 1
    while (names.has('分组' + index)) index++
    groupSelection('分组' + index)
    if (scope) setScope(null)
    if (query.trim()) setQuery('')
  }
  function saveSelectionAsset() {
    const name = assetName?.trim()
    if (!name) return
    if (templateStore.templates.length >= 20) { toast('子图模板已满，请先移除不用的模板'); return }
    const template = { id: newId('tpl'), name, doc: { version: 1 as const, ...copySelection(), viewport: null } }
    try {
      templateStore.write([...templateStore.templates, template])
      setAssetName(null); toast('已存为组合资产，可在「子图模板」中插入')
    } catch { toast('本机模板空间不足，组合资产未保存') }
  }
  async function downloadSelection() {
    const selected = { version: 1 as const, ...copySelection(), viewport: null }
    if (!selected.nodes.length || downloadingSelection) return
    setDownloadingSelection(true)
    try {
      const { downloadCanvasSelection } = await import('../../canvas-selection-download')
      await downloadCanvasSelection(selected, media.store.getSnapshot().assets, activeGroup ?? '画布选区')
    } catch (error) { toast('批量下载失败：' + errMsg(error)) }
    finally { setDownloadingSelection(false) }
  }
  /** 方向键微移；连续按键合并为一步撤销。 */
  function nudge(dx: number, dy: number) {
    const ids = selectedInScope()
    moveTo(Object.fromEntries(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => [n.id, { x: n.x + dx, y: n.y + dy }])), 'nudge')
  }
  function collapseSelection(collapsed: boolean) {
    const ids = selectedInScope()
    mutate(d => ({ ...d, nodes: d.nodes.map(n => ids.has(n.id) ? { ...n, collapsed } : n) }))
  }
  function insertRule(edgeId: string) {
    // 下游被右移的节点高度不变，按原 id 量取即可。
    const graph = interactionGraph()
    const result = insertOnEdge(graph, edgeId, rectOf)
    if (!result) return
    if (scope) result.node.layout_group = scope
    const changed = new Map(result.nodes.map(n => [n.id, n])), replacedEdges = new Set(graph.edges.map(e => e.id))
    mutate(d => ({ ...d, nodes: [...d.nodes.map(n => changed.get(n.id) ?? n), result.node],
      edges: [...d.edges.filter(e => !replacedEdges.has(e.id)), ...result.edges] }))
    setSelection(new Set([result.node.id])); setSelectedEdge(null)
  }
  function addNode(type: CanvasNodeType, wx: number, wy: number, from?: string, design?: CanvasDraftNode, group = scope) {
    const x = wx - NODE_SPECS[type].width / 2, y = wy - 20
    const node = type === 'game' && !design && !docRef.current.nodes.length
      ? projectGameNode(project, x, y) : createNode(type, x, y, design?.name, design?.data)
    if (group) node.layout_group = group
    mutate(d => {
      const ok = from && !connectionError([...d.nodes, node], d.edges, from, node.id, edgeKindRef.current)
      return { ...d, nodes: [...d.nodes, node], edges: ok ? [...d.edges, { id: newId('e'), from: from!, to: node.id, kind: edgeKindRef.current }] : d.edges }
    })
    setSelection(new Set([node.id])); setSelectedEdge(null); setMenu(null); setPanel('inspect')
    return node
  }
  function addAtCenter(type: CanvasNodeType, design?: CanvasDraftNode) {
    const r = stageRect()
    const c = screenToWorld(viewRef.current, r.width / 2, r.height / 2)
    // 视野中心被占用时向右下错开，避免新节点盖住已有节点。
    const probe = createNode(type, 0, 0, design?.name, design?.data)
    const w = NODE_SPECS[type].width, h = estimateHeight(probe)
    const rects = interactionNodes().map(rectOf)
    let x = c.x, y = isGenerationNode(probe) ? c.y - h / 2 + 20 : c.y
    for (let i = 0; ; i++) {
      const bounds = { x: x - w / 2 - 20, y: y - 40, w: w + 40, h: h + 40 }
      const occupied = rects.find(b => intersects(bounds, b))
      if (!occupied) break
      if (i >= 40) {
        y = occupied.y + occupied.h + 40
      } else if (i % 8 === 7) {
        x = c.x
        y += 120
      } else {
        x += 60
      }
    }
    const added = addNode(type, x, y, undefined, design)
    if (isGenerationNode(added) || (type === 'game' && !rects.length)) requestAnimationFrame(() => fit(new Set([added.id])))
    return added
  }
  async function importOffice(rows: CanvasDraftNode[], current: () => boolean) {
    const before = docRef.current
    if (before.nodes.length + rows.length > 400) throw new Error('画布最多支持 400 个节点，请减少所选条目。')
    const visible = interactionNodes()
    const left = visible.length ? Math.max(...visible.map(n => n.x + NODE_SPECS[n.type].width)) + 80 : 0
    const nodes = rows.map((draft,i) => ({ ...createNode(draft.type, left + (i % 3)*360, Math.floor(i/3)*480, draft.name, draft.data), layout_group: scope }))
    await api.validateCanvas(project.id, {version:1, ...before, nodes:[...before.nodes, ...nodes], viewport:viewRef.current})
    if (!current()) return
    if (docRef.current !== before) throw new Error('画布已更新，请再次确认导入。')
    mutate(d => ({...d, nodes:[...d.nodes,...nodes]}))
    const ids = new Set(nodes.map(n => n.id))
    setSelection(ids); fit(ids,nodes); toast(`已导入 ${nodes.length} 个条目`)
  }
  function addFrame(x: number, y: number) {
    const node = { ...createNode('note', x, y, '注释框'), layout_group: scope, frame: { width: 600, height: 360, color: 'amber' as const } }
    mutate(d => ({ ...d, nodes: [...d.nodes, node] }))
    setSelection(new Set([node.id])); setSelectedEdge(null); setPanel('inspect')
  }
  function link(from: string, to: string) {
    const ids = new Set(interactionNodes().map(n => n.id))
    if (!ids.has(from) || !ids.has(to)) return
    const error = connectionError(docRef.current.nodes, docRef.current.edges, from, to, edgeKindRef.current)
    if (error) { if (error !== '已经连接') toast(error); return }
    mutate(d => ({ ...d, edges: [...d.edges, { id: newId('e'), from, to, kind: edgeKindRef.current }] }))
  }

  // --- 指针交互 -------------------------------------------------------------------------------------
  function onPointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement
    if (target.closest('.cv-ui') || e.button === 2) return
    setMenu(null)
    pointer.current = local(e)
    const portOut = graphView === 'story' ? null : target.closest<HTMLElement>('[data-port-out]')
    const head = target.closest<HTMLElement>('[data-node-drag]')
    const card = target.closest<HTMLElement>('[data-node]')
    const edge = target.closest<SVGElement>('[data-edge]')
    const additiveClick = e.shiftKey || e.ctrlKey || e.metaKey
    const onSelectionFrame = !additiveClick && target.classList.contains('cv-selection-frame')
    const groupFrame = !additiveClick && target.closest<HTMLElement>('[data-canvas-group]')
    const start = (next: Drag) => {
      drag.current = next
      window.addEventListener('pointermove', onPointerMove)
      window.addEventListener('pointerup', onPointerUp, { once: true })
      window.addEventListener('pointercancel', onPointerUp, { once: true })
    }
    if (e.button === 1 || spaceDown || (!onSelectionFrame && !groupFrame && !portOut && !card && !edge && tool === 'pan' && !e.shiftKey)) {
      e.preventDefault()
      start({ kind: 'pan', x: e.clientX, y: e.clientY, start: viewRef.current, clearOnClick: !spaceDown && e.button === 0 })
      return
    }
    if (portOut) {
      e.preventDefault()
      const p = local(e)
      setPendingLink({ from: portOut.dataset.portOut!, ...screenToWorld(viewRef.current, p.x, p.y) })
      setLinkTarget(null)
      start({ kind: 'connect', from: portOut.dataset.portOut! })
      return
    }
    const route = target.closest<SVGElement>('[data-route]')
    if (route && edge) { e.preventDefault(); start({ kind: 'route', edge: edge.dataset.edge!, index: Number(route.dataset.route), before: docRef.current }); return }
    const resize = target.closest<HTMLElement>('[data-frame-resize]')
    if (resize) {
      const node = docRef.current.nodes.find(n => n.id === resize.dataset.frameResize)
      if (node?.frame) { e.preventDefault(); start({ kind: 'frame', id: node.id, x: e.clientX, y: e.clientY, ...node.frame, before: docRef.current }) }
      return
    }
    if (edge) { setSelectedEdge(edge.dataset.edge!); setSelection(new Set()); setPanel('inspect'); return }
    if (card || onSelectionFrame || groupFrame) {
      let ids = selectedInScope()
      if (groupFrame) {
        ids = new Set(expandedGroups.get(groupFrame.dataset.canvasGroup!)!.map(n => n.id))
        setSelection(ids); setSelectedEdge(null)
      } else if (card) {
        const id = card.dataset.node!
        const members = cardMemberIds(card)
        if (additiveClick) {
          const remove = members.every(member => ids.has(member))
          for (const member of members) {
            if (remove) ids.delete(member)
            else ids.add(member)
          }
        } else if (!ids.has(id)) ids = new Set(members)
        setSelection(ids); setSelectedEdge(null)
        if (ids.size === 1 && !additiveClick) {
          setPanel(current => current === 'preview' && project.engine === 'dsl' ? current : 'inspect')
          if (mobileCommands) { setMobileChatOpen(false); setMobileLibrary(false) }
        }
        if (!head || !ids.has(id) || target.closest('button, input')) return
      }
      e.preventDefault()
      const d = docRef.current
      const moving = d.nodes.filter(n => ids.has(n.id))
      const box = unionRects(groupedNodes.filter(n => ids.has(n.id)).map(rectOf))
      if (!box) return
      start({ kind: 'nodes', x: e.clientX, y: e.clientY, origin: Object.fromEntries(moving.map(n => [n.id, { x: n.x, y: n.y }])),
        box, others: groupedNodes.filter(n => !ids.has(n.id)).map(rectOf), before: d, moved: false, clearOnClick: onSelectionFrame })
      return
    }
    e.preventDefault()
    const additive = additiveClick ? selectedInScope() : new Set<string>()
    if (!additive.size) setSelection(new Set())
    setSelectedEdge(null)
    const p = local(e)
    start({ kind: 'marquee', x: p.x, y: p.y, additive })
  }
  function onPointerMove(e: PointerEvent) {
    pendingMove.current = e
    if (moveFrame.current === undefined) moveFrame.current = requestAnimationFrame(() => {
      moveFrame.current = undefined
      const next = pendingMove.current; pendingMove.current = null
      if (next) applyPointerMove(next)
    })
  }
  function applyPointerMove(e: PointerEvent) {
    const d = drag.current
    if (!d || !stage.current) return
    const p = local(e)
    pointer.current = p
    if (d.kind === 'pan') {
      const dx = e.clientX - d.x, dy = e.clientY - d.y
      if (Math.hypot(dx, dy) >= 3) d.clearOnClick = false
      setViewport({ ...d.start, x: d.start.x + dx, y: d.start.y + dy })
    }
    else if (d.kind === 'route') {
      const world = screenToWorld(viewRef.current, p.x, p.y)
      const point = { x: Math.max(-1e6, Math.min(1e6, Math.round(world.x))), y: Math.max(-1e6, Math.min(1e6, Math.round(world.y))) }
      setDoc({ ...docRef.current, edges: docRef.current.edges.map(edge => edge.id === d.edge ? { ...edge, points: edge.points?.map((v, i) => i === d.index ? point : v) } : edge) }, false)
    } else if (d.kind === 'frame') {
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => n.id === d.id ? { ...n, frame: { ...n.frame!, width: Math.min(4000, Math.max(240, Math.round(d.width + (e.clientX - d.x) / viewRef.current.zoom))), height: Math.min(4000, Math.max(140, Math.round(d.height + (e.clientY - d.y) / viewRef.current.zoom))) } } : n) }, false)
    }
    else if (d.kind === 'nodes') {
      if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 3) return
      d.moved = true
      const zoom = viewRef.current.zoom
      let dx = (e.clientX - d.x) / zoom, dy = (e.clientY - d.y) / zoom
      // 靠近其他节点的边缘或中线时吸附并显示辅助线；按住 Alt 临时关闭。
      if (e.altKey) setGuides([])
      else {
        const snap = snapMove({ ...d.box, x: d.box.x + dx, y: d.box.y + dy }, d.others, SNAP_PX / zoom)
        dx += snap.dx; dy += snap.dy
        setGuides(snap.guides)
      }
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => d.origin[n.id] ? { ...n, x: Math.round(d.origin[n.id].x + dx), y: Math.round(d.origin[n.id].y + dy) } : n),
        edges: moveRoutePoints(docRef.current.edges, d.before.edges, d.origin, dx, dy) }, false)
      if (Date.now() - dragDraftAt.current >= 250) { dragDraftAt.current = Date.now(); saver.update(fullDoc()) }
    } else if (d.kind === 'connect') {
      setPendingLink(old => old && { ...old, ...screenToWorld(viewRef.current, p.x, p.y) })
      setLinkTarget(connectionTarget(e)?.id ?? null)
    }
    else if (d.kind === 'marquee') {
      const rect = normalizeRect(d.x, d.y, p.x, p.y)
      setMarquee(rect)
      const v = viewRef.current
      const world = { x: (rect.x - v.x) / v.zoom, y: (rect.y - v.y) / v.zoom, w: rect.w / v.zoom, h: rect.h / v.zoom }
      const hit = new Set(groupedNodes.filter(n => intersects(rectOf(n), world)).map(n => n.id))
      setSelection(new Set(interactionNodes().filter(n => d.additive.has(n.id) || hit.has(representatives.get(n.id)?.id ?? n.id)).map(n => n.id)))
    }
  }
  function connectionTarget(e: PointerEvent) {
    const p = local(e), world = screenToWorld(viewRef.current, p.x, p.y)
    const hit = (document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null)?.closest<HTMLElement>('[data-node]')
    const nodes = interactionNodes()
    return hit ? nodes.find(n => n.id === hit.dataset.node)
      : [...nodes].reverse().find(n => intersects({ x: world.x - 16, y: world.y - 16, w: 32, h: 32 }, rectOf(n)))
  }
  function onPointerUp(e: PointerEvent) {
    if (moveFrame.current !== undefined) cancelAnimationFrame(moveFrame.current)
    moveFrame.current = undefined
    if (pendingMove.current) { applyPointerMove(pendingMove.current); pendingMove.current = null }
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', onPointerUp)
    window.removeEventListener('pointercancel', onPointerUp)
    const d = drag.current
    drag.current = null
    if (!d || !stage.current) return
    if (d.kind === 'pan') {
      if (d.clearOnClick && e.type === 'pointerup') { setSelection(new Set()); setSelectedEdge(null) }
      saver.update(fullDoc())
    }
    if (d.kind === 'route' || d.kind === 'frame') {
      if (e.type === 'pointercancel') setDoc(d.before)
      else if (!same(d.before, docRef.current)) { remember(d.before); saver.update(fullDoc()) }
    }
    if (d.kind === 'nodes') {
      setGuides([])
      if (d.moved) { remember(d.before); saver.update(fullDoc()) }
      else if (d.clearOnClick && e.type === 'pointerup') setSelection(new Set())
      else if (e.type === 'pointerup' && compactCommands && !focusMode && sideVisibility === 'auto' && selRef.current.size === 1) setSideVisibility('open')
    }
    if (d.kind === 'marquee') {
      setMarquee(null)
      if (e.type === 'pointercancel') setSelection(d.additive)
    }
    if (d.kind !== 'connect') return
    setPendingLink(null); setLinkTarget(null)
    if (e.type === 'pointercancel') return
    const p = local(e)
    const world = screenToWorld(viewRef.current, p.x, p.y)
    // 松开在卡片上（或附近）即连到该节点；松开在空白处弹出可接收的节点类型。
    const target = connectionTarget(e)
    if (target) { if (target.id !== d.from) link(d.from, target.id); return }
    setMenu({ sx: p.x, sy: p.y, wx: world.x, wy: world.y, from: d.from })
  }
  function onContextMenu(e: ReactMouseEvent) {
    const target = e.target as HTMLElement
    if (target.closest('input, textarea')) return
    e.preventDefault()
    if (target.closest('.cv-ui')) return
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    const card = target.closest<HTMLElement>('[data-node]'), edge = target.closest<SVGElement>('[data-edge]')
    const groupFrame = target.closest<HTMLElement>('[data-canvas-group]')
    setMenu(null); setZoomOpen(false)
    if (edge) {
      setSelectedEdge(edge.dataset.edge!); setSelection(new Set()); setPanel('inspect')
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'edge', id: edge.dataset.edge })
    } else if (card || groupFrame || target.classList.contains('cv-selection-frame')) {
      // 右键不在选区内的节点时改为只选它；在选区内则作用于整个选区。
      if (card && !selRef.current.has(card.dataset.node!)) {
        setSelection(new Set(cardMemberIds(card)))
      } else if (groupFrame) setSelection(new Set(expandedGroups.get(groupFrame.dataset.canvasGroup!)!.map(n => n.id)))
      setSelectedEdge(null)
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'node' })
    } else setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'pane' })
  }
  useEffect(() => () => {
    if (moveFrame.current !== undefined) cancelAnimationFrame(moveFrame.current)
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', onPointerUp)
    window.removeEventListener('pointercancel', onPointerUp)
    observers.current.forEach(o => o.disconnect())
  }, [])

  // 滚轮围绕光标缩放；需非被动监听才能阻止页面滚动。
  useEffect(() => {
    const el = stage.current!
    const wheel = (e: WheelEvent) => {
      const target = e.target as HTMLElement
      if (target.closest('.cv-ui') || (target.tagName === 'TEXTAREA' && target.scrollHeight > target.clientHeight)) return
      e.preventDefault()
      const p = local(e)
      const factor = e.ctrlKey ? Math.exp(-e.deltaY * 0.01) : e.deltaY > 0 ? 1 / WHEEL_STEP : WHEEL_STEP
      setViewport(v => zoomAt(v, v.zoom * factor, p.x, p.y))
    }
    // 焦点移到视野外节点里的输入框时，浏览器会滚动这个 overflow:hidden 的容器，
    // 让工具栏与点阵错位；改为等量平移画布，容器始终保持在原点。
    const scroll = () => {
      const dx = el.scrollLeft, dy = el.scrollTop
      if (!dx && !dy) return
      el.scrollLeft = 0; el.scrollTop = 0
      setViewport(v => ({ ...v, x: v.x - dx, y: v.y - dy }))
    }
    el.addEventListener('wheel', wheel, { passive: false })
    el.addEventListener('scroll', scroll)
    return () => { el.removeEventListener('wheel', wheel); el.removeEventListener('scroll', scroll) }
  }, [])
  // 画布尺寸：菜单收边与小地图的视野框都要用。
  useEffect(() => {
    const el = stage.current!
    let previous = { w: el.clientWidth, h: el.clientHeight }
    setStageSize(previous)
    const observer = new ResizeObserver(() => {
      const next = { w: el.clientWidth, h: el.clientHeight }
      // Keep the same world point in the centre when a dock opens or the window narrows.
      if (previous.w && previous.h && next.w && next.h && (next.w !== previous.w || next.h !== previous.h)) {
        const dx = (next.w - previous.w) / 2, dy = (next.h - previous.h) / 2
        const fit = lastFit.current
        if (fit && fit.viewport === documentStore.getState().viewport) {
          frameCanvas(fit.bounds)
        } else {
          setViewport(current => ({ ...current, x: current.x + dx, y: current.y + dy }))
        }
      }
      previous = next
      setStageSize(next)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { localStorage.setItem(MINIMAP_KEY, minimap ? 'on' : 'off') }, [minimap])
  useEffect(() => { localStorage.setItem(COMPACT_KEY, compact ? 'on' : 'off') }, [compact])

  // --- 键盘 ---------------------------------------------------------------------------------------
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (editable(e.target) || document.querySelector('.modal-backdrop, .confirm-dialog[open]') || (e.target instanceof Element && e.target.closest('.cv-generation-content, .cv-effect-content'))) return
      const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase()
      // 工程台打开时接管键盘：只保留撤销/重做，Esc 返回画布。
      if (stageOpen) {
        if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo() }
        else if (mod && k === 'y') { e.preventDefault(); redo() }
        else if (k === 'escape') setStageOpen(false)
        return
      }
      if (k === ' ') { e.preventDefault(); setSpaceDown(true); return }
      if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return }
      if (mod && k === 'y') { e.preventDefault(); redo(); return }
      if (mod && k === 'a') { e.preventDefault(); setSelectedEdge(null); setSelection(new Set(interactionNodes().map(n => n.id))); return }
      if (mod && k === 'c') { clipboard.current = copySelection(); return }
      if (mod && k === 'v' && clipboard.current) { e.preventDefault(); paste(clipboard.current, screenToWorld(viewRef.current, pointer.current.x, pointer.current.y)); return }
      if (mod && k === 'd') { e.preventDefault(); paste(copySelection()); return }
      if (mod && k === 'o') { e.preventDefault(); organizeAll(); return }
      if (mod && e.code === 'Digit1') { e.preventDefault(); fit(); return }
      if (mod && (k === '=' || k === '+')) { e.preventDefault(); zoomBy(BUTTON_STEP); return }
      if (mod && k === '-') { e.preventDefault(); zoomBy(1 / BUTTON_STEP); return }
      if (mod) return
      if (e.shiftKey && e.code === 'Digit1') { zoomTo(1); return }
      if (e.shiftKey && e.code === 'Digit5') { zoomTo(0.5); return }
      // 方向键微移选中节点（Shift 加大步长）；焦点在侧栏等画布外的控件时不接管。
      const arrow = ({ arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] } as Record<string, number[]>)[k]
      if (arrow && selRef.current.size && (e.target === document.body || (e.target instanceof Element && e.target.closest('.cv-stage')))) {
        e.preventDefault()
        const step = e.shiftKey ? 20 : 4
        nudge(arrow[0] * step, arrow[1] * step)
        return
      }
      if (k === 'delete' || k === 'backspace') { e.preventDefault(); removeSelection() }
      else if (k === 'escape') {
        if (drag.current?.kind === 'marquee') { drag.current = null; setMarquee(null) }
        if (selection.size || selectedEdge || menu || ctx || zoomOpen) {
          setSelection(new Set()); setSelectedEdge(null); setMenu(null); setCtx(null); setZoomOpen(false)
        } else if (focusMode) {
          setFocusMode(false); setChatOpen(true)
        }
      }
      else if (k === 'f') fit(selRef.current)
      else if (k === 'v') setTool('select')
      else if (k === 'h') setTool('pan')
    }
    const up = (e: KeyboardEvent) => { if (e.key === ' ') setSpaceDown(false) }
    addEventListener('keydown', down)
    addEventListener('keyup', up)
    return () => { removeEventListener('keydown', down); removeEventListener('keyup', up) }
  })

  // 首次打开：把已有内容放进视野。
  useEffect(() => { if (doc.nodes.length && !initial.viewport?.zoom) requestAnimationFrame(() => fit()) }, [])

  // --- 右侧栏宽度：拖动左边缘调整，至少给画布留 360px ------------------------------------------------
  // 窗口变窄时 CSS 会让侧栏暂时窄于 sideW，交互一律从实际宽度算起。
  const shownSide = () => side.current?.offsetWidth ?? sideW
  const sideRoom = () => stageRect().width + shownSide()
  const resizeSide = (w: number) => setSideW(clampSide(w, sideRoom()))
  useEffect(() => { localStorage.setItem(SIDE_KEY, String(sideW)) }, [sideW])
  function startResize(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const handle = e.currentTarget, x0 = e.clientX, w0 = shownSide(), room = sideRoom()
    handle.setPointerCapture(e.pointerId)
    setResizing(true)
    const move = (ev: PointerEvent) => setSideW(clampSide(w0 + x0 - ev.clientX, room))
    const end = () => {
      handle.removeEventListener('pointermove', move)
      handle.removeEventListener('pointerup', end)
      handle.removeEventListener('pointercancel', end)
      setResizing(false)
    }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', end)
    handle.addEventListener('pointercancel', end)
  }
  function resizeKey(e: ReactKeyboardEvent) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); resizeSide(shownSide() + (e.key === 'ArrowLeft' ? 24 : -24)) }
    else if (e.key === 'Home') { e.preventDefault(); resizeSide(SIDE_DEFAULT) }
  }
  function startLeftResize(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const x = e.clientX, start = leftW
    const total = editorRef.current?.clientWidth || window.innerWidth
    setResizing(true)
    let lastSnapFull = false, lastSnapCollapse = false
    const move = (ev: PointerEvent) => {
      const raw = start + ev.clientX - x
      const res = resolveLeftSplitDrag(raw, total)
      lastSnapFull = res.snapFullscreen
      lastSnapCollapse = res.snapCanvasCollapsed
      setLeftDragFade(res.fadeProgress)
      setSnapFullscreenHint(res.snapFullscreen)
      if (!res.snapFullscreen) {
        setLeftW(res.width)
        localStorage.setItem(LEFT_KEY, String(res.width))
      }
    }
    const end = () => {
      setResizing(false)
      setLeftDragFade(0)
      setSnapFullscreenHint(false)
      if (lastSnapFull) setFocusMode(true)
      else if (lastSnapCollapse) setCanvasCollapsed(true)
      else setCanvasCollapsed(false)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
      window.removeEventListener('pointercancel', end)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
  }
  function leftResizeKey(e: ReactKeyboardEvent) {
    if (e.key === 'ArrowRight') { e.preventDefault(); const w = Math.min(560, leftW + 24); setLeftW(w); localStorage.setItem(LEFT_KEY, String(w)) }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); const w = Math.max(220, leftW - 24); setLeftW(w); localStorage.setItem(LEFT_KEY, String(w)) }
    else if (e.key === 'Home') { e.preventDefault(); setLeftW(LEFT_DEFAULT); localStorage.setItem(LEFT_KEY, String(LEFT_DEFAULT)) }
  }
  const wide = sideW > (SIDE_DEFAULT + SIDE_WIDE) / 2

  // --- 交给专家：记下画布发起的运行，结束时提示并刷新预览台 -----------------------------------------------
  type TrackedRun = { snapshot: CanvasDoc; ids: string[]; all: boolean }
  const runKey = (id: string) => `ruojing.canvasRun:${project.id}:${id}`
  const [tracked] = useState(() => {
    const records = new Map<string, TrackedRun>()
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (!key?.startsWith(`ruojing.canvasRun:${project.id}:`)) continue
      try {
        const record = JSON.parse(localStorage.getItem(key) || '') as TrackedRun
        if (record.snapshot?.version === 1 && Array.isArray(record.ids)) records.set(key.split(':').at(-1)!, record)
      } catch { /* Preserve unreadable recovery records. */ }
    }
    return records
  })
  const reconciling = useRef(new Set<string>())
  const finalizing = useRef(new Set<string>())
  const editorLive = useRef(true)
  function trackRun(id: string, record: TrackedRun) {
    tracked.set(id, record)
    setConversationRunId(id)
    setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => record.ids.includes(n.id) ? { ...n, evidence: { run_id: id, task_ids: [] } } : n) })
    try { localStorage.setItem(runKey(id), JSON.stringify(record)) }
    catch { setDraftError('运行恢复记录保存失败，请保持页面打开直到执行结束') }
    setNodeRun(current => ({ ...current, ...Object.fromEntries(record.ids.map(id => [id, 'queued'])) }))
    // Let the submit handler finish its notice before reconciling a very fast run.
    window.setTimeout(() => { if (editorLive.current) void reconcileRef.current(id) }, 0)
  }
  function applyRunResult(run: Run, record: TrackedRun) {
    const { states, settled, suspended, done, acknowledgeAll } = canvasRunProgress(run, record.ids, record.all)
    const tasks = run.tasks ?? []
    setNodeRun(current => ({ ...current, ...states }))
    setRunSnapshots(current => ({ ...current, [run.id]: run }))
    if (suspended) {
      setNotice({ text: '执行待恢复，修改仍待同步。请在制作记录中处理中断并继续，恢复记录已保留。', run: true })
      return
    }
    if (!settled) return
    if (acknowledgeAll || done.size) {
      const next = acknowledgeSync(fullDoc(), record.snapshot, {}, done, acknowledgeAll)
      setDoc(next)
      history.current = { past: [], future: [] }
    }
    setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => record.ids.includes(n.id) ? { ...n, evidence: { run_id: run.id,
      task_ids: tasks.filter(t => !t.superseded && (record.all || t.canvas_node_ids?.includes(n.id))).map(t => t.id) } } : n) })
    finalizing.current.add(run.id)
    // Keep the execution journal until its acknowledgement has reached the server.
    // If saving fails, reload can safely reconcile this same immutable snapshot again.
    void finishAcknowledgement(run.id)
    setExecutionRefresh(v => ({ version: v.version + 1, changedAt: Date.now() }))
    const failed = record.ids.filter(id => !done.has(id))
    if (failed.length || run.status !== 'completed') {
      setNotice({ text: `执行${RUN_STATUS_LABEL[run.status]}，未完成的修改仍待同步。可查看原因后重试。`, retry: record.all ? undefined : failed, run: true })
    } else {
      toast('修改已生效，可以开始试玩验证')
      setNotice({ text: '修改已生效。请在预览台试玩确认；修改完成不代表试玩验证通过。', extract: true })
    }
  }
  async function finishAcknowledgement(id: string) {
    try {
      await flushSave()
      localStorage.removeItem(runKey(id))
      finalizing.current.delete(id); tracked.delete(id)
      setTick(t => t + 1)
    } catch { /* Keep the journal and prevent another run until the acknowledgement is saved. */ }
  }
  async function reconcileRun(id: string) {
    if (recovering.current || !tracked.has(id) || reconciling.current.has(id)) return
    if (finalizing.current.has(id)) { await finishAcknowledgement(id); return }
    reconciling.current.add(id)
    try {
      const run = await api.run(id)
      const record = tracked.get(id)
      if (editorLive.current && !recovering.current && record) applyRunResult(run, record)
    } catch { /* Network recovery and polling retry without acknowledging changes. */ }
    finally { reconciling.current.delete(id) }
  }
  const reconcileRef = useRef(reconcileRun)
  reconcileRef.current = reconcileRun
  useEffect(() => {
    editorLive.current = true
    const refresh = () => { for (const id of tracked.keys()) void reconcileRef.current(id) }
    refresh()
    const timer = window.setInterval(refresh, 3000)
    window.addEventListener('online', refresh)
    return () => { editorLive.current = false; window.clearInterval(timer); window.removeEventListener('online', refresh) }
  }, [tracked])

  /** Save first; the server compiles exactly the acknowledged revision. */
  async function startCanvasRun(prompt: string, options: RunOptions, nodeIds?: string[], submitted?: CanvasDoc) {
    if (tracked.size) throw new Error('请等待当前执行完成后再运行')
    const saved = await flushSave()
    if (submitted && !same(saved.doc, submitted)) throw new Error('保存期间画布又有修改，请检查最新内容后重新同步')
    const ids = nodeIds ?? pendingChanges(saved.doc).flatMap(item => item.kind === 'removed' ? [] : [item.node.id])
    const result = await api.runCanvas(project.id, {
      node_ids: ids, expected_revision: saved.revision, prompt,
      team_id: options.mode === 'team' ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? false,
      review_plan: options.reviewPlan ?? false,
    }).catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    trackRun(result.run_id, { snapshot: saved.doc, ids: [...new Set(result.canvas.tasks.flatMap(task => task.node_ids))], all: false })
    return result
  }

  async function startRun(prompt: string, options: RunOptions, submitted?: CanvasDoc, nodeIds?: string[]) {
    if (tracked.size) throw new Error('请等待当前执行完成后再运行')
    const saved = await flushSave()
    if (submitted && !same(saved.doc, submitted)) throw new Error('保存期间画布又有修改，请检查最新内容后重新同步')
    const run = await api.createRun(project.id, {
      prompt, mode: options.mode, expected_canvas_revision: saved.revision,
      attachments: options.attachments,
      role: options.mode === 'expert' ? engineerFor(project.engine) : undefined,
      team_id: options.mode === 'team' && options.teamId ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      workflow: options.workflow ?? 'auto',
      workflow_steps: options.workflow === 'custom' ? options.workflowSteps : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? false,
      review_plan: options.reviewPlan ?? false,
    }).catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    // A game-node run acknowledges only the connected design captured at submission.
    const snapshot = submitted && nodeIds ? { ...submitted, nodes: submitted.nodes.filter(node => nodeIds.includes(node.id)), removed: [] } : submitted ?? emptyDoc()
    trackRun(run.id, { snapshot, ids: nodeIds ?? (submitted
      ? pendingChanges(submitted).flatMap(item => item.kind === 'removed' ? [] : [item.node.id]) : []), all: !!submitted })
  }
  async function makeGame(id: string, download = false) {
    if (gameStarting.current || busy || watch.running) throw new Error('请等待当前制作任务完成。')
    gameStarting.current = true; setBusy('run')
    try {
      const saved = await flushSave()
      const request = canvasGameRequest(saved.doc, id, await api.assets(project.id), project.engine)
      if (download) {
        if (!saved.revision) throw new Error('请先保存画布')
        const blob = await api.downloadCanvasDesign(project.id, {game_id:id, expected_revision:saved.revision, node_ids:request.designNodeIds, prompt:request.prompt})
        saveDownload(blob, (saved.doc.nodes.find(n => n.id === id)?.name || project.name) + '-设计包.zip')
        return
      }
      let prompt = request.prompt
      if (project.engine === 'web') {
        if (!saved.revision) throw new Error('请先保存画布')
        const { path } = await api.exportCanvasRuntime(project.id, id, saved.revision, !request.usesRuntime)
        if (path) prompt += '\n画布运行时模块（游戏目录内）：' + path
      }
      await startRun(prompt, { mode: settings?.creation.mode ?? 'agent', attachments: request.attachments, quality: project.quality }, saved.doc, request.nodeIds)
      setNotice({ text: '已按游戏节点及连入的素材和规则开始制作。', run: true })
      toast('已按连线开始制作，可在顶部查看进度')
    } finally { gameStarting.current = false; setBusy('') }
  }
  const watched = useGameWatch(project.id, id => { void reconcileRun(id) }, id => { void reconcileRun(id) })
  const watch = { ...watched, running: Math.max(watched.running, tracked.size), version: watched.version + executionRefresh.version,
    changedAt: Math.max(watched.changedAt, executionRefresh.changedAt) }
  async function retryNodes(ids: string[]) {
    if (!ids.length) return
    setBusy('run'); setNotice(null)
    try {
      await startCanvasRun('重跑规则画布中没有执行成功的节点', { mode: 'team', quality: project.quality }, ids)
      setNotice({ text: '已重新提交失败的画布节点。', run: true })
    } catch (e) {
      setNotice({ text: '重跑失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function fixFromPreview(prompt: string) {
    setBusy('run'); setNotice(null)
    try {
      await startRun(prompt, { mode: 'expert' })
      setNotice({ text: '已把运行错误交给专家修复，修好后预览台会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  function openConversationRun(runId?: string) {
    setConversationRunId(runId)
    setConversationOpen(true)
    onOpenConversation(project.id, runId)
  }
  async function openProjectConversation() {
    let runId = conversationRunId ?? initialRunId
    if (watch.running) {
      try { runId = (await api.activeRuns(project.id))[0]?.id ?? runId }
      catch { /* The conversation remains available if active-run lookup is temporarily offline. */ }
    }
    openConversationRun(runId)
  }
  function openConversationTab(tab: Tab) {
    setConversationOpen(false)
    if (tab === 'play') setPanel('preview')
    else onOpenProject(project.id, tab)
  }

  // --- 读取游戏 / 模板 -----------------------------------------------------------------------------
  const requestExtract = () => void extract()
  async function extract(numericOnly = false) {
    if (tracked.size) { setNotice({ text: '请等待当前执行完成，再从游戏增量读取' }); return }
    setBusy('extract')
    try {
      const result = await api.extractCanvas(project.id, modelPolicy, numericOnly)
      setExtractChoices({}); setCleanDependencies(true); setExtraction(result)
    } catch (e) {
      setNotice({ text: '从游戏读取失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  function startFromTemplate() {
    const r = stageRect()
    const c = screenToWorld(viewRef.current, r.width / 2, r.height / 2)
    const graph = starterGraph(c.x, c.y, project.name)
    mutate(d => ({ ...d, nodes: [...d.nodes, ...graph.nodes], edges: [...d.edges, ...graph.edges] }))
    requestAnimationFrame(() => fit(undefined, [...docRef.current.nodes]))
  }

  // --- 项目问答与节点修改建议 ------------------------------------------------------------------------
  const matchingNodes = useMemo(() => findCanvasNodes(doc.nodes.filter(n => !scope || n.layout_group === scope), query, filter, nodeRun), [doc.nodes, query, filter, nodeRun, scope])
  const selectedNodes = matchingNodes.filter(n => selection.has(n.id))
  const aiNodes = selectedNodes.filter(n => n.type !== 'note')
  const promptNodes = instructionTargets.map(id => doc.nodes.find(node => node.id === id)).filter((node): node is CanvasNode => !!node && node.type !== 'note')
  useEffect(() => {
    if (instruction.trim() || instructionTargetsLocked) return
    const selected = [...selection].filter(id => doc.nodes.some(node => node.id === id && node.type !== 'note'))
    setInstructionTargets(current => current.length === selected.length && current.every((id, index) => id === selected[index]) ? current : selected)
  }, [selection, doc.nodes, instruction, instructionTargetsLocked])
  function setAssistantInstruction(value: string) {
    if (value.trim()) {
      if (!instruction.trim()) setInstructionTargetsLocked(true)
    } else {
      setInstructionTargetsLocked(false)
    }
    setInstruction(value)
  }
  function projectAIContext(lastExchange = '') {
    const snapshot = fullDoc()
    const header = `项目「${project.name}」 · 画布有 ${snapshot.nodes.length} 个节点、${snapshot.edges.length} 条连线。\n${lastExchange}`
    return header + canvasAIContext(snapshot, new Set(), 6000 - header.length)
  }
  async function askAI(retry = false, requestedInstruction?: string) {
    const question = requestedInstruction ?? instruction.trim()
    if (busy || (!retry && !question)) return
    if (!retry) lastAskedQuestion.current = question
    const jobs = retry ? aiFailures.map(f => ({ node: docRef.current.nodes.find(n => n.id === f.id), instruction: f.instruction }))
      : instructionTargets.map(id => ({ node: docRef.current.nodes.find(node => node.id === id && node.type !== 'note'), instruction: question }))
    if (jobs.length > 30) { setNotice({ text: '每次最多对 30 个节点生成建议，请缩小选区' }); return }
    setBusy('assist'); setNotice(null)
    const failures: typeof aiFailures = []
    const results: { proposal: CanvasProposal; node: CanvasNode }[] = []
    try {
      if (!retry && !jobs.length) {
        setAssistProgress([{ id: '__project__', name: project.name, type: 'game', expert: '策划', status: 'drawing' }])
        const lastExchange = projectReply ? `上次提问：${projectReply.question}\n上次回答：${projectReply.answer.slice(0, 1500)}\n` : ''
        const reply = await api.assistCanvas(project.id, { instruction: question, nodes: [], context: projectAIContext(lastExchange), model_policy: modelPolicy })
        setAssistProgress([{ id: '__project__', name: project.name, type: 'game', expert: '策划', status: 'done' }])
        setProcessTrail(buildProcessTrail(reply.new_nodes.map(n => n.type)))
        setAiFailures([])
        setProposalChoices({})
        setProposalSelection(new Set(reply.new_nodes.map((_, i) => `new:${i}`)))
        setProposal(reply.new_nodes.length ? { ...reply, base: {} } : null)
        setProjectReply({ question, answer: reply.summary })
        if (instructionRef.current?.value.trim() === question) {
          setInstruction('')
          setInstructionTargetsLocked(false)
        }
        return
      }
      setAssistProgress(jobs.flatMap(j => j.node ? [{ id: j.node.id, name: j.node.name, type: j.node.type, expert: expertLabelForNodeType(j.node.type), status: 'queued' as const }] : []))
      const previous = retry ? proposal : null
      setProposalChoices({})
      const publishCompleted = () => {
        const changes = [...(previous?.changes ?? []), ...results.flatMap(r => r.proposal.changes)]
        const new_nodes = [...(previous?.new_nodes ?? []), ...results.flatMap(r => r.proposal.new_nodes)]
        const base = { ...(previous?.base ?? {}), ...Object.fromEntries(results.map(r => [r.node.id, r.node])) }
        if (changes.length || new_nodes.length) setProposal({
          summary: results.map(r => r.proposal.summary).join('；').slice(0, 1000), changes, new_nodes, base,
          usage: results.length === 1 ? results[0].proposal.usage : undefined,
        })
        let nextNewNodeIndex = (previous?.new_nodes.length ?? 0) + results.slice(0, -1).reduce((total, result) => total + result.proposal.new_nodes.length, 0)
        const completed = results.at(-1)
        const completedKeys = completed ? [
          ...completed.proposal.changes.map(change => change.id),
          ...completed.proposal.new_nodes.map(() => `new:${nextNewNodeIndex++}`),
        ] : []
        if (completedKeys.length) setProposalSelection(current => new Set([...current, ...completedKeys]))
        setProcessTrail(buildProcessTrail([...results.map(r => r.node.type), ...new_nodes.map(node => node.type)]))
      }
      // Bounded per-node requests preserve successful suggestions when another node fails.
      let next = 0
      await Promise.all(Array.from({ length: Math.min(3, jobs.length) }, async () => {
        while (next < jobs.length) {
          const job = jobs[next++], node = job.node && structuredClone(job.node)
          if (!node) continue
          setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'drawing' } : item))
          const context = canvasAIContext(fullDoc(), new Set([node.id]))
          try {
            results.push({ node, proposal: await api.assistCanvas(project.id, { instruction: job.instruction, nodes: [node], context, model_policy: modelPolicy }) })
            publishCompleted()
            setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'done' } : item))
          }
          catch (e) {
            const msg = errMsg(e)
            failures.push({ id: node.id, name: node.name, instruction: job.instruction, error: msg })
            setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'failed', error: msg } : item))
          }
        }
      }))
      setAiFailures(failures)
      if (instructionRef.current?.value.trim() === question) {
        setInstruction('')
        setInstructionTargetsLocked(false)
      }
    } catch (e) {
      setNotice({ text: errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  function assistDesignNode(id: string) {
    setDesign(null)
    locateNode(id, undefined, false)
    attachNodeToAssistant(id)
  }
  function acceptProposal() {
    if (!proposal || !selectedProposal || busy) return false
    const existing = new Set(canvasProblems(fullDoc()).map(p => `${p.id}:${p.message}`))
    if (preview?.problems.some(p => p.severity === 'error' && !existing.has(`${p.id}:${p.message}`))) { setNotice({ text: '建议引入了新的引用或连线错误，请取消相关建议后再采纳。' }); return false }
    if (proposalConflicts.some(c => !proposalChoices[c.path])) return false
    if (docRef.current.nodes.length + selectedProposal.new_nodes.length > 400) { setNotice({ text: '采纳后会超过 400 个节点，请减少新增建议' }); return false }
    const before = fullDoc()
    const chosen = before.nodes.filter(n => proposal.base[n.id])
    const box = unionRects(chosen.map(rectOf))
    const result = applyProposal(before, selectedProposal, box ? { x: box.x + box.w + 80, y: box.y } : { x: 0, y: 0 }, proposalChoices)
    mutate(() => result.doc)
    updateEditSources(current => {
      const next = { ...current }
      for (const node of result.doc.nodes) {
        const previous = before.nodes.find(candidate => candidate.id === node.id)
        if (!previous) {
          next[node.id] = { ...(next[node.id] ?? {}), '@node': 'ai' }
          continue
        }
        const changed = diffData(previous.data, node.data)
        const pendingKeys = new Set((previous.synced ? diffData(previous.synced, node.data) : changed).map(editSourceKey))
        const fields = { ...(next[node.id] ?? {}) }
        for (const diff of changed) {
          const field = editSourceKey(diff)
          if (pendingKeys.has(field)) fields[field] = 'ai'
          else delete fields[field]
        }
        if (Object.keys(fields).length) next[node.id] = fields
        else delete next[node.id]
      }
      return next
    })
    setSelection(new Set([...Object.keys(proposal.base), ...result.added]))
    const remaining = { ...proposal, changes: proposal.changes.filter(c => !proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => !proposalSelection.has(`new:${i}`)) }
    setProposal(remaining.changes.length || remaining.new_nodes.length ? remaining : null)
    setProposalSelection(new Set())
    setProjectReply({ question: lastAskedQuestion.current, answer: proposal.summary })
    toast('已采纳 AI 建议，点「同步到游戏」生效')
    return true
  }
  function sendFollowup(question: string) {
    if (proposal) {
      const total = proposal.changes.length + proposal.new_nodes.length
      if (proposalSelection.size !== total) { setNotice({ text: '先选中全部建议，再用快捷追问开始下一轮。' }); return }
      if (!acceptProposal()) return
    }
    setAssistantInstruction(question)
    requestAnimationFrame(() => void askAI(false, question))
  }
  async function runDirect(mode: RunMode) {
    if (busy || !instruction.trim()) return
    setBusy('run'); setNotice(null)
    const details = promptNodes.length
      ? ['涉及的规则画布节点：', ...promptNodes.map(n => '- ' + nodeSummary(n)), '', '只改与这些节点相关的玩法与数值，其余保持不变。']
      : [projectAIContext()]
    const prompt = [`请按以下要求修改游戏「${project.name}」：${instruction.trim()}`, '', ...details, '改完自测确保游戏可正常运行。'].join('\n').slice(0, 7900)
    try {
      await startRun(prompt, { mode, quality: project.quality })
      setNotice({ text: '已交给专家修改游戏。完成后会在这里提示，预览台也会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  // --- 同步到游戏 ---------------------------------------------------------------------------------
  const pending = useMemo(() => pendingChanges({ version: 1, ...doc }), [doc])
  const pendingTotal = pendingCount(pending)
  const activeEditSources = useMemo(() => {
    const active: CanvasEditSources = {}
    for (const change of pending) {
      if (change.kind === 'removed') continue
      const sources = editSources[change.node.id]
      if (!sources) continue
      if (change.kind === 'added') {
        active[change.node.id] = sources
        continue
      }
      const fields = Object.fromEntries(change.diffs.flatMap(diff => {
        const key = editSourceKey(diff), source = sources[key]
        return source ? [[key, source]] : []
      }))
      if (Object.keys(fields).length) active[change.node.id] = fields
    }
    return active
  }, [pending, editSources])
  useEffect(() => {
    if (!same(editSources, activeEditSources)) updateEditSources(activeEditSources)
  }, [editSources, activeEditSources])
  const sourceCounts = useMemo(() => {
    let user = 0, ai = 0
    for (const change of pending) {
      if (change.kind === 'removed') { user++; continue }
      const sources = activeEditSources[change.node.id]
      if (change.kind === 'added') {
        if (sources?.['@node'] === 'ai') ai++
        else user++
        continue
      }
      for (const diff of change.diffs) {
        if (sources?.[editSourceKey(diff)] === 'ai') ai++
        else user++
      }
    }
    return { user, ai }
  }, [pending, activeEditSources])
  const dirtyOf = useMemo(() => Object.fromEntries(pending.flatMap(p => p.kind === 'node' ? [[p.node.id, p.diffs.length]] : [])), [pending])
  async function writeDirect(snapshot: CanvasDoc, expectedRevision: string | null) {
    const pending = pendingChanges(snapshot)
    const direct = directChanges(pending)
    const anchors: WrittenBindings = {}
    const failures: string[] = []
    if (!direct.length) return { anchors, failures, rejectedParameter: false }
    const sources = editSourcesRef.current
    const result = await api.applyCanvas(project.id, direct,
      `画布数值同步（${direct.length} 项）`, expectedRevision)
      .catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    for (const r of result.results) {
      if (r.ok && r.binding) anchors[r.id] = r.binding
      else if (r.ok && r.anchor) anchors[r.id] = r.anchor
      else failures.push(r.error ?? '写入失败')
    }
    if (result.preview_error) failures.push('源码已写入，预览构建失败：' + result.preview_error)
    if (result.version_id && result.files.includes('tuning.json')) {
      const fields = pending.flatMap(change => change.kind === 'node' ? change.diffs.flatMap(diff => {
        if (diff.kind !== 'value' || !diff.item.binding || !('parameter' in diff.item.binding)
            || !Object.hasOwn(anchors, `${change.node.id}.${diff.item.id}`)) return []
        return [{ nodeId: change.node.id, diff, source: sources[change.node.id]?.[editSourceKey(diff)] ?? 'user' }]
      }) : [])
      if (fields.length) setLastTuningSync({ version: result.version_id, fields })
    }
    return { anchors, failures, rejectedParameter: direct.some(c => 'parameter' in c && !Object.hasOwn(anchors, c.id)) }
  }
  /** 工程台的「直写」：只写入可直写的数值，其余改动继续留在待同步里。 */
  async function quickApply() {
    setBusy('sync'); setNotice(null)
    try {
      if (tracked.size) throw new Error('请等待当前执行完成后再同步')
      const { doc: snapshot, revision: expectedRevision } = await flushSave()
      const { anchors, failures } = await writeDirect(snapshot, expectedRevision)
      const written = Object.keys(anchors).length
      if (written) {
        // 与 sync 相同：写入后的锚点不进入撤销栈。
        setDoc(acknowledgeSync(fullDoc(), snapshot, anchors))
        history.current = { past: [], future: [] }
        setTick(t => t + 1)
        toast(`${written} 个数值已直接写入游戏`)
      }
      if (failures.length) setNotice({ text: `未完成：${[...new Set(failures)].join('；')}` })
    } catch (e) {
      setNotice({ text: '写入失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function sync(options: SyncOptions) {
    setBusy('sync'); setNotice(null)
    try {
      if (tracked.size) throw new Error('请等待当前执行完成后再同步')
      const { extra, ...runOptions } = options
      const { doc: snapshot, revision: expectedRevision } = await flushSave()
      const changes = pendingChanges(snapshot)
      const { anchors, failures, rejectedParameter } = await writeDirect(snapshot, expectedRevision)
      // Acknowledge only the values actually written, before attempting any expert run.
      const submitted = acknowledgeSync(snapshot, snapshot, anchors)
      setDoc(acknowledgeSync(fullDoc(), snapshot, anchors))
      if (Object.keys(anchors).length) history.current = { past: [], future: [] }
      if (rejectedParameter) {
        setNotice({ text: ['玩法参数仍待同步', ...new Set(failures)].join(' · ') })
        setSyncing(false)
        return
      }
      // 只有真正需要专家处理的节点才进入画布工作流；直写成功的数值不再单独排任务。
      const expertIds = changes.flatMap(item => {
        if (item.kind === 'removed') return []
        if (item.kind === 'added') return [item.node.id]
        return item.diffs.some(diff => !(diff.kind === 'value' && Object.hasOwn(anchors, `${item.node.id}.${diff.item.id}`)))
          ? [item.node.id] : []
      })
      const hasRemoved = changes.some(item => item.kind === 'removed')
      const canvasWorkflow = runOptions.mode === 'team' && expertIds.some(id => snapshot.nodes.find(n => n.id === id)?.type !== 'game') && !hasRemoved
      const changed = new Set(changes.flatMap(c => c.kind === 'removed' ? [] : [c.node.id]))
      const modules: string[] = []
      if (project.engine === 'web') {
        const targets = snapshot.nodes.filter(n => n.type === 'game').flatMap(game => {
          const { nodes } = canvasGameInputs(snapshot, game.id)
          return hasRemoved || nodes.some(n => changed.has(n.id)) ? [{ game, existingOnly: !nodes.some(usesCanvasRuntime) }] : []
        })
        if (targets.length) {
          const saved = await flushSave()
          if (!saved.revision || !same(saved.doc, submitted)) throw Error('画布已修改，请按当前版本重新同步')
          for (const { game, existingOnly } of targets) {
            const { path } = await api.exportCanvasRuntime(project.id, game.id, saved.revision, existingOnly)
            if (path) modules.push(game.name + ' · ' + path)
          }
        }
      }
      // The workflow carries the complete design in each compiled task. Avoid
      // duplicating/truncating a large canvas in the run's short summary prompt.
      let prompt = canvasWorkflow ? `按已保存的规则画布执行选中的 ${expertIds.length} 个节点。${extra.trim() ? '\n补充要求：' + extra.trim() : ''}`
        : syncPrompt(project.name, changes, new Set(Object.keys(anchors)), extra)
      if (modules.length && prompt) prompt += '\n游戏入口接入已生成的 createCanvasRuntime，页面传入同一实例。模块路径：\n' + modules.join('\n')
      let started = false
      if (prompt) {
        try {
          if (canvasWorkflow) {
            try {
              await startCanvasRun(prompt, runOptions, expertIds, submitted)
            } catch (e) {
              // 画布里只剩游戏描述等无法编译的节点时，退回原来的专家团同步。
              if ((e as { status?: number }).status !== 400 || !errMsg(e).includes('没有可执行节点')) throw e
              await startRun(prompt, runOptions, submitted)
            }
          } else {
            await startRun(prompt, runOptions, submitted)
          }
          started = true
        } catch (e) {
          failures.push('启动专家失败：' + errMsg(e))
        }
      }
      setTick(t => t + 1)
      setSyncing(false)
      const written = Object.keys(anchors).length
      const parts = [written && `${written} 个数值已直接写入游戏`, started && '其余改动已交给专家'].filter(Boolean)
      if (parts.length) toast(parts.join('，'))
      // 直写的数值立即生效：切到预览台马上试玩。
      if (written) setPanel('preview')
      if (failures.length || started) {
        const running = started
          ? (runOptions.reviewPlan ? '画布工作流已提交，确认计划后开始执行。' : '专家正在按画布工作流修改游戏，完成后预览台会自动刷新。')
          : ''
        setNotice({ text: [running, failures.length ? `未完成：${[...new Set(failures)].join('；')}` : ''].filter(Boolean).join(' '), run: started })
      }
    } catch (e) {
      setSyncing(false)
      setNotice({ text: '同步失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  // --- 视图 -----------------------------------------------------------------------------------------
  const byId = useMemo(() => new Map(doc.nodes.map(n => [n.id, n])), [doc.nodes])
  const targets = useMemo(() => new Set(doc.edges.filter(e => (e.kind ?? 'influence') === edgeKind).map(e => e.to)), [doc.edges, edgeKind])
  const sources = useMemo(() => new Set(doc.edges.filter(e => (e.kind ?? 'influence') === edgeKind).map(e => e.from)), [doc.edges, edgeKind])
  const minor = gridStep(24, viewport.zoom, 16), major = gridStep(120, viewport.zoom, 80)
  const menuTypes = menu?.from ? connectionNodeTypes(doc.nodes, doc.edges, menu.from, edgeKind) : null
  const connectionErrors = useMemo(() => new Map(pendingLink ? doc.nodes.map(n => [n.id, connectionError(doc.nodes, doc.edges, pendingLink.from, n.id, edgeKind)]) : []), [pendingLink?.from, doc.nodes, doc.edges, edgeKind])
  const currentRuns = Object.values(runSnapshots).filter(run => tracked.has(run.id) || doc.nodes.some(n => n.evidence?.run_id === run.id))
  const executionDetails = useCanvasExecution(project.id, doc.nodes, currentRuns, `${watch.version}:${watch.pending}:${watch.running}`, !!pendingTotal || watch.pending || !!watch.running,
    new Map([...tracked].flatMap(([runId, record]) => record.ids.map(id => [id, runId] as const))))
  const canUndo = history.current.past.length > 0, canRedo = history.current.future.length > 0
  const proposed = new Set(proposal?.changes.map(c => c.id) ?? [])
  const selectedProposal = proposal ? { ...proposal, changes: proposal.changes.filter(c => proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => proposalSelection.has(`new:${i}`)) } : null
  const preview = useMemo(() => {
    if (!proposal) return null
    const selected = { ...proposal, changes: proposal.changes.filter(c => proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => proposalSelection.has(`new:${i}`)) }
    const box = unionRects(doc.nodes.filter(n => proposal.base[n.id]).map(rectOf))
    const result = applyProposal({ version: 1, ...doc }, selected, { x: box ? box.x + box.w + 80 : 0, y: box?.y ?? 0 }, proposalChoices)
    result.doc.nodes = refreshRuleReferences(result.doc.nodes)
    return { ...result, problems: canvasProblems(result.doc) }
  }, [proposal, proposalSelection, proposalChoices, doc])
  const questLinks = useMemo(() => storyEdges(doc.nodes), [doc.nodes])
  const related = useMemo(() => relatedPath([...doc.edges, ...referenceEdges(doc.nodes), ...questLinks], proposal ? new Set(proposal.changes.filter(c => proposalSelection.has(c.id)).map(c => c.id)) : selection, proposal ? 'both' : pathDirection, graphView), [doc.edges, doc.nodes, proposal, proposalSelection, selection, pathDirection, graphView, questLinks])
  const proposalConflicts = selectedProposal ? applyProposal(fullDoc(), { ...selectedProposal, new_nodes: [] }, { x: 0, y: 0 }).conflicts : []
  const makingGame = watch.running > 0
  // Following a note link is a reading action. Only auto-extract after a new game change.
  const inspectingNote = !!initialNode && watch.version === 0 && initial.nodes.some(n => n.id === initialNode && n.type === 'note')
  useEffect(() => {
    let live = true
    setProduction(null)
    setReadingProduction(!makingGame && !inspectingNote)
    if (!makingGame && !inspectingNote) {
      api.productionCanvas(project.id, { known_revision: docRef.current.game_source_revision })
        .then(result => { if (live && result) { setExtractChoices({}); setProduction(result) } })
        .catch(error => {
          if (live) {
            const text = '自动读取游戏节点失败：' + errMsg(error)
            setNotice({ text, extract: true }); toast(text)
          }
        })
        .finally(() => { if (live) setReadingProduction(false) })
    }
    return () => { live = false }
  }, [project.id, watch.productionVersion, watch.version, makingGame, inspectingNote])
  const canMergeProduction = !makingGame && !tracked.size && !busy && !syncing && !drafts.length && !comparison
    && save !== 'conflict' && !proposal && !drag.current
  const automatic = !extraction && canMergeProduction && production?.source_revision !== doc.game_source_revision ? production : null
  const currentExtraction = extraction ?? automatic
  const extracted = useMemo(() => currentExtraction ? mergeExtraction({ version: 1, ...doc }, currentExtraction, extractChoices,
    automatic ? project.description ?? '' : undefined, cleanDependencies) : null,
  [currentExtraction, extractChoices, doc, automatic, project.description, cleanDependencies])
  const exceedsCanvas = !!extracted && (extracted.doc.nodes.length > 400 || extracted.doc.edges.length > 1200)
  function applyExtraction() {
    if (!extracted || exceedsCanvas || docRef.current !== doc) return
    mutate(() => extracted.doc)
    setExtraction(null); setProduction(null)
    if (extracted.initialLayout || !automatic) requestAnimationFrame(() => fit())
    if (!automatic) setSelection(new Set([...extracted.updated, ...extracted.added]))
    const cleaned = extracted.cleaned ? `，移除 ${extracted.cleaned} 个依赖节点` : ''
    toast(`已从游戏读取，新增 ${extracted.added.length} 个节点，更新 ${extracted.updated.length} 个${cleaned}${currentExtraction?.warning ? '。' + currentExtraction.warning : ''}`)
  }
  useEffect(() => {
    if (automatic && extracted && !exceedsCanvas && !extracted.conflicts.length) applyExtraction()
  }, [automatic, extracted, exceedsCanvas])
  function dismissExtraction() { setExtraction(null); setProduction(null) }
  useEffect(() => {
    const ids = new Set(matchingNodes.map(n => n.id))
    setSelection(current => {
      const next = new Set([...current].filter(id => ids.has(id)))
      return next.size === current.size ? current : next
    })
    setSelectedEdge(current => doc.edges.some(e => e.id === current && ids.has(e.from) && ids.has(e.to)) ? current : null)
  }, [matchingNodes, doc.edges])
  const collapsedGroups = new Map<string, CanvasNode[]>()
  for (const node of matchingNodes) if (node.layout_group && node.group_collapsed) collapsedGroups.set(node.layout_group, [...(collapsedGroups.get(node.layout_group) ?? []), node])
  const cardMemberIds = (card: HTMLElement) => collapsedGroups.get(card.dataset.group ?? '')?.map(n => n.id) ?? [card.dataset.node!]
  const groupedNodes = matchingNodes.filter(n => !n.layout_group || !n.group_collapsed || collapsedGroups.get(n.layout_group)?.[0].id === n.id)
  const representatives = new Map(matchingNodes.map(n => [n.id, n.layout_group && n.group_collapsed ? collapsedGroups.get(n.layout_group)![0] : n]))
  const selectedCards = new Set(selectedNodes.map(n => representatives.get(n.id)!))
  const expandedGroups = new Map<string, CanvasNode[]>()
  for (const node of groupedNodes) {
    const name = node.layout_group
    if (!name || node.group_collapsed || name === scope) continue
    const members = expandedGroups.get(name)
    if (members) members.push(node)
    else expandedGroups.set(name, [node])
  }
  // 选框的留白按屏幕像素计算，缩放后仍与卡片保持相同距离。
  function screenFrame(members: CanvasNode[]): Rect {
    const bounds = unionRects(members.map(rectOf))!
    return {
      x: viewport.x + bounds.x * viewport.zoom - SELECTION_PADDING,
      y: viewport.y + bounds.y * viewport.zoom - SELECTION_PADDING,
      w: bounds.w * viewport.zoom + 2 * SELECTION_PADDING,
      h: bounds.h * viewport.zoom + 2 * SELECTION_PADDING,
    }
  }
  const groupFrames = Array.from(expandedGroups, ([name, members]) => ({ name, members, box: screenFrame(members) }))
  const group = selectedNodes[0]?.layout_group
  const activeGroup = group && expandedGroups.has(group) && selectedNodes.every(n => n.layout_group === group)
    && selectedNodes.length === doc.nodes.filter(n => n.layout_group === group).length ? group : null
  const selectionBox = !marquee && (selectedCards.size > 1 || activeGroup) ? screenFrame([...selectedCards]) : null
  const focusedId = document.activeElement?.closest<HTMLElement>('[data-node]')?.dataset.node
  const visibleNodes = viewportNodes(groupedNodes, viewport, stageSize, sizes, new Set(focusedId ? [focusedId] : []))
  const visibleIds = new Set(visibleNodes.map(n => n.id))
  const matchingIds = new Set(groupedNodes.map(n => n.id))
  function changeEdge(id: string, kind: CanvasEdge['kind']) {
    const edge = docRef.current.edges.find(e => e.id === id)
    if (!edge) return
    const error = connectionError(docRef.current.nodes, docRef.current.edges.filter(e => e.id !== id), edge.from, edge.to, kind)
    if (error) { toast(error); return }
    mutate(d => ({ ...d, edges: d.edges.map(e => e.id === id ? { ...e, kind } : e) }))
  }
  function reconnectEdge(id: string, from: string, to: string) {
    const edge = docRef.current.edges.find(e => e.id === id)
    if (!edge) return
    const error = connectionError(docRef.current.nodes, docRef.current.edges.filter(e => e.id !== id), from, to, edge.kind)
    if (error) { toast(error); return }
    mutate(d => ({ ...d, edges: d.edges.map(e => e.id === id ? { ...e, from, to } : e) }))
  }
  async function restoreCanvasVersion(id: string, expected: string) {
    if (tracked.size) throw Error('请先结束当前画布运行')
    await flushSave()
    await api.restoreVersion(project.id, id, expected)
    setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => n.type === 'note' ? n : { ...n, synced: null }) })
    history.current = { past: [], future: [] }
    setExecutionRefresh(v => ({ version: v.version + 1, changedAt: Date.now() }))
    await flushSave()
    setNotice({ text: '工程版本已恢复并备份恢复前源码。画布设计已保留，请从游戏增量读取核对。' })
  }

  // --- 试玩工程台：与画布共用文档、撤销栈与运行监听 ---------------------------------------------------
  const openProjectPage = () => onOpenProject(project.id, project.engine === 'unreal' ? 'play' : project.engine === 'web' ? 'team' : 'workspace')
  const openTraceSource = (source: SourceLocation) => onOpenSource(project.id, source)
  const locateTraceNode = (id: string) => {
    if (!docRef.current.nodes.some(node => node.id === id)) return
    setGraphView('all')
    locateNode(id, undefined, false)
  }
  const stageContext: PreviewContext = {
    project, nodes: doc.nodes, pending, pendingTotal, dirtyOf, watch, busy: !!busy, canUndo, canRedo, undo, redo,
    canvasRevision: saver.revision, openSource: openTraceSource,
    selected: selection.size === 1 ? byId.get([...selection][0]) ?? null : null,
    notice: notice?.text ?? null,
    dismissNotice: () => setNotice(null),
    pick: id => { setSelection(id ? new Set([id]) : new Set()); setSelectedEdge(null) },
    locate: id => {
      setStageOpen(false)
      setSelection(new Set([id])); setSelectedEdge(null)
      requestAnimationFrame(() => fit(new Set([id])))
    },
    update: updateNode,
    rename: (id, name) => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? { ...n, name } : n) })),
    sync: () => setSyncing(true),
    quickApply: () => void quickApply(),
    extract: requestExtract,
    fix: prompt => void fixFromPreview(prompt),
    undoTuning: tuning => {
      setLastTuningSync(null)
      const nodes = restoreTuningValues(docRef.current.nodes, tuning.parameters)
      setDoc({ ...docRef.current, nodes })
      history.current = { past: [], future: [] }
      setTick(tick => tick + 1)
    },
    openProject: openProjectPage,
  }

  function onDrop(e: ReactDragEvent) {
    if (e.dataTransfer.files.length) {
      e.preventDefault()
      const p = local(e)
      void importMediaFiles(Array.from(e.dataTransfer.files), screenToWorld(viewRef.current, p.x, p.y))
      return
    }
    const type = e.dataTransfer.getData(MIME) as CanvasNodeType
    if (!type || !NODE_SPECS[type]) return
    e.preventDefault()
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    addNode(type, w.x, w.y)
  }
  async function importMediaFiles(files: File[], at?: { x: number; y: number }) {
    if (uploading) return
    setUploading(true)
    const bounds = stageRect()
    const center = at ?? screenToWorld(viewRef.current, bounds.width / 2, bounds.height / 2)
    const added: string[] = []
    try {
      for (const [index, file] of files.slice(0, 10).entries()) {
        if (docRef.current.nodes.length >= 400) { toast('画布节点已达上限'); break }
        try {
          const asset = await media.upload(file)
          const node = mediaNodeForAsset(asset, center.x - 160 + index * 370, center.y - 160)
          if (!node) continue
          if (scope) node.layout_group = scope
          mutate(d => ({ ...d, nodes: [...d.nodes, node] }))
          added.push(node.id)
        } catch (error) { toast(`${file.name}：${errMsg(error)}`) }
      }
      if (added.length) { setSelection(new Set(added)); setSelectedEdge(null); requestAnimationFrame(() => fit(new Set(added))) }
    } finally { setUploading(false) }
  }
  function startCreationGraph() {
    const bounds = stageRect(), at = screenToWorld(viewRef.current, bounds.width / 2, bounds.height / 2)
    const graph = creationGraph(at.x, at.y)
    if (scope) graph.nodes = graph.nodes.map(n => ({ ...n, layout_group: scope }))
    mutate(d => ({ ...d, nodes: [...d.nodes, ...graph.nodes], edges: [...d.edges, ...graph.edges] }))
    setSelection(new Set()); requestAnimationFrame(() => fit())
  }
  const importMediaRef = useRef(importMediaFiles); importMediaRef.current = importMediaFiles
  useEffect(() => {
    const pasteImage = (event: ClipboardEvent) => {
      if (editable(event.target) || document.querySelector('.modal-backdrop, .confirm-dialog[open]')) return
      const files = Array.from(event.clipboardData?.files ?? [])
      if (files.length) { event.preventDefault(); void importMediaRef.current(files) }
    }
    window.addEventListener('paste', pasteImage)
    return () => window.removeEventListener('paste', pasteImage)
  }, [])
  function onDoubleClick(e: ReactMouseEvent) {
    if ((e.target as HTMLElement).closest('[data-node], .cv-ui, [data-edge], [data-canvas-group]')) return
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    setMenu({ sx: p.x - 20, sy: p.y - 16, wx: w.x, wy: w.y })
  }

  // --- 右键菜单 -------------------------------------------------------------------------------------
  const closeCtx = () => setCtx(null)
  const ctxItems: MenuEntry[] = !ctx ? [] : ctx.kind === 'edge' ? [
    { label: '添加重路由点', icon: Plus, disabled: (doc.edges.find(e => e.id === ctx.id)?.points?.length ?? 0) >= 12, run: () => mutate(d => ({ ...d, edges: d.edges.map(e => e.id === ctx.id ? { ...e, points: [...(e.points ?? []), { x: Math.round(ctx.wx), y: Math.round(ctx.wy) }] } : e) })) },
    { label: '在中间插入规则', icon: GitBranchPlus, run: () => insertRule(ctx.id!) },
    'sep',
    { label: '删除连线', icon: Trash2, keys: 'Delete', danger: true, run: () => { mutate(d => ({ ...d, edges: d.edges.filter(e => e.id !== ctx.id) })); setSelectedEdge(null) } },
  ] : ctx.kind === 'node' ? [
    { label: '复制', icon: Copy, keys: 'Ctrl C', run: () => { clipboard.current = copySelection() } },
    { label: '创建副本', icon: CopyPlus, keys: 'Ctrl D', run: () => paste(copySelection()) },
    selectedNodes.some(n => !n.collapsed)
      ? { label: '折叠', icon: ChevronsDownUp, run: () => collapseSelection(true) }
      : { label: '展开', icon: ChevronsUpDown, run: () => collapseSelection(false) },
    { label: '让 AI 修改', icon: Sparkles, disabled: !aiNodes.length, run: attachSelectionToAssistant },
    { label: '节点检查器', icon: Workflow, run: () => revealPanel('inspect') },
    { label: '聚焦所选', icon: Scan, keys: 'F', run: () => fit(selRef.current) },
    { label: '高亮上游路径', icon: Network, run: () => setPathDirection('upstream') },
    { label: '高亮下游路径', icon: Network, run: () => setPathDirection('downstream') },
    'sep',
    { label: selectedNodes.length > 1 ? `删除 ${selectedNodes.length} 个节点` : '删除', icon: Trash2, keys: 'Delete', danger: true, run: () => removeNodes(selRef.current) },
  ] : [
    { label: '添加节点…', icon: Plus, run: () => setMenu({ sx: ctx.sx, sy: ctx.sy, wx: ctx.wx, wy: ctx.wy }) },
    { label: '在这里添加便签', icon: StickyNote, run: () => addNode('note', ctx.wx + NODE_SPECS.note.width / 2, ctx.wy + 20) },
    { label: '在这里添加注释框', icon: SquareDashedMousePointer, run: () => addFrame(ctx.wx, ctx.wy) },
    { label: '粘贴到这里', icon: ClipboardPaste, keys: 'Ctrl V', disabled: !clipboard.current?.nodes.length, run: () => paste(clipboard.current!, { x: ctx.wx, y: ctx.wy }) },
    'sep',
    { label: '全选', icon: SquareDashedMousePointer, keys: 'Ctrl A', disabled: !matchingNodes.length, run: () => { setSelectedEdge(null); setSelection(new Set(interactionNodes().map(n => n.id))) } },
    { label: '整理布局', icon: Network, keys: 'Ctrl O', disabled: matchingNodes.length < 2, run: organizeAll },
    { label: '适配视图', icon: Maximize, keys: 'Ctrl 1', disabled: !matchingNodes.length, run: () => fit() },
  ]

  const gameControls = <>
    <button className="cv-sync-action" disabled={!!busy || !pendingTotal || !!proposal} onClick={() => setSyncing(true)}><Send size={14} />同步到游戏{pendingTotal ? ` · ${pendingTotal}` : ''}</button>
    <button className="cv-play-action" onClick={() => setStageOpen(true)}><MonitorPlay size={15} />试玩</button>
  </>
  const projectActions = <>
    <button onClick={() => void openProjectConversation()}>
      {watch.running ? <LoaderCircle size={14} className="spin" /> : <Sparkles size={14} />}
      {watch.running ? '制作中 · 查看进度' : '项目对话'}
    </button>
    {project.engine === 'godot' && <button onClick={() => setShowModelSlots(true)}><Gamepad2 size={14} />模型换装与复验</button>}
    {project.engine === 'dsl' && <button disabled={!!busy} onClick={() => void extract(true)}><SlidersHorizontal size={14} />读取 DSL 数值</button>}
    {project.engine === 'dsl' && <button onClick={() => { revealPanel('inspect'); setBalanceRequest(n => n + 1) }}><Gamepad2 size={14} />平衡性试玩</button>}
    {(project.engine === 'dsl' || project.engine === 'web') && <button onClick={() => { revealPanel('inspect'); setExperienceRequest(n => n + 1) }}><ChartNoAxesCombined size={14} />体验曲线</button>}
    {!!doc.nodes.length && (focusMode || compactCommands) && <button disabled={!!busy} onClick={requestExtract}>
      {busy === 'extract' ? <LoaderCircle size={14} className="spin" /> : <Download size={14} />}从游戏读取</button>}
    <button className="cv-check-toolbar" disabled={checking || !doc.nodes.some(n => n.type !== 'note' && !isGenerationNode(n))} onClick={() => setCheckRequest(v => v + 1)}><ListChecks size={14} />{checking ? '正在检查…' : '检查画布'}</button>
    <button onClick={() => setDesign({ page: 'overview' })}><BookOpen size={14} />设计工作台</button>
    <CanvasWorkflowControls nodeIds={(selectedNodes.length ? selectedNodes : matchingNodes).filter(isGenerationNode).map(node => node.id)} scopeLabel={selectedNodes.length ? '所选节点' : scope ? `子图「${scope}」` : query || filter !== 'all' ? '当前筛选' : '当前画布'} />
    {pendingTotal > 0 && <span className="cv-change-summary" role="status" aria-label={`改动 ${pendingTotal}，你 ${sourceCounts.user}，AI ${sourceCounts.ai}`}>
      <i className="cv-change-dot" />改动 {pendingTotal}<span>你 {sourceCounts.user} · AI {sourceCounts.ai}</span>
    </span>}
    {mobileCommands && gameControls}
  </>
  const graphControls = <>
    <select aria-label="关系视图" value={graphView} onChange={e => { setGraphView(e.target.value as GraphView); setSelectedEdge(null) }}>
      <option value="all">全部关系</option><option value="influence">玩法关系</option>
      <option value="dependency">任务执行</option><option value="story">剧情顺序</option>
    </select>
    {graphView !== 'story' && <label>新连线 <select aria-label="新连线类型" value={edgeKind} onChange={e => {
      const kind = e.target.value as typeof edgeKind
      setEdgeKind(kind)
      if (graphView !== 'all') setGraphView(kind)
    }}><option value="influence">玩法影响</option><option value="dependency">任务依赖</option></select></label>}
    <select aria-label="关联路径" value={pathDirection} onChange={e => setPathDirection(e.target.value as PathDirection)}><option value="off">路径高亮关闭</option><option value="upstream">上游路径</option><option value="downstream">下游路径</option><option value="both">上下游路径</option></select>
    <button aria-label="紧凑节点" aria-pressed={compact} onClick={() => setCompact(v => !v)}>{compact ? '紧凑节点' : '展开编辑'}</button>
    <span className="cv-edge-legend">
      {graphView === 'all' ? <><i />玩法影响 <i className="dependency" />任务依赖 <i className="story" />剧情顺序</>
        : graphView === 'influence' ? '查看规则与数值如何相互影响'
        : graphView === 'dependency' ? '上游完成后执行下游任务'
        : '在设计工作台的剧情任务中编辑后续顺序'}
    </span>
    {graphView === 'story' && <button onClick={() => setDesign({ page: 'quests' })}>编辑剧情任务</button>}
    {(query || filter !== 'all') && <button onClick={() => { setQuery(''); setFilter('all') }}>清除筛选 · {matchingNodes.length} 个节点</button>}
  </>
  const brief = project.description?.trim()
  const loadBrief = !doc.nodes.length && !!brief
  const gameAction = <button className="cv-dock-game" aria-label={loadBrief ? '载入项目简介' : '添加游戏节点'} title={loadBrief ? '用项目名称和简介创建游戏节点' : '连接素材和规则，开始制作游戏'} draggable
      onDragStart={e => { e.dataTransfer.setData(MIME, 'game'); e.dataTransfer.effectAllowed = 'copy' }} onClick={() => addAtCenter('game')}>
      <Gamepad2 size={18} /><span>{doc.nodes.length ? '游戏' : loadBrief ? '载入项目简介' : '添加游戏'}</span></button>
  const uploadAction = <button aria-label="上传画布素材" title="上传图片、视频、音频或 GLB 模型" disabled={uploading} onClick={() => mediaInput.current?.click()}>
      {uploading ? <LoaderCircle size={18} className="spin" /> : <Upload size={18} />}<span>{doc.nodes.length ? '上传' : '上传素材'}</span></button>
  const proposalTargets = proposal ? [
    ...Object.keys(proposal.base).map(id => byId.get(id)).filter((node): node is CanvasNode => !!node),
    ...proposal.new_nodes.map(node => createNode(node.type, 0, 0, node.name, node.data)),
  ] : []
  const proposalBreakdown = Object.entries(proposalTargets.reduce<Record<string, number>>((counts, node) => {
    const label = NODE_SPECS[node.type].label
    counts[label] = (counts[label] ?? 0) + 1
    return counts
  }, {})).map(([label, count]) => `${count} 个${label}`).join(' · ')
  function acceptProposalAndSync() {
    const total = proposal ? proposal.changes.length + proposal.new_nodes.length : 0
    if (proposalSelection.size !== total) { setNotice({ text: '请先选中全部建议，或在逐项差异中选择要采纳的内容。' }); return }
    if (acceptProposal()) setSyncing(true)
  }
  function acceptProposalAndContinue() {
    const total = proposal ? proposal.changes.length + proposal.new_nodes.length : 0
    if (proposalSelection.size !== total) { setNotice({ text: '请先选中全部建议，或在逐项差异中选择要采纳的内容。' }); return }
    if (acceptProposal()) requestAnimationFrame(() => instructionRef.current?.focus())
  }
  const assistantPanel = <div id="cv-assistant-pane" className="cv-assistant-pane">
    <div className="cv-assistant-messages">
      {!busy && !proposal && !projectReply && !lastTuningSync && !aiFailures.length && !promptNodes.length && (
        <div className="cv-assistant-intro">
          <span className="cv-assistant-mark"><Sparkles size={20} /></span>
          <strong>与 AI 一起设计游戏</strong>
          <p>从一个想法开始，或选中画布上的节点，告诉我想改什么。</p>
          {!instruction.trim() && canvasStarters.map(({ icon: Icon, label, message }) => (
            <button key={label} type="button" title={message} onClick={() => {
              setAssistantInstruction(message)
              instructionRef.current?.focus()
            }}><Icon size={15} />{label}<ArrowUpRight size={14} /></button>
          ))}
        </div>
      )}
      {busy === 'assist' && assistProgress.length > 0 && (
        <div className="cv-assist-progress" role="status" aria-label="AI 实时绘制进度">
          {assistProgress.map(item => (
            <div key={item.id} className={`cv-assist-card status-${item.status}`}>
              <span className="cv-assist-expert">{item.expert}</span>
              <span className="cv-assist-name">{item.name}</span>
              <span className="cv-assist-state">
                {item.status === 'drawing' ? <><LoaderCircle size={12} className="spin" />绘制中</> : item.status === 'done' ? <><Check size={12} />完成</> : item.status === 'failed' ? '失败' : '已写好'}
              </span>
            </div>
          ))}
        </div>
      )}
      {projectReply && <article className="cv-project-reply" role="status">
        <strong>{projectReply.question}</strong><p className="cv-proposal-summary">{projectReply.answer}</p>
        {!proposal && <div className="cv-followups">{followupInstructions(promptNodes).map(question => <button type="button" key={question} title="发送这条追问" onClick={() => sendFollowup(question)}>{question}</button>)}</div>}
      </article>}
      {lastTuningSync && <article className="cv-proposal-result" aria-label="上次玩法参数同步">
        <strong>上次玩法参数同步</strong>
        <ul className="cv-diff">{lastTuningSync.fields.map(({ nodeId, diff, source }) =>
          <DiffLine key={`${nodeId}.${diff.item.id}`} d={diff} source={source} />)}</ul>
        <small>版本 <code>{lastTuningSync.version}</code></small>
        <div className="cv-proposal-result-actions"><button type="button" className="btn" onClick={() => {
          const ids = lastTuningSync.fields.map(field => field.nodeId).filter(id => byId.has(id))
          setSelection(new Set(ids)); setSelectedEdge(null); setStageOpen(true)
        }}><MonitorPlay size={14} />试玩当前版本</button></div>
      </article>}
      {preview && <div className="cv-proposal-check"><strong>整体一致性检查</strong><p>{preview.problems.filter(p => p.severity === 'error').length} 个错误 · {preview.problems.filter(p => p.severity === 'warning').length} 个提示 · 新增和字段修改已在画布预览</p>{preview.problems.slice(0, 12).map(p => <button key={p.id} onClick={() => p.nodeId && byId.has(p.nodeId) && locateNode(p.nodeId, p.field)}>{p.message}</button>)}<button onClick={() => { if (preview) fit(undefined, preview.doc.nodes) }}>查看全部建议</button></div>}
      {!!aiFailures.length && <div className="cv-ai-failures" role="status"><strong>{aiFailures.length} 项建议生成失败</strong>{aiFailures.map(f => <p key={f.id}>{f.name}：{f.error}</p>)}<button className="btn" disabled={!!busy} onClick={() => void askAI(true)}>只重试失败项</button></div>}
      {proposal && <>
        <article className="cv-proposal-result" aria-label="AI 修改结果">
          <div className="cv-proposal-result-heading"><Sparkles size={15} /><strong>方案已生成</strong></div>
          <details className="cv-process-collapse"><summary>{processTrail ? `过程：${processTrail}` : `查看生成详情 · ${proposal.changes.length} 处修改 · 新增 ${proposal.new_nodes.length} 个节点`}</summary>
            {proposal.summary && <p>{proposal.summary}</p>}
            {proposal.usage && <small>{proposal.usage.model || '默认模型'} · {((proposal.usage.prompt_tokens ?? 0) + (proposal.usage.completion_tokens ?? 0))} tokens · {(proposal.usage.elapsed_ms / 1000).toFixed(1)} 秒</small>}
          </details>
          {proposalBreakdown && <p className="cv-proposal-result-stats">{proposalBreakdown}</p>}
          <div className="cv-proposal-result-actions">
            <button type="button" className="btn primary" disabled={!!busy || !proposalSelection.size} onClick={acceptProposalAndSync}><Send size={14} />采纳并同步到游戏</button>
            <button type="button" className="btn" disabled={!!busy || !proposalSelection.size} onClick={acceptProposalAndContinue}>采纳到画布，接着改</button>
            <button type="button" className="cv-proposal-discard" disabled={!!busy} onClick={() => { setProposal(null); setProposalSelection(new Set()) }}>放弃建议</button>
          </div>
          <div className="cv-followups" aria-label="接着修改">
            {followupInstructions(proposalTargets).map(question => <button type="button" key={question} title="采纳当前建议并发送这条追问" onClick={() => sendFollowup(question)}>{question}</button>)}
          </div>
          {proposalConflicts.length > 0 && <p className="cv-hint">存在字段冲突。展开逐项差异，选好保留值后再采纳。</p>}
        </article>
        <details className="cv-proposal-review">
          <summary>逐项查看改动与冲突选择</summary>
          <ProposalView proposal={proposal} conflicts={proposalConflicts} choices={proposalChoices} onChoice={(path, value) => setProposalChoices(c => ({ ...c, [path]: value }))}
        selected={proposalSelection} busy={!!busy} onToggle={key => setProposalSelection(old => { const next = new Set(old); if (next.has(key)) next.delete(key); else next.add(key); return next })}
            onAccept={acceptProposal} onDiscard={() => { setProposal(null); setProposalSelection(new Set()) }} />
        </details>
      </>}
      {!!promptNodes.length && !proposal && !busy && !projectReply && <div className="cv-quick">
        <strong>试试这样修改</strong>
        {quickInstructions(promptNodes).map(question => <button key={question} className={instruction === question ? 'active' : ''} onClick={() => {
          setAssistantInstruction(question)
          instructionRef.current?.focus()
        }}>{question}</button>)}
      </div>}
    </div>
    <div className="cv-assistant-composer">
      {!!promptNodes.length && <div className="cv-chosen" aria-label="本条消息的节点">
        {promptNodes.slice(0, 8).map(n => { const Icon = NODE_ICONS[n.type]; return <span key={n.id}>
          <Icon size={12} />{n.name}<button type="button" aria-label={`移除${n.name}`} onClick={() => {
            setInstructionTargets(current => current.filter(id => id !== n.id))
            setInstructionTargetsLocked(true)
          }}><X size={12} /></button>
        </span> })}
        {promptNodes.length > 8 && <span>+{promptNodes.length - 8}</span>}
      </div>}
      <textarea ref={instructionRef} className="cv-instruction" aria-label="给 AI 助手的消息" rows={3} maxLength={1000} value={instruction}
        placeholder={promptNodes.length ? `说说「${promptNodes[0].name}」要怎么改…` : '描述游戏创意，或说出想调整的玩法…'}
        onChange={e => setAssistantInstruction(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void askAI() } }} />
      {!!promptNodes.length && <p className="cv-hint">选择节点后自动添加引用。输入中更改选区时，本条消息仍使用这些引用。</p>}
      {proposal && <p className="cv-hint">请先采纳或放弃当前建议，再发送下一条修改要求。</p>}
      <label className="cv-model" title="画布模型可在设置 → 大语言模型 → 按角色选择模型中指定。">
        <span className="sr-only">模型</span>
        <select value={modelPolicy} disabled={!!busy} onChange={e => setModelPolicy(e.target.value as CanvasModelPolicy)}>
          <option value="fast">快速 · 省用量</option>
          <option value="balanced">均衡 · 推荐</option>
          <option value="quality">高质量 · 复杂规则</option>
        </select>
      </label>
      <button className="btn primary" title="发送给 AI 助手 (Ctrl + Enter)" disabled={!!busy || !!proposal || !instruction.trim()} onClick={() => void askAI()}>
        {busy === 'assist' ? <LoaderCircle size={15} className="spin" /> : <Wand2 size={15} />}{promptNodes.length ? '生成修改建议' : '发送'}</button>
      <button className="btn block cv-direct-edit" disabled={!!busy || !!proposal || !instruction.trim()} onClick={() => runDirect('expert')}>
        {busy === 'run' ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}直接让专家按要求改游戏</button>
    </div>
  </div>
  const canvasNotice = notice && <div className={'cv-notice cv-ui' + (notice.run || notice.extract ? ' run' : '')} role="status">
    <span>{notice.text}</span>
    {notice.run && <button onClick={() => void openProjectConversation()}>查看进度</button>}
    {notice.retry?.length ? <button disabled={!!busy} onClick={() => void retryNodes(notice.retry!)}>重跑失败节点</button> : null}
    {notice.extract && <button disabled={!!busy} onClick={() => { setNotice(null); requestExtract() }}>从游戏读取</button>}
    <button aria-label="关闭提示" onClick={() => setNotice(null)}><X size={13} /></button>
  </div>
  const expertCursors = useMemo(() => busy === 'assist' ? buildExpertCursors(doc.nodes, assistProgress.filter(p => p.status === 'drawing').map(p => p.id)) : [], [busy, doc.nodes, assistProgress])
  return (
    <CanvasMediaContext.Provider value={media}>
    {showModelSlots && <GodotModelSlots pid={project.id} onClose={() => setShowModelSlots(false)} />}
    <div ref={editorRef} className={'cv-editor' + (resizing ? ' resizing' : '') + (focusMode ? ' cv-focus' : '') + (sideOpen ? '' : ' cv-side-closed') + (mobileLibrary ? ' cv-library-open' : '') + (mobileChatOpen ? ' cv-chat-open' : '') + (leftOpen ? '' : ' cv-left-closed') + (canvasCollapsed ? ' cv-canvas-collapsed' : '')} style={{ '--cv-side-w': `${sideW}px`, '--cv-left-w': `${leftW}px` } as CSSProperties}>
      <input ref={mediaInput} type="file" hidden multiple accept="image/png,image/jpeg,image/webp,image/gif,video/mp4,video/webm,.glb,.vrm,.mp3,.wav,.ogg" onChange={e => { if (e.target.files) void importMediaFiles(Array.from(e.target.files)); e.target.value = '' }} />
      <div className="cv-command-row cv-ui">
        <div className="cv-workspace-actions" role="group" aria-label="画布操作">
          {scope && <nav className="cv-breadcrumb" aria-label="子图导航"><button onClick={() => { setScope(null); if (rootViewport.current) setViewport(rootViewport.current) }}>完整画布</button><span>› {scope}</span></nav>}
          {canvasCollapsed && <button type="button" className="cv-canvas-restore" onClick={() => setCanvasCollapsed(false)} title="拉回画布">
            <Workflow size={14} />画布 · {doc.nodes.length} 节点
          </button>}
          <button className="cv-focus-toggle" onClick={() => { setCanvasCollapsed(false); toggleFocusMode() }} aria-pressed={focusMode} title={focusMode ? '退出专注' : '专注画布'}><Scan size={15} /><span>{focusMode ? '退出专注' : '专注画布'}</span></button>
          <button ref={assistantToggle} className="cv-assistant-toggle" aria-expanded={assistantOpen} aria-controls="cv-assistant-pane"
            title={assistantOpen ? '收起 AI 助手' : '展开 AI 助手'} onClick={toggleAssistant}><Sparkles size={15} /><span>AI 助手</span></button>
          <button className="cv-mobile-library" aria-expanded={mobileLibrary} title="结构与复用" onClick={() => mobileLibrary ? setMobileLibrary(false) : showStructure()}><Layers size={15} /><span>结构与复用</span></button>
          <div className="cv-project-actions">
            {compactCommands && <button className="cv-actions-toggle" popoverTarget="cv-project-tools">更多<ChevronDown size={13} /></button>}
            <div className="cv-project-tools" id="cv-project-tools" popover={compactCommands ? 'auto' : undefined} onClick={e => {
              if (e.currentTarget.matches(':popover-open') && (e.target as Element).closest('button')) e.currentTarget.hidePopover()
            }}>{projectActions}</div>
          </div>
          {readingProduction && <span className="cv-production-progress" role="status"><LoaderCircle size={14} className="spin" />正在读取游戏节点…</span>}
          {!mobileCommands && <div className="cv-game-controls">{gameControls}</div>}
        </div>
        <SaveBadge state={save} />
        <button type="button" className="cv-panel-toggle" aria-expanded={sideOpen} aria-controls="cv-side-panel"
          title={sideOpen ? '收起节点、预览与同步面板' : '展开节点、预览与同步面板'} onClick={() => sideOpen ? setSideVisibility('closed') : revealPanel()}><PanelRight size={16} /></button>
      </div>
      <aside className="cv-palette cv-ui" aria-label="AI 对话与结构" style={leftDragFade ? { opacity: Math.max(0.2, 1 - leftDragFade * 0.78) } : undefined}>
        <div className="cv-left-resize" role="separator" aria-orientation="vertical" aria-label="调整左侧对话宽度" aria-valuenow={leftW}
          tabIndex={0} title="拖动调整分屏宽度；往左拖到底可全屏画布" onPointerDown={startLeftResize} onDoubleClick={() => { setLeftW(LEFT_DEFAULT); localStorage.setItem(LEFT_KEY, String(LEFT_DEFAULT)) }} onKeyDown={leftResizeKey} />
        {snapFullscreenHint && <div className="cv-snap-hint" role="status">松手：画布全屏</div>}
        <div className="cv-left-heading">
          <div className="cv-left-tabs" role="tablist" aria-label="左侧工作区">
            <button role="tab" aria-selected={leftPane === 'assistant'} onClick={openAssistant}><Sparkles size={14} />AI 对话</button>
            <button role="tab" aria-selected={leftPane === 'library'} onClick={showStructure}><Layers size={14} />结构与复用</button>
          </div>
          {mobileCommands && <button className="cv-left-close" aria-label="关闭左侧面板" onClick={() => { setMobileChatOpen(false); setMobileLibrary(false) }}><X size={16} /></button>}
        </div>
        {leftPane === 'assistant' ? assistantPanel : <div className="cv-structure-pane">
        <button className="cv-mobile-library" onClick={openAssistant}>返回 AI 对话</button>
        <details className="cv-node-library"><summary>添加节点</summary>
        {NODE_GROUPS.map(group => (
          <div key={group.label} className="cv-palette-group"><span>{group.label}</span>
            {group.types.map(type => {
              const Icon = NODE_ICONS[type]
              return <button key={type} draggable title={`${NODE_SPECS[type].desc}（点击添加，或拖到画布）`}
                onDragStart={e => { e.dataTransfer.setData(MIME, type); e.dataTransfer.effectAllowed = 'copy' }} onClick={() => addAtCenter(type)}>
                <Icon size={16} /><strong>{NODE_SPECS[type].label}</strong></button>
            })}
          </div>
        ))}
        <button onClick={() => { const r = stageRect(); const at = screenToWorld(viewRef.current, r.width / 2, r.height / 2); addFrame(at.x - 300, at.y - 180) }}><SquareDashedMousePointer size={16} />注释框</button>
        </details>
        <div className="cv-palette-group"><span>游戏</span>
          <button disabled={!!busy} onClick={requestExtract}>
            {busy === 'extract' ? <LoaderCircle size={16} className="spin" /> : <Download size={16} />}<strong>从游戏读取</strong></button>
        </div>
        <div className="cv-palette-group"><span>管理</span><button title="搜索、分组、模板与导入导出" onClick={() => setLibraryOpen(v => !v)}><Scan size={16} /><strong>搜索与复用</strong></button>
          <button title="节点执行配置与试玩证据" onClick={() => revealPanel('inspect')}><Workflow size={16} /><strong>节点检查器</strong></button>
        </div>
        {libraryOpen && <CanvasLibrary pid={project.id} doc={fullDoc()} selection={selection} query={query} filter={filter} matches={matchingNodes} runs={nodeRun} templateStore={templateStore}
            enter={enterGroup}
            setQuery={setQuery} setFilter={setFilter} locate={id => locateNode(id)}
            group={groupSelection}
            collapse={(name,collapsed) => mutate(d => ({ ...d,nodes:d.nodes.map(n => n.layout_group === name ? { ...n,group_collapsed:collapsed } : n) }))}
            insert={insertSubgraph} />}

        </div>}
      </aside>

      <div className="cv-center">
      <div ref={stage} className={`cv-stage tool-${spaceDown ? 'pan' : tool}`} data-empty={!doc.nodes.length || undefined}
        style={{ '--cv-stage-height': `${stageSize.h}px` } as CSSProperties}
        data-multiselect={selectedCards.size > 1 || !!activeGroup || undefined}
        data-narrow={stageSize.w < 680 || undefined} data-small={stageSize.w < 480 || undefined}
        onPointerDown={onPointerDown} onDoubleClick={onDoubleClick}
        onDragOver={e => { if (e.dataTransfer.types.includes(MIME) || e.dataTransfer.types.includes('Files')) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy' } }} onDrop={onDrop}
        onContextMenu={onContextMenu}>
        <div className="cv-grid" style={{ backgroundSize: `${minor}px ${minor}px, ${major}px ${major}px`, backgroundPosition: `${viewport.x}px ${viewport.y}px, ${viewport.x}px ${viewport.y}px` }} />
        {groupFrames.map(({ name, members, box }) => <div key={name} data-canvas-group={name}
          className={'cv-expanded-group' + (activeGroup === name ? ' active' : '')} style={{ left: box.x, top: box.y, width: box.w, height: box.h }}>
          <button type="button" className="cv-group-label" aria-label={`选择分组 ${name}，${members.length} 个节点`}
            onKeyDown={e => { if (e.key === ' ') e.stopPropagation() }}
            onClick={() => { setSelection(new Set(members.map(n => n.id))); setSelectedEdge(null) }}>
            <Layers size={12} /><span>{name}</span><b>{members.length}</b>
          </button>
        </div>)}
        {marquee && <div className="cv-marquee" aria-hidden="true" style={{ left: marquee.x, top: marquee.y, width: marquee.w, height: marquee.h }} />}
        {selectionBox && !activeGroup && <div className="cv-selection-frame" aria-hidden="true" style={{ left: selectionBox.x, top: selectionBox.y, width: selectionBox.w, height: selectionBox.h }} />}
        {!!doc.nodes.length && <nav className="cv-creation-dock cv-ui" aria-label="创作节点">
          {CREATION_TYPES.map(type => { const Icon = NODE_ICONS[type]; return <button key={type} className={`cv-dock-${type}`} aria-label={`添加${NODE_SPECS[type].label}节点`} title={NODE_SPECS[type].label} draggable onDragStart={e => { e.dataTransfer.setData(MIME, type); e.dataTransfer.effectAllowed = 'copy' }} onClick={() => addAtCenter(type)}><Icon size={20} strokeWidth={1.6} /><span>{type === 'effect' ? '特效' : type === 'audio' ? '音频' : type === 'model3d' ? '3D' : type === 'image' ? '图片' : type === 'text' ? '文本' : '视频'}</span></button> })}
          <i />{gameAction}{uploadAction}
        </nav>}
        <CanvasMediaLoadStatus />
        {!sideOpen && canvasNotice}
        {!!doc.nodes.length && <div className="cv-edge-mode cv-ui">{stageSize.w < 680 ? <details>
          <summary><SlidersHorizontal size={14} />视图设置<ChevronDown size={13} /></summary>
          <div className="cv-graph-options">{graphControls}</div>
        </details> : graphControls}</div>}
        <div className="cv-world" style={{ transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.zoom})` }}>
          <svg className="cv-edges" width="1" height="1">
            <defs><marker id={`cv-arrow-${arrowId}`} viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" className="cv-edge-arrow" /></marker></defs>
            {doc.edges.map((edge: CanvasEdge) => {
              if (!edgeInView(edge, graphView)) return null
              const a = representatives.get(edge.from), b = representatives.get(edge.to)
              if (!a || !b || a.id === b.id) return null
              if (!matchingIds.has(a.id) || !matchingIds.has(b.id)) return null
              if (!edge.points?.length && !visibleIds.has(a.id) && !visibleIds.has(b.id)) {
                const view = { x: -viewport.x / viewport.zoom, y: -viewport.y / viewport.zoom, w: stageSize.w / viewport.zoom, h: stageSize.h / viewport.zoom }
                if (!intersects({ x: Math.min(a.x,b.x)-300, y: Math.min(a.y,b.y)-60, w: Math.abs(a.x-b.x)+600, h: Math.abs(a.y-b.y)+120 }, view)) return null
              }
              const path = routedPath(edge, a, b)
              return <g key={edge.id} className={`cv-edge cv-edge-${edge.kind ?? 'legacy'} ${selectedEdge === edge.id ? 'selected' : ''} ${selection.has(a.id) || selection.has(b.id) ? 'active' : ''} ${related.edges.has(edge.id) ? 'related' : ''} ${dependencyIsRunning(edge, currentRuns) ? 'executing' : ''}`} data-edge={edge.id}>
                <title>{isGenerationNode(a) && isGenerationNode(b) ? '媒体输入：批量生成时先完成上游，再使用新结果' : edge.kind === 'influence' ? '玩法影响：不控制任务顺序' : edge.kind === 'dependency' ? '任务依赖：前项完成后执行' : '旧版：分组与任务依赖'}</title>
                <path className="cv-edge-hit" d={path} /><path className="cv-edge-line" d={path} markerEnd={`url(#cv-arrow-${arrowId})`} /><path className="cv-edge-flow" d={path} />
                {selectedEdge === edge.id && edge.points?.map((p, i) => <circle className="cv-route-point" key={i} data-route={i} cx={p.x} cy={p.y} r={7 / viewport.zoom} onDoubleClick={e => { e.stopPropagation(); mutate(d => ({ ...d, edges: d.edges.map(v => v.id === edge.id ? { ...v, points: v.points?.filter((_, index) => index !== i) } : v) })) }}><title>拖动调整路径；双击删除</title></circle>)}
              </g>
            })}
            {(graphView === 'story' || graphView === 'all') && questLinks.map(edge => {
              const from = representatives.get(edge.from), to = representatives.get(edge.to)
              if (!from || !to || from.id === to.id || !matchingIds.has(from.id) || !matchingIds.has(to.id)) return null
              return <g key={edge.id} className={'cv-edge cv-edge-story' + (related.edges.has(edge.id) ? ' related' : '')} data-story-edge={edge.id}>
                <title>剧情顺序：{from.name} → {to.name}</title>
                <path className="cv-edge-line" d={routedPath(edge, from, to)} markerEnd={'url(#cv-arrow-' + arrowId + ')'} />
              </g>
            })}
            {pendingLink && (() => { const a = byId.get(pendingLink.from); if (!a) return null; const s = outputAnchor(a); return <path className="cv-edge-pending" d={edgePath(s.x, s.y, pendingLink.x, pendingLink.y)} /> })()}
          </svg>
          {preview && <>
            <svg className="cv-edges cv-proposal-edges" width="1" height="1">{preview.doc.edges.filter(e => !doc.edges.some(v => v.id === e.id) && edgeInView(e, graphView)).map(e => { const a = preview.doc.nodes.find(n => n.id === e.from), b = preview.doc.nodes.find(n => n.id === e.to); return a && b ? <path key={e.id} d={routedPath(e, a, b)} /> : null })}</svg>
            {preview.doc.nodes.filter(n => preview.added.includes(n.id)).map(n => <div className="cv-proposal-ghost" data-proposal-node={n.id} key={n.id} style={{ left:n.x, top:n.y, width:NODE_SPECS[n.type].width }}><b>AI 新增建议 · 未采纳</b><strong>{n.name}</strong><p>{nodeSummary(n)}</p></div>)}
          </>}
          {visibleNodes.map(node => node.type === 'note' && node.frame ? <div key={node.id} data-node={node.id} className={`cv-annotation ${node.frame.color}${selection.has(node.id) ? ' selected' : ''}`} style={{ left:node.x, top:node.y, width:node.frame.width, height:node.collapsed ? 48 : node.frame.height }}>
            <header data-node-drag={node.id}><strong>{node.name}</strong><button onPointerDown={e => e.stopPropagation()} onClick={() => locateNode(node.id)}>编辑注释</button></header>
            {!node.collapsed && <><p>{node.data.text}</p><span role="separator" aria-label="调整注释框大小" tabIndex={0} data-frame-resize={node.id} onKeyDown={e => { if (!['ArrowRight','ArrowLeft','ArrowUp','ArrowDown'].includes(e.key)) return; e.preventDefault(); e.stopPropagation(); editNode(node.id, n => ({ ...n, frame: { ...n.frame!, width: Math.min(4000, Math.max(240, n.frame!.width + (e.key === 'ArrowRight' ? 20 : e.key === 'ArrowLeft' ? -20 : 0))), height: Math.min(4000, Math.max(140, n.frame!.height + (e.key === 'ArrowDown' ? 20 : e.key === 'ArrowUp' ? -20 : 0))) } })) }} /></>}
          </div> : node.layout_group && node.group_collapsed ? <div className={'cv-group-card' + (selectedCards.has(node) ? ' selected' : '')} ref={measure(node.id)} data-node={node.id} data-group={node.layout_group} key={node.id} style={{ left:node.x,top:node.y,width:NODE_SPECS[node.type].width }}>
            <div data-node-drag={node.id}><strong>{node.layout_group}</strong><span>{collapsedGroups.get(node.layout_group)?.length} 个节点</span></div>
            {(() => { const members = collapsedGroups.get(node.layout_group!) ?? [], ids = new Set(members.map(n => n.id)); const incoming = doc.edges.filter(e => edgeInView(e, graphView) && !ids.has(e.from) && ids.has(e.to)), outgoing = doc.edges.filter(e => edgeInView(e, graphView) && ids.has(e.from) && !ids.has(e.to)); return <p className="cv-group-summary" title={`输入：${incoming.map(e => byId.get(e.from)?.name).join('、') || '无'}；输出：${outgoing.map(e => byId.get(e.to)?.name).join('、') || '无'}`}>输入 {incoming.length} → 输出 {outgoing.length} · 运行 {members.filter(n => nodeRun[n.id] === 'running').length} · 失败 {members.filter(n => ['failed','incomplete'].includes(nodeRun[n.id])).length}</p> })()}
            <button onPointerDown={e => e.stopPropagation()} onClick={() => mutate(d => ({ ...d, nodes:d.nodes.map(n => n.layout_group === node.layout_group ? { ...n, group_collapsed:false } : n) }))}>展开分组</button>
            <button onPointerDown={e => e.stopPropagation()} onClick={() => enterGroup(node.layout_group!)}>进入子图</button>
          </div> : (
            <NodeCard key={node.id} node={node} selected={selection.has(node.id)} dirty={dirtyOf[node.id] ?? 0} proposed={proposed.has(node.id)} editSources={activeEditSources[node.id]}
              related={(pathDirection !== 'off' || !!proposal) && related.nodes.has(node.id)} nodes={!compact && node.type === 'rule' ? doc.nodes : undefined} suggestion={preview?.doc.nodes.find(n => n.id === node.id && (!same(n.data, node.data) || n.name !== node.name))}
              execution={executionDetails.get(node.id)?.execution} verification={executionDetails.get(node.id)?.verification}
              runState={nodeRun[node.id]} actions={nodeActions}
              productionBusy={!!busy || !!watch.running}
              inputLinked={targets.has(node.id)} outputLinked={sources.has(node.id)} edgeKind={edgeKind}
              connection={!pendingLink || pendingLink.from === node.id ? 'idle' : connectionErrors.get(node.id) ? 'invalid' : 'valid'}
              connectionReason={connectionErrors.get(node.id) ?? undefined} detail={viewport.zoom < DETAIL_ZOOM ? 'overview' : compact ? 'summary' : 'full'}
              measure={measure(node.id)} />
          ))}
          {(() => {
            // 选中连线时在中点给出「插入规则」按钮；对称控制点的贝塞尔中点正好是两端中点。
            const edge = selectedEdge ? doc.edges.find(e => e.id === selectedEdge) : null
            const a = edge && byId.get(edge.from), b = edge && byId.get(edge.to)
            if (!edge || !a || !b || b.type === 'playtest' || edge.points?.length) return null
            const s = outputAnchor(a), t = inputAnchor(b)
            return <button type="button" className="cv-edge-insert cv-ui" style={{ left: (s.x + t.x) / 2, top: (s.y + t.y) / 2 }} title="在中间插入规则"
              aria-label="在连线中间插入规则" onClick={() => insertRule(edge.id)}><Plus size={13} /></button>
          })()}
          {guides.length > 0 && (
            <svg className="cv-edges cv-guides" width="1" height="1" aria-hidden="true">
              {guides.map((g, i) => <line key={i} x1={g.vertical ? g.at : g.from} x2={g.vertical ? g.at : g.to} y1={g.vertical ? g.from : g.at} y2={g.vertical ? g.to : g.at} />)}
            </svg>
          )}
          {expertCursors.map(cursor => (
            <div key={cursor.id} className="cv-expert-cursor" style={{ left: cursor.x, top: cursor.y, '--cursor-color': cursor.color } as CSSProperties}>
              <MousePointer2 size={14} fill={cursor.color} color="#fff" />
              <span className="cv-cursor-tag">{cursor.label} · {cursor.action}</span>
            </div>
          ))}
        </div>
        {pendingLink && <div className={'cv-link-feedback' + (linkTarget && connectionErrors.get(linkTarget) ? ' invalid' : '')}
          role="status" style={{ left: Math.max(8, Math.min(stageSize.w - 260, pendingLink.x * viewport.zoom + viewport.x + 16)), top: Math.max(60, Math.min(stageSize.h - 75, pendingLink.y * viewport.zoom + viewport.y + 16)) }}>
          {linkTarget ? connectionErrors.get(linkTarget) || `连接到「${byId.get(linkTarget)?.name}」` : '松开以创建可连接的节点'}
        </div>}
        {selectionBox && intersects(selectionBox, { x: 0, y: 0, ...stageSize }) && !ctx && !menu && <>
          <SelectionToolbar box={selectionBox} stage={stageSize} group={activeGroup} downloading={downloadingSelection}
            canEditWithAI={aiNodes.length > 0} onEditWithAI={() => attachSelectionToAssistant()}
            onOrganize={organizeSelection} onDownload={downloadSelection} onGroup={createSelectionGroup}
            onSaveAsset={() => setAssetName(activeGroup ?? '')} onUngroup={() => groupSelection('')} />
          <button type="button" className="cv-frame-add cv-ui" title="添加节点" aria-label={activeGroup ? '在分组中添加节点' : '向选区添加节点'}
            style={{ left: selectionBox.x + selectionBox.w + 5, top: selectionBox.y + selectionBox.h / 2 }}
            onClick={() => {
              const sx = selectionBox.x + selectionBox.w + 28, sy = selectionBox.y + selectionBox.h / 2
              const at = screenToWorld(viewport, sx, sy)
              setMenu({ sx, sy, wx: at.x, wy: at.y, extend: { ids: selectedInScope(), group: activeGroup ?? scope } })
            }}><Plus size={12} /></button>
        </>}
        {ctx && (
          <FloatingMenu x={ctx.sx} y={ctx.sy} bounds={stageSize} onClose={closeCtx}
            label={ctx.kind === 'edge' ? '连线操作' : ctx.kind === 'node' ? '节点操作' : '画布操作'}>
            {ctx.kind === 'node' && selection.size > 1 && <AlignGrid count={selection.size} onAlign={mode => { closeCtx(); align(mode) }} />}
            <MenuItems items={ctxItems} close={closeCtx} />
          </FloatingMenu>
        )}
        {menu && <CanvasAddMenu x={menu.sx} y={menu.sy} bounds={stageSize} types={menuTypes} connecting={!!menu.from} close={() => setMenu(null)} add={type => {
          if (!menu.extend) { addNode(type, menu.wx, menu.wy, menu.from); return }
          if (docRef.current.nodes.length >= 400) { toast('画布最多支持 400 个节点'); return }
          const node = addNode(type, menu.wx + NODE_SPECS[type].width / 2, menu.wy, undefined, undefined, menu.extend.group)
          setSelection(new Set([...menu.extend.ids, node.id]))
        }} />}
        {!doc.nodes.length && (
          <div className="cv-empty cv-creation-empty cv-ui">
            <h2>从第一个节点开始</h2>
            {loadBrief ? <p className="cv-project-brief"><strong>项目简介</strong>　{brief}</p>
              : <p>用游戏节点定义玩法，或从已有游戏中读取规则与数值。</p>}
            <div className="cv-start-actions cv-ui">
              {loadBrief && gameAction}
              <button onClick={startCreationGraph} title="连接文本、图片、视频和 3D 生成节点"><Workflow size={16} />创建创作工作流</button>
              {!loadBrief && gameAction}
              <button disabled={!!busy} onClick={requestExtract}><Download size={15} />从游戏读取</button>
              <button onClick={startFromTemplate}><ListChecks size={15} />规则模板</button>
              {uploadAction}
            </div>
            <div className="cv-start-label"><strong>素材节点</strong><span>点击添加，或拖到画布上</span></div>
            <div className="cv-start-nodes cv-ui">{CREATION_TYPES.map(type => {
              const Icon = NODE_ICONS[type]
              return <button key={type} className={`cv-start-${type}`} aria-label={`添加${NODE_SPECS[type].label}节点`}
                draggable onDragStart={e => { e.dataTransfer.setData(MIME, type); e.dataTransfer.effectAllowed = 'copy' }} onClick={() => addAtCenter(type)}>
                <span><Icon size={23} strokeWidth={1.7} /></span>
                <strong>{NODE_SPECS[type].label}</strong><small>{starterDescriptions[type]}</small><Plus size={13} />
              </button>
            })}</div>
          </div>
        )}
        <div className="cv-toolbar cv-ui" role="toolbar" aria-label="画布工具">
          <div className="cv-seg">
            <button aria-pressed={tool === 'select'} className={tool === 'select' ? 'active' : ''} title="框选工具 (V)" onClick={() => setTool('select')}><MousePointer2 size={15} /></button>
            <button aria-pressed={tool === 'pan'} className={tool === 'pan' ? 'active' : ''} title="平移工具 (H)，按住 Shift 框选" onClick={() => setTool('pan')}><Hand size={15} /></button>
          </div>
          <button title="缩小 (Ctrl -)" aria-label="缩小" onClick={() => zoomBy(1 / BUTTON_STEP)}><Minus size={15} /></button>
          <span className="cv-zoom-wrap">
            <button className="cv-zoom" title="缩放选项" aria-haspopup="menu" aria-expanded={zoomOpen} onClick={() => setZoomOpen(o => !o)}>{Math.round(viewport.zoom * 100)}%</button>
            {zoomOpen && <ZoomMenu zoom={viewport.zoom} onClose={() => setZoomOpen(false)} onStep={dir => zoomBy(dir > 0 ? BUTTON_STEP : 1 / BUTTON_STEP)}
              onZoom={z => { zoomTo(z); setZoomOpen(false) }} onFit={() => { fit(); setZoomOpen(false) }} />}
          </span>
          <button title="放大 (Ctrl +)" aria-label="放大" onClick={() => zoomBy(BUTTON_STEP)}><Plus size={15} /></button>
          <button title="适配视图 (F)" aria-label="适配视图" onClick={() => fit(selection)}><Maximize size={15} /></button>
          <button title="整理布局 (Ctrl+O)" aria-label="整理布局" disabled={matchingNodes.length < 2} onClick={organizeAll}><Network size={15} /></button>
          <button title={minimap ? '隐藏小地图' : '显示小地图'} aria-label="小地图" aria-pressed={minimap} className={minimap ? 'on' : ''} onClick={() => setMinimap(!minimap)}><MapIcon size={15} /></button><i />
          <button title="撤销 (Ctrl+Z)" aria-label="撤销" disabled={!canUndo} onClick={undo}><Undo2 size={15} /></button>
          <button title="重做 (Ctrl+Shift+Z)" aria-label="重做" disabled={!canRedo} onClick={redo}><Redo2 size={15} /></button>
          <button title="删除所选 (Delete)" aria-label="删除所选" disabled={!selection.size && !selectedEdge} onClick={removeSelection}><Trash2 size={15} /></button><i />
          <button title="操作说明" aria-label="操作说明" aria-expanded={help} onClick={() => setHelp(!help)}><CircleHelp size={15} /></button>
        </div>
        {help && (
          <div className="cv-help cv-ui">
            <strong>画布操作</strong>
            <p><kbd>双击</kbd> 空白处添加节点 · 从右侧圆点拖出连线，松开在空白处可直接新建 · <kbd>右键</kbd> 节点、连线或空白处查看更多操作</p>
            <p><kbd>滚轮</kbd> 缩放 · <kbd>空格</kbd>/中键拖动 平移 · <kbd>Shift</kbd>+拖动 框选 · <kbd>Shift 1</kbd>/<kbd>Shift 5</kbd> 缩放到 100%/50%</p>
            <p><kbd>Ctrl Z</kbd> 撤销 · <kbd>Ctrl C/V/D</kbd> 复制/粘贴/再制 · <kbd>Delete</kbd> 删除 · <kbd>F</kbd> 聚焦所选 · <kbd>Ctrl 1</kbd> 适配全部</p>
            <p>拖动节点会吸附对齐（按住 <kbd>Alt</kbd> 关闭）· <kbd>方向键</kbd> 微移 · 多选后拖动选框可整体移动，点「创建分组」可保存分组 · 右键可对齐或等距分布</p>
            <p>数值旁的 <Link2 size={11} /> 链接图标表示可直接写回源码；其他改动在同步时交给专家。</p>
          </div>
        )}
        {minimap && matchingNodes.length > 0 && stageSize.w >= 520 && stageSize.h >= 360 && (
          <Minimap nodes={matchingNodes} rectOf={rectOf} selection={selection} viewport={viewport} stage={stageSize} onViewport={setViewport} />
        )}
        {(save === 'conflict' || save === 'error' || draftError) && (
          <div className="cv-conflict cv-ui" role="alert"><AlertCircle size={14} />
            <span>{draftError || (save === 'conflict' ? '其他窗口已修改画布，本地修改已保留。' : `保存失败，本地修改已保留。${saveError}`)}</span>
            {save === 'conflict' ? <button onClick={() => void compareRemote()}>比较并合并</button>
              : <button onClick={() => void flushSave().catch(() => {})}><RefreshCw size={13} />重试保存</button>}
            <button onClick={exportDraft}>导出草稿</button></div>
        )}
        {focusMode && (
          <div className="cv-mini-bar cv-ui" role="region" aria-label="全屏迷你对话条">
            <Sparkles size={14} className="cv-mini-icon" />
            <input aria-label="快速给 AI 发消息" placeholder={promptNodes.length ? `说说「${promptNodes[0].name}」要怎么改…` : '输入想法，回车发送给 AI…'} value={instruction} onChange={e => setAssistantInstruction(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void askAI() } }} />
            {busy === 'assist' && <span className="cv-mini-busy"><LoaderCircle size={13} className="spin" />绘制中</span>}
            <button type="button" className="cv-mini-exit" onClick={() => { setFocusMode(false); setChatOpen(true) }}>Esc 返回分屏</button>
          </div>
        )}
      </div>
      <CanvasDiagnostics pid={project.id} doc={fullDoc()} sourceState={`${watch.version}:${watch.pending}:${watch.running}`} runs={currentRuns} running={!!busy || tracked.size > 0}
        checkRequest={checkRequest} onChecking={setChecking}
        flush={flushSave} locate={locateNode} retry={ids => void retryNodes(ids)} openRun={openConversationRun}
        locateEdge={id => { const edge = docRef.current.edges.find(e => e.id === id); if (!edge) return; setScope(null); setGraphView('all'); setQuery(''); setFilter('all'); setSelectedEdge(id); setSelection(new Set()); revealPanel('inspect'); fit(new Set([edge.from, edge.to]), docRef.current.nodes) }} />
      </div>

      <aside ref={side} id="cv-side-panel" className="cv-side cv-ui" aria-label="属性检查、同步与试玩">
        <div className="cv-side-resize" role="separator" aria-orientation="vertical" aria-label="调整侧栏宽度" aria-valuenow={sideW}
          tabIndex={0} title="拖动调整宽度，双击恢复默认" onPointerDown={startResize} onDoubleClick={() => resizeSide(SIDE_DEFAULT)} onKeyDown={resizeKey} />
        <div className="cv-side-heading">
          <div className="cv-side-tabs" role="tablist" aria-label="画布详情">
            <button role="tab" aria-selected={panel === 'inspect'} className={panel === 'inspect' ? 'active' : ''} onClick={() => setPanel('inspect')}><Workflow size={14} />节点</button>
            <button role="tab" aria-selected={panel === 'preview'} className={panel === 'preview' ? 'active' : ''} onClick={() => setPanel('preview')}>
              <MonitorPlay size={14} />预览台{watch.running ? <i className="cv-tab-live" title="专家正在修改游戏" /> : null}</button>
            <button role="tab" aria-selected={panel === 'sync'} className={panel === 'sync' ? 'active' : ''} onClick={() => setPanel('sync')}><Send size={14} />待同步{pendingTotal ? <b>{pendingTotal}</b> : null}</button>
          </div>
        </div>
        {sideOpen && canvasNotice}
        {panel === 'inspect' ? <CanvasInspector project={project} doc={fullDoc()} edit={updateNode} editSources={activeEditSources[[...selection][0]]} onAttachAI={attachNodeToAssistant} sourceState={`${watch.version}:${watch.pending}:${watch.running}`} sourcePending={watch.pending || !!watch.running} node={selection.size === 1 ? byId.get([...selection][0]) : undefined}
          balanceRequest={balanceRequest} experienceRequest={experienceRequest} designPending={pendingTotal > 0}
          edge={doc.edges.find(e => e.id === selectedEdge)} update={editNode} updateEdge={changeEdge} reconnect={reconnectEdge} clearRoute={id => mutate(d => ({ ...d, edges: d.edges.map(e => e.id === id ? { ...e, points: [] } : e) }))} locate={locateNode}
          dependency={(from,to) => { const error = connectionError(docRef.current.nodes,docRef.current.edges,from,to,'dependency'); if (error) { toast(error); return } mutate(d => ({ ...d,edges:[...d.edges,{id:newId('e'),from,to,kind:'dependency'}] })) }}
          compile={() => compileSaved(docRef.current.nodes.filter(n => n.type !== 'note').map(n => n.id))} flush={flushSave} restore={restoreCanvasVersion} />

          : panel === 'preview' ? (
          // 工程台打开时卸载侧栏试玩，避免同一个游戏跑两份（声音、性能、错误重复上报）。
          stageOpen ? null : (
            <PreviewPane project={project} watch={watch} pendingTotal={pendingTotal} busy={!!busy} wide={wide}
              nodes={doc.nodes} selected={stageContext.selected} canvasRevision={saver.revision}
              onLocateNode={locateTraceNode} onOpenSource={openTraceSource}
              onWide={() => resizeSide(wide ? SIDE_DEFAULT : SIDE_WIDE)} onSync={() => setSyncing(true)} onFix={fixFromPreview}
              onOpenProject={openProjectPage} onOpenStage={() => setStageOpen(true)} />
          )
        ) : (
          <div className="cv-side-body">
            {pending.length ? (
              <>
                <PendingList pending={pending} />
                <button className="btn primary block" disabled={!!busy} onClick={() => setSyncing(true)}>
                  {busy === 'sync' ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}同步到游戏</button>
              </>
            ) : (
              <div className="cv-side-empty">
                <Check size={22} />
                <strong>画布与游戏一致</strong>
                <p>修改数值、规则或增删节点后，这里会列出待同步的改动。</p>
              </div>
            )}
          </div>
        )}
      </aside>

      {design && <DesignWorkspace project={project} initialPage={design.page} initialId={design.id} doc={doc} mutate={mutate}
        saveStatus={<SaveBadge state={save} />}
        addDialogue={() => { try { insertSubgraph(dialogueTemplate()); setDesign(null) } catch (error) { toast(errMsg(error)) } }}
        add={draft => addAtCenter(draft.type, draft)} importOffice={importOffice} assist={assistDesignNode}
        openCanvas={id => { setDesign(null); locateNode(id, undefined, false) }}
        close={() => setDesign(null)} />}
      {assetName !== null && <Modal title="存为组合资产" onClose={() => setAssetName(null)} footer={<>
        <button className="btn" onClick={() => setAssetName(null)}>取消</button>
        <button className="btn primary" type="submit" form="cv-save-selection" disabled={!assetName.trim()}>保存</button>
      </>}>
        <form id="cv-save-selection" onSubmit={e => { e.preventDefault(); saveSelectionAsset() }}>
          <label className="field"><span>组合资产名称</span><input autoFocus maxLength={60} value={assetName} onChange={e => setAssetName(e.target.value)} /></label>
        </form>
      </Modal>}
      {stageOpen && <PreviewFullView context={stageContext} close={() => setStageOpen(false)} />}
      {workbenchId && (() => { const node = doc.nodes.find(n => n.id === workbenchId); return node?.type === 'model3d' ? <ModelWorkbench key={node.id} node={node} close={() => setWorkbenchId(null)} />
        : node?.type === 'effect' ? <Suspense fallback={<div className="cv-loading" role="status">正在打开特效工作台…</div>}><EffectWorkbench key={node.id} node={node} close={() => setWorkbenchId(null)} /></Suspense>
        : node?.type === 'blockout' ? <Suspense fallback={<div className="cv-loading" role="status">正在打开白膜工作台…</div>}><BlockoutWorkbench key={node.id} node={node} close={() => setWorkbenchId(null)} /></Suspense>
        : node?.type === 'playtest' ? <Suspense fallback={<div className="cv-loading" role="status">正在读取试玩场景…</div>}>
          <CanvasPlaytestNode key={node.id} node={node} game={byId.get(doc.edges.find(e => e.to === node.id)?.from ?? '')}
            subscribe={subscribe} versionSignal={`${watch.version}:${watch.running}:${watch.pending}`} active={!!watch.running}
            close={() => setWorkbenchId(null)} onExperience={() => { setWorkbenchId(null); revealPanel('inspect'); setExperienceRequest(n => n + 1) }} />
        </Suspense> : node?.type === 'page' ? <Suspense fallback={<div className="cv-loading" role="status">正在打开页面拼装…</div>}><PageWorkbench key={node.id} node={node} close={() => setWorkbenchId(null)} /></Suspense> : null })()}
      {currentExtraction && extracted && (extraction || exceedsCanvas || extracted.conflicts.length > 0) && <Modal title={automatic ? '游戏已更新 · 核对画布改动' : '从游戏增量读取 · 修改预览'} onClose={dismissExtraction} footer={<><button className="btn" onClick={dismissExtraction}>稍后处理</button><button className="btn primary" disabled={exceedsCanvas || extracted.conflicts.some(c => !extractChoices[c.path])} onClick={applyExtraction}>应用增量更新</button></>}>
        <p>{extracted.added.length + extracted.updated.length ? `新增 ${extracted.added.length} 个节点，更新 ${extracted.updated.length} 个节点。` : '本次读取没有新增或更新的玩法节点。'}</p>
        {exceedsCanvas && <p>合并后超过画布容量，请先整理节点或连线，再从游戏读取。</p>}
        {currentExtraction.warning && <p>{currentExtraction.warning}</p>}
        {!!extracted.obsolete.length && <label className="cv-check cv-extract-cleanup">
          <input type="checkbox" checked={cleanDependencies} onChange={event => setCleanDependencies(event.target.checked)} />
          <span>从画布移除 {extracted.obsolete.length} 个旧的依赖节点
            <small>{extracted.obsolete.map(node => node.name).join('、')}</small>
          </span>
        </label>}
        <ConflictFields conflicts={extracted.conflicts} choices={extractChoices} nodes={doc.nodes} incomingLabel="游戏源码当前值" onChoice={(path,value) => setExtractChoices(old => ({...old,[path]:value}))} />
        <ExtractionChanges nodes={extracted.doc.nodes} added={extracted.added} updated={extracted.updated} />
      </Modal>}
      {!!drafts.length && !comparison && <Modal title="发现本地草稿" onClose={() => setDrafts([])} footer={<button className="btn" onClick={() => setDrafts([])}>暂不恢复（保留草稿）</button>}>
        <p>以下修改尚未确认保存。恢复前会与服务器版本比较，保留其他窗口的新内容。</p>
        <ul className="cv-pending">{drafts.map(d => <li key={d.writer}>
          <strong>{new Date(d.updatedAt).toLocaleString()} · {d.doc.nodes.length} 个节点</strong>
          <button className="btn" onClick={() => { setMergeChoices({}); setComparison({ base: d.base, remote: fullDoc(), revision: saver.revision, draft: d }) }}>比较并恢复</button>
        </li>)}</ul>
      </Modal>}
      {comparison && merged && <Modal title={comparison.draft ? '恢复草稿 · 比较修改' : '其他窗口修改 · 比较并合并'} onClose={() => { if (!merging) setComparison(null) }} footer={<>
        <button className="btn" onClick={exportDraft}>导出当前草稿</button>
        <button className="btn primary" disabled={merging || merged.conflicts.some(c => !mergeChoices[c.path])} onClick={() => void acceptMerge()}>{merging ? '合并保存中…' : '合并并保存'}</button>
      </>}>
        <p>互不冲突的字段会自动合并。同一字段的冲突需要逐项选择。</p>
        <ConflictFields conflicts={merged.conflicts} choices={mergeChoices} nodes={[...(comparison.draft?.doc.nodes ?? doc.nodes), ...comparison.base.nodes]} incomingLabel="服务器版本" onChoice={(path, value) => setMergeChoices(c => ({ ...c, [path]: value }))} />
        <details><summary>查看完整差异（本地 / 服务器）</summary>
          <div className="cv-compare"><pre>{JSON.stringify(comparison.draft?.doc ?? fullDoc(), null, 2)}</pre><pre>{JSON.stringify(comparison.remote, null, 2)}</pre></div>
        </details>
      </Modal>}
      {syncing && <SyncDialog project={project} pending={pending} busy={busy === 'sync'} onCompile={compileSaved} onClose={() => setSyncing(false)} onSync={sync} />}
      {conversationOpen && <Suspense fallback={<div className="cv-loading" role="status">正在打开项目对话…</div>}>
        <CanvasConversationDrawer project={project} subscribe={subscribe} initialRunId={conversationRunId}
          chatFocused={conversationFocused} onChatFocusChange={setConversationFocused} onChatSelected={onChatSelected}
          onOpenRun={openConversationRun} onOpenTab={openConversationTab}
          onConfigure={section => { setConversationOpen(false); onConfigure(section) }} onClose={() => setConversationOpen(false)} />
      </Suspense>}
    </div>
    </CanvasMediaContext.Provider>
  )
}

const EXTRACT_TYPES = [
  ['entity', '角色与道具'], ['level', '场景与关卡'], ['params', '玩法数值'], ['rule', '规则与任务'], ['game', '游戏概况'],
] as const

function ExtractionChanges({ nodes, added, updated }: { nodes: CanvasNode[]; added: string[]; updated: string[] }) {
  const newIds = new Set(added), changedIds = new Set(updated)
  const changes = nodes.filter(node => newIds.has(node.id) || changedIds.has(node.id))
  return <div className="cv-extract-changes">
    {EXTRACT_TYPES.map(([kind, label]) => {
      const group = changes.filter(node => node.type === kind)
      return group.length > 0 && <details key={kind}>
        <summary>{label} · {group.length}</summary>
        <ul>{group.map(node => {
          const file = node.source_key?.match(/^(?:json|code):([^:]+):/)?.[1]
            ?? (hasItems(node) ? node.data.items.find(item => item.binding)?.binding?.file : undefined)
          return <li key={node.id}>
            <span>{node.name}{file && <small>{file}</small>}</span>
            <small>{newIds.has(node.id) ? '新增' : '更新'}</small>
          </li>
        })}</ul>
      </details>
    })}
  </div>
}

function SaveBadge({ state }: { state: SaveState }) {
  const label = { saved: '已保存', pending: '未保存', saving: '保存中', error: '保存失败', conflict: '已停止保存' }[state]
  return <span className={`cv-save cv-save-${state}`} role="status">{state === 'saving' ? <LoaderCircle size={12} className="spin" /> : state === 'saved' ? <Check size={12} /> : <i />}{label}</span>
}

function ConflictFields({ conflicts, choices, onChoice, incomingLabel, nodes }: { conflicts: MergeConflict[]; choices: MergeChoices; onChoice: (path: string, value: 'local' | 'incoming') => void; incomingLabel: string; nodes: CanvasNode[] }) {
  const show = (value: unknown) => value === undefined ? '（已删除）' : typeof value === 'string' ? value : JSON.stringify(value)
  const label = (path: string) => {
    const parts = path.split('.').filter(p => !['nodes', 'data', 'items'].includes(p))
    const node = nodes.find(n => n.id === parts[0])
    const names: Record<string, string> = { name: '名称', when: '触发条件', then: '结果', enabled: '启用状态', summary: '核心玩法', goal: '胜负条件', description: '说明', value: '数值', min: '最小值', max: '最大值', label: '显示名称', binding: '源码关联', x: '横向位置', y: '纵向位置', viewport: '视图', removed: '待删除节点', exec: '执行配置', synced: '已生效内容' }
    if (node) {
      names[node.id] = node.name
      if (hasItems(node)) for (const item of node.data.items) names[item.id] = item.label
    }
    return parts.map(p => names[p] ?? p).join(' / ')
  }
  return <div className="cv-merge-fields">{conflicts.length ? <p role="alert">有 {conflicts.length} 处冲突，请选择要保留的内容。</p> : <p>没有字段冲突，可直接合并。</p>}
    {conflicts.map(c => <fieldset key={c.path}><legend>{label(c.path)}</legend>
      <small>修改前：{show(c.base)}</small>
      <label><input type="radio" name={c.path} checked={choices[c.path] === 'local'} onChange={() => onChoice(c.path, 'local')} /><span>保留本地：<code>{show(c.local)}</code></span></label>
      <label><input type="radio" name={c.path} checked={choices[c.path] === 'incoming'} onChange={() => onChoice(c.path, 'incoming')} /><span>{incomingLabel}：<code>{show(c.incoming)}</code></span></label>
    </fieldset>)}
  </div>
}

function ProposalView({ proposal, conflicts, choices, onChoice, onAccept, onDiscard, selected, onToggle, busy }: {
  proposal: CanvasProposal & { base: Record<string, CanvasNode> }; conflicts: MergeConflict[]; choices: MergeChoices
  onChoice: (path: string, value: 'local' | 'incoming') => void; onAccept: () => void; onDiscard: () => void
  selected: Set<string>; onToggle: (key: string) => void; busy: boolean
}) {
  return (
    <div className="cv-proposal">
      <p className="cv-side-lead"><Sparkles size={14} />AI 建议</p>
      {proposal.summary && <p className="cv-proposal-summary">{proposal.summary}</p>}
      <p className="cv-hint">涉及 {proposal.changes.length} 个已有节点、{proposal.new_nodes.length} 个新节点。勾选后只采纳所选建议，其余保留。</p>
      {proposal.usage && <p className="cv-hint">
        模型 {proposal.usage.model || '默认'} · {((proposal.usage.prompt_tokens ?? 0) + (proposal.usage.completion_tokens ?? 0))} tokens · {(proposal.usage.elapsed_ms / 1000).toFixed(1)} 秒
      </p>}
      <ul className="cv-pending">
        {proposal.changes.map(c => {
          const base = proposal.base[c.id]
          if (!base) return null
          const diffs = diffData(base.data, c.data)
          return <li key={c.id}><label className="cv-check"><input type="checkbox" aria-label={`采纳${base.name}`} disabled={busy} checked={selected.has(c.id)} onChange={() => onToggle(c.id)} /><strong>{c.name !== base.name ? `${base.name} → ${c.name}` : base.name}</strong></label>
            {diffs.length ? <ul className="cv-diff">{diffs.map((d, i) => <DiffLine key={i} d={d} />)}</ul> : <p className="cv-hint">只调整了显示信息</p>}</li>
        })}
        {proposal.new_nodes.map((n, i) => <li key={'n' + i}><label className="cv-check"><input type="checkbox" aria-label={`采纳新节点${n.name}`} disabled={busy} checked={selected.has(`new:${i}`)} onChange={() => onToggle(`new:${i}`)} /><strong>新增{NODE_SPECS[n.type].label}「{n.name}」</strong></label>
          <p className="cv-hint">{nodeSummary({ ...createNode(n.type, 0, 0, n.name, n.data) }).replace(/^\[[^\]]+\] [^：]+：/, '')}</p></li>)}
      </ul>
      {!!conflicts.length && <ConflictFields conflicts={conflicts} choices={choices} onChoice={onChoice} nodes={Object.values(proposal.base)} incomingLabel="采用 AI 建议" />}
      <div className="cv-proposal-actions">
        <button className="btn" disabled={busy} onClick={onDiscard}>放弃剩余建议</button>
        <button className="btn primary" disabled={busy || !selected.size || conflicts.some(c => !choices[c.path])} onClick={onAccept}><Check size={15} />采纳到画布（{selected.size}）</button>
      </div>
    </div>
  )
}
