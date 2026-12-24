import { useStore } from 'zustand'
import { createTeamHistory, createTeamOptions, setTeamField } from './team-stores'
import { useCallback, useEffect, useMemo, useRef, useState, type SetStateAction } from 'react'
import {
  AlertCircle,
  Bot,
  ArrowRight,
  ArrowUp,
  Check,
  CheckCheck,
  ClipboardCheck,
  Code2,
  CornerDownLeft,
  Gamepad2,
  History,
  Layers,
  Lightbulb,
  ListChecks,
  LoaderCircle,
  Pause,
  PenLine,
  Settings2,
  Sparkles,
  Square,
  Target,
  Users,
  Workflow,
  X,
} from 'lucide-react'
import { API_BASE, api, errMsg } from '../../api'
import { CapabilityPreflight, useCreationPreflight } from '../shared/CapabilityPreflight'
import type { CapabilitySettings } from '../../types'
import { blankChatDraft, draftKey, isChatDraft } from '../../drafts'
import { useDraft } from '../../useDraft'
import { formatCosts } from '../../costs'
import { localIntent } from '../../intent'
import { useEvents, type Subscribe } from '../../events'
import { reduceRun, RUN_STATUS_LABEL } from '../../feed'
import { mergeRunSummaries, RunActivityHistory, RunHistoryPages } from '../../run-history'
import type { ConversationList, ProjectChatSelection, RunSummary } from '../../types'
import { roleName, useMeta } from '../../meta'
import { AGENT_STEPS, progressOf, STEPS, taskProgress } from '../../progress'
import { ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES, type Project, type Run, type RuoEvent, type WorkflowMode } from '../../types'
import { PRODUCTION_ROUTE_LABELS, productionRouteIssue } from '../../production-route'
import ProductionRouteSelect from '../home/ProductionRouteSelect'
import CreationCapabilities, { CreationModeSelect } from '../home/CreationCapabilities'
import WorkflowSteps from './WorkflowSteps'
import { engineerFor, fmtRelative, type Tab } from '../../ui'
import TaskBoard from './TaskBoard'
import RunGraph from './RunGraph'
import ActivityFeed from './ActivityFeed'
import Markdown from '../shared/Markdown'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import Modal from '../shared/Modal'
import RunReplayPlayer from './RunReplayPlayer'
import RunContextDetails from '../settings/RunContextDetails'
import { useChatSkill } from './useChatSkill'
import { skillRoster } from '../../skill-inputs'
import { useComputerUseCommand } from './useComputerUseCommand'
import { useExpertMenu } from './ExpertMenu'
import ComposerPlusMenu from './ComposerPlusMenu'
import { assetAttachment, useAttachments } from './ComposerAttachments'
import QualitySelector from '../home/QualitySelector'
import { qualityLabel } from '../../production-quality'
import CreationStageSelect from '../home/CreationStageSelect'
import { ValidationBriefFields, ValidationBriefSummary } from '../home/ValidationBriefEditor'
import { briefError, emptyBrief, normalizeBrief, STAGE_LABELS } from '../../iteration'
import type { IterationDraft, ValidationBrief } from '../../types'
import SteeringComposer, { SteeringHistory } from './SteeringComposer'
import AcceptanceDetails from './AcceptanceDetails'
import PermissionAudit from './PermissionAudit'
import { useKnowledgeToggle } from './KnowledgeToggle'
import PlanReviewCard, { TuningProgress, useRunModeMenu } from './PlanReviewCard'
import CreationSelect from '../home/CreationSelect'
import AgentRuntimeSelect from './AgentRuntimeSelect'
import { runtimeBudgetIssue, runtimeForMode } from '../../agent-runtimes'
import type { CallResolution, StageDecision } from '../../types'
import RunEfficiency from './RunEfficiency'
import RunChampion from './RunChampion'
import HandoffReviews from './HandoffReviews'
import DecisionTrace from './DecisionTrace'
import CollaborationTimeline from '../project/CollaborationTimeline'
import ComposerPermissions, { useComposerPermission } from './ComposerPermissions'
import { useVoiceInput } from './useVoiceInput'
import ConversationBar, { type ChatWorkspace } from './ConversationBar'
import ChatInspector from './ChatInspector'
import { EarlierTurns, ProjectContext, TuningOutcome } from './ChatTurns'
import ConversationSearch from './ConversationSearch'
import StageReviewCard from './StageReviewCard'
import McpAppCard from './McpAppCard'
import { isStageGate, parseStageSpec } from '../../stage-review'
import './request-composer.css'

type Props = {
  workspace?: ChatWorkspace
  project: Project
  subscribe: Subscribe
  onChatSelected: (chat: ProjectChatSelection) => void
  chatFocused: boolean
  onChatFocusChange: (focused: boolean) => void
  initialRunId?: string
  onOpenRun: (runId?: string) => void
  onOpenTab: (tab: Tab) => void
  onConfigure: (section: CapabilitySettings) => void
  /** 来自试玩页等处的待发送文字（例如运行错误修复请求），放入合适的输入框后清除。 */
  draft?: string
  iterationDraft?: IterationDraft | null
  onDraftConsumed?: () => void
}

function parseAskUser(argumentsText: string): { question: string; options: string[] } | null {
  try {
    const value: unknown = JSON.parse(argumentsText)
    if (!value || typeof value !== 'object') return null
    const data = value as { question?: unknown; options?: unknown }
    if (typeof data.question !== 'string' || !data.question.trim()) return null
    return {
      question: data.question,
      options: Array.isArray(data.options) ? data.options.filter((item): item is string => typeof item === 'string') : [],
    }
  } catch {
    return null
  }
}

const RUN_TONE: Record<string, string> = {
  queued: 'busy',
  planning: 'busy',
  awaiting_approval: 'warn',
  running: 'busy',
  completed: 'good',
  incomplete: 'warn',
  failed: 'bad',
  cancelled: 'warn',
  interrupted: 'warn',
}

function defaultRun(list: RunSummary[]) {
  const predecessors = new Set(list.filter(item => item.status === 'queued').map(item => item.queue_after_run_id))
  return list.find(item => item.status !== 'queued' && predecessors.has(item.id)) ?? list[0]
}

