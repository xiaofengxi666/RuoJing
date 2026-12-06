import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Blocks,
  Box,
  CircleHelp,
  Check,
  Cpu,
  FolderPlus,
  Gamepad2,
  Globe,
  Layers3,
  LoaderCircle,
  Package,
  Palette,
  Puzzle,
  RefreshCw,
  Rocket,
  Settings2,
  Sparkles,
  Users,
  Wrench,
  Workflow,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useMeta } from '../meta'
import { generationOptionsForCapabilities } from '../capabilities'
import { useComposerSkills } from './useComposerSkills'
import { prepareSkillInputs, selectSkill } from '../skill-inputs'
import SkillParameterFields from './SkillParameterFields'
import type { SkillInputValues } from '../types'
import type { AgentRuntime, Dimension, GameQuality, Project, ProductionRoute, RunMode, Skill, TeamProfile, WorkflowMode, WorkflowStep } from '../types'
import { productionRouteIssue, routeForEngine } from '../production-route'
import ProductionRouteSelect from './ProductionRouteSelect'
import CreationCapabilities, { CreationModeSelect } from './CreationCapabilities'
import type { GenerationOptions } from '../types'
import WorkflowSteps from './WorkflowSteps'
import QualitySelector from './QualitySelector'
import { selectableQuality } from '../production-quality'
import CreationStageSelect from './CreationStageSelect'
import ValidationBriefEditor from './ValidationBriefEditor'
import { briefError, normalizeBrief } from '../iteration'
import { runtimeBudgetIssue, runtimeForMode } from '../agent-runtimes'
import AgentRuntimeSelect from './AgentRuntimeSelect'
import type { CreationStage, ValidationBrief } from '../types'
import { engineIcon, engineShort, engineerFor, fmtRelative } from '../ui'
import { exportTargets } from '../toolchains'
import type { SettingsTab } from './SettingsPage'
import Mascot from './Mascot'
import HomeHero from './HomeHero'
import { HomeSkillCards, HomeSkillMenu, matchesSkill, skillIcon, skillSample } from './HomeSkills'
import './home-skills.css'
import ComposerPlusMenu, { type PlusEntry } from './ComposerPlusMenu'
import { useExpertMenu } from './ExpertMenu'
import { useAttachments, type DraftAttachment } from './ComposerAttachments'
import CreationSelect from './CreationSelect'
import ExampleShelf from './ExampleShelf'
import TemplateShelf from './TemplateShelf'
import { useKnowledgeToggle } from './KnowledgeToggle'
import { useRunModeMenu } from './PlanReviewCard'
import type { CapabilityKind, CapabilitySection } from './CapabilityPage'
import './creation-workbench.css'
import ComposerPermissions, { useComposerPermission } from './ComposerPermissions'
import { useVoiceInput } from './useVoiceInput'
import type { PermissionMode } from '../types'

