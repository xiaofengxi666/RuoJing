import type { EngineId } from '../../types'
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type SetStateAction } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Blocks,
  Box,
  Check,
  FolderPlus,
  Gamepad2,
  Globe,
  Layers3,
  LoaderCircle,
  MessageCircle,
  Package,
  Palette,
  RefreshCw,
  Rocket,
  Settings2,
  Sparkles,
  Workflow,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useMeta } from '../../meta'
import { CapabilityPreflight, useCreationPreflight } from '../shared/CapabilityPreflight'
import { useComposerSkills } from '../team/useComposerSkills'
import { engineForSkill, expertForSkill, prepareSkillInputs, recipientLabel, selectSkill, skillFitsRoster, skillRoster, skillSupportsScope } from '../../skill-inputs'
import SkillParameterFields from '../ecosystem/SkillParameterFields'
import type { Role, SkillInputValues } from '../../types'
import type { AgentRuntime, Dimension, GameQuality, Project, ProductionRoute, RunMode, Skill, TeamProfile, WorkflowMode, WorkflowStep } from '../../types'
import { productionRouteIssue, routeForEngine } from '../../production-route'
import ProductionRouteSelect from './ProductionRouteSelect'
import CreationCapabilities, { CreationModeSelect } from './CreationCapabilities'
import type { GenerationOptions } from '../../types'
import WorkflowSteps from '../team/WorkflowSteps'
import QualitySelector from './QualitySelector'
import { selectableQuality } from '../../production-quality'
import CreationStageSelect from './CreationStageSelect'
import ValidationBriefEditor from './ValidationBriefEditor'
import { briefError, normalizeBrief } from '../../iteration'
import { runtimeBudgetIssue, runtimeForMode } from '../../agent-runtimes'
import AgentRuntimeSelect from '../team/AgentRuntimeSelect'
import type { CreationStage, ValidationBrief } from '../../types'
import { engineIcon, engineShort, engineerFor, fmtRelative } from '../../ui'
import { exportTargets } from '../../toolchains'
import type { SettingsTab } from '../settings/SettingsPage'
import Mascot from '../shared/Mascot'
import HomeHero from './HomeHero'
import HomeDiscussion from './HomeDiscussion'
import { discussionPerspective } from '../../creation-discussion'
import { useHomeDiscussion } from './useHomeDiscussion'
import './home-discussion.css'
import { HomeSkillCards, HomeSkillMenu, matchesSkill, skillIcon, skillSample } from './HomeSkills'
import './home-skills.css'
import ComposerPlusMenu, { type PlusEntry } from '../team/ComposerPlusMenu'
import { useExpertMenu } from '../team/ExpertMenu'
import { useAttachments, type DraftAttachment } from '../team/ComposerAttachments'
import CreationSelect from './CreationSelect'
import ExampleShelf from './ExampleShelf'
import TemplateShelf from './TemplateShelf'
import TemplateSuggestions from './TemplateSuggestions'
import { useKnowledgeToggle } from '../team/KnowledgeToggle'
import { useRunModeMenu } from '../team/PlanReviewCard'
import './creation-workbench.css'
import ComposerPermissions, { useComposerPermission } from '../team/ComposerPermissions'
import { useVoiceInput } from '../team/useVoiceInput'
import { useComputerUseCommand } from '../team/useComputerUseCommand'
import type { PermissionMode } from '../../types'

export type CreationRequest = {
  permission_mode?: PermissionMode
  creation_stage?: CreationStage
  validation_brief?: ValidationBrief | null
  quality?: GameQuality
  prompt: string
  engine: EngineId
  dimension: Dimension
  mode: RunMode
  runtime?: AgentRuntime
  workflow?: WorkflowMode
  workflow_steps?: WorkflowStep[]
  production_route?: ProductionRoute
  expert_roles?: string[]
  generation_options?: GenerationOptions
  role?: string
  skill_ids?: string[]
  skill_inputs?: SkillInputValues[]
  team_id?: string
  review_plan?: boolean
  goal_mode?: boolean
  knowledge_enabled?: boolean
  attachments?: DraftAttachment[]
}

type Props = {
  projects: Project[]
  busy: boolean
  onStart: (req: CreationRequest) => void
  onOpenProject: (pid: string) => void
  onProjects: () => void
  onTemplates?: () => void
  onNewProject: () => void
  onSettings: (tab?: SettingsTab | 'extensions') => void
  initialTeam?: TeamProfile
  initialSkill?: Skill
  initialExpert?: Role
  initialEngine?: string
  onSkills: () => void
  onExampleCreated: (project: Project, prompt?: string) => void
}

type Starter = {
  id: string
  icon: LucideIcon
  name: string
  desc: string
  shortcut?: string
  engine: string
  dimension: Dimension
  roles: string
  sample: string
  /** 选中时星灵说的话 */
  cheer: string
}