export default function TeamPanel({ workspace, project, subscribe, onChatSelected, chatFocused, onChatFocusChange, initialRunId, onOpenRun, onOpenTab, onConfigure, draft, iterationDraft, onDraftConsumed }: Props) {
  const { roles, blender, settings, promptForModel } = useMeta()
  const fusion = settings?.llm.team_fusion
  const input = useRef<HTMLTextAreaElement>(null)
  const recoveryPanel = useRef<HTMLDivElement>(null)

  const [optionsStore] = useState(() => createTeamOptions(project))
  const [historyStore] = useState(createTeamHistory)
  const [harnessActions, setHarnessActions] = useState<HTMLDivElement | null>(null)
  const { mode: preferredMode, selectedRuntime, expertRoles, generation, creationSettingsOpen, quality, creationStage,
    validationBrief, role: preferredRole, teamId, workflow: preferredWorkflow, workflowSteps, productionRoute: preferredRoute } = useStore(optionsStore)
  const { conversations, conversationId, conversationBusy, conversationRevision, runs, nextCursor, listLoading,
    hasActiveRuns, runId, run, detailLoading, feed, olderLoading, olderError, taskFilter, side, runsLoaded } = useStore(historyStore)

  // Composer
  const composerDraft = useDraft(conversationId ? draftKey(API_BASE || window.location.origin, project.id, 'chat', conversationId) : null,
    blankChatDraft, isChatDraft)
  const prompt = composerDraft.value.prompt
  const setPrompt = useCallback((next: SetStateAction<string>) => composerDraft.setValue(previous => ({ ...previous,
    prompt: typeof next === 'function' ? next(previous.prompt) : next })), [composerDraft.setValue])
  const permission = useComposerPermission()
  const [submitting, setSubmitting] = useState(false)
  const computerUse = useComputerUseCommand(prompt, setPrompt, input, { permissionMode: permission.mode,
    runtime: selectedRuntime, disabled: submitting || conversationBusy || !conversationId || !composerDraft.ready,
    onConfigure: () => onConfigure('extensions') })
  const tuningReview = composerDraft.value.tuningReview
  const mode = computerUse.active ? computerUse.isBlender ? 'expert' : 'agent' : tuningReview ? 'team' : preferredMode
  const role = computerUse.active ? computerUse.isBlender ? 'modeler' : '' : preferredRole
  const workflow = computerUse.active ? 'auto' : preferredWorkflow
  const productionRoute = computerUse.active ? computerUse.isBlender ? 'blender' : 'auto' : preferredRoute
  const runtime = runtimeForMode(selectedRuntime, mode)
  const optionsTouched = useRef(false)
  const runtimeTouched = useRef(false)
  const [briefDraft, setBriefDraft] = useState<ValidationBrief | null>(null)
  const draftIssue = briefError(briefDraft)
  const validationError = briefError(validationBrief)
  const runtimeIssue = runtimeBudgetIssue(runtime, settings?.agent.max_run_tokens, validationBrief?.max_tokens)
  const routeTouched = useRef(false)
  const routeIssue = computerUse.active && !computerUse.isBlender ? '' : productionRouteIssue(productionRoute, mode, role)
    || (workflow === 'custom' && !workflowSteps.length ? '请在制作设置中至少选择一个制作步骤。' : '')
    || (runtime === 'native' && (mode === 'team' || mode === 'auto') && fusion?.enabled && !teamId && expertRoles !== null && !expertRoles.includes('qa')
      ? '混合模式需要勾选 QA，由领导模型完成验收。' : '')
    || ((mode === 'team' || mode === 'auto') && !teamId && expertRoles !== null
      ? !expertRoles.length ? '请至少选择一位专家。' : productionRoute === 'blender' && !expertRoles.includes('modeler') ? 'Blender 制作需要勾选 3D 建模师。' : '' : '')
  const [cancelling, setCancelling] = useState(false)
  const [pausing, setPausing] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [resolutions, setResolutions] = useState<CallResolution[]>([])
  const [budgetTotal, setBudgetTotal] = useState('')
  const [stageTotals, setStageTotals] = useState<Record<string, string>>({})
  const [replayRunId, setReplayRunId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [steerDraft, setSteerDraft] = useState('')
  const [queueFor, setQueueFor] = useState<string | null>(null)
  const [steeringBusy, setSteeringBusy] = useState(false)

  const conversationRef = useRef<string | null>(null)
  const defaultConversationRef = useRef<string | null>(null)
  const conversationSelection = useRef(0)
  const conversationListRequest = useRef(0)
  const requestedRun = useRef<string | null>(null)
  const feedbackId = composerDraft.value.feedbackId
  const setFeedbackId = (value: string | undefined) => composerDraft.setValue(previous => ({ ...previous, feedbackId: value }))

  // Runs
  const pages = useMemo(() => new RunHistoryPages(cursor => api.runsPage(project.id, cursor, 30, conversationId)), [project.id, conversationId])
  const listRequest = useRef(0)
  const olderRequest = useRef<RunActivityHistory | null>(null)
  const selectedCard = useRef<HTMLElement>(null)
  const dialogue = useRef<HTMLDivElement>(null)
  const taskArea = useRef<HTMLDivElement>(null)
  const taskDetails = useRef<HTMLDetailsElement>(null)
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [contextOpen, setContextOpen] = useState(false)
  const closeDetails = useCallback(() => setDetailsOpen(false), [])
  const searchArea = useRef<HTMLDivElement>(null)
  const showExpertRoster = (run?.mode ?? mode) !== 'agent'

  const runIdRef = useRef<string | null>(null)
  const loadingRef = useRef(false)
  const bufferRef = useRef<RuoEvent[]>([])
  const activity = useRef(new RunActivityHistory())
  const runRef = useRef<Run | null>(null)
  const selectionVersion = useRef(0)
  runRef.current = run
  const active = !!run && ACTIVE_RUN_STATUSES.includes(run.status)
  const awaiting = run?.status === 'awaiting_approval' && !!run.plan_proposal
  const canQueue = !!run && (active || run.status === 'interrupted')
  const queueMode = !!run && queueFor === run.id
  const steeringMode = active && !awaiting && !queueMode && run?.purpose !== 'verification' && !run?.tuning_review && !run?.tuning_contract
  const followUps = run ? runs.filter(item => item.queue_after_run_id === run.id) : []

  useEffect(() => {
    if (computerUse.active) return
    const current = roles.find(expert => expert.id === role)
    if (current?.engines?.length && !current.engines.includes(project.engine)) {
      setTeamField(optionsStore, 'role', engineerFor(project.engine))
    } else if (!role && roles.length) {
      const first = roles.find(expert => !expert.engines?.length || expert.engines.includes(project.engine))
      if (first) setTeamField(optionsStore, 'role', first.id)
    }
  }, [roles, role, project.engine, optionsStore, computerUse.active])
  const expertMenu = useExpertMenu({ engine: project.engine, mode, role, teamId, experts: roles, disabled: submitting || computerUse.active || !!tuningReview,
    onMode: value => { optionsTouched.current = true; setTeamField(optionsStore, 'mode', value); if (value === 'agent' || value === 'expert' && workflow === 'direct') setTeamField(optionsStore, 'workflow', 'auto') },
    onRole: value => setTeamField(optionsStore, 'role', value), onTeam: value => {
      optionsTouched.current = true
      setTeamField(optionsStore, 'teamId', value)
      if (value && workflow === 'direct') setTeamField(optionsStore, 'workflow', 'auto')
    } })
  const activeTeam = mode === 'team' ? teamId || undefined : undefined
  const selectedExperts = (mode === 'team' || mode === 'auto') && !activeTeam ? expertRoles ?? undefined : undefined
  const roster = skillRoster(roles, project.engine, { mode, role, route: productionRoute, selected: selectedExperts,
    team: activeTeam ? expertMenu.team : undefined })
  const chatSkill = useChatSkill(project.id, project.engine, activeTeam, roster, composerDraft.value.skill,
    skill => composerDraft.setValue(previous => ({ ...previous, skill })), submitting || !composerDraft.ready)
  const preflight = useCreationPreflight(!routeIssue && !chatSkill.issue && (chatSkill.skill || activeTeam)
    ? { engine: project.engine, project_id: project.id, mode, runtime, role: mode === 'expert' ? role : undefined,
        team_id: activeTeam, expert_roles: selectedExperts, skill_ids: chatSkill.skill_ids, generation_options: generation,
        production_route: productionRoute, workflow, workflow_steps: workflow === 'custom' ? workflowSteps : undefined }
    : undefined)
  const runMode = useRunModeMenu(mode === 'auto' || mode === 'team', submitting, !!tuningReview)
  const knowledge = useKnowledgeToggle(submitting)
  const attachments = useAttachments({ project, disabled: submitting || conversationBusy || !conversationId || !composerDraft.ready,
    effects: { dimension: project.dimension, context: prompt.trim() || project.description },
    items: composerDraft.value.attachments,
    onItemsChange: next => composerDraft.setValue(previous => ({ ...previous,
      attachments: typeof next === 'function' ? next(previous.attachments) : next })) })
  useEffect(() => {
    if (runtime === 'deepseek_harness' && permission.mode === 'ask') permission.change('auto')
  }, [runtime, permission.mode])
  const voice = useVoiceInput({ onChange: setPrompt, disabled: submitting || conversationBusy || !conversationId || !composerDraft.ready || steeringMode })

  const loadRuns = useCallback(async () => {
    if (!conversationId) return []
    const ticket = ++listRequest.current
    setTeamField(historyStore, 'listLoading', true)
    try {
      const [page, active] = await Promise.all([pages.load(true), api.activeRuns(project.id)])
      if (!page || ticket !== listRequest.current || conversationId !== conversationRef.current) return []
      const list = page.items
      historyStore.setState(current => ({
        hasActiveRuns: active.length > 0,
        runs: mergeRunSummaries(current.runs.filter(item => item.id === runIdRef.current), list),
        nextCursor: page.next_cursor,
      }))
      const previous = list.find(item => !item.computer_use)
      if (!routeTouched.current && previous?.production_route) setTeamField(optionsStore, 'productionRoute', previous.production_route)
      if (!optionsTouched.current && previous) {
        optionsStore.setState({
          mode: previous.requested_mode ?? previous.mode,
          expertRoles: previous.expert_roles ?? project.expert_roles ?? null,
          generation: previous.generation_options ?? project.generation_options ?? { image: false, model3d: false },
        })
      }
      if (!runtimeTouched.current && previous) setTeamField(optionsStore, 'selectedRuntime', previous.runtime ?? 'native')
      return list
    } catch (e) {
      if (ticket === listRequest.current) setError(errMsg(e))
      return []
    } finally {
      if (ticket === listRequest.current) setTeamField(historyStore, 'listLoading', false)
    }
  }, [project.id, pages, conversationId])

  const loadMore = async () => {
    if (listLoading) return
    const ticket = listRequest.current
    setTeamField(historyStore, 'listLoading', true)
    try {
      const page = await pages.load()
      if (page && ticket === listRequest.current) {
        setTeamField(historyStore, 'runs', current => mergeRunSummaries(current, page.items))
        setTeamField(historyStore, 'nextCursor', page.next_cursor)
      }
    } catch (e) { if (ticket === listRequest.current) setError(errMsg(e)) }
    finally { if (ticket === listRequest.current) setTeamField(historyStore, 'listLoading', false) }
  }

  const applyConversation = (list: ConversationList, cid: string, targetRun: string | null = null) => {
    pages.invalidate()
    listRequest.current++
    void selectRun(null)
    requestedRun.current = targetRun
    conversationRef.current = cid
    defaultConversationRef.current = list.default_id
    onChatSelected({ project_id: project.id, active_id: cid, default_id: list.default_id })
    historyStore.setState(current => ({
      runs: [], nextCursor: null, runsLoaded: false,
      conversations: { ...list, active_id: cid }, conversationId: cid, conversationRevision: current.conversationRevision + 1,
    }))
    setSteerDraft('')
  }

  const loadConversations = async () => {
    const ticket = ++conversationSelection.current
    conversationListRequest.current++
    setTeamField(historyStore, 'conversationBusy', true)
    setError(null)
    try {
      const [list, target] = await Promise.all([api.conversations(project.id), initialRunId ? api.run(initialRunId) : null])
      if (ticket !== conversationSelection.current) return
      if (target && target.project_id !== project.id) throw new Error('该运行记录不属于当前项目。')
      const cid = target ? target.conversation_id ?? list.default_id : list.active_id
      const selected = cid === list.active_id ? list : await api.activateConversation(project.id, cid)
      if (ticket === conversationSelection.current) {
        applyConversation(selected, cid, target?.id ?? null)
      }
    } catch (e) {
      if (ticket === conversationSelection.current) setError(errMsg(e))
    } finally {
      if (ticket === conversationSelection.current) setTeamField(historyStore, 'conversationBusy', false)
    }
  }

  const refreshConversations = async () => {
    const cid = conversationRef.current
    if (!cid) return
    const ticket = ++conversationListRequest.current
    try {
      const list = await api.conversations(project.id)
      if (ticket === conversationListRequest.current && cid === conversationRef.current) {
        setTeamField(historyStore, 'conversations', { ...list, active_id: cid })
      }
    } catch (e) {
      if (ticket === conversationListRequest.current) setError(errMsg(e))
    }
  }

  const changeConversation = async (cid?: string) => {
    if (conversationBusy || submitting || voice.active || steeringBusy || !conversationRef.current || cid === conversationRef.current) return
    if (attachments.items.length) {
      setError('请先发送或移除输入框中的附件，再切换聊天。')
      return
    }
    const ticket = ++conversationSelection.current
    conversationListRequest.current++
    setTeamField(historyStore, 'conversationBusy', true)
    setError(null)
    try {
      const list = cid ? await api.activateConversation(project.id, cid)
        : await api.createConversation(project.id, conversationRef.current)
      if (ticket === conversationSelection.current) {
        applyConversation(list, list.active_id)
        if (initialRunId) onOpenRun()
      }
    } catch (e) {
      if (ticket === conversationSelection.current) setError(errMsg(e))
    } finally {
      if (ticket === conversationSelection.current) setTeamField(historyStore, 'conversationBusy', false)
    }
  }

  useEffect(() => {
    if (initialRunId && initialRunId === runIdRef.current) return
    void loadConversations()
    return () => { conversationSelection.current++; conversationListRequest.current++ }
  }, [project.id, initialRunId])

  useEffect(() => {
    if (!conversationId) return
    let current = true
    loadRuns().then((list) => {
      if (!current) return
      const target = requestedRun.current
      requestedRun.current = null
      if (target) void selectRun(target)
      else if (!runIdRef.current && list.length) void selectRun(defaultRun(list).id)
      setTeamField(historyStore, 'runsLoaded', true)
    })
    return () => { current = false; pages.invalidate(); listRequest.current++; selectionVersion.current++ }
  }, [loadRuns, conversationRevision])

  const taskTitle = (id: string) => runRef.current?.tasks.find((t) => t.id === id)?.title ?? id

  // A status event can replace the initial list request before it finishes.
  useEffect(() => {
    if (runsLoaded && !runIdRef.current && !conversationBusy && runs.length) void selectRun(defaultRun(runs).id)
  }, [runsLoaded, runs, conversationBusy])

  const applyEvent = (ev: RuoEvent) => {
    if (!activity.current.append(ev, taskTitle)) return
    if (runRef.current) runRef.current = reduceRun(runRef.current, ev)
    setTeamField(historyStore, 'run', (r) => (r ? reduceRun(r, ev) : r))
    setTeamField(historyStore, 'feed', activity.current.items)
  }

  const selectRun = async (rid: string | null) => {
    const version = ++selectionVersion.current
    if (rid !== runIdRef.current) setQueueFor(null)
    runIdRef.current = rid
    historyStore.setState({ runId: rid, taskFilter: null, feed: [], run: null, detailLoading: !!rid, olderLoading: false, olderError: '' })
    setResolutions([])
    setBudgetTotal('')
    setStageTotals({})
    setError(null)
    runRef.current = null
    activity.current = new RunActivityHistory()
    olderRequest.current = null
    bufferRef.current = []
    loadingRef.current = false
    if (!rid) return
    loadingRef.current = true
    try {
      const r = await api.run(rid)
      if (runIdRef.current !== rid || version !== selectionVersion.current) return
      if ((r.conversation_id ?? defaultConversationRef.current) !== conversationRef.current) {
        throw new Error('该运行属于其他聊天，请先切换聊天。')
      }
      const { events = [], next_before_seq, ...rest } = { ...r, conversation_id: r.conversation_id ?? defaultConversationRef.current ?? undefined,
        conversation_sequence: r.conversation_sequence ?? 0 }
      runRef.current = { ...rest, events: undefined }
      activity.current.merge(events, next_before_seq ?? null, taskTitle)
      setTeamField(historyStore, 'run', runRef.current)
      setTeamField(historyStore, 'runs', current => mergeRunSummaries(current, [rest]))
      setTeamField(historyStore, 'feed', activity.current.items)
    } catch (e) {
      if (version === selectionVersion.current) setError(errMsg(e))
    } finally {
      if (runIdRef.current === rid && version === selectionVersion.current) {
        loadingRef.current = false
        setTeamField(historyStore, 'detailLoading', false)
        const buffered = bufferRef.current
        bufferRef.current = []
        buffered.forEach(applyEvent)
      }
    }
  }

  const loadOlderEvents = async (captureScroll: () => void) => {
    const history = activity.current
    const rid = runIdRef.current
    if (!rid || history.before === null || olderRequest.current === history) return
    olderRequest.current = history
    const wasReadingHistory = history.readingHistory
    history.readingHistory = true
    setTeamField(historyStore, 'olderLoading', true)
    setTeamField(historyStore, 'olderError', '')
    try {
      const page = await api.runEventsPage(rid, history.before)
      if (activity.current !== history) return
      captureScroll()
      history.merge(page.items, page.next_before_seq, taskTitle)
      setTeamField(historyStore, 'feed', history.items)
    } catch (failure) {
      if (activity.current === history) {
        history.readingHistory = wasReadingHistory
        setTeamField(historyStore, 'olderError', errMsg(failure))
      }
    }
    finally {
      if (olderRequest.current === history) { olderRequest.current = null; setTeamField(historyStore, 'olderLoading', false) }
    }
  }

  const refreshRunDetail = async (rid: string) => {
    try {
      const { events: _ignored, ...rest } = await api.run(rid)
      void _ignored
      if (runIdRef.current === rid) setTeamField(historyStore, 'run', (r) => (r ? { ...r, ...rest } : r))
      setTeamField(historyStore, 'runs', (rs) => rs.map((x) => (x.id === rid ? { ...x, ...rest } : x)))
    } catch {
      /* ignore */
    }
  }

  const revisionTimer = useRef<number | undefined>(undefined)
  const revisionRequest = useRef(0)
  const refreshPlanRevision = () => {
    const selected = historyStore.getState().run
    if (!selected?.tasks.some(task => task.execution_plan?.steps.some(step => step.evidence.length))) return
    const { id, tasks } = selected
    const request = ++revisionRequest.current
    const selection = selectionVersion.current
    window.clearTimeout(revisionTimer.current)
    revisionTimer.current = window.setTimeout(() => {
      void api.run(id).then(detail => {
        if (request !== revisionRequest.current || selection !== selectionVersion.current) return
        setTeamField(historyStore, 'run', current => {
          if (current?.id !== id || current.tasks.some((task, index) =>
            task.execution_plan?.version !== tasks[index]?.execution_plan?.version)) return current
          return { ...current, execution_plan_revision: detail.execution_plan_revision }
        })
      }).catch(() => undefined)
    }, 200)
  }

  useEffect(() => {
    window.addEventListener('focus', refreshPlanRevision)
    return () => {
      window.removeEventListener('focus', refreshPlanRevision)
      window.clearTimeout(revisionTimer.current)
      revisionRequest.current += 1
    }
  }, [historyStore])

  useEvents(subscribe, (ev) => {
    if (ev.type === 'connection.restored') {
      void refreshConversations()
      loadRuns().then((list) => {
        const selected = runIdRef.current ?? defaultRun(list)?.id
        if (selected) selectRun(selected)
      })
      return
    }
    if (ev.type === 'file.changed' || ev.type === 'file.updated' || ev.type === 'project.restored' || ev.type === 'project.version') {
      refreshPlanRevision()
    }
    if (!ev.run_id) return
    if (ev.type === 'run.status') {
      void loadRuns()
      void refreshConversations()
      if (runs.some((r) => r.id === ev.run_id)) {
        setTeamField(historyStore, 'runs', (rs) => rs.map((r) => (r.id === ev.run_id ? { ...r, status: ev.data.status ?? r.status } : r)))
      }
      if (TERMINAL_RUN_STATUSES.includes(ev.data.status)) refreshRunDetail(ev.run_id)
    }
    if (ev.run_id !== runIdRef.current) return
    if (loadingRef.current) bufferRef.current.push(ev)
    else applyEvent(ev)
  })

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault()
    const text = prompt.trim()
    if (computerUse.blocked) return
    if ((text.length < 2 && !attachments.items.length) || submitting || voice.active || conversationBusy || !conversationId || !composerDraft.ready || !runsLoaded || detailLoading) return
    if (chatSkill.issue) { setError(chatSkill.issue); return }
    if (tuningReview && (mode !== 'team' || queueMode || computerUse.active)) {
      setError('调参评审需要单独提交给专家团。请切回专家团协作或移除预查关联。')
      return
    }
    if (validationError) { setError(validationError); return }
    if (routeIssue) { setError(routeIssue); return }
    if (preflight.blocked) return
    if (runtimeIssue) { setError(runtimeIssue); return }
    if (mode === 'expert' && !role) return
    if (mode === 'team' && expertMenu.teamIssue) return
    const action = !queueMode && mode === 'auto' && !attachments.items.length && !feedbackId && !composerDraft.value.skill ? localIntent(text) : null
    if (action) {
      setPrompt('')
      onOpenTab(action)
      return
    }
    if (runtime === 'native' && promptForModel()) return
    setSubmitting(true)
    setError(null)
    const submittedPrompt = text.length >= 2 ? text : `${text ? `${text}\n\n` : ''}请结合我附上的附件继续处理。`
    // Uploads replace local files with stable asset references. Only this exact submitted
    // content may be cleared; a remounted composer may already contain a later edit.
    let submittedDraft = composerDraft.value
    try {
      const refs = attachments.items.length ? await attachments.resolve(project.id, (key, asset) => {
        submittedDraft = { ...submittedDraft, attachments: submittedDraft.attachments.map(item => item.key === key
          ? assetAttachment(asset, item) : item) }
      }) : undefined
      const r = await api.createRun(project.id, { conversation_id: conversationId, queue_after_run_id: queueMode ? run.id : undefined, attachments: refs, prompt: submittedPrompt, permission_mode: mode === 'agent' && runtime === 'jiuwenswarm' ? 'auto' : permission.mode, creation_stage: creationStage, validation_brief: normalizeBrief(validationBrief), feedback_id: feedbackId, tuning_review: tuningReview, mode, runtime, skill_ids: chatSkill.skill_ids, skill_inputs: chatSkill.skill_inputs, expert_roles: (mode === 'team' || mode === 'auto') && !teamId ? expertRoles ?? undefined : undefined, generation_options: generation, quality: project.engine === 'web' ? quality : undefined, role: mode === 'expert' ? role : undefined, team_id: mode === 'team' && teamId ? teamId : undefined, review_plan: runMode.reviewPlan, goal_mode: runMode.goalMode, knowledge_enabled: knowledge.enabled, workflow, workflow_steps: workflow === 'custom' ? workflowSteps : undefined, production_route: productionRoute })
      setTeamField(historyStore, 'runs', (rs) => [r, ...rs.filter((x) => x.id !== r.id)])
      composerDraft.clearMatching(submittedDraft)
      knowledge.reset()
      if (queueMode) setQueueFor(null)
      else await selectRun(r.id)
      void refreshConversations()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  const pause = async () => {
    if (!run || pausing) return
    setPausing(true)
    try {
      await api.pauseRun(run.id)
      await refreshRunDetail(run.id)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setPausing(false)
    }
  }

  const cancel = async () => {
    if (!run || cancelling) return
    setCancelling(true)
    try {
      await api.cancelRun(run.id)
      await refreshRunDetail(run.id)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setCancelling(false)
    }
  }

  const budgetPaused = run?.pause_reason === 'run_token_budget' || !!run?.token_budget?.blocked
  const blockedStages = Object.entries(run?.token_budget?.stages ?? {}).filter(([, stage]) => stage.blocked)
  const globalBudgetPaused = budgetPaused && (run?.token_budget?.global_blocked ?? !blockedStages.length)
  const minimumBudget = run?.token_budget
    ? Math.max(run.token_budget.limit + 1, run.token_budget.used + Math.max(1, run.token_budget.required)) : 1
  const validBudget = (!globalBudgetPaused || (Number.isSafeInteger(Number(budgetTotal)) && Number(budgetTotal) >= minimumBudget && Number(budgetTotal) <= 100_000_000))
    && blockedStages.every(([id, stage]) => Number.isSafeInteger(Number(stageTotals[id])) && Number(stageTotals[id]) >= Math.max(stage.limit + 1, stage.used + Math.max(1, stage.required)) && Number(stageTotals[id]) <= 100_000_000)
  const resume = async (override?: CallResolution[]) => {
    if (!run || resuming) return
    if (budgetPaused && !validBudget) {
      setError('请按每项最低额度填写需要提高的运行或阶段预算。')
      return
    }
    setResuming(true)
    setError(null)
    try {
      const submitted = override ?? resolutions
      const restored = await api.resumeRun(run.id, submitted, globalBudgetPaused ? Number(budgetTotal) : undefined,
        Object.fromEntries(blockedStages.map(([id]) => [id, Number(stageTotals[id])])))
      if (runIdRef.current === restored.id) {
        setResolutions(items => items.filter(item => !submitted.some(done => done.key === item.key && done.session_id === item.session_id)))
        await refreshRunDetail(restored.id)
      }
      await loadRuns()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setResuming(false)
    }
  }
  const resolveCall = (pending: NonNullable<Run['pending_calls']>[number],
                       patch: { decision: CallResolution['decision']; value?: string }) =>
    setResolutions((items) => [
      ...items.filter((item) => item.session_id !== pending.session_id || item.key !== pending.key),
      { session_id: pending.session_id, key: pending.key, ...patch },
    ])
  // 阶段确认卡：只剩这一项待处理且没有预算暂停时直接继续；否则记下选择，与其他待处理项一起提交。
  const stageDirect = (pending: NonNullable<Run['pending_calls']>[number]) =>
    !budgetPaused && (run?.pending_calls ?? []).every((item) => item.session_id === pending.session_id && item.key === pending.key)
  const decideStage = (pending: NonNullable<Run['pending_calls']>[number], decision: StageDecision, value?: string) => {
    if (!stageDirect(pending)) return resolveCall(pending, { decision, value })
    void resume([{ session_id: pending.session_id, key: pending.key, decision, value }])
  }
  const stageGates = run?.status === 'interrupted' && !run.recovery_error
    ? (run.pending_calls ?? []).filter(item => isStageGate(item) && parseStageSpec(item.arguments)) : []
  const planning = run?.status === 'planning'
  const taskQuestionOwner = (call: NonNullable<Run['pending_calls']>[number]) =>
    run?.tasks.find(t => t.status === 'waiting_for_user' && t.waiting_calls?.some(q => q.session_id === call.session_id && q.key === call.key))
  const localQuestionsOnly = !!run?.pending_calls?.length && !budgetPaused && !run.recovery_error
    && (!run.pause_reason || run.pause_reason === 'task_questions') && run.pending_calls.every(call => taskQuestionOwner(call))

  // 外部传来的草稿：运行中（非待确认）放进补充要求，否则放进新任务输入框。
  useEffect(() => {
    if ((!draft && !iterationDraft) || !composerDraft.ready || !runsLoaded || detailLoading || (runId && !run)) return
    const text = iterationDraft?.text ?? draft ?? ''
    if (iterationDraft && hasActiveRuns) {
      setError('本项目已有任务正在执行或等待恢复，请先结束任务，再生成草稿。')
      onDraftConsumed?.()
      return
    }
    if (run && ACTIVE_RUN_STATUSES.includes(run.status)) {
      setQueueFor(null)
      setSteerDraft(text)
    } else {
      composerDraft.setValue(previous => ({ ...previous, prompt: text, feedbackId: iterationDraft?.feedback_id,
        tuningReview: iterationDraft?.tuning_review }))
      if (!iterationDraft?.tuning_review) setTeamField(optionsStore, 'mode', 'team')
      window.setTimeout(() => input.current?.focus(), 0)
    }
    onDraftConsumed?.()
  }, [draft, iterationDraft, composerDraft.ready, hasActiveRuns, runsLoaded, detailLoading, runId, run, onDraftConsumed])
  const { currentTasks, done, total } = taskProgress(run?.tasks ?? [])
  const busyRoles = new Set(currentTasks.filter((t) => t.status === 'running').map((t) => t.role))
  const focusComposer = () => { closeDetails(); requestAnimationFrame(() => input.current?.focus()) }
  const showTasks = () => {
    if (taskDetails.current) taskDetails.current.open = true
    taskArea.current?.scrollIntoView({ block: 'start' })
  }
  const showHistory = () => {
    if (chatFocused) onChatFocusChange(false)
    setTeamField(historyStore, 'side', 'runs')
    setDetailsOpen(true)
    requestAnimationFrame(() => {
      searchArea.current?.scrollIntoView({ block: 'start' })
      searchArea.current?.querySelector('input')?.focus({ preventScroll: true })
    })
  }
  const openTurn = async (id: string) => {
    if (workspace?.compact) closeDetails()
    if (id !== runIdRef.current) { const selecting = selectRun(id); onOpenRun(id); await selecting }
    requestAnimationFrame(() => {
      if (id === runIdRef.current) {
        selectedCard.current?.focus({ preventScroll: true })
        selectedCard.current?.scrollIntoView({ block: 'start' })
      }
    })
  }
  const currentChat = conversations?.items.find(chat => chat.id === conversationId)
  const latestTurn = runs.length ? defaultRun(runs) : undefined
  const tuningStopped = !!workspace && !!run?.tuning_contract && !run.tuning_publication && ['incomplete', 'failed'].includes(run.status)
  const canDraft = !hasActiveRuns && !computerUse.active && !voice.active && !submitting && !conversationBusy && composerDraft.ready
  const runtimeSelect = <AgentRuntimeSelect mode={mode} value={runtime} disabled={submitting}
    onChange={value => { runtimeTouched.current = true; setTeamField(optionsStore, 'selectedRuntime', value); if (value === 'deepseek_harness' && permission.mode === 'ask') permission.change('auto') }}/>

  const openBrief = () => setBriefDraft(validationBrief ?? emptyBrief())
  const closeSettings = () => setTeamField(optionsStore, 'creationSettingsOpen', false)
  const settingsSummary = [PRODUCTION_ROUTE_LABELS[productionRoute], STAGE_LABELS[creationStage], project.engine === 'web' && `质量：${qualityLabel(quality)}`].filter(Boolean).join(' · ')
  // 详情加载完成前先用列表里的摘要显示进度，切换运行时不闪回空闲状态。
  const shown = run ?? runs.find((r) => r.id === runId) ?? null
  const progress = progressOf(shown, project)
  const SummaryIcon = progress.tone === 'bad' || progress.tone === 'warn' ? AlertCircle : progress.tone === 'busy' ? LoaderCircle : progress.tone === 'done' ? CheckCheck : Sparkles
  const filterActivity = (id: string) => {
    setTeamField(historyStore, 'taskFilter', current => current === id ? null : id)
    dialogue.current?.scrollIntoView({ block: 'start' })
  }
  // Both project briefs and manual follow-ups preserve any existing unsent draft.
  const appendDraft = (brief: string) => {
    setPrompt((current) => !current.trim() ? brief : current.includes(brief) ? current : `${current.trimEnd()}\n${brief}`)
    window.setTimeout(() => {
      const el = input.current
      if (!el) return
      el.focus()
      el.setSelectionRange(el.value.length, el.value.length)
    }, 0)
  }

  const pauseControls = run && <>
    {run.status !== 'awaiting_approval' && <button className="secondary full" onClick={pause}
      disabled={pausing || cancelling || !!run.pause_reason}>
      <Pause size={14} />{pausing || run.pause_reason === 'user_pause' ? '正在保存暂停点…' : '暂停运行'}
    </button>}
    <button className="secondary full danger-hover" onClick={cancel} disabled={cancelling}>
      <Square size={14} />
      {cancelling ? '正在取消…' : '取消运行'}
    </button>
  </>
  const inspector = (
    <div className="inspector-inner">
      {!workspace && <div className="inspector-heading">
        <span>
          <Sparkles size={15} />
          制作面板
        </span>
        <span className={'panel-indicator ' + (shown ? RUN_TONE[shown.status] ?? '' : '')}>
          <i />
          {shown ? (RUN_STATUS_LABEL[shown.status] ?? shown.status) : '空闲'}
        </span>
      </div>}

      {/* 五步制作流程：跟随当前查看的运行 */}
      {shown?.production_route && <p className="composer-hint">{shown.mode === 'agent' ? '单智能体 · ' : ''}制作方式：{shown.computer_use === 'blender' ? 'Blender 窗口实时建模' : shown.computer_use === 'computer' ? `应用工具 · ${shown.computer_use_app || '自动选择'}` : PRODUCTION_ROUTE_LABELS[shown.production_route]}</p>}
      {shown && <ValidationBriefSummary stage={shown.creation_stage} brief={shown.validation_brief} feedbackId={shown.feedback_id}/>}
      <section className={'production-summary ' + progress.tone} aria-label="制作进度">
        {shown && (
          <div className="summary-main" aria-live="polite">
            <span className="summary-icon">
              <SummaryIcon size={16} className={progress.tone === 'busy' ? 'spin' : ''} />
            </span>
            <div>
              <strong>{progress.title}</strong>
              <p title={progress.desc}>{progress.desc}</p>
            </div>
          </div>
        )}
        <ol className="workflow" aria-label="制作流程">
          {(shown?.mode === 'agent' || !shown && mode === 'agent' ? AGENT_STEPS : STEPS).map((label, i) => {
            const stepDone = i < progress.done
            const current = !stepDone && i === progress.current
            return (
              <li key={label} className={'step' + (stepDone ? ' done' : current ? ' current' : '')} aria-current={current ? 'step' : undefined}>
                <b aria-hidden="true">{stepDone ? <Check size={11} strokeWidth={3} /> : i + 1}</b>
                <span>
                  {i === STEPS.length - 1 && shown?.acceptance && shown.acceptance.scope !== 'game' ? '查看成果' : label}
                  {stepDone && <span className="sr-only">（已完成）</span>}
                </span>
                {current && !shown && <small>{progress.desc}</small>}
              </li>
            )
          })}
        </ol>
        {run && (
          <dl className="brief-stats">
            <div>
              <dt>任务</dt>
              <dd>{total ? <>{done}<small> / {total}</small></> : '—'}</dd>
            </div>
            <div>
              <dt>输入 Tokens</dt>
              <dd>{compact(run.usage?.prompt_tokens)}</dd>
            </div>
            <div>
              <dt>输出 Tokens</dt>
              <dd>{compact(run.usage?.completion_tokens)}</dd>
            </div>
          </dl>
        )}
      </section>

      {run && (!workspace || !active) && (
        <div className="inspector-bottom">
          <div className="action-caption">下一步</div>
          {active ? (
            <>
              {pauseControls}
              <p>已完成任务的产出会保留</p>
            </>
          ) : run.status === 'interrupted' ? (
            <>
              <button className="primary full" onClick={() => { closeDetails(); recoveryPanel.current?.scrollIntoView({ block: 'center' }) }}>
                查看恢复选项 <ArrowRight size={15} />
              </button>
              <p>保留已有成果，核对后继续原任务</p>
            </>
          ) : run.status === 'completed' && (project.preview_url || project.engine === 'unreal') && !['asset', 'presentation'].includes(run.acceptance?.scope ?? '') ? (
            <>
              <button className="primary full" onClick={() => onOpenTab('play')}>
                <Gamepad2 size={16} />
                去试玩
                <ArrowRight size={15} />
              </button>
              <p>不满意？在输入框继续提修改意见</p>
            </>
          ) : run.status === 'completed' ? (
            <>
              <button className="primary full" onClick={() => onOpenTab('workspace')}>
                <Code2 size={16} />
                打开工程
                <ArrowRight size={15} />
              </button>
              <p>{['asset', 'presentation'].includes(run.acceptance?.scope ?? '') ? '查看本轮成果及需要人工评审的项目' : project.engine === 'web' ? '在工程页运行或导出 Web 版本即可试玩' : '在工程页查看、校验和运行当前引擎的工程'}</p>
            </>
          ) : (
            <>
              <button className="primary full" onClick={focusComposer}>
                <PenLine size={16} />
                {run.status === 'incomplete' ? '继续完善' : '调整需求，重新开始'}
                <ArrowRight size={15} />
              </button>
              <p>{run.status === 'incomplete' ? '查看未完成任务或验收问题，补充要求后继续制作' : '修改或补充需求后重新提交'}</p>
            </>
          )}
        </div>
      )}

      {workspace?.verification(run?.id, harnessActions)}
      <div className="inspector-tabs">
        <button className={side === 'runs' ? 'active' : ''} aria-pressed={side === 'runs'} onClick={() => setTeamField(historyStore, 'side', 'runs')}>
          本聊天记录{runs.length > 0 && <small>{runs.length}{nextCursor ? '+' : ''}</small>}
        </button>
        {showExpertRoster && <button className={side === 'roles' ? 'active' : ''} aria-pressed={side === 'roles'} onClick={() => setTeamField(historyStore, 'side', 'roles')}>
          专家团{roles.length > 0 && <small>{roles.length}</small>}
        </button>}
      </div>
      <div ref={searchArea} className="inspector-body">
        {side === 'runs' || !showExpertRoster ? (
          conversationId && <ConversationSearch key={conversationId} projectId={project.id} chatId={conversationId}
            selected={runId} onSelect={openTurn}>
            {runs.length ? (
              <div className="version-list">
                {runs.map((r) => (
                  <button
                    key={r.id}
                    className={'version-item' + (r.id === runId ? ' current-version' : '')}
                    aria-pressed={r.id === runId}
                    onClick={() => void openTurn(r.id)}
                  >
                    <span className={'version-dot ' + (RUN_TONE[r.status] ?? '')} />
                    <span className="version-content">
                      <span className="label-row">
                        <strong>{r.mode === 'agent' ? '单智能体' : r.requested_mode === 'auto' ? '自动安排' : r.mode === 'team' ? '专家团协作' : roleName(roles, r.role)}</strong>
                        <small>{fmtRelative(r.created_at)}</small>
                      </span>
                      <span className="version-prompt">{r.prompt}</span>
                      <small>{RUN_STATUS_LABEL[r.status] ?? r.status}</small>
                    </span>
                  </button>
                ))}
                {nextCursor && <button className="btn" disabled={listLoading} onClick={loadMore}>
                  {listLoading ? '正在加载…' : '加载更多运行'}
                </button>}
              </div>
            ) : (
              <div className="panel-empty">
                <History size={20} />
                <p>本聊天提交的每一次需求都会记录在这里，可随时切回查看</p>
              </div>
            )}
          </ConversationSearch>
        ) : (
          <div className="role-list">
            {roles.map((r) => (
              <div key={r.id} className="role-row" style={{ ['--role' as string]: r.color }} title={r.tools.join(' · ')}>
                <span className="role-avatar">{r.name.slice(0, 1)}</span>
                <span>
                  <strong>
                    {r.name}
                    {busyRoles.has(r.id) && <em>工作中</em>}
                  </strong>
                  <small>{r.title}</small>
                  <p>{r.description}</p>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
  return (
    <div className={'team-layout' + (workspace && detailsOpen && !chatFocused ? ' details-open' : '')}>
      <div className="team-main">
        <ConversationBar workspace={workspace} projectName={project.name} details={detailsOpen} onDetails={() => setDetailsOpen(!detailsOpen)}
          onSearch={showHistory} chats={conversations} selected={conversationId} busy={conversationBusy}
          disabled={submitting || voice.active || steeringBusy} onSelect={cid => void changeConversation(cid)}
          onCreate={() => void changeConversation()} onReload={() => void loadConversations()}
          focused={chatFocused} onFocusChange={value => { closeDetails(); onChatFocusChange(value) }}/>
        {run ? (
          <div className="team-stream" data-activity-viewport>
            {workspace && <EarlierTurns key={run.id} runs={runs} selected={run.id} onSelect={openTurn} onHistory={showHistory}
              onLoadMore={nextCursor ? loadMore : undefined} loading={listLoading}/>}
            <section className="run-card run-thread" ref={selectedCard} tabIndex={-1}>
              <div className="run-dialogue">
                <div className="run-user-message">
                  <div className="run-prompt"><Markdown content={run.prompt} className="run-markdown" /></div>
                  {!!run.attachments?.length && <div className="run-attachments" aria-label="本次需求的附件">{run.attachments.map(item => item.pixel_effect
                    ? <span key={item.ref} className="run-attachment-name">特效 · {item.pixel_effect.name || item.name}{item.effect_usage && ` · ${item.effect_usage}`}</span>
                    : item.kind === 'asset' && item.asset_kind === 'image' && item.url
                    ? <ResourceLink key={item.ref} href={item.url} target="_blank" className="run-attachment-image" title={item.name}>
                      <ResourceImage src={item.preview_url || item.url} alt={item.name} loading="lazy"/>
                    </ResourceLink>
                    : <span key={`${item.kind}:${item.ref}`} className="run-attachment-name">{item.kind === 'file' ? item.ref : item.name}</span>)}</div>}
                </div>
                <div className="run-card-head">
                  {workspace ? <span className="chat-author"><Sparkles size={18} aria-hidden="true"/>若境</span> : <strong>本次需求</strong>}
                  {!tuningStopped && <span className={'status-chip ' + (RUN_TONE[run.status] ?? '')}>
                    <i />
                    {RUN_STATUS_LABEL[run.status] ?? run.status}
                  </span>}
                  <span className="grow" />
                  {run.tasks.length > 0 && <button type="button" className="text-button" onClick={showTasks}><ListChecks size={14} />任务看板</button>}
                  <button className="secondary small" onClick={() => setReplayRunId(run.id)}><History size={13} />运行回放</button>
                  <small className="muted">{fmtRelative(run.created_at)}</small>
                </div>
              {awaiting && <PlanReviewCard key={run.id} run={run} proposal={run.plan_proposal!} initialFeedback={steerDraft}
                cancelling={cancelling} onCancel={cancel} onDecided={() => { setSteerDraft(''); void refreshRunDetail(run.id) }} />}
              {stageGates.map((pending) => <StageReviewCard key={`${pending.session_id}:${pending.key}`} run={run} pending={pending}
                busy={resuming || cancelling} submitsDirectly={stageDirect(pending)} onOpenTab={onOpenTab}
                canPlay={!!project.preview_url || project.engine === 'unreal'}
                resolution={resolutions.find((item) => item.session_id === pending.session_id && item.key === pending.key)}
                onDecide={(decision, value) => decideStage(pending, decision, value)}/>)}
              {run.mcp_apps?.map(app => <McpAppCard key={run.id + app.id} runId={run.id} app={app}/>)}
              {!!run.steering?.length && <SteeringHistory run={run} active={active} onChanged={() => void refreshRunDetail(run.id)} />}
                <div ref={dialogue} className="run-dialogue-body">
                  {tuningStopped && <TuningOutcome run={run} onDraft={canDraft ? appendDraft : undefined}/>}
                  {run.error && !tuningStopped && !run.summary?.includes(run.error) && <p className="job-error" role="alert">{run.error}</p>}
                  {!tuningStopped && run.summary && <section className="run-delivery">
                    <h3>{run.computer_use ? '应用操作结果' : '交付总结'}</h3>
                    <Markdown content={run.summary} className="run-markdown" />
                  </section>}

                  <ActivityFeed
                    key={run.id}
                    conversationProject={project.id}
                    condensed={!!workspace && (awaiting || localQuestionsOnly || !!run.live_permissions?.length || (!active && !!(run.summary || run.error || run.status === 'interrupted')))}
                    items={feed}
                    tasks={run.tasks}
                    taskFilter={taskFilter}
                    active={active}
                    onLoadEarlier={activity.current.before === null ? undefined : loadOlderEvents}
                    earlierLoading={olderLoading}
                    earlierError={olderError}
                    onClearFilter={() => setTeamField(historyStore, 'taskFilter', null)}
                  />
                  {workspace && run.runtime === 'deepseek_harness' && <div ref={setHarnessActions} className="harness-actions"/>}
                </div>
              </div>

              {run.live_permissions?.map(card => <div className="run-block" key={card.id} role="group" aria-label="运行中审批">
                <strong>{card.tool} 请求批准</strong>
                <p>{card.detail}</p>
                {card.options.map(option => <button type="button" className="secondary small" key={option.id}
                  onClick={() => void api.decideLivePermission(run.id, card.id, option.id)
                    .catch(reason => setError(errMsg(reason)))}>{option.label}</button>)}
              </div>)}
              {(run.status === 'interrupted' || (run.status === 'running' && localQuestionsOnly)) && (() => {
                const pending = run.pending_calls ?? []
                const asks = pending.filter(item => item.tool === 'ask_user' && parseAskUser(item.arguments))
                const title = localQuestionsOnly ? '任务等待回答' : budgetPaused ? 'Token 预算不足，已暂停'
                  : run.pause_reason === 'user_pause' ? '已按你的要求暂停'
                  : run.pause_reason === 'quota_exceeded' ? '模型服务商额度不足，已暂停'
                  : run.pause_reason === 'model_connection' ? '模型连接中断，已暂停'
                  : run.pause_reason === 'rate_limited' ? '模型服务限流，已暂停' : '继续本次运行'
                return <div className="run-block recovery-panel" ref={recoveryPanel}>
                  <strong>{title}</strong>
                  {run.pause_reason === 'model_connection' && <p>检查点和已用预算已保存。连接恢复后，点击“从中断处继续”可接着执行当前步骤。</p>}
                  {run.pause_reason === 'rate_limited' && <p>服务暂时繁忙，已保留成果和检查点。稍后点击继续可重试当前步骤，不会重新规划已完成的任务。</p>}
                  {budgetPaused && <>
                    <p>已完成的工作和检查点已保存。提高不足的预算后继续，也可以结束本次运行。</p>
                    {globalBudgetPaused && <label>新的总预算（Tokens）<input type="number" min={minimumBudget} max={100_000_000} step={1}
                      value={budgetTotal} onChange={event => setBudgetTotal(event.target.value)} disabled={resuming || cancelling}
                      placeholder={`至少 ${minimumBudget.toLocaleString()}`} /></label>}
                    {blockedStages.map(([id, stage]) => <label key={id}>{run.tasks.find(task => task.id === id)?.title ?? id} · 新阶段上限（Tokens）
                      <input type="number" min={Math.max(stage.limit + 1, stage.used + Math.max(1, stage.required))} max={100000000} step={1}
                        placeholder={`至少 ${Math.max(stage.limit + 1, stage.used + Math.max(1, stage.required)).toLocaleString()}`}
                        value={stageTotals[id] ?? ''} disabled={resuming || cancelling} onChange={e => setStageTotals({ ...stageTotals, [id]: e.target.value })}/>
                    </label>)}
                    <p className="muted">新上限包含已用额度；阶段额度与运行总额度同时约束，不修改其他运行。</p>
                  </>}
                  {!localQuestionsOnly && <p>{asks.length ? '专家需要你确认一个决定；回答后会从中断处继续，已完成的步骤会保留。' : pending.length ? '请逐项处理下方请求，已完成的步骤会保留。' : '已完成的步骤会保留，继续执行原任务中尚未完成的部分。'}</p>}
                  {pending.map((pending) => {
                    const ask = pending.tool === 'ask_user' ? parseAskUser(pending.arguments) : null
                    const resolution = resolutions.find((item) => item.session_id === pending.session_id && item.key === pending.key)
                    return <div className="recovery-call" key={`${pending.session_id}:${pending.key}`}>
                      {stageGates.includes(pending) ? <>
                        <strong>{pending.tool === 'approve_task_result' ? '阶段产出确认' : '阶段开工确认'}</strong>
                        {!resolution && <p>请在上方的阶段确认卡中查看并决定。</p>}
                        {resolution?.decision === 'retry' && <p>已选择：批准此阶段。</p>}
                        {resolution?.decision === 'skip' && <p>已选择：拒绝并结束运行。</p>}
                        {resolution?.decision === 'revise' && <p className="stage-review-feedback">发回专家修改：{resolution.value}</p>}
                      </> : ask ? <>
                        <strong>{taskQuestionOwner(pending)?.title ?? '专家提问'}</strong>
                        <p>{ask.question}</p>
                        {!!ask.options.length && <div className="recovery-options">{ask.options.map((option) => <button type="button" key={option} className={resolution?.decision === 'answer' && resolution.value === option ? 'btn small primary' : 'btn small'} disabled={resuming} onClick={() => resolveCall(pending, { decision: 'answer', value: option })}>{option}</button>)}</div>}
                        <label>你的回答<textarea rows={3} maxLength={4000} value={resolution?.decision === 'answer' ? resolution.value ?? '' : ''} placeholder="选择上面的选项，或直接输入回答" onChange={(event) => resolveCall(pending, { decision: 'answer', value: event.target.value })}/></label>
                        <button type="button" className={resolution?.decision === 'skip' ? 'btn small primary' : 'btn small'} disabled={resuming} onClick={() => resolveCall(pending, { decision: 'skip' })}>跳过问题</button>
                        {localQuestionsOnly && <button type="button" className="primary" disabled={resuming || cancelling
                          || !resolution || !(resolution.decision === 'skip' || resolution.value?.trim())}
                          onClick={() => resolution && void resume([resolution])}>继续此任务</button>}
                      </> : <>
                        <strong>{pending.tool}</strong>
                        <p>{pending.message || (pending.reason === 'approval' ? '此调用尚未执行。请检查工具与参数，再决定是否允许本次调用。' : '执行结果未确认，请先检查文件或外部服务中的实际状态。')}</p>
                        <pre>{pending.arguments}</pre>
                        <label>
                          处理方式
                          <select disabled={resuming} aria-label={`${pending.tool} ${pending.key} 处理方式`}
                            value={resolution?.decision ?? (pending.resumable ? 'reconnect' : '')}
                            onChange={(event) => event.target.value
                              ? resolveCall(pending, { decision: event.target.value as CallResolution['decision'] })
                              : setResolutions((items) => items.filter((item) => item.session_id !== pending.session_id || item.key !== pending.key))}>
                            {!pending.resumable && <option value="">{pending.reason === 'approval' ? '请选择是否允许' : '请选择核对结果'}</option>}
                            {pending.resumable && <option value="reconnect">接回已有任务</option>}
                            <option value="skip">{pending.tool.startsWith('approve_task') ? '拒绝此阶段并结束运行' : pending.reason === 'approval' ? '拒绝本次调用' : '不重试，继续检查'}</option>
                            <option value="retry">{pending.resumable ? '重新提交（原任务不会取消，可能再次计费）' : pending.tool === 'approve_task_result' ? '确认阶段产出，继续下游' : pending.tool === 'approve_task' ? '批准此阶段' : pending.reason === 'approval' ? '允许本次调用' : '确认未执行，重试'}</option>
                            {pending.run_grantable && <option value="allow_run">本次运行内允许 {pending.tool}，不再询问</option>}
                          </select>
                        </label>
                      </>}
                    </div>
                  })}
                  {run.recovery_error && <p className="job-error">{run.recovery_error}</p>}
                  {!localQuestionsOnly && <button className="primary" onClick={() => void resume()} disabled={resuming || cancelling || !!run.recovery_error || (budgetPaused && !validBudget) || pending.some((pending) => {
                    const item = resolutions.find((entry) => entry.session_id === pending.session_id && entry.key === pending.key)
                    return (!item && !pending.resumable && !taskQuestionOwner(pending)) || (item?.decision === 'answer' && !item.value?.trim())
                  })}>
                    {resuming ? '正在恢复…' : budgetPaused ? '提高预算并继续' : '从中断处继续'}
                  </button>}
                  <button className="secondary" onClick={cancel} disabled={resuming || cancelling}>结束本次运行</button>
                </div>
              })()}
              <details key={run.id} className="chat-records" ref={taskDetails} open={!workspace || undefined}>
                <summary><ListChecks size={16}/>任务与验收{total > 0 && <span>· {total} 个任务</span>}</summary>
                <div className="run-attributes">
                  <span className="note-shot">{run.mode === 'agent' ? '单智能体' : run.requested_mode === 'auto' ? '自动安排' : run.mode === 'team' ? '专家团' : roleName(roles, run.role)}</span>
                  {run.goal_mode && <span className="note-shot"><Target size={12}/> 目标模式</span>}
                  {run.computer_use ? <span className="note-shot">应用操作 · {run.computer_use === 'blender' ? 'Blender 实时通道' : run.computer_use_app || '自动选择'}</span>
                    : project.engine === 'web' && run.quality && <span className="note-shot">{qualityLabel(run.quality)}</span>}
                </div>
                {!awaiting && run.tuning_contract && <TuningProgress run={run} />}
                {tuningStopped && run.summary && <Markdown content={run.summary} className="run-markdown"/>}
                {run.routing && <div className="run-block" role="status">
                  <span className="section-eyebrow">{run.routing.strategy === 'pending' ? '正在安排' : run.routing.strategy === 'focused' ? '局部制作 · 保留验收' : run.routing.escalated ? '已升级为专家团' : '专家团协作'}</span>
                  <Markdown content={run.routing.reason} className="run-markdown" />
                </div>}
                <RunChampion run={run}/>
                <RunEfficiency key={run.id} run={run} runs={runs} onReviewDraft={run.status === 'completed' && !hasActiveRuns
                  && composerDraft.ready && conversationId && !conversationBusy && !submitting
                  && !computerUse.active && !voice.active && !detailLoading ? appendDraft : undefined}/>
                <CollaborationTimeline run={run} feed={feed} selectedTask={taskFilter} onSelectTask={filterActivity}/>
                <HandoffReviews reviews={run.handoff_reviews} tasks={run.tasks}/>
                <DecisionTrace run={run}/>
                {run.team_fusion && <div className="run-block" role="status">
                  <span className="section-eyebrow">专家团混合模式</span>
                  <p>领导：{run.team_fusion.lead_model} · 执行：{run.team_fusion.executor_model}</p>
                  <p className="muted">领导模型规划与最终 QA，执行模型制作与自测。</p>
                  {run.fusion_escalations?.map(item => <p key={item.task_id}>领导模型接管：{run.tasks.find(task => task.id === item.task_id)?.title ?? item.task_id} · {item.reason}</p>)}
                </div>}
                {run.cost_summary && <p className="muted small">模型请求费用估算：{formatCosts(run.cost_summary)}</p>}
                {!!run.session_model_calls && <details className="run-block">
                  <summary>{run.mode === 'agent' ? '智能体' : '专家'}推理记录 · {Object.values(run.session_model_calls).flat().length} 次</summary>
                  <p className="muted">记录规划、制作、验收及视觉工具的模型请求；资产生成服务调用见对应工具记录。</p>
                  {Object.entries(run.session_model_calls).map(([session, calls]) => <div key={session}>
                    <small className="muted">{session.startsWith('plan') ? '规划' : session.startsWith('summary') ? '交付总结' : roleName(roles, calls[0]?.role)}</small>
                    {calls.map((call, index) => <p key={index}>
                      {call.model}{call.connection && ' · ' + call.connection}
                      {call.dsh_session_id && <span title={call.dsh_session_id}>{call.dsh_descendant ? ' · 子会话' : ' · 主会话'}</span>}
                      {call.elapsed_ms != null && ` · ${(call.elapsed_ms / 1000).toFixed(1)} 秒`} · {call.status === 'completed' ? '已返回' : '未完成'}
                      {' · '}{call.prompt_tokens == null || call.completion_tokens == null ? '用量未知' : `${call.prompt_tokens + call.completion_tokens} Tokens`}
                      {call.cached_tokens != null ? ` · 缓存命中 ${call.cached_tokens}` : ' · 缓存命中未知'}
                      {call.cache_creation_tokens != null && ` · 缓存写入 ${call.cache_creation_tokens}`}
                      {call.network_attempts != null ? ` · 网络尝试 ${call.network_attempts} 次` : ' · 网络尝试未知'}
                      {call.retries != null && call.retries > 0 && ` · 重试 ${call.retries} 次`}
                    </p>)}
                  </div>)}
                </details>}
                <RunContextDetails context={run.context} tasks={run.tasks} loads={run.skill_loads} reads={run.knowledge_reads} wikiSearches={run.game_wiki_searches} calls={run.session_model_calls}/>
                {run.plan_summary && (
                  <div className="run-block">
                    <span className="section-eyebrow">{run.mode === 'agent' ? '制作方式' : '制作人规划'}</span>
                    <Markdown content={run.plan_summary} className="run-markdown" />
                  </div>
                )}
                <AcceptanceDetails contract={run.acceptance} history={run.acceptance_history}
                  results={run.tasks.find(t => t.id === run.final_qa_id)?.qa?.acceptance_results}/>
                <PermissionAudit key={run.id} runId={run.id} status={run.status} />
                <RunGraph run={run} selected={taskFilter} onSelect={filterActivity}/>
                <div ref={taskArea} className="run-task-area">
                  <TaskBoard
                    runId={run.id}
                    decisions={run.steering}
                    feedbackEnabled={['queued', 'planning', 'running'].includes(run.status)}
                    tasks={run.tasks}
                    projectRevision={run.execution_plan_revision}
                    selected={taskFilter}
                    onSelect={filterActivity}
                    onOpenRunLog={() => setReplayRunId(run.id)}
                    planning={planning}
                  />
                </div>
              </details>
            </section>
          </div>
        ) : (
          <div className="viewport">
            <div className="empty-viewport">
              {detailLoading || conversationBusy || (conversationId && !runsLoaded) ? (
                <LoaderCircle size={28} className="spin" />
              ) : runId ? (
                <>
                  <h2>运行记录暂时无法加载</h2>
                  <button className="secondary" onClick={() => selectRun(runId)}>重新加载运行记录</button>
                </>
              ) : workspace ? (
                <div className="chat-welcome">
                  <Sparkles size={28} aria-hidden="true"/>
                  <h2>{project.preview_url || currentChat?.inherited_from ? '接下来想改点什么？' : '想做一个什么样的游戏？'}</h2>
                  {currentChat?.inherited_from && <p>已继承「{currentChat.inherited_from}」的交接摘要。</p>}
                  {project.description.trim() && <button type="button" className="secondary" disabled={submitting || !composerDraft.ready}
                    onClick={() => appendDraft(project.description.trim())}><CornerDownLeft size={15}/>用项目简介起草</button>}
                </div>
              ) : (
                <>
                  <div className="orbital" aria-hidden="true">{mode === 'agent' ? <Bot size={30} strokeWidth={1.6}/> : <Users size={30} strokeWidth={1.6}/>}</div>
                  <h2>{(conversations?.items.length ?? 0) > 1 ? '开始新的聊天，继续完善这个游戏。' : project.preview_url ? '玩一玩，再说说想怎么改。' : mode === 'agent' ? '让智能体，实现你的游戏创意。' : '让专家团，为你造一个游戏。'}</h2>
                  <p>{project.preview_url ? '调整玩法、画风或难度，从一个具体想法开始。切换到「试玩」查看游戏效果。' : mode === 'agent' ? '在下方描述你的想法，由一个智能体直接完成制作、调试与自测。' : '在下方描述你的想法，制作人会拆解任务，调度所选专家完成制作与检查。'}</p>
                  {project.description.trim() && (
                    <button type="button" className="brief-starter" onClick={() => appendDraft(project.description.trim())} disabled={submitting}>
                      <span className="brief-starter-icon" aria-hidden="true"><Sparkles size={16} /></span>
                      <span className="brief-starter-text">
                        <strong>从项目简介开始</strong>
                        <small>把项目简介填进输入框，补充细节后发送</small>
                      </span>
                      <ArrowRight size={16} aria-hidden="true" />
                    </button>
                  )}
                  <p className="prompt-tip"><Lightbulb size={13} aria-hidden="true" />写清核心玩法、操作方式、画面风格和胜负条件，{mode === 'agent' ? '智能体' : '专家团'}会更快理解你的想法。</p>
                </>
              )}
            </div>
          </div>
        )}

        <div className="composer-dock">
          {workspace && run && latestTurn && latestTurn.id !== run.id &&
            <button className="text-button chat-latest" onClick={() => void openTurn(latestTurn.id)}>正在查看历史记录 · 返回最新一轮<ArrowRight size={14}/></button>}
          {workspace && run && active && <div className="chat-live-controls">
            <span role="status">{progress.title}</span>
            {pauseControls}
          </div>}
          {submitting && <p role="status" className="muted small">{queueMode ? '正在提交下一轮需求…' : '正在提交本轮需求…'}</p>}
          {conversationId && !composerDraft.ready && <p role="status">正在恢复此聊天的草稿…</p>}
          {composerDraft.warning && <p role="status" className="editor-notice">{composerDraft.warning}</p>}
          {error && (
            <div className="error-banner" role="alert">
              <span>{error}</span>
              <button className="icon-button" aria-label="关闭错误提示" onClick={() => setError(null)}>
                <X size={16} />
              </button>
            </div>
          )}

          {!!followUps.length && <div className="queued-followups" aria-label="后续轮次" aria-live="polite">
            {followUps.slice().reverse().map(item => <button type="button" key={item.id} className="text-button" disabled={submitting || steeringBusy || voice.active} onClick={() => { void selectRun(item.id); onOpenRun(item.id) }}>
              <span>{RUN_STATUS_LABEL[item.status]}</span>{item.prompt}<ArrowRight size={13}/>
            </button>)}
          </div>}
          {canQueue && <div className="segmented round-input-mode" role="group" aria-label="需求处理方式">
            <button type="button" aria-pressed={!queueMode} className={!queueMode ? 'active' : ''} disabled={submitting || steeringBusy || voice.active} onClick={() => setQueueFor(null)}>
              {run.status === 'interrupted' ? '新建任务' : awaiting ? '本轮计划' : run.tuning_review ? '本轮调参' : run.purpose === 'verification' ? '本轮验证' : '调整本轮'}
            </button>
            <button type="button" aria-pressed={queueMode} className={queueMode ? 'active' : ''} disabled={submitting || steeringBusy || voice.active} onClick={() => setQueueFor(run.id)}>排到下一轮</button>
          </div>}
          {steeringMode && run ? <SteeringComposer key={run.id + (steerDraft ? ':draft' : '')} run={run} initialText={steerDraft} onBusyChange={setSteeringBusy} onSent={() => { setSteerDraft(''); void refreshRunDetail(run.id) }}/> : active && !queueMode ? null : <form className="composer revise-composer request-composer" onSubmit={submit} {...attachments.dropProps}>
            {attachments.input}
            {attachments.chips}
            {chatSkill.fields}
            <div className="request-context">
              {mode !== 'agent' && expertMenu.chip}
              {runMode.chips}{knowledge.chip}
              {validationBrief && <button type="button" className="request-brief-chip" disabled={submitting} onClick={openBrief} aria-haspopup="dialog" title="编辑本轮验证卡">
                <ClipboardCheck size={14}/>验证卡<span>{validationBrief.question}</span><PenLine size={12}/>
              </button>}
            </div>
            <textarea
              ref={input}
              aria-label={queueMode ? '下一轮需求' : mode === 'agent' ? '给智能体的需求' : '给专家团的需求'}
              onPaste={attachments.onPaste}
              value={prompt}
              maxLength={8000}
              disabled={submitting || conversationBusy || !conversationId || !composerDraft.ready}
              {...computerUse.inputProps}
              onChange={(e) => { setPrompt(e.target.value); computerUse.suggest(e.target.value) }}
              placeholder={
                queueMode ? '填写下一轮需求，本轮结束后按提交顺序开始…' : mode !== 'expert'
                  ? run
                    ? workspace ? '继续讨论，或描述你想做的改动…' : '继续制作，例如：把主角换成像素风小狐狸，再加一个 Boss 关…'
                    : project.preview_url ? '说说想改什么，例如：降低第一关难度，换成太空主题…' : '描述你的游戏想法，例如：让一只会二段跳的猫在像素城市里冒险…'
                  : '给这位专家布置任务…'
              }
              rows={2}
              onKeyDown={(e) => {
                if (computerUse.onKeyDown(e)) return
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) { e.preventDefault(); void submit() }
              }}
            />
            {computerUse.suggestions}
            {computerUse.feedback}
            <div className="composer-bar request-tools" role="group" aria-label="本轮需求操作">
              <ComposerPlusMenu onOpen={() => { attachments.refresh(); computerUse.refresh() }} disabled={submitting}
                entries={[...attachments.entries, { kind: 'divider', id: 'attachments' }, ...computerUse.entries, chatSkill.entry,
                  ...(!computerUse.active ? [expertMenu.entry] : []), { kind: 'divider', id: 'modes' },
                  ...(workspace ? [{ kind: 'action' as const, id: 'validation', label: '本轮验证卡', icon: ClipboardCheck, onClick: openBrief }] : []),
                  ...runMode.entries, knowledge.entry]}/>
              {workspace && <button type="button" className="request-option chat-context" aria-haspopup="dialog" aria-label="项目上下文"
                title="项目上下文" onClick={() => setContextOpen(true)}><Layers size={16}/><span>项目上下文</span></button>}
              <div className="request-selects" data-permission={permission.mode}>
                {runtime === 'jiuwenswarm' && mode === 'agent'
                  ? <span className="muted" title="工具权限由 JiuwenSwarm Gateway 管理；ACP 授权请求需在 Gateway 侧预先配置">Gateway 工具权限</span>
                  : <ComposerPermissions value={permission.mode} onChange={permission.change} disabled={submitting} askDisabled={runtime === 'deepseek_harness'}/>}
                <CreationModeSelect value={mode} disabled={submitting || computerUse.active || !!tuningReview} onChange={value => { optionsTouched.current = true; setTeamField(optionsStore, 'mode', value); if (value !== 'team') setTeamField(optionsStore, 'teamId', ''); if (value === 'agent' || value === 'expert' && workflow === 'direct') setTeamField(optionsStore, 'workflow', 'auto') }}/>
                {!workspace && runtimeSelect}
              </div>
              <button type="button" className="request-option" disabled={submitting || computerUse.active} aria-haspopup="dialog" aria-label="制作设置" title={`制作设置：${settingsSummary}`}
                onClick={() => setTeamField(optionsStore, 'creationSettingsOpen', true)}><Settings2 size={16}/><span>制作设置</span></button>
              {!workspace && <button type="button" className="request-option" disabled={submitting} aria-haspopup="dialog" aria-label="本轮验证卡" title={validationBrief ? '编辑本轮验证卡' : '添加本轮验证卡'}
                onClick={openBrief}><ClipboardCheck size={16}/><span>验证卡</span></button>}
              <div className="request-send">
                {voice.button}
                <button type="submit" className="send-button" title={queueMode ? '排到下一轮（Ctrl + Enter）' : '发送（Ctrl + Enter）'} aria-keyshortcuts="Control+Enter Meta+Enter" aria-label={queueMode ? '提交下一轮需求' : mode === 'agent' ? '发送给智能体' : '发送给专家团'} disabled={computerUse.blocked || conversationBusy || !conversationId || !composerDraft.ready || !runsLoaded || detailLoading || voice.active || !!chatSkill.issue || !!routeIssue || !!runtimeIssue || !!validationError || preflight.blocked || (prompt.trim().length < 2 && !attachments.items.length) || submitting || (mode === 'team' && expertMenu.teamIssue)}>
                  {submitting ? <LoaderCircle className="spin" size={17} /> : <ArrowUp size={17} strokeWidth={2.4} />}
                  <span>{queueMode ? '排队' : '发送'}</span>
                </button>
              </div>
            </div>
            {voice.feedback}
            {runtime === 'native' && (mode === 'team' || mode === 'auto') && fusion?.enabled && <p className="muted small" role="status">
              混合模型 · 领导：{fusion.lead_model} · 执行：{fusion.executor_model}。可在设置 → 大语言模型调整。
            </p>}
            {runtime !== 'native' && (mode === 'team' || mode === 'auto') && fusion?.enabled &&
              <p className="muted small" role="status">本次使用外部 CLI 模型，未启用若境专家团混合模式。</p>}
            {validationError && <p role="status" className="iteration-source">{validationError}</p>}
            {feedbackId && <div className="iteration-source">来源试玩反馈：{feedbackId}<button type="button" className="text-button" onClick={() => setFeedbackId(undefined)}>移除关联</button></div>}
            {tuningReview && <div className="iteration-source tuning-association">
              调参预查 · {tuningReview.parameter} → {tuningReview.value} · 批准后锁定此值，改目标请重新预查
              <button type="button" disabled={submitting} className="text-button"
                onClick={() => composerDraft.setValue(previous => ({ ...previous, tuningReview: undefined }))}>移除关联</button></div>}
            {expertMenu.dialog}
            {routeIssue && <p role="alert">{routeIssue}</p>}
            {runtimeIssue && <p role="alert">{runtimeIssue}</p>}
            <CapabilityPreflight result={preflight} onConfigure={onConfigure} onWorkspace={() => onOpenTab('context')}
              onEnable={id => {
                optionsTouched.current = true
                setTeamField(optionsStore, 'generation', current => ({ ...current, [id]: true }))
              }}/>
          </form>}
          {attachments.effectPicker}
        </div>
        {contextOpen && <ProjectContext project={project} chat={currentChat} run={run} onClose={() => setContextOpen(false)} onWorkspace={() => onOpenTab('context')}/>}
        {creationSettingsOpen && <Modal className="request-settings" title={<><Settings2 size={18}/>制作设置</>} onClose={closeSettings}
          footer={<button type="button" className="primary" onClick={closeSettings}>完成</button>}>
          <div className="request-settings-grid">
            {workspace && <div><span>智能体运行时</span>{runtimeSelect}</div>}
            <div><span>制作方式</span><ProductionRouteSelect engine={project.engine} value={productionRoute} blender={blender} disabled={submitting || computerUse.active} issue={routeIssue}
              onChange={value => { routeTouched.current = true; setTeamField(optionsStore, 'productionRoute', value) }}/></div>
            {mode !== 'agent' && <div><span>制作流程</span><CreationSelect<WorkflowMode> label="制作流程" hint="选择自动、快速直出或自定义步骤" icon={Workflow} value={workflow} onChange={value => setTeamField(optionsStore, 'workflow', value)} disabled={submitting || computerUse.active}
              options={[{ value: 'auto', label: '自动安排', description: '根据需求选择最小充分流程', icon: Sparkles },
                { value: 'direct', label: '快速直出', description: productionRoute === 'blender' ? 'Blender 建模后接入网页，保留实际验收' : '网页工程师直接制作、自测并验收', icon: Sparkles,
                  disabled: project.engine !== 'web' || mode === 'expert' || !!teamId, badge: project.engine !== 'web' ? '仅 Web' : mode === 'expert' || teamId ? '使用内置流程' : undefined },
                { value: 'default', label: '默认流程', description: '按项目类型安排标准步骤', icon: Workflow }, { value: 'custom', label: '自定义流程', description: '只执行你勾选的步骤', icon: Check }]}/></div>}
            <div><span>创作阶段</span><CreationStageSelect value={creationStage} onChange={value => setTeamField(optionsStore, 'creationStage', value)} disabled={submitting}/></div>
            {project.engine === 'web' && <div><span>制作质量</span><QualitySelector value={quality} onChange={value => setTeamField(optionsStore, 'quality', value)} disabled={submitting}/></div>}
          </div>
          {workflow === 'custom' && <WorkflowSteps value={workflowSteps} onChange={value => setTeamField(optionsStore, 'workflowSteps', value)} productionRoute={productionRoute} disabled={submitting}/>}
          <CreationCapabilities engine={project.engine} mode={mode} teamId={teamId} roles={roles} expertRoles={expertRoles}
            onExperts={value => { optionsTouched.current = true; setTeamField(optionsStore, 'expertRoles', value) }} generation={generation}
            onGeneration={value => { optionsTouched.current = true; setTeamField(optionsStore, 'generation', value) }} route={productionRoute} disabled={submitting}/>
          {routeIssue && <p role="alert" className="warning small">{routeIssue}</p>}
        </Modal>}
        {briefDraft && <Modal className="request-brief" title={<><ClipboardCheck size={18}/>本轮验证卡</>} onClose={() => setBriefDraft(null)}
          footer={<>
            {validationBrief && <button type="button" className="text-button danger-hover" disabled={submitting} onClick={() => { setTeamField(optionsStore, 'validationBrief', null); setBriefDraft(null) }}>移除验证卡</button>}
            <button type="button" className="secondary" onClick={() => setBriefDraft(null)}>取消</button>
            <button type="button" className="primary" disabled={submitting || !!draftIssue} onClick={() => { setTeamField(optionsStore, 'validationBrief', normalizeBrief(briefDraft)); setBriefDraft(null) }}>{validationBrief ? '保存修改' : '添加到本轮'}</button>
          </>}>
          <ValidationBriefFields value={briefDraft} onChange={setBriefDraft} disabled={submitting}/>
          {draftIssue && <p role="status">{draftIssue}</p>}
        </Modal>}
      </div>

      {workspace ? <ChatInspector open={detailsOpen && !chatFocused} compact={workspace.compact} onClose={closeDetails}>
        {inspector}
      </ChatInspector> : <aside className="inspector" aria-label="制作面板">{inspector}</aside>}
      {replayRunId && <RunReplayPlayer key={replayRunId} runId={replayRunId} onClose={() => setReplayRunId(null)} />}
    </div>
  )
}

function compact(n: number | undefined): string {
  if (!n) return '—'
  return n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString()
}
