import { useStore } from 'zustand'
import { COMPACT_KEY, MINIMAP_KEY, createCanvasDocumentStore, createCanvasViewStore } from './canvas-stores'
import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import type { CSSProperties, DragEvent as ReactDragEvent } from 'react'
import {
  AlertCircle, BookOpen, ChartNoAxesCombined, Check, ChevronsDownUp, ChevronsUpDown, CircleHelp,
  ClipboardPaste, Copy, CopyPlus, Download, Gamepad2, GitBranchPlus, Hand, ListChecks, ArrowUpRight,
  ChevronDown, Layers, Link2, LoaderCircle, Map as MapIcon, Maximize, Minus, MonitorPlay, MousePointer2,
  Network, PanelRight, Plus, Redo2, RefreshCw, Scan, Send, SlidersHorizontal, Sparkles,
  SquareDashedMousePointer, StickyNote, Trash2, Undo2, Upload, Wand2, Workflow, X,
} from 'lucide-react'
import { api, errMsg } from '../../api'
import {
  BUTTON_STEP, CREATION_TYPES, NODE_SPECS, connectionError, connectionNodeTypes, createNode,
  isGenerationNode, edgePath, gridStep, inputAnchor, intersects, newId, nodeSummary, outputAnchor,
  restoreTuningValues, screenToWorld, starterGraph, unionRects,
} from '../../canvas'
import type { Rect } from '../../canvas'
import { same, type MergeChoices } from '../../canvas-reliability'
import { mergeExtraction, viewportNodes } from '../../canvas-workbench'
import { buildExpertCursors } from '../../canvas-blueprint'
import {
  edgeInView, referenceEdges, relatedPath, routedPath, storyEdges, type GraphView, type PathDirection,
} from '../../canvas-graph'
import DesignWorkspace, { type DesignPage } from './DesignWorkspace'
import { dialogueTemplate } from '../../canvas-dialogue'
import CanvasInspector from './CanvasInspector'
import CanvasLibrary from './CanvasLibrary'
import CanvasAddMenu from './CanvasAddMenu'
import CanvasDiagnostics from './CanvasDiagnostics'
import { useCanvasExecution } from './useCanvasExecution'
import type { Subscribe } from '../../events'
import { dependencyIsRunning } from '../../canvas-diagnostics'
import type {
  CanvasDoc, CanvasEdge, CanvasExtract, CanvasModelPolicy, CanvasNode, CanvasNodeType, CapabilitySettings,
  Project, ProjectChatSelection,
} from '../../types'
import { useToast, type Tab } from '../../ui'
import Modal from '../shared/Modal'
import { AlignGrid, FloatingMenu, MenuItems, Minimap, SelectionToolbar, ZoomMenu } from './CanvasMenus'
import type { MenuEntry } from './CanvasMenus'
import { NODE_GROUPS, NODE_ICONS, NodeCard, type CanvasNodeActions } from './CanvasNodes'
import { PreviewFullView, PreviewPane } from './CanvasPreview'
import type { PreviewContext } from './CanvasPreview'
import type { SourceLocation } from './RuntimeEntityTrace'
import './canvas.css'
import './canvas-creation.css'
import { creationGraph, mediaNodeForAsset } from '../../canvas-generation'
import { CanvasMediaContext, CanvasMediaLoadStatus, useCanvasMedia } from './useCanvasMedia'
import SyncDialog, { DiffLine, PendingList } from './CanvasSyncDialog'
import CanvasWorkflowControls from './CanvasWorkflowControls'
import ModelWorkbench from '../models/ModelWorkbench'
import GodotModelSlots from './GodotModelSlots'
import { ConflictFields, ExtractionChanges, ProposalView, SaveBadge } from './CanvasChanges'
import { useCanvasEdits } from './useCanvasEdits'
import { useCanvasPanels } from './useCanvasPanels'
import type { CanvasNotice } from './canvas-stores'
import { useCanvasScope } from './useCanvasScope'
import { useCanvasViewport, DETAIL_ZOOM } from './useCanvasViewport'
import { useCanvasHistory } from './useCanvasHistory'
import { useCanvasDelivery } from './useCanvasDelivery'
import { useCanvasCommands } from './useCanvasCommands'
import { useCanvasInput, useCanvasTools, editable } from './useCanvasInput'
import { useCanvasAssistant } from './useCanvasAssistant'