const STARTERS: Starter[] = [
  {
    id: 'web-game',
    icon: Globe,
    name: '网页小游戏',
    shortcut: '像素跳跃',
    desc: '浏览器即开即玩的 HTML5 小游戏',
    engine: 'web',
    dimension: '2d',
    roles: '策划、原画师、网页工程师、QA',
    sample: '做一个像素风横版跳跃小游戏：主角是一只会二段跳的猫，收集星星、躲避尖刺，三关后通关。',
    cheer: '网页小游戏！先试玩，再把作品发布给朋友～',
  },
  {
    id: 'godot-2d',
    icon: Gamepad2,
    name: 'Godot 2D 游戏',
    desc: '用 GDScript 实现的 2D 玩法',
    engine: 'godot',
    dimension: '2d',
    roles: '策划、Godot 工程师、QA',
    sample: '用 Godot 做一个俯视角射击小游戏：WASD 移动、鼠标瞄准射击，敌人一波波刷新，坚持 3 分钟获胜。',
    cheer: 'Godot 2D，手感交给工程师慢慢调～',
  },
  {
    id: 'godot-3d',
    icon: Box,
    name: 'Godot 3D 场景',
    shortcut: '小岛探索',
    desc: '3D 关卡、角色控制与镜头',
    engine: 'godot',
    dimension: '3d',
    roles: '策划、建模师、Godot 工程师',
    sample: '做一个 3D 低多边形小岛探索 demo：第三人称控制角色，岛上有 5 颗可拾取的宝石，全部收集后显示胜利。',
    cheer: '去 3D 世界冒险啦，镜头我帮你盯着～',
  },
  {
    id: 'art',
    icon: Palette,
    name: '角色与美术',
    shortcut: '角色美术',
    desc: '统一风格的精灵、背景与 UI',
    engine: 'web',
    dimension: '2d',
    roles: '原画师',
    sample: '为一款蒸汽朋克风格的横版游戏生成美术资源：主角精灵、3 种敌人、两张关卡背景和一套 UI 按钮。',
    cheer: '原画师上场！整套风格会保持统一哦～',
  },
  {
    id: 'props',
    icon: Package,
    name: '3D 道具建模',
    desc: 'Blender 参数化建模，导出 glb',
    engine: 'godot',
    dimension: '3d',
    roles: '建模师',
    sample: '建模一组低多边形风格的地牢道具：木质宝箱、火把、石柱和铁门，导出 glb 供游戏使用。',
    cheer: '建模师在磨刻刀了，道具马上成形～',
  },
  {
    id: 'full',
    icon: Rocket,
    name: '完整游戏项目',
    desc: '从 GDD 到可玩版本的全流程',
    engine: 'godot',
    dimension: '2d',
    roles: '制作人统筹全部专家',
    sample: '做一个完整的塔防游戏：先写 GDD，再制作美术、5 种防御塔与 3 种敌人、10 波关卡，最后由 QA 验收。',
    cheer: '完整项目！制作人会先写好 GDD 再开工～',
  },
]

export const HOME_DRAFT_KEY = 'ruojing.homeDraft'
const HOME_ENGINE_KEY = 'ruojing.homeEngine'
const HOME_DIMENSION_KEY = 'ruojing.homeDimension'
const HOME_MODE_KEY = 'ruojing.homeMode'
const HOME_QUALITY_KEY = 'ruojing.homeQuality'
const HOME_ROUTE_KEY = 'ruojing.homeProductionRoute'
const HOME_ADVANCED_KEY = 'ruojing.homeAdvanced'
const dslExportNames = exportTargets('dsl').map(([id]) => engineShort(id)).join('、')

function SettingField({ label, children }: { label: string; children: ReactNode }) {
  return <div className="home-setting-field"><span>{label}</span>{children}</div>
}