export type CreationRequest = {
  permission_mode?: PermissionMode
  creation_stage?: CreationStage
  validation_brief?: ValidationBrief | null
  quality?: GameQuality
  prompt: string
  engine: string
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
  onNewProject: () => void
  onSettings: (tab?: SettingsTab) => void
  onGuide: () => void
  initialTeam?: TeamProfile
  onCapability: (kind: CapabilityKind, section?: CapabilitySection) => void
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

export default function HomePage({ projects, busy, onStart, onOpenProject, onProjects, onNewProject, onSettings, onGuide, initialTeam, onCapability, onExampleCreated }: Props) {
  const { engines, roles, llm, blender, settings } = useMeta()
  const input = useRef<HTMLTextAreaElement>(null)
  const composer = useRef<HTMLFormElement>(null)
  const [advanced, setAdvanced] = useState(() => !!initialTeam || localStorage.getItem(HOME_ADVANCED_KEY) === 'true')
  const toggleAdvanced = () => setAdvanced(value => {
    localStorage.setItem(HOME_ADVANCED_KEY, String(!value))
    return !value
  })
  const [prompt, setPrompt] = useState(() => localStorage.getItem(HOME_DRAFT_KEY) ?? '')
  const permission = useComposerPermission()
  const voice = useVoiceInput({ onChange: setPrompt, disabled: busy })
  const [selectedStage, setSelectedStage] = useState<CreationStage | null>(null)
  const [validationBrief, setValidationBrief] = useState<ValidationBrief | null>(null)
  const validationError = briefError(validationBrief)
  const [starterId, setStarterId] = useState<string | null>(null)
  const [skillDraft, setSkillDraft] = useState<SkillInputValues>()
  const skillId = skillDraft?.skill_id ?? null
  const { skills, loading: skillsLoading, error: skillsError, reload: loadSkills } = useComposerSkills()
  const [skillMenu, setSkillMenu] = useState<{ query: string; index: number } | null>(null)
  const [launcher, setLauncher] = useState<'skills' | 'starters'>('skills')
  const [engineId, setEngineId] = useState(() => initialTeam?.engine ?? localStorage.getItem(HOME_ENGINE_KEY) ?? '')
  const browserGame = engineId === 'web' || engineId === 'dsl'
  const creationStage = selectedStage ?? (browserGame && !validationBrief ? 'deliver' : 'prototype')
  const [teamId, setTeamId] = useState(initialTeam?.id ?? '')
  const [dimension, setDimension] = useState<Dimension>(() => (localStorage.getItem(HOME_DIMENSION_KEY) as Dimension | null) ?? '2d')
  const [quality, setQuality] = useState<GameQuality>(() => selectableQuality(localStorage.getItem(HOME_QUALITY_KEY)))
  const hasSavedQuality = useRef(localStorage.getItem(HOME_QUALITY_KEY) !== null)
  const qualityInitialized = useRef(false)
  const [mode, setMode] = useState<RunMode>(() => initialTeam ? 'team' : (localStorage.getItem(HOME_MODE_KEY) as RunMode | null) ?? 'agent')
  const [selectedRuntime, setRuntime] = useState<AgentRuntime>('native')
  const runtime = runtimeForMode(selectedRuntime, mode)
  const [expertRoles, setExpertRoles] = useState<string[] | null>(null)
  const [generation, setGeneration] = useState<GenerationOptions>(() => generationOptionsForCapabilities({ image: false, model3d: false }, initialTeam?.capabilities ?? []))
  const [workflow, setWorkflow] = useState<WorkflowMode>('auto')
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>(['viewer'])
  const [routePreference, setRoutePreference] = useState<ProductionRoute>(() => {
    const saved = localStorage.getItem(HOME_ROUTE_KEY)
    return saved === 'auto' || saved === 'blender' || saved === 'html' ? saved : 'engine'
  })
  const productionRoute = routeForEngine(routePreference, engineId)
  const [role, setRole] = useState('')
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
    if (engineId || engines.length === 0 || !settings) return
    const savedEngine = localStorage.getItem(HOME_ENGINE_KEY)
    if (!savedEngine) {
      setEngineId(settings.creation.engine)
      setDimension(settings.creation.dimension)
      setMode(settings.creation.mode)
    }
  }, [engines, engineId, settings])

  // 自动保存草稿和配置项到 localStorage
  useEffect(() => {
    localStorage.setItem(HOME_DRAFT_KEY, prompt)
  }, [prompt])

  useEffect(() => {
    if (engineId) localStorage.setItem(HOME_ENGINE_KEY, engineId)
  }, [engineId])

  useEffect(() => {
    localStorage.setItem(HOME_DIMENSION_KEY, dimension)
  }, [dimension])

  useEffect(() => {
    localStorage.setItem(HOME_MODE_KEY, mode)
  }, [mode])

  useEffect(() => {
    localStorage.setItem(HOME_QUALITY_KEY, quality)
  }, [quality])

  useEffect(() => { if (!busy) setLaunched(false) }, [busy])

  const experts = useMemo(() => roles.filter((r) => r.id !== 'producer'), [roles])
  useEffect(() => {
    if (!role && experts.length) setRole(experts[0].id)
  }, [experts, role])

  const engine = engines.find((e) => e.id === engineId)
  const dims: Dimension[] = engine?.dimensions ?? ['2d', '3d']
  useEffect(() => {
    if (!dims.includes(dimension)) setDimension(dims[0])
  }, [dims, dimension])

  const starter = STARTERS.find((s) => s.id === starterId)
  const skill = skills?.find(s => s.id === skillId)
  useEffect(() => {
    if (skill?.capabilities?.length) {
      setGeneration(current => generationOptionsForCapabilities(current, skill.capabilities!.map(entry => entry.id)))
    }
  }, [skill?.id])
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
  const skillMatches = skills?.filter(s => s.enabled && matchesSkill(s, skillMenu?.query ?? '')) ?? []
  const skillIndex = Math.min(skillMenu?.index ?? 0, Math.max(skillMatches.length - 1, 0))
  const skillIssue = !skillId ? '' : !skill || !skill.enabled ? '所选 Skill 已停用或删除，请重新选择。'
    : skill.engines.length && !skill.engines.includes(engineId) ? `「${skill.name}」适用于 ${skill.engines.map(engineShort).join('、')}，请调整引擎或重新选择 Skill。`
    : mode === 'expert' && skill.roles.length && !skill.roles.includes(effectiveRole) ? `「${skill.name}」不适用于当前引擎下的${roles.find(item => item.id === effectiveRole)?.name || '专家'}，请调整引擎、专家或 Skill。` : preparedSkill.error ?? ''
  const slashQuery = /^\/[^\s]*$/.test(prompt)
  const expertMenu = useExpertMenu({ engine: engineId, mode, role, teamId, experts, disabled: busy,
    onMode: value => { setMode(value); if (value === 'agent' || value === 'expert' && workflow === 'direct') setWorkflow('auto') },
    onRole: setRole, onTeam: (value, selected) => { setTeamId(value); if (value && workflow === 'direct') setWorkflow('auto'); if (selected?.capabilities?.length) setGeneration(current => generationOptionsForCapabilities(current, selected.capabilities!)) } })
  const runMode = useRunModeMenu(mode === 'auto' || mode === 'team', busy)
  const knowledge = useKnowledgeToggle(busy)
  const attachments = useAttachments({ disabled: busy, effects: { dimension, context: prompt } })
  const runtimeIssue = runtimeBudgetIssue(runtime, settings?.agent.max_run_tokens, validationBrief?.max_tokens)
  const routeIssue = productionRouteIssue(productionRoute, mode, role)
    || ((mode === 'team' || mode === 'auto') && !teamId && expertRoles !== null
      ? !expertRoles.length ? '请至少选择一位专家。' : productionRoute === 'blender' && !expertRoles.includes('modeler') ? 'Blender 制作需要勾选 3D 建模师。' : '' : '')
  const canSend = !busy && !voice.active && !routeIssue && !runtimeIssue && !slashQuery && !skillIssue && !(mode === 'team' && expertMenu.teamIssue) && (!skillId || (!skillsLoading && !skillsError)) && prompt.trim().length >= 2 && !!engineId && (mode !== 'expert' || !!role) && (workflow !== 'custom' || workflowSteps.length > 0)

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
    const targetEngine = s.engines.length && !s.engines.includes(engineId)
      ? s.engines.find(id => engines.some(e => e.id === id && e.available)) ?? s.engines[0] : engineId
    if (targetEngine !== engineId) { setEngineId(targetEngine); setTeamId(''); setExpertRoles(null) }
    if (mode === 'expert' && s.roles.length && !s.roles.includes(fittedRole(role, targetEngine))) {
      const eligible = s.roles.filter(id => experts.some(expert => expert.id === id))
      const nextRole = eligible.find(id => s.roles.includes(fittedRole(id, targetEngine))) ?? eligible[0]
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
    if (e.nativeEvent.isComposing) return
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
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() }
  }

  const manageSkills = () => { setSkillMenu(null); onCapability('skills', 'mine') }
  const enabledSkills = skills?.filter(s => s.enabled) ?? []
  const plusEntries: PlusEntry[] = [
    ...attachments.entries,
    { kind: 'divider', id: 'attachments' },
    { kind: 'submenu', id: 'skills', label: '技能', icon: Blocks, value: skill?.name ?? '自动匹配', searchPlaceholder: '搜索技能名称或描述…',
      groups: [{ options: [
        { id: 'auto', label: '自动匹配', description: '按需求自动选用合适的 Skill', icon: Sparkles, checked: !skillId, onSelect: autoSkills },
        ...(skillsLoading || skillsError ? [] : enabledSkills.map(s => ({ id: s.id, label: s.name, description: s.description, icon: skillIcon(s), checked: s.id === skillId, onSelect: () => chooseSkill(s) }))),
      ] }],
      note: skillsError ? `Skill 加载失败：${skillsError}` : skillsLoading ? '正在读取 Skill…' : !enabledSkills.length ? '暂无已启用的 Skill，可在管理中添加或启用。' : undefined, warning: !!skillsError,
      actions: [...(skillsError ? [{ label: '重新加载 Skill', icon: RefreshCw, onClick: () => void loadSkills() }] : []), { label: '管理 Skill', icon: Settings2, onClick: manageSkills }] },
    expertMenu.entry,
    { kind: 'divider', id: 'modes' },
    ...runMode.entries, knowledge.entry,
  ]

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!canSend || validationError) return
    setSkillMenu(null)
    setLaunched(true)
    onStart({ prompt: prompt.trim(), permission_mode: mode === 'agent' && runtime === 'jiuwenswarm' ? 'auto' : permission.mode, creation_stage: creationStage, validation_brief: normalizeBrief(validationBrief), engine: engineId, dimension, mode, runtime, workflow, production_route: productionRoute, expert_roles: (mode === 'team' || mode === 'auto') && !teamId ? expertRoles ?? undefined : undefined, generation_options: generation, workflow_steps: workflow === 'custom' ? workflowSteps : undefined, quality: browserGame ? quality : undefined, role: mode === 'expert' ? role : undefined, skill_ids: preparedSkill.skill_ids, skill_inputs: preparedSkill.skill_inputs, team_id: mode === 'team' && teamId ? teamId : undefined, review_plan: runMode.reviewPlan, goal_mode: runMode.goalMode, knowledge_enabled: knowledge.enabled, attachments: attachments.items.length ? attachments.items : undefined })
  }

  const godot = engines.find((e) => e.id === 'godot')
  const web = engines.find((e) => e.id === 'web')
  const status = [
    { name: 'Godot', ok: !!godot?.available },
    { name: 'HTML5', ok: !!web?.available },
    { name: 'Blender', ok: blender },
  ]

  return (
    <section className="home">
      <HomeHero inputRef={input} expandedSettings={advanced} mascot={<Mascot
        pick={skill ? { key: `skill:${skill.id}`, line: `「${skill.name}」，好眼光！我记住啦～` } : starter ? { key: `starter:${starter.id}`, line: starter.cheer } : null}
        draft={prompt} ready={canSend} launching={launched && busy}
      />}>
      <form ref={composer} className="composer hero-composer" onSubmit={submit} {...attachments.dropProps}>
        {attachments.input}
        <div className="home-prompt-heading">
          <label htmlFor="home-idea">游戏创意</label>
          {engineId && <span className="creation-current">{engineShort(engineId)} · {dimension.toUpperCase()}</span>}
        </div>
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
            <small>{skill.description}</small>
          </div>
        )}
        {skill && skillDraft && <SkillParameterFields skill={skill} draft={skillDraft} disabled={busy} onChange={setSkillDraft}/>}
        {starter && <div className="composer-skill"><span className="skill-tag"><starter.icon size={14}/><span className="skill-tag-kind">模板</span>{starter.name}<button type="button" disabled={busy} aria-label={`移除模板 ${starter.name}`} onClick={() => setStarterId(null)}><X size={12}/></button></span><small>{starter.desc}</small></div>}
        {skillIssue && <div className="home-skill-issue" role="alert"><span>{skillIssue}</span><button type="button" disabled={busy} onClick={autoSkills}>恢复自动匹配</button></div>}
        {attachments.chips}
        <textarea
          ref={input}
          id="home-idea"
          aria-label="游戏创意"
          onPaste={attachments.onPaste}
          rows={3}
          maxLength={8000}
          value={prompt}
          disabled={busy}
          aria-describedby="creation-hint"
          onChange={(e) => {
            const value = e.target.value
            setPrompt(value)
            const slash = /^\/([^\s]*)$/.exec(value)
            setSkillMenu(slash ? { query: slash[1], index: 0 } : null)
          }}
          onKeyDown={skillKeys}
          aria-controls={skillMenu ? 'home-skill-options' : undefined}
          aria-activedescendant={skillMenu && skillMatches.length ? `home-skill-option-${skillMatches[skillIndex].id}` : undefined}
          placeholder="例如，让小猫二段跳，收集星星、躲开尖刺。"
        />
        {!prompt.trim() && !skillId && !starterId && (
          <div className="home-prompt-ideas" role="group" aria-label="灵感模板">
            <span>试试</span>
            {STARTERS.filter(item => item.shortcut).map(item => (
              <button key={item.id} type="button" disabled={busy} onClick={() => chooseStarter(item)} title={item.sample}>
                <item.icon size={14} aria-hidden="true"/>{item.shortcut}
              </button>
            ))}
          </div>
        )}
        {voice.feedback}
        <div className="composer-bar moon-toolbar">
          <div className="moon-tools">
            <ComposerPlusMenu entries={plusEntries} disabled={busy}/>
            {runtime === 'jiuwenswarm' && mode === 'agent'
              ? <span className="muted" title="工具权限由 JiuwenSwarm Gateway 管理；ACP 授权请求需在 Gateway 侧预先配置">Gateway 工具权限</span>
              : <ComposerPermissions value={permission.mode} onChange={permission.change} disabled={busy} askDisabled={runtime === 'deepseek_harness'}/>}
            <CreationModeSelect value={mode} onChange={value => { setMode(value); if (value !== 'team') setTeamId(''); if (value === 'agent' || value === 'expert' && workflow === 'direct') setWorkflow('auto') }} disabled={busy}/>
            {browserGame && <CreationStageSelect value={creationStage} onChange={setSelectedStage} disabled={busy}/>}
            <AgentRuntimeSelect mode={mode} value={runtime} disabled={busy}
              onChange={value => { setRuntime(value); if (value === 'deepseek_harness' && permission.mode === 'ask') permission.change('auto') }}/>
            {mode !== 'agent' && expertMenu.chip}
            {runMode.chips}{knowledge.chip}
            {(mode === 'team' || mode === 'auto') && runtime !== 'native' && settings?.llm.team_fusion.enabled &&
              <span className="muted small" role="status">本次使用外部 CLI 模型，未启用若境专家团混合模式。</span>}
          </div>
          <div className="moon-actions">
            <button type="button" className="text-button creation-options-toggle" aria-expanded={advanced} aria-controls="home-advanced-options" onClick={toggleAdvanced}><Settings2 size={15}/>高级设置</button>
            {voice.button}
            <button className="primary creation-start" aria-label="开始制作" title="开始制作（Ctrl + Enter）" disabled={!canSend || !!validationError}>
              {busy ? '正在创建' : '开始制作'}{busy ? <LoaderCircle className="spin" size={17} /> : <ArrowRight size={16} />}
            </button>
          </div>
        </div>
        <div id="home-advanced-options" className="home-advanced-options" hidden={!advanced}>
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
              <ProductionRouteSelect engine={engineId} value={productionRoute} blender={blender} disabled={busy} issue={routeIssue}
                onChange={value => { setRoutePreference(value); localStorage.setItem(HOME_ROUTE_KEY, value) }}/>
            </SettingField>
            {mode !== 'agent' && <SettingField label="制作流程">
              <CreationSelect<WorkflowMode> label="制作流程" hint="选择自动、快速直出或自定义步骤" icon={Workflow} value={workflow} onChange={setWorkflow} disabled={busy}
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
        </div>
        {!advanced && validationBrief && <p className="iteration-source">本次已填写验证卡，可在高级设置中查看。</p>}
        {validationError && <p role="status" className="iteration-source">{validationError}</p>}
        {expertMenu.dialog}
        {routeIssue && <p role="alert">{routeIssue}</p>}
        {runtimeIssue && <p role="alert">{runtimeIssue}</p>}
        {skillMenu && <HomeSkillMenu skills={skillMatches} loading={skillsLoading} error={skillsError} selectedId={skillId} busy={busy} onSelect={s => chooseSkill(s)} onRetry={() => void loadSkills()} query={skillMenu.query} index={skillIndex} onQuery={query => setSkillMenu({ query, index: 0 })} onIndex={index => setSkillMenu(current => current ? { ...current, index } : null)} onKeys={skillKeys} onAuto={autoSkills} onManage={manageSkills}/>}
      </form>
      {attachments.effectPicker}
      <div className="composer-foot" id="creation-hint">
        {advanced && status.map((s) => (
          <span key={s.name} className={s.ok ? 'online' : ''}>
            <i />
            {s.name} {s.ok ? '已就绪' : '未检测到'}
          </span>
        ))}
        {runtime === 'native' && llm && !llm.configured ? (
          <button type="button" className="foot-warning" onClick={() => onSettings('llm')}>
            配置模型以生成游戏 <ArrowRight size={13} aria-hidden="true"/>
          </button>
        ) : engine && !engine.available ? (
          <span className="foot-warning">{engineShort(engine.id)} 未就绪：可生成工程，但无法构建运行</span>
        ) : (
          <span>{advanced && `${skill ? '本次使用所选 Skill' : 'Skill 自动匹配'} · `}输入 / 选择技能 · Ctrl + Enter 开始制作</span>
        )}
      </div>
      </HomeHero>
      <ExampleShelf busy={busy} onCreated={onExampleCreated} />
      <TemplateShelf busy={busy} onCreated={onExampleCreated} />

      <section className="home-professional" hidden={!advanced} aria-label="专业创作工具">
      <nav className="home-capability-links" aria-label="发现与定制能力">
        <button type="button" onClick={() => onCapability('experts')}><Users size={21}/><span><strong>专家广场</strong><small>认识专家 · 组建专属团队</small></span><ArrowUpRight/></button>
        <button type="button" onClick={() => onCapability('skills')}><Blocks size={21}/><span><strong>技能广场</strong><small>发现方法 · 创建自己的 Skill</small></span><ArrowUpRight/></button>
        <button type="button" onClick={() => onCapability('extensions')}><Puzzle size={21}/><span><strong>扩展中心</strong><small>添加插件 · 连接 MCP 工具</small></span><ArrowUpRight/></button>
      </nav>
      <div className="skill-launcher">
        <div className="recent-heading">
          <div className="home-launcher-tabs" role="group" aria-label="创作起点"><button type="button" className={launcher === 'skills' ? 'active' : ''} aria-pressed={launcher === 'skills'} onClick={() => setLauncher('skills')}><Blocks size={15}/>从一个 Skill 开始</button><button type="button" className={launcher === 'starters' ? 'active' : ''} aria-pressed={launcher === 'starters'} onClick={() => setLauncher('starters')}><Sparkles size={15}/>灵感模板</button></div>
          <button type="button" className="home-skills-manage" onClick={manageSkills}><Settings2 size={14}/>管理 Skill<ArrowUpRight size={13}/></button>
        </div>
        {launcher === 'skills' ? <HomeSkillCards skills={skills} loading={skillsLoading} error={skillsError} selectedId={skillId} busy={busy} onSelect={s => chooseSkill(s, true)} onRetry={() => void loadSkills()} roles={roles}/> : <><p className="home-starter-hint">选中模板设置引擎与协作方式，空白需求会填入示例。</p><div className="starter-grid">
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
        <button className="quick" onClick={() => onSettings('llm')}>
          <span className="quick-icon">
            <Cpu size={19} />
          </span>
          模型接口
        </button>
        <button className="quick" onClick={() => onSettings('engines')}>
          <span className="quick-icon">
            <Wrench size={19} />
          </span>
          引擎路径
        </button>
        <button className="quick" onClick={onGuide}>
          <span className="quick-icon">
            <CircleHelp size={19} />
          </span>
          使用指南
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
    </section>
  )
}