const BlockoutWorkbench = lazy(() => import('./BlockoutWorkbench'))
const EffectWorkbench = lazy(() => import('../effects/EffectWorkbench'))
const PageWorkbench = lazy(() => import('./PageWorkbench'))
const CanvasPlaytestNode = lazy(() => import('./CanvasPlaytestNode'))
const CanvasConversationDrawer = lazy(() => import('./CanvasConversationDrawer'))

const MIME = 'application/x-ruojing-node'
const SELECTION_PADDING = 20
const starterDescriptions: Partial<Record<CanvasNodeType, string>> = {
  image: '生成图像或导入参考图', text: '编写脚本与提示词', video: '从文字或首帧生成视频',
  model3d: '从文字或图片生成模型', audio: '制作配音、音效或音乐', effect: '编辑图层与动画',
}

const canvasStarters = [
  { icon: Gamepad2, label: '构思核心玩法', message: '帮我构思一个两分钟能玩完的小游戏，先列出目标、操作和胜负条件。' },
  { icon: Workflow, label: '规划素材工作流', message: '根据项目的玩法，列出需要的素材和制作顺序，说明画布节点应该如何连接。' },
  { icon: ListChecks, label: '检查游戏规则', message: '检查当前项目的玩法规则，找出缺失的条件和可能让玩家卡住的地方。' },
]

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