export default function HomePage({ projects, busy, onStart, onOpenProject, onProjects, onTemplates, onNewProject, onSettings, initialTeam, initialSkill, initialExpert, initialEngine, onSkills, onExampleCreated }: Props) {
  const { engines, roles, llm, blender, settings, cloudModel, modelSetupRequired, promptForModel } = useMeta()
  const input = useRef<HTMLTextAreaElement>(null)
  const composer = useRef<HTMLFormElement>(null)
  const [advanced, setAdvanced] = useState(() => !!initialTeam || localStorage.getItem(HOME_ADVANCED_KEY) === 'true')
  const toggleAdvanced = () => setAdvanced(value => {
    localStorage.setItem(HOME_ADVANCED_KEY, String(!value))
    return !value
  })
  const [discussing, setDiscussing] = useState(false)
  const discussion = useHomeDiscussion()
  // Preview an unsent idea in an empty production box without persisting it as a production draft.
  const [production, setProduction] = useState(() => localStorage.getItem(HOME_DRAFT_KEY) || null)
  const prompt = production ?? (discussing ? '' : discussion.draft)
  const setPrompt = (next: SetStateAction<string>) => setProduction(current =>
    typeof next === 'function' ? next(current ?? discussion.draft) : next)
  const [prepared, setPrepared] = useState(false)
  const permission = useComposerPermission()
  const [selectedRuntime, setRuntime] = useState<AgentRuntime>('native')
  const computerUse = useComputerUseCommand(discussing ? '' : prompt, setPrompt, input, { permissionMode: permission.mode,
    runtime: selectedRuntime, disabled: busy || discussing, onConfigure: () => onSettings('extensions') })
  const voice = useVoiceInput({ onChange: discussing ? discussion.setDraft : setPrompt, disabled: busy || !!discussion.pending })
  const [selectedStage, setSelectedStage] = useState<CreationStage | null>(null)
  const [validationBrief, setValidationBrief] = useState<ValidationBrief | null>(null)
  const validationError = briefError(validationBrief)
  const [starterId, setStarterId] = useState<string | null>(null)
  const [skillDraft, setSkillDraft] = useState<SkillInputValues | undefined>(() => initialSkill && selectSkill(initialSkill))
  const skillId = skillDraft?.skill_id ?? null
  const [skillMenu, setSkillMenu] = useState<{ query: string; index: number } | null>(null)
  const [launcher, setLauncher] = useState<'skills' | 'starters'>('skills')
  const [engineId, setEngineId] = useState(() => {
    const preferred = initialTeam?.engine ?? initialEngine ?? localStorage.getItem(HOME_ENGINE_KEY) ?? ''
    return initialSkill ? engineForSkill(initialSkill, preferred, engines, initialExpert) : preferred
  })
  const browserGame = engineId === 'web' || engineId === 'dsl'
  const creationStage = selectedStage ?? (browserGame && !validationBrief ? 'deliver' : 'prototype')
  const [teamId, setTeamId] = useState(initialTeam?.id ?? '')
  const [dimension, setDimension] = useState<Dimension>(() => initialSkill?.marketplace?.suggested_dimension
    ?? (localStorage.getItem(HOME_DIMENSION_KEY) as Dimension | null) ?? '2d')
  const [quality, setQuality] = useState<GameQuality>(() => selectableQuality(localStorage.getItem(HOME_QUALITY_KEY)))
  const hasSavedQuality = useRef(localStorage.getItem(HOME_QUALITY_KEY) !== null)
  const qualityInitialized = useRef(false)
  const [preferredMode, setMode] = useState<RunMode>(() => {
    if (initialTeam || initialExpert?.id === 'producer') return 'team'
    if (initialExpert) return 'expert'
    return (localStorage.getItem(HOME_MODE_KEY) as RunMode | null) ?? 'agent'
  })
  const mode = computerUse.active ? computerUse.isBlender ? 'expert' : 'agent' : preferredMode
  const activeTeam = mode === 'team' ? teamId || undefined : undefined
  const { skills, loading: skillsLoading, error: skillsError, reload: loadSkills } = useComposerSkills(undefined, activeTeam)
  const runtime = runtimeForMode(selectedRuntime, mode)
  const [expertRoles, setExpertRoles] = useState<string[] | null>(null)
  const [generation, setGeneration] = useState<GenerationOptions>({ image: false, model3d: false })
  const [preferredWorkflow, setWorkflow] = useState<WorkflowMode>('auto')
  const workflow = computerUse.active ? 'auto' : preferredWorkflow
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>(['viewer'])
  const [routePreference, setRoutePreference] = useState<ProductionRoute>(() => {
    const saved = localStorage.getItem(HOME_ROUTE_KEY)
    return saved === 'auto' || saved === 'blender' || saved === 'html' ? saved : 'engine'
  })
  const productionRoute = computerUse.active ? computerUse.isBlender ? 'blender' : 'auto' : routeForEngine(routePreference, engineId)
  const [preferredRole, setRole] = useState(initialExpert?.id === 'producer' ? '' : initialExpert?.id ?? '')
  const role = computerUse.active ? computerUse.isBlender ? 'modeler' : '' : preferredRole
  // 本次提交是否还在进行：成功会离开首页，留在首页时 busy 结束即没能出发（星灵据此反应）
  const [launched, setLaunched] = useState(false)

  useEffect(() => {
    if (!skillMenu) return
    const closeOutside = (event: PointerEvent) => {
      if (!composer.current?.contains(event.target as Node) || (event.target instanceof Element && event.target.closest('.creation-select-trigger, .plus-trigger'))) setSkillMenu(null)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [!!skillMenu])

  // Initialize once; a later metadata refresh must not overwrite an in-progress idea.
  useEffect(() => {
    if (!settings || qualityInitialized.current) return
    if (!hasSavedQuality.current) setQuality(selectableQuality(settings.creation.quality))
    qualityInitialized.current = true
  }, [settings])

  useEffect(() => {
    if (engines.length === 0 || !settings || engines.some(engine => engine.id === engineId)) return
    const savedEngine = localStorage.getItem(HOME_ENGINE_KEY)
    if (!savedEngine) {
      setEngineId(settings.creation.engine)
      setDimension(settings.creation.dimension)
      if (!initialTeam && !initialExpert) setMode(settings.creation.mode)
    }
  }, [engines, engineId, settings, initialExpert, initialTeam])

  // 自动保存草稿和配置项到 localStorage
  useEffect(() => {
    if (production !== null) localStorage.setItem(HOME_DRAFT_KEY, production)
  }, [production])

  useEffect(() => {
    if (engineId) localStorage.setItem(HOME_ENGINE_KEY, engineId)
  }, [engineId])

  useEffect(() => {
    localStorage.setItem(HOME_DIMENSION_KEY, dimension)
  }, [dimension])

  useEffect(() => {
    localStorage.setItem(HOME_MODE_KEY, preferredMode)
  }, [preferredMode])

  useEffect(() => {
    localStorage.setItem(HOME_QUALITY_KEY, quality)
  }, [quality])

  useEffect(() => { if (!busy) setLaunched(false) }, [busy])

  const experts = useMemo(() => roles.filter((r) => r.id !== 'producer'), [roles])
  useEffect(() => {
    if (computerUse.active || !experts.length || !engineId) return
    if (role) {
      const current = experts.find(expert => expert.id === role)
      if (current?.engines?.length && !current.engines.includes(engineId)) setRole(engineerFor(engineId))
      return
    }
    if (mode === 'expert' && initialSkill?.roles.length) {
      const matching = expertForSkill(initialSkill, experts, engineId)
      if (matching) { setRole(matching); return }
      setMode('team')
    }
    setRole(experts.find(expert => !expert.engines?.length || expert.engines.includes(engineId))?.id ?? '')
  }, [experts, role, mode, initialSkill, engineId, computerUse.active])

  const engine = engines.find((e) => e.id === engineId)
  const dims: Dimension[] = engine?.dimensions ?? ['2d', '3d']
  useEffect(() => {
    if (!dims.includes(dimension)) setDimension(dims[0])
  }, [dims, dimension])

  const starter = STARTERS.find((s) => s.id === starterId)
  const skill = skills?.find(s => s.id === skillId)
  const preparedSkill = prepareSkillInputs(skill, skillDraft)
  const SkillIcon = skill ? skillIcon(skill) : Blocks
  // The backend adapts engine-specific experts before validating Skill scope.
  const fittedRole = (id: string, targetEngine: string) => {
    const spec = roles.find(item => item.id === id)
    return spec?.engines?.length && !spec.engines.includes(targetEngine)
      ? engineerFor(targetEngine)
      : id
  }
  const effectiveRole = fittedRole(role, engineId)
  const slashQuery = /^\/[^\s]*$/.test(prompt)
  const expertMenu = useExpertMenu({ engine: engineId, mode, role, teamId, experts, disabled: busy || computerUse.active,
    onMode: value => { setMode(value); if (value === 'agent' || value === 'expert' && workflow === 'direct') setWorkflow('auto') },
    onRole: setRole, onTeam: value => { setTeamId(value); if (value && workflow === 'direct') setWorkflow('auto') } })
  const runMode = useRunModeMenu(mode === 'auto' || mode === 'team', busy)
  const knowledge = useKnowledgeToggle(busy)
  const attachments = useAttachments({ disabled: busy || !!discussion.pending, effects: { dimension, context: prompt } })
  useEffect(() => {
    if (attachments.items.length) input.current?.focus()
  }, [attachments.items.length])
  const runtimeIssue = runtimeBudgetIssue(runtime, settings?.agent.max_run_tokens, validationBrief?.max_tokens)
  const routeIssue = productionRouteIssue(productionRoute, mode, role)
    || ((mode === 'team' || mode === 'auto') && !teamId && expertRoles !== null
      ? !expertRoles.length ? '请至少选择一位专家。' : productionRoute === 'blender' && !expertRoles.includes('modeler') ? 'Blender 制作需要勾选 3D 建模师。' : '' : '')
  const selectedExperts = (mode === 'team' || mode === 'auto') && !activeTeam ? expertRoles ?? undefined : undefined
  const roster = skillRoster(roles, engineId, { mode, role, route: productionRoute, selected: selectedExperts,
    team: activeTeam ? expertMenu.team : undefined })
  const availableSkills = activeTeam || selectedExperts
    ? skills?.filter(item => skillSupportsScope(item, undefined, engineId) && skillFitsRoster(item, roster)) ?? null : skills
  const enabledSkills = availableSkills?.filter(item => item.enabled) ?? []
  const skillMatches = enabledSkills.filter(item => matchesSkill(item, skillMenu?.query ?? ''))
  const skillIndex = Math.min(skillMenu?.index ?? 0, Math.max(skillMatches.length - 1, 0))
  const skillIssue = !skillId ? '' : !skill || !skill.enabled ? '所选 Skill 已停用或删除，请重新选择。'
    : skill.engines.length && !skill.engines.includes(engineId) ? `「${skill.name}」适用于 ${skill.engines.map(engineShort).join('、')}，请调整引擎或重新选择 Skill。`
    : mode === 'expert' && skill.roles.length && !skill.roles.includes(effectiveRole) ? `「${skill.name}」不适用于当前引擎下的${roles.find(item => item.id === effectiveRole)?.name || '专家'}，请调整引擎、专家或 Skill。`
    : !skillFitsRoster(skill, roster) ? `「${skill.name}」在本次团队中没有适用的专家，请调整成员、制作方式或技能。` : preparedSkill.error ?? ''
  const preflight = useCreationPreflight(!discussing && engine && !routeIssue && !skillIssue && (skill || activeTeam)
    ? { engine: engine.id, mode, runtime, role: mode === 'expert' ? role : undefined, team_id: activeTeam,
        expert_roles: selectedExperts, skill_ids: preparedSkill.skill_ids, generation_options: generation,
        production_route: productionRoute, workflow, workflow_steps: workflow === 'custom' ? workflowSteps : undefined }
    : undefined)
  const canSend = !computerUse.blocked && !busy && !voice.active && !routeIssue && !runtimeIssue && !slashQuery && !skillIssue && !preflight.blocked && !(mode === 'team' && expertMenu.teamIssue) && (!skillId || (!skillsLoading && !skillsError)) && prompt.trim().length >= 2 && !!engineId && (mode !== 'expert' || !!role) && (workflow !== 'custom' || workflowSteps.length > 0)

  const chooseStarter = (s: Starter) => {
    setStarterId(s.id)
    setPrompt(current => current.trim() && !/^\/[^\s]*$/.test(current) ? current : s.sample)
    // Fall back to the web engine when the template's engine is not installed.
    const target = engines.find((e) => e.id === s.engine)
    setTeamId('')
    setExpertRoles(null)
    setEngineId(target && !target.available && engines.some((e) => e.id === 'web' && e.available) ? 'web' : s.engine)
    setDimension(s.dimension)
    setMode(s.id === 'art' || s.id === 'props' ? 'expert' : 'team')
    if (s.id === 'art') setRole('artist')
    if (s.id === 'props') setRole('modeler')
    input.current?.focus()
  }

  const chooseSkill = (s: Skill, fill = false) => {
    if (busy || !s.enabled) return
    setSkillDraft(previous => previous?.skill_id === s.id && previous.version === s.version ? previous : selectSkill(s))
    setStarterId(null)
    setPrompt(current => {
      const kept = /^\/[^\s]*$/.test(current) ? '' : current
      return fill && !kept.trim() ? skillSample(s) : kept
    })
    const selectedExpert = mode === 'expert' ? experts.find(expert => expert.id === role && skillSupportsScope(s, expert)) : undefined
    const targetEngine = engineForSkill(s, engineId, engines, selectedExpert)
    if (targetEngine !== engineId) { setEngineId(targetEngine); setTeamId(''); setExpertRoles(null) }
    if (s.marketplace?.suggested_dimension) setDimension(s.marketplace.suggested_dimension)
    if (mode === 'expert' && s.roles.length && !s.roles.includes(fittedRole(role, targetEngine))) {
      const nextRole = expertForSkill(s, experts, targetEngine)
      if (nextRole) setRole(nextRole)
      else setMode('team')
    }
    setSkillMenu(null)
    input.current?.focus()
  }

  const autoSkills = () => {
    setSkillDraft(undefined)
    setSkillMenu(null)
    setPrompt(current => /^\/[^\s]*$/.test(current) ? '' : current)
    input.current?.focus()
  }

  const skillKeys = (e: KeyboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || computerUse.onKeyDown(e)) return
    if (skillMenu) {
      if (e.key === 'Escape') { e.preventDefault(); setSkillMenu(null); input.current?.focus(); return }
      if (skillMatches.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        e.preventDefault()
        const index = (skillIndex + (e.key === 'ArrowDown' ? 1 : -1) + skillMatches.length) % skillMatches.length
        setSkillMenu({ ...skillMenu, index })
        document.getElementById(`home-skill-option-${skillMatches[index].id}`)?.scrollIntoView({ block: 'nearest' })
        return
      }
      if ((e.key === 'Enter' && !e.ctrlKey && !e.metaKey) || (e.key === 'Tab' && !e.shiftKey && skillMatches.length > 0)) {
        e.preventDefault()
        if (!skillsLoading && !skillsError && skillMatches[skillIndex]) chooseSkill(skillMatches[skillIndex])
        return
      }
    }
    if (e.currentTarget === input.current && e.key === 'Backspace' && skillId && e.currentTarget.selectionStart === 0 && e.currentTarget.selectionEnd === 0) { setSkillDraft(undefined); return }
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (!e.repeat) submit() }
  }

  const manageSkills = () => { setSkillMenu(null); onSkills() }
  const plusEntries: PlusEntry[] = [
    ...attachments.entries,
    { kind: 'divider', id: 'attachments' },
    ...computerUse.entries,
    { kind: 'submenu', id: 'skills', label: '技能', icon: Blocks, value: skill?.name ?? '自动匹配', searchPlaceholder: '搜索技能名称或描述…',
      groups: [{ options: [
        { id: 'auto', label: '自动匹配', description: '按需求自动选用合适的 Skill', icon: Sparkles, checked: !skillId, onSelect: autoSkills },
        ...(skillsLoading || skillsError ? [] : enabledSkills.map(s => ({ id: s.id, label: s.name, description: s.description, icon: skillIcon(s), checked: s.id === skillId, onSelect: () => chooseSkill(s) }))),
      ] }],
      note: skillsError ? `Skill 加载失败：${skillsError}` : skillsLoading ? '正在读取 Skill…' : !enabledSkills.length ? '暂无已启用的 Skill，可在管理中添加或启用。' : undefined, warning: !!skillsError,
      actions: [...(skillsError ? [{ label: '重新加载 Skill', icon: RefreshCw, onClick: () => void loadSkills() }] : []), { label: '管理 Skill', icon: Settings2, onClick: manageSkills }] },
    ...(!computerUse.active ? [expertMenu.entry] : []),
    { kind: 'divider', id: 'modes' },
    ...runMode.entries, knowledge.entry,
  ]

  const missingModel = runtime === 'native' && llm?.configured === false
  const setupAction = missingModel && (modelSetupRequired || !prompt.trim()) && !busy && !voice.active
  const setupLabel = cloudModel?.enabled ? (cloudModel.signed_in ? '使用云模型' : '登录云模型') : '配置模型'
  const actionLabel = setupAction ? setupLabel : computerUse.active ? '发送应用任务' : '开始制作'
  const configureModel = () => {
    if (!promptForModel()) onSettings('llm')
  }

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (discussing) return
    if (setupAction) return configureModel()
    if (!canSend || !engine || validationError) return
    setSkillMenu(null)
    setLaunched(true)
    onStart({ prompt: prompt.trim(), permission_mode: mode === 'agent' && runtime === 'jiuwenswarm' ? 'auto' : permission.mode, creation_stage: creationStage, validation_brief: normalizeBrief(validationBrief), engine: engine.id, dimension, mode, runtime, workflow, production_route: productionRoute, expert_roles: (mode === 'team' || mode === 'auto') && !teamId ? expertRoles ?? undefined : undefined, generation_options: generation, workflow_steps: workflow === 'custom' ? workflowSteps : undefined, quality: browserGame ? quality : undefined, role: mode === 'expert' ? role : undefined, skill_ids: preparedSkill.skill_ids, skill_inputs: preparedSkill.skill_inputs, team_id: mode === 'team' && teamId ? teamId : undefined, review_plan: runMode.reviewPlan, goal_mode: runMode.goalMode, knowledge_enabled: knowledge.enabled, attachments: attachments.items.length ? attachments.items : undefined })
  }

  const switchLocked = busy || voice.active || !!discussion.pending
  const switchIntent = (next: boolean) => {
    if (next === discussing || switchLocked) return
    setSkillMenu(null)
    computerUse.inputProps.onBlur()
    if (next) {
      if (!discussion.turns.length && !discussion.draft) discussion.setDraft(prompt)
      if (production === '') setProduction(null)
    }
    setDiscussing(next)
  }
  const prepareProduction = (draft: string) => {
    setPrompt(draft)
    setPrepared(true)
    setDiscussing(false)
    requestAnimationFrame(() => {
      const field = input.current
      if (!field) return
      field.focus({ preventScroll: true })
      field.setSelectionRange(0, 0)
      field.scrollTop = 0
      field.closest('.home')?.scrollTo({ top: 0 })
    })
  }

  const godot = engines.find((e) => e.id === 'godot')
  const web = engines.find((e) => e.id === 'web')
  const status = [
    { name: 'Godot', ok: !!godot?.available },
    { name: 'HTML5', ok: !!web?.available },
    { name: 'Blender', ok: blender },
  ]

  return (
    <section className="home" data-intent={discussing ? 'discuss' : 'produce'}>
      <HomeHero inputRef={input} discussing={discussing} computerUse={computerUse.active} engineLabel={engineId ? `${engineShort(engineId)} · ${dimension.toUpperCase()}` : ''} expandedSettings={!discussing && advanced} mascot={!discussing && <Mascot
        pick={skill ? { key: `skill:${skill.id}`, line: `「${skill.name}」，好眼光！我记住啦～` } : starter ? { key: `starter:${starter.id}`, line: starter.cheer } : null}
        draft={prompt} ready={canSend && !setupAction && !validationError} launching={launched && busy}
      />}>
      {discussing ? <HomeDiscussion discussion={discussion} inputRef={input} attachments={attachments} voice={voice}
        projects={projects} busy={busy} setupLabel={llm?.configured === false ? setupLabel : ''} configureModel={configureModel}
        expertMenu={expertMenu.entry} perspective={discussionPerspective(mode, role, selectedExperts, expertMenu.team)}
        unavailable={mode === 'team' && expertMenu.teamIssue || mode === 'expert' && !role}
        productionPrompt={prompt} onHandoff={prepareProduction}/> : <>
      <form ref={composer} className="composer hero-composer" onSubmit={submit} {...attachments.dropProps}>
        {attachments.input}
        {attachments.chips}
        {prepared && <div className="discussion-prepared" role="status"><Check size={15}/>已整理为草稿，可编辑后再开始制作。
          <button type="button" className="icon-btn" aria-label="关闭草稿提示" onClick={() => setPrepared(false)}><X size={14}/></button></div>}
        {skill && (
          <div className="composer-skill">
            <span className="skill-tag">
              <SkillIcon size={14} />
              <span className="skill-tag-kind">Skill</span>
              <span className="home-skill-tag-name">{skill.name}</span>
              <button type="button" disabled={busy} aria-label={`移除技能 ${skill.name}`} onClick={autoSkills}>
                <X size={12} />
              </button>
            </span>
            <small>{recipientLabel(skill, roster) || skill.description}</small>
          </div>
        )}
        {skill && skillDraft && <SkillParameterFields skill={skill} draft={skillDraft} disabled={busy} onChange={setSkillDraft}/>}
        {starter && <div className="composer-skill"><span className="skill-tag"><starter.icon size={14}/><span className="skill-tag-kind">模板</span>{starter.name}<button type="button" disabled={busy} aria-label={`移除模板 ${starter.name}`} onClick={() => setStarterId(null)}><X size={12}/></button></span><small>{starter.desc}</small></div>}
        {skillIssue && <div className="home-skill-issue" role="alert"><span>{skillIssue}</span><button type="button" disabled={busy} onClick={autoSkills}>恢复自动匹配</button></div>}
        <span id="creation-hint" hidden>{computerUse.active ? '输入 [应用名] 指定应用' : '输入 / 选择技能，@ 操作应用'}，Ctrl + Enter {actionLabel}</span>
        <textarea
          ref={input}
          id="home-idea"
          aria-label={computerUse.active ? '应用任务' : '游戏创意'}
          onPaste={attachments.onPaste}
          rows={3}
          maxLength={8000}
          value={prompt}
          disabled={busy}
          aria-describedby="creation-hint"
          onChange={(e) => {
            const value = e.target.value
            if (!value.trim()) setPrepared(false)
            setPrompt(value)
            computerUse.suggest(value)
            const slash = /^\/([^\s]*)$/.exec(value)
            setSkillMenu(slash ? { query: slash[1], index: 0 } : null)
          }}
          onKeyDown={skillKeys}
          {...computerUse.inputProps}
          aria-controls={skillMenu ? 'home-skill-options' : computerUse.inputProps['aria-controls']}
          aria-activedescendant={skillMenu && skillMatches.length ? `home-skill-option-${skillMatches[skillIndex].id}` : computerUse.inputProps['aria-activedescendant']}
          placeholder={computerUse.active ? '要在哪个应用中完成什么任务？' : '例如，做一个像素风跳跃游戏，踩着云朵收集星星，在天黑前到达山顶…'}
        />
        {!attachments.items.length && !computerUse.active && !prompt.trim() && !skillId && !starterId && (
          <div className="home-prompt-ideas" role="group" aria-label="灵感模板">
            {STARTERS.filter(item => item.shortcut).map(item => (
              <button key={item.id} type="button" disabled={busy} onClick={() => chooseStarter(item)} title={item.sample}>
                <item.icon size={14} aria-hidden="true"/>{item.shortcut}
              </button>
            ))}
          </div>
        )}
        {computerUse.suggestions}
        {computerUse.feedback}
        {voice.feedback}
        <div className="moon-context">
          {mode !== 'agent' && expertMenu.chip}
          {runMode.chips}{knowledge.chip}
          {(mode === 'team' || mode === 'auto') && runtime !== 'native' && settings?.llm.team_fusion.enabled &&
            <span className="muted small" role="status">本次使用外部 CLI 模型，未启用若境专家团混合模式。</span>}
        </div>
        <div className="composer-bar moon-toolbar">
          <div className="moon-tools" data-permission={permission.mode}>
            <ComposerPlusMenu onOpen={computerUse.refresh} entries={plusEntries} disabled={busy}/>
            {runtime === 'jiuwenswarm' && mode === 'agent'
              ? <span className="muted" title="工具权限由 JiuwenSwarm Gateway 管理；ACP 授权请求需在 Gateway 侧预先配置">Gateway 工具权限</span>
              : <ComposerPermissions value={permission.mode} onChange={permission.change} disabled={busy} askDisabled={runtime === 'deepseek_harness'}/>}
            <CreationModeSelect value={mode} onChange={value => { setMode(value); if (value !== 'team') setTeamId(''); if (value === 'agent' || value === 'expert' && workflow === 'direct') setWorkflow('auto') }} disabled={busy || computerUse.active}/>
            {browserGame && !computerUse.active && <CreationStageSelect value={creationStage} onChange={setSelectedStage} disabled={busy}/>}
            <AgentRuntimeSelect mode={mode} value={runtime} disabled={busy}
              onChange={value => { setRuntime(value); if (value === 'deepseek_harness' && permission.mode === 'ask') permission.change('auto') }}/>
          </div>
          <div className="moon-actions">
            <button type="button" className="text-button creation-options-toggle" title="高级设置" aria-expanded={advanced} aria-controls="home-advanced-options" onClick={toggleAdvanced}><Settings2 size={15}/>高级设置</button>
            {voice.button}
            <button type="submit" className="primary creation-start" aria-label={busy ? '正在创建' : actionLabel}
              title={setupAction ? setupLabel : 'Ctrl + Enter 发送'} disabled={!setupAction && (!canSend || !!validationError)}>
              {busy ? '正在创建' : actionLabel}{busy ? <LoaderCircle className="spin" size={17} /> : <ArrowRight size={16} />}
            </button>
          </div>
        </div>
        {!advanced && validationBrief && <p className="iteration-source">本次已填写验证卡，可在高级设置中查看。</p>}
        {validationError && <p role="status" className="iteration-source">{validationError}</p>}
        {expertMenu.dialog}
        {routeIssue && <p role="alert">{routeIssue}</p>}
        {runtimeIssue && <p role="alert">{runtimeIssue}</p>}
        <CapabilityPreflight result={preflight} onConfigure={onSettings}
          onEnable={id => setGeneration(current => ({ ...current, [id]: true }))}/>
        {skillMenu && <HomeSkillMenu skills={skillMatches} loading={skillsLoading} error={skillsError} selectedId={skillId} busy={busy} onSelect={s => chooseSkill(s)} onRetry={() => void loadSkills()} query={skillMenu.query} index={skillIndex} onQuery={query => setSkillMenu({ query, index: 0 })} onIndex={index => setSkillMenu(current => current ? { ...current, index } : null)} onKeys={skillKeys} onAuto={autoSkills} onManage={manageSkills}/>}
      </form>
      {engineId === 'web' && creationStage === 'deliver' && mode !== 'expert' && !activeTeam && !skillId &&
        !computerUse.active && !validationBrief && !slashQuery && workflow !== 'custom' &&
        productionRoute !== 'html' && productionRoute !== 'blender' &&
        <TemplateSuggestions prompt={prompt} dimension={dimension} busy={busy} onCreated={onExampleCreated}
          autoComponents={mode === 'agent' && runtime === 'native' && permission.mode !== 'ask' &&
            !attachments.items.length && !settings?.agent.staged_run_workspace && !settings?.agent.web_game_mind}
          freeCreation={!!settings?.agent.web_free_creation && quality === 'high' &&
            !runMode.goalMode && !settings.agent.agent_goal_loop}
          onChoose={next => { setPrompt(next); input.current?.focus() }} />}
      {attachments.effectPicker}
      </>}
      <div className="home-intent-row">
        <div className="home-intent" role="group" aria-label="创作意图">
          <button type="button" aria-pressed={discussing} disabled={switchLocked} onClick={() => switchIntent(true)} title="只聊想法，不启动制作"><MessageCircle size={16}/>对话</button>
          <button type="button" aria-pressed={!discussing} disabled={switchLocked} onClick={() => switchIntent(false)} title="设置制作方式并开始创作"><Sparkles size={16}/>制作</button>
        </div>
      </div>
      {!discussing && <>
        <form id="home-advanced-options" className="home-advanced-options" hidden={!advanced} onSubmit={submit} aria-label="制作高级设置">
          <div className="home-settings-grid">
            <SettingField label="游戏引擎">
              <CreationSelect label="游戏引擎" hint="选择适合创意的制作引擎" icon={engineIcon(engineId)} value={engineId} placeholder="正在检测引擎…" disabled={busy || !engines.length}
                onChange={value => { setEngineId(value); setTeamId(''); setExpertRoles(null); if (value !== 'web' && workflow === 'direct') setWorkflow('auto') }} options={engines.map(engine => ({ value: engine.id, label: engineShort(engine.id), icon: engineIcon(engine.id),
                  description: { web: '浏览器即开即玩，轻量分享', dsl: `.rj 源码可导出 ${dslExportNames}`, aot: '同一 Rust 核心，构建 Web 与 Windows', wechat: '开发者工具预览与小程序自动验证', android: '原生工程、调试 APK 与设备运行', godot: '开源引擎，适合独立游戏', cocos: '轻量跨平台，适合小游戏', unity: '多平台开发，丰富的工具生态', unreal: '高品质画面，构建立体世界' }[engine.id],
                  badge: engine.available ? '已就绪' : '未就绪', tone: engine.available ? 'ready' : 'warning' }))}
                actions={[{ label: '引擎与工具设置', description: '配置本机引擎与检测状态', icon: Settings2, onClick: () => onSettings('engines') }]}/>
            </SettingField>
            <SettingField label="空间维度">
              <CreationSelect<Dimension> label="维度" hint="选择游戏的空间表现" icon={dimension === '3d' ? Box : Layers3} value={dimension} onChange={setDimension} disabled={busy}
                options={([{ value: '2d', label: '2D', description: '平面世界 · 横版、俯视与像素玩法', icon: Layers3 }, { value: '3d', label: '3D', description: '立体空间 · 场景探索与空间交互', icon: Box }] as const).map(option => ({ ...option, disabled: !dims.includes(option.value), badge: !dims.includes(option.value) ? '引擎不支持' : undefined }))}/>
            </SettingField>
            <SettingField label="制作方式">
              <ProductionRouteSelect engine={engineId} value={productionRoute} blender={blender} disabled={busy || computerUse.active} issue={routeIssue}
                onChange={value => { setRoutePreference(value); localStorage.setItem(HOME_ROUTE_KEY, value) }}/>
            </SettingField>
            {mode !== 'agent' && <SettingField label="制作流程">
              <CreationSelect<WorkflowMode> label="制作流程" hint="选择自动、快速直出或自定义步骤" icon={Workflow} value={workflow} onChange={setWorkflow} disabled={busy || computerUse.active}
                options={[{ value: 'auto', label: '自动安排', description: '根据需求选择最小充分流程', icon: Sparkles },
                  { value: 'direct', label: '快速直出', description: productionRoute === 'blender' ? 'Blender 建模后接入网页，保留实际验收' : '网页工程师直接制作、自测并验收', icon: Sparkles,
                    disabled: engineId !== 'web' || mode === 'expert' || !!teamId, badge: engineId !== 'web' ? '仅 Web' : mode === 'expert' || teamId ? '使用内置流程' : undefined },
                  { value: 'default', label: '默认流程', description: '按项目类型安排标准步骤', icon: Workflow }, { value: 'custom', label: '自定义流程', description: '只执行你勾选的步骤', icon: Check }]}/>
            </SettingField>}
            {!browserGame && <SettingField label="创作阶段">
              <CreationStageSelect value={creationStage} onChange={setSelectedStage} disabled={busy}/>
            </SettingField>}
            {browserGame && <SettingField label="制作投入">
              <QualitySelector value={quality} onChange={value => { qualityInitialized.current = true; setQuality(value) }} disabled={busy}/>
            </SettingField>}
          </div>
          {workflow === 'custom' && <WorkflowSteps value={workflowSteps} onChange={setWorkflowSteps} productionRoute={productionRoute} disabled={busy}/>}
          <CreationCapabilities engine={engineId} mode={mode} teamId={teamId} roles={roles} expertRoles={expertRoles} onExperts={setExpertRoles}
            generation={generation} onGeneration={setGeneration} route={productionRoute} disabled={busy}/>
          <ValidationBriefEditor value={validationBrief} onChange={setValidationBrief} disabled={busy}/>
        </form>
      <div className="composer-foot">
        {advanced && status.map((s) => (
          <span key={s.name} className={s.ok ? 'online' : ''}>
            <i />
            {s.name} {s.ok ? '已就绪' : '未检测到'}
          </span>
        ))}
        {missingModel && !setupAction && !busy && !voice.active && (
          <button type="button" className="foot-warning" onClick={configureModel}>模型未连接 · {setupLabel}<ArrowRight size={13} aria-hidden="true"/></button>
        )}
        {!computerUse.active && engine && !engine.available && <span className="foot-warning">{engineShort(engine.id)} 未就绪：可生成工程，但无法构建运行</span>}
      </div>
      </>}
      </HomeHero>
      {!discussing && <>
      <ExampleShelf busy={busy} onCreated={onExampleCreated} />
      <TemplateShelf busy={busy} onCreated={onExampleCreated} onOpenAll={onTemplates} />

      <section className="home-professional" hidden={!advanced} aria-label="专业创作工具">
      <div className="skill-launcher">
        <div className="recent-heading">
          <div className="home-launcher-tabs" role="group" aria-label="创作起点"><button type="button" className={launcher === 'skills' ? 'active' : ''} aria-pressed={launcher === 'skills'} onClick={() => setLauncher('skills')}><Blocks size={15}/>从一个 Skill 开始</button><button type="button" className={launcher === 'starters' ? 'active' : ''} aria-pressed={launcher === 'starters'} onClick={() => setLauncher('starters')}><Sparkles size={15}/>灵感模板</button></div>
          <button type="button" className="home-skills-manage" onClick={manageSkills}><Settings2 size={14}/>管理 Skill<ArrowUpRight size={13}/></button>
        </div>
        {launcher === 'skills' ? <HomeSkillCards skills={availableSkills} loading={skillsLoading} error={skillsError} selectedId={skillId} busy={busy} onSelect={s => chooseSkill(s, true)} onRetry={() => void loadSkills()} roles={roles}/> : <><p className="home-starter-hint">选中模板设置引擎与协作方式，空白需求会填入示例。</p><div className="starter-grid">
          {STARTERS.map((s) => (
            <button
              key={s.id}
              className={'starter-card' + (s.id === starterId ? ' active' : '')}
              disabled={busy}
              aria-pressed={s.id === starterId}
              onClick={() => chooseStarter(s)}
            >
              <span className="starter-icon">
                <s.icon size={18} />
              </span>
              <strong>{s.name}</strong>
              <small>{s.desc}</small>
              <em>{s.roles}</em>
              <ArrowUpRight size={14} className="starter-arrow" />
            </button>
          ))}
        </div></>}
      </div>

      <div className="quick-actions">
        <button className="quick" onClick={onNewProject}>
          <span className="quick-icon">
            <FolderPlus size={19} />
          </span>
          新建空项目
        </button>
      </div>
      </section>

      {projects.length > 0 && (
        <section className="recent" aria-label="最近项目">
          <div className="recent-heading">
            <strong>最近项目</strong>
            <span>·</span>
            <span>{projects.length} 个项目</span>
            <button className="text-button recent-all" onClick={onProjects}>查看全部<ArrowUpRight size={14} /></button>
          </div>
          <div className="recent-grid">
            {[...projects].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 8).map((p) => {
              const Icon = engineIcon(p.engine)
              return (
                <button key={p.id} className="recent-card" onClick={() => onOpenProject(p.id)} title={p.description || p.name}>
                  <div className={'recent-thumb engine-' + p.engine}>
                    <Icon size={30} strokeWidth={1.3} />
                    <span>{p.dimension.toUpperCase()}</span>
                    {p.preview_url && <small>可试玩</small>}
                  </div>
                  <strong>{p.name}</strong>
                  <small>
                    {engineShort(p.engine)} · 更新于 {fmtRelative(p.updated_at)}
                  </small>
                </button>
              )
            })}
          </div>
        </section>
      )}
      </>}
    </section>
  )
}