export default function CanvasEditor({ project, initial, revision, initialNode, initialRunId, subscribe, onChatSelected,
  onOpenProject, onOpenConversation, onConfigure, onOpenSource }: EditorProps) {
  const arrowId = useId()
  const [showModelSlots, setShowModelSlots] = useState(false)
  const toast = useToast()
  const [documentStore] = useState(() => createCanvasDocumentStore(initial))
  const [viewStore] = useState(() => createCanvasViewStore(localStorage))
  const documentState = useStore(documentStore)
  const view = useStore(viewStore)
  const { doc, viewport, selection, selectedEdge, setViewport, setSelection, setSelectedEdge } = documentState
  const { focusMode, sideVisibility, panel, libraryOpen, mobileLibrary, minimap, compact, query, filter, edgeKind,
    graphView, pathDirection, scope, setFocusMode, toggleFocusMode, openPanel, setPanel, setSideVisibility, setLibraryOpen,
    setMobileLibrary, setMinimap, setCompact, setQuery, setFilter, setEdgeKind, setGraphView, setPathDirection, setScope } = view
  const [help, setHelp] = useState(false)
  const {
    editorRef, stage, side, mobileCommands, compactCommands, canvasCollapsed, setCanvasCollapsed,
    leftW, sideW, resizing, wide, leftDragFade, snapFullscreenHint, startResize, resizeKey, startLeftResize,
    leftResizeKey, resetLeftWidth, resetSideWidth, toggleSideWidth,
  } = useCanvasPanels(setFocusMode)
  const [chatOpen, setChatOpen] = useState(true)
  const [mobileChatOpen, setMobileChatOpen] = useState(false)
  const [conversationOpen, setConversationOpen] = useState(!!initialRunId)
  const [conversationFocused, setConversationFocused] = useState(false)
  const [conversationRunId, setConversationRunId] = useState(initialRunId)
  const [leftPane, setLeftPane] = useState<'assistant' | 'library'>('assistant')
  useEffect(() => {
    if (!initialRunId) return
    setConversationRunId(initialRunId)
    setConversationOpen(true)
  }, [initialRunId])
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
  const [design, setDesign] = useState<{ page: DesignPage; id?: string } | null>(null)
  const [stageOpen, setStageOpen] = useState(false)
  const [workbenchId, setWorkbenchId] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const mediaInput = useRef<HTMLInputElement>(null)
  const [extraction, setExtraction] = useState<CanvasExtract | null>(null)
  const [production, setProduction] = useState<CanvasExtract | null>(null)
  const [readingProduction, setReadingProduction] = useState(false)
  const [extractChoices, setExtractChoices] = useState<MergeChoices>({})
  const [cleanDependencies, setCleanDependencies] = useState(true)
  const [nodeRun, setNodeRun] = useState<Record<string, string>>({})

  const [notice, setNotice] = useState<CanvasNotice>(null)
  const tools = useCanvasTools()
  const { tool, setTool, menu, setMenu, ctx, setCtx, zoomOpen, setZoomOpen, clipboard, isDragging } = tools
  const graph = useCanvasScope(documentState, view, nodeRun)
  const { docRef, viewRef, selRef, interactionNodes, selectedInScope, matchingNodes, selectedNodes, aiNodes, collapsedGroups,
    groupedNodes, expandedGroups, representatives, selectedCards, activeGroup } = graph
  const geometry = useCanvasViewport({ stage, documentStore, viewStore, doc, interactionNodes })
  const { stageSize, sizes, rectOf, stageRect, local, measure, fit, zoomBy, zoomTo } = geometry
  const edits = useCanvasEdits(project.id, doc)
  const { editSourcesRef, updateEditSources, pending, pendingTotal, activeEditSources, sourceCounts, dirtyOf } = edits
  const changes = useCanvasHistory({
    pid: project.id, initial, revision, document: documentState, graph, edits,
    lastFit: geometry.lastFit, isDragging, setNotice,
  })
  const { saver, save, saveError, draftError, drafts, setDrafts, comparison, setComparison, mergeChoices,
    setMergeChoices, merging, merged, flushSave, compileSaved, compareRemote, exportDraft, acceptMerge,
    canUndo, canRedo, undo, redo, clearHistory, fullDoc, setDoc, mutate, updateNode, editNode } = changes
  const delivery = useCanvasDelivery({
    project, initialRunId, conversationRunId, setConversationRunId, setConversationOpen, onOpenConversation,
    onOpenProject, setPanel, changes, editSourcesRef, docRef, setNodeRun, setNotice,
  })
  const { busy, setBusy, syncing, setSyncing, sync, quickApply, lastTuningSync, setLastTuningSync, tracked,
    runSnapshots, retryNodes, makeGame, watch, fixFromPreview, restoreCanvasVersion,
    openProjectConversation, openConversationRun, openConversationTab } = delivery
  const media = useCanvasMedia({ pid: project.id, doc: { version: 1, ...doc, viewport }, getDoc: fullDoc, set: updateNode, flush: flushSave, openWorkbench: setWorkbenchId, openTasks: openConversationRun })
  const commands = useCanvasCommands({
    project, document: documentState, view, graph, geometry, changes, media, closeMenu: () => setMenu(null),
  })
  const { removeNodes, removeSelection, copySelection, paste, enterGroup, insertSubgraph, rootViewport, organizeAll,
    organizeSelection, align, groupSelection, createSelectionGroup, collapseSelection,
    templateStore, assetName, setAssetName, saveSelectionAsset, downloadSelection, downloadingSelection,
    addNode, addAtCenter, addFrame, insertRule, importOffice } = commands
  const { onPointerDown, onContextMenu, onDoubleClick, guides, pendingLink, linkTarget, marquee, spaceDown } =
    useCanvasInput({ project, document: documentState, view, graph, geometry, changes, commands, tools, stage,
      compactCommands, mobileCommands, stageOpen, setStageOpen, setChatOpen, setMobileChatOpen })
  const {
    instruction, setAssistantInstruction, setInstructionTargets, setInstructionTargetsLocked, promptNodes,
    projectReply, aiFailures, assistProgress, processTrail, modelPolicy, setModelPolicy, sendFollowup, askAI,
    runDirect, preview, proposal, setProposal, proposalSelection, setProposalSelection, acceptProposal,
    proposalChoices, setProposalChoices, proposalConflicts, proposed,
  } = useCanvasAssistant({
    project, document: documentState, changes, delivery, docRef, instructionRef, rectOf, updateEditSources, setNotice,
  })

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
  useEffect(() => { localStorage.setItem(MINIMAP_KEY, minimap ? 'on' : 'off') }, [minimap])
  useEffect(() => { localStorage.setItem(COMPACT_KEY, compact ? 'on' : 'off') }, [compact])

  // 首次打开：把已有内容放进视野。
  useEffect(() => { if (doc.nodes.length && !initial.viewport?.zoom) requestAnimationFrame(() => fit()) }, [])

  // 读取游戏 / 模板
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

  // 项目问答与节点修改建议
  function assistDesignNode(id: string) {
    setDesign(null)
    locateNode(id, undefined, false)
    attachNodeToAssistant(id)
  }
  // 视图
  const byId = useMemo(() => new Map(doc.nodes.map(n => [n.id, n])), [doc.nodes])
  const targets = useMemo(() => new Set(doc.edges.filter(e => (e.kind ?? 'influence') === edgeKind).map(e => e.to)), [doc.edges, edgeKind])
  const sources = useMemo(() => new Set(doc.edges.filter(e => (e.kind ?? 'influence') === edgeKind).map(e => e.from)), [doc.edges, edgeKind])
  const minor = gridStep(24, viewport.zoom, 16), major = gridStep(120, viewport.zoom, 80)
  const menuTypes = menu?.from ? connectionNodeTypes(doc.nodes, doc.edges, menu.from, edgeKind) : null
  const connectionErrors = useMemo(() => new Map(pendingLink ? doc.nodes.map(n => [n.id, connectionError(doc.nodes, doc.edges, pendingLink.from, n.id, edgeKind)]) : []), [pendingLink?.from, doc.nodes, doc.edges, edgeKind])
  const currentRuns = Object.values(runSnapshots).filter(run => tracked.has(run.id) || doc.nodes.some(n => n.evidence?.run_id === run.id))
  const executionDetails = useCanvasExecution(project.id, doc.nodes, currentRuns, `${watch.version}:${watch.pending}:${watch.running}`, !!pendingTotal || watch.pending || !!watch.running,
    new Map([...tracked].flatMap(([runId, record]) => record.ids.map(id => [id, runId] as const))))
  const questLinks = useMemo(() => storyEdges(doc.nodes), [doc.nodes])
  const related = useMemo(() => relatedPath([...doc.edges, ...referenceEdges(doc.nodes), ...questLinks], proposal ? new Set(proposal.changes.filter(c => proposalSelection.has(c.id)).map(c => c.id)) : selection, proposal ? 'both' : pathDirection, graphView), [doc.edges, doc.nodes, proposal, proposalSelection, selection, pathDirection, graphView, questLinks])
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
    && save !== 'conflict' && !proposal && !isDragging()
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
  // 试玩工程台：与画布共用文档、撤销栈与运行监听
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
      clearHistory()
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
  // 右键菜单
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
          tabIndex={0} title="拖动调整分屏宽度；往左拖到底可全屏画布" onPointerDown={startLeftResize} onDoubleClick={resetLeftWidth} onKeyDown={leftResizeKey} />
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
          tabIndex={0} title="拖动调整宽度，双击恢复默认" onPointerDown={startResize} onDoubleClick={resetSideWidth} onKeyDown={resizeKey} />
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
              onWide={toggleSideWidth} onSync={() => setSyncing(true)} onFix={fixFromPreview}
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
