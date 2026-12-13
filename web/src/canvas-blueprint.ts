// 画布蓝图预演、字段语义推断、分屏吸附计算与多专家光标队列。
// 不依赖 React，可直接用 node --test 测试（tests/canvas-blueprint.test.ts）。
import { hasItems, NODE_SPECS } from './canvas.ts'
import type { CanvasDoc, CanvasItem, CanvasNode, PlanProposal, Project } from './types.ts'

// ---- 1. 字段语义自动推断 -------------------------------------------------------------------------

export type SemanticTag = 'percent' | 'seconds' | 'boolean' | 'asset'

export type InferredItemPatch = {
  tag: SemanticTag
  badge: string
  kind: CanvasItem['kind']
  unit: string
  min?: number | null
  max?: number | null
  step?: number | null
  value: CanvasItem['value']
  hint?: string
}

const SEMANTIC_RULES: { tag: SemanticTag; badge: string; pattern: RegExp; patch: Omit<InferredItemPatch, 'tag' | 'badge'> }[] = [
  {
    tag: 'boolean',
    badge: '开关',
    pattern: /(开关|解锁|启用|允许|无敌|自动|是否|隐藏|开启|关闭|循环|穿透|toggle|enable|unlock|auto|is_|has_)/i,
    patch: { kind: 'boolean', unit: '', min: null, max: null, step: null, value: false },
  },
  {
    tag: 'asset',
    badge: '资产引用',
    pattern: /(立绘|图标|音效|音乐|配音|背景图|贴图|纹理|模型|特效|动画|皮肤|头像|素材|资产|sprite|icon|sound|sfx|bgm|audio|texture|model|asset)/i,
    patch: { kind: 'text', unit: '资产', min: null, max: null, step: null, value: '', hint: '填写资产名称或路径引用' },
  },
  {
    tag: 'percent',
    badge: '百分比',
    pattern: /(概率|暴击|闪避|命中|掉落|减伤|增伤|比例|百分比|吸血|格挡|抗性|几率|rate|chance|crit|percent|ratio)/i,
    patch: { kind: 'number', unit: '%', min: 0, max: 100, step: 1, value: 15 },
  },
  {
    tag: 'seconds',
    badge: '秒数',
    pattern: /(冷却|时长|时间|间隔|持续|延迟|倒计时|前摇|后摇|cd|cooldown|duration|interval|delay|timeout)/i,
    patch: { kind: 'number', unit: '秒', min: 0, max: 60, step: 0.5, value: 3 },
  },
]

/** 根据字段名称关键词推断最合适的控件类型、单位与默认范围。 */
export function inferItemSemantics(label: string): InferredItemPatch | null {
  const text = label.trim()
  if (!text || text === '新数值') return null
  for (const rule of SEMANTIC_RULES) {
    if (rule.pattern.test(text)) {
      return { tag: rule.tag, badge: rule.badge, ...rule.patch }
    }
  }
  return null
}

/** 对未绑定源码的新字段应用语义推断，保留已有非默认数值。 */
export function applyInferredSemantics(item: CanvasItem, nextLabel: string): { item: CanvasItem; inferred: InferredItemPatch | null } {
  if (item.binding) return { item: { ...item, label: nextLabel }, inferred: null }
  const inferred = inferItemSemantics(nextLabel)
  if (!inferred) return { item: { ...item, label: nextLabel }, inferred: null }
  const isDefaultNumeric = item.kind === 'number' && (item.value === 1 || item.value === 0) && !item.unit && item.min == null && item.max == null
  const isDefaultText = item.kind === 'text' && item.value === '' && !item.unit
  const canRewrite = isDefaultNumeric || isDefaultText || item.kind === inferred.kind
  if (!canRewrite) return { item: { ...item, label: nextLabel }, inferred }
  const value = inferred.kind === item.kind && !isDefaultNumeric && !isDefaultText ? item.value : inferred.value
  return {
    inferred,
    item: {
      ...item,
      label: nextLabel,
      kind: inferred.kind,
      unit: inferred.unit,
      min: inferred.min ?? null,
      max: inferred.max ?? null,
      step: inferred.step ?? null,
      value,
      hint: item.hint || inferred.hint,
    },
  }
}

// ---- 2. 分屏拖拽与吸附全屏计算 -------------------------------------------------------------------

export const LEFT_DEFAULT = 310
export const LEFT_MIN = 220
export const LEFT_MAX = 560
export const LEFT_SNAP_FULLSCREEN = 150
export const CANVAS_MIN_KEEP = 260

export type SplitDragResult = {
  width: number
  snapFullscreen: boolean
  snapCanvasCollapsed: boolean
  /** 0 = 正常显示，1 = 完全渐淡准备全屏 */
  fadeProgress: number
}

/** 计算左侧 AI 对话栏拖拽时的宽度、过线吸附全屏状态与文字渐淡比例。 */
export function resolveLeftSplitDrag(rawWidth: number, containerWidth: number): SplitDragResult {
  const maxExpanded = Math.max(LEFT_MIN + 80, containerWidth - CANVAS_MIN_KEEP)
  const snapFullscreen = rawWidth < LEFT_SNAP_FULLSCREEN
  const snapCanvasCollapsed = containerWidth >= 680 && rawWidth > containerWidth - 180
  const fadeProgress = rawWidth >= LEFT_MIN
    ? 0
    : Math.max(0, Math.min(1, (LEFT_MIN - rawWidth) / Math.max(1, LEFT_MIN - LEFT_SNAP_FULLSCREEN)))
  const clamped = Math.round(Math.max(LEFT_MIN, Math.min(Math.min(LEFT_MAX, maxExpanded), rawWidth)))
  return { width: clamped, snapFullscreen, snapCanvasCollapsed, fadeProgress }
}

// ---- 3. 多专家光标与实时绘制队列 -----------------------------------------------------------------

export type ExpertCursorRole = 'designer' | 'balance' | 'artist'

export type ExpertCursorState = {
  id: string
  role: ExpertCursorRole
  label: string
  color: string
  nodeId?: string
  nodeName: string
  x: number
  y: number
  action: string
}

export type AssistCardProgress = {
  id: string
  name: string
  type: CanvasNode['type']
  expert: string
  status: 'queued' | 'drawing' | 'done' | 'failed'
  error?: string
}

const EXPERT_META: Record<ExpertCursorRole, { label: string; color: string }> = {
  designer: { label: '策划', color: '#6b5ce7' },
  balance: { label: '数值', color: '#1f7a8c' },
  artist: { label: '美术', color: '#c45198' },
}

export function expertRoleForNodeType(type: CanvasNode['type']): ExpertCursorRole {
  if (type === 'params' || type === 'level') return 'balance'
  if (type === 'image' || type === 'video' || type === 'model3d' || type === 'effect' || type === 'blockout' || type === 'component' || type === 'page') return 'artist'
  return 'designer'
}

export function expertLabelForNodeType(type: CanvasNode['type']): string {
  return EXPERT_META[expertRoleForNodeType(type)].label
}

/** 为正在并行绘制的节点生成最多 3 个带角色标签的 AI 专家光标位置。 */
export function buildExpertCursors(nodes: CanvasNode[], activeIds: string[]): ExpertCursorState[] {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const cursors: ExpertCursorState[] = []
  const seenRoles = new Set<ExpertCursorRole>()
  for (const id of activeIds) {
    const node = byId.get(id)
    if (!node) continue
    const role = expertRoleForNodeType(node.type)
    if (seenRoles.has(role) && cursors.length >= 3) continue
    seenRoles.add(role)
    const meta = EXPERT_META[role]
    const width = NODE_SPECS[node.type].width
    cursors.push({
      id: `${role}:${node.id}`,
      role,
      label: meta.label,
      color: meta.color,
      nodeId: node.id,
      nodeName: node.name,
      x: node.x + Math.round(width * 0.72),
      y: node.y + 34,
      action: `正在绘制「${node.name}」`,
    })
    if (cursors.length >= 3) break
  }
  return cursors
}

/** 生成完成后自动折叠的一行过程摘要路径。 */
export function buildProcessTrail(types: CanvasNode['type'][]): string {
  const steps = ['理解需求']
  if (types.some(t => t === 'entity' || t === 'params')) steps.push('角色与数值')
  if (types.some(t => t === 'level' || t === 'blockout')) steps.push('关卡场景')
  if (types.some(t => t === 'rule' || t === 'game')) steps.push('玩法规则')
  if (types.some(t => t === 'component' || t === 'page' || t === 'image' || t === 'effect')) steps.push('界面与美术')
  steps.push('一致性校验')
  return steps.join(' → ')
}

// ---- 4. 蓝图预演：主循环三栏泳道 + UI 微缩草图卡片 -----------------------------------------------

export type LoopPhaseId = 'start' | 'play' | 'end'

export type BlueprintLoopItem = {
  id: string
  title: string
  subtitle: string
  nodeId?: string
  badge: string
}

export type BlueprintLoopPhase = {
  id: LoopPhaseId
  title: string
  hint: string
  items: BlueprintLoopItem[]
}

export type BlueprintUiCard = {
  id: 'title' | 'hud' | 'result'
  title: string
  subtitle: string
  elements: string[]
  cta: string
}

export type BlueprintPreview = {
  gameTitle: string
  summary: string
  goal: string
  counts: { characters: number; levels: number; rules: number; params: number; ui: number }
  phases: BlueprintLoopPhase[]
  uiCards: BlueprintUiCard[]
}

function classifyLoopPhase(text: string, type?: CanvasNode['type']): LoopPhaseId {
  if (/(开始|标题|开局|初始化|进入|准备|引导|菜单|选关|start|title|init|menu)/i.test(text)) return 'start'
  if (/(结算|胜利|失败|通关|重开|结束|死亡|归零|排行|评分|win|lose|over|victory|defeat|restart|result)/i.test(text)) return 'end'
  if (type === 'game') return 'start'
  return 'play'
}

function defaultUiCards(gameTitle: string, hudMetrics: string[], goalText: string): BlueprintUiCard[] {
  const title = gameTitle || '未命名游戏'
  const metrics = hudMetrics.length ? hudMetrics.slice(0, 4) : ['生命 ×3', '分数 0', '倒计时 60s']
  return [
    {
      id: 'title',
      title: '标题页',
      subtitle: title,
      elements: ['主视觉背景 / 角色剪影', '玩法一句话提示', '音效与难度开关'],
      cta: '开始游戏',
    },
    {
      id: 'hud',
      title: '游玩 HUD',
      subtitle: '核心交互视图',
      elements: [...metrics, '暂停 / 技能快捷栏'],
      cta: '操作中',
    },
    {
      id: 'result',
      title: '结算弹窗',
      subtitle: goalText ? goalText.slice(0, 26) : '胜负与评分反馈',
      elements: ['本局得分与最高分', '达成条件 / 失败原因', '分享或下一关入口'],
      cta: '再来一局',
    },
  ]
}

/** 从当前画布文档构建「主循环三栏泳道 + UI 微缩草图」蓝图预演。 */
export function buildBlueprintFromDoc(projectName: string, doc: Pick<CanvasDoc, 'nodes' | 'edges'>): BlueprintPreview {
  const game = doc.nodes.find((n): n is Extract<CanvasNode, { type: 'game' }> => n.type === 'game')
  const entities = doc.nodes.filter(n => n.type === 'entity')
  const levels = doc.nodes.filter(n => n.type === 'level')
  const rules = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'rule' }> => n.type === 'rule')
  const params = doc.nodes.filter(n => n.type === 'params')
  const uiNodes = doc.nodes.filter(n => n.type === 'page' || n.type === 'component')

  const phases: Record<LoopPhaseId, BlueprintLoopItem[]> = { start: [], play: [], end: [] }
  if (game) {
    phases.start.push({
      id: `loop:${game.id}:start`,
      nodeId: game.id,
      title: game.name || projectName,
      subtitle: game.data.summary.trim().slice(0, 44) || '进入游戏并初始化核心玩法',
      badge: '开局',
    })
    if (game.data.goal.trim()) {
      phases.end.push({
        id: `loop:${game.id}:end`,
        nodeId: game.id,
        title: '胜负判定',
        subtitle: game.data.goal.trim().slice(0, 44),
        badge: '目标',
      })
    }
  }
  for (const level of levels) {
    phases.play.push({
      id: `loop:${level.id}`,
      nodeId: level.id,
      title: level.name,
      subtitle: level.type === 'level' && level.data.description ? level.data.description.slice(0, 40) : '关卡节奏与地图挑战',
      badge: '关卡',
    })
  }
  for (const rule of rules) {
    const text = `${rule.name} ${rule.data.when} ${rule.data.then}`
    const phase = classifyLoopPhase(text, 'rule')
    phases[phase].push({
      id: `loop:${rule.id}`,
      nodeId: rule.id,
      title: rule.name,
      subtitle: rule.data.when ? `当 ${rule.data.when.slice(0, 26)}` : (rule.data.then.slice(0, 32) || '待补充触发规则'),
      badge: rule.data.quest ? '剧情' : '规则',
    })
  }
  if (!phases.start.length) {
    phases.start.push({ id: 'placeholder:start', title: '标题页与初始化', subtitle: '加载初始数值、角色位置与操作引导', badge: '默认' })
  }
  if (!phases.play.length) {
    phases.play.push({ id: 'placeholder:play', title: '核心游玩循环', subtitle: '添加角色、关卡或规则节点以细化战斗与交互', badge: '待补充' })
  }
  if (!phases.end.length) {
    phases.end.push({ id: 'placeholder:end', title: '结算与重开', subtitle: '统计分数、显示胜负并支持一键重开', badge: '默认' })
  }

  const hudMetrics: string[] = []
  for (const node of [...params, ...entities]) {
    if (!hasItems(node)) continue
    for (const item of node.data.items) {
      const val = item.kind === 'boolean' ? (item.value ? '开' : '关') : `${item.value}${item.unit ?? ''}`
      hudMetrics.push(`${item.label} ${val}`)
      if (hudMetrics.length >= 4) break
    }
    if (hudMetrics.length >= 4) break
  }
  const uiCards = defaultUiCards(game?.name || projectName, hudMetrics, game?.data.goal ?? '')
  if (uiNodes.length) {
    uiCards[1] = {
      ...uiCards[1],
      subtitle: `已配置 ${uiNodes.length} 个界面节点`,
      elements: [...uiNodes.slice(0, 3).map(n => n.name), ...hudMetrics.slice(0, 2)].slice(0, 4),
    }
  }

  return {
    gameTitle: game?.name || projectName,
    summary: game?.data.summary ?? '',
    goal: game?.data.goal ?? '',
    counts: {
      characters: entities.length,
      levels: levels.length,
      rules: rules.length,
      params: params.reduce((n, node) => n + (hasItems(node) ? node.data.items.length : 0), 0),
      ui: uiNodes.length || 3,
    },
    phases: [
      { id: 'start', title: '开始 / 引导', hint: '开局状态与玩家目标', items: phases.start },
      { id: 'play', title: '游玩 / 战斗', hint: '核心操作、关卡与规则', items: phases.play },
      { id: 'end', title: '结算 / 重开', hint: '胜负条件与反馈循环', items: phases.end },
    ],
    uiCards,
  }
}

/** 从计划确认卡（PlanProposal）生成代码制作前的轻量蓝图预演。 */
export function buildBlueprintFromPlan(projectName: string, proposal: Pick<PlanProposal, 'summary' | 'tasks' | 'acceptance'>): BlueprintPreview {
  const phases: Record<LoopPhaseId, BlueprintLoopItem[]> = { start: [], play: [], end: [] }
  for (const task of proposal.tasks) {
    const phase = classifyLoopPhase(task.title)
    phases[phase].push({
      id: task.id,
      title: task.title,
      subtitle: `负责角色：${task.role}`,
      badge: task.role,
    })
  }
  if (!phases.start.length) {
    phases.start.push({ id: 'plan:start', title: '场景与开局初始化', subtitle: proposal.summary.slice(0, 42) || '加载初始状态与玩法说明', badge: '开局' })
  }
  if (!phases.play.length) {
    phases.play.push({ id: 'plan:play', title: '核心交互与关卡循环', subtitle: '按计划实现核心操作、数值与反馈', badge: '核心' })
  }
  if (!phases.end.length) {
    phases.end.push({
      id: 'plan:end',
      title: '胜负判定与验收',
      subtitle: proposal.acceptance?.goal?.slice(0, 42) || '结算分数、胜负弹窗与重新开始',
      badge: '结算',
    })
  }
  const criteriaHints = (proposal.acceptance?.criteria ?? []).slice(0, 3).map(c => c.description.slice(0, 18))
  const uiCards = defaultUiCards(projectName, criteriaHints, proposal.acceptance?.goal ?? '')
  return {
    gameTitle: projectName,
    summary: proposal.summary,
    goal: proposal.acceptance?.goal ?? '',
    counts: {
      characters: proposal.tasks.filter(t => /角色|主角|敌人|美术|建模|artist|modeler/i.test(`${t.title} ${t.role}`)).length,
      levels: proposal.tasks.filter(t => /关卡|地图|场景|波次|level|scene/i.test(t.title)).length,
      rules: proposal.tasks.length,
      params: proposal.acceptance?.criteria.length ?? 0,
      ui: 3,
    },
    phases: [
      { id: 'start', title: '开始 / 引导', hint: '开局入口与初始化', items: phases.start },
      { id: 'play', title: '游玩 / 战斗', hint: '核心机制与关卡推进', items: phases.play },
      { id: 'end', title: '结算 / 重开', hint: '胜负条件与复玩循环', items: phases.end },
    ],
    uiCards,
  }
}

// ---- 5. 未建成草稿态判定 -------------------------------------------------------------------------

/** 判断项目是否仍处于「未建成」蓝图草稿态（尚未产出可试玩预览且非外部已有工程）。 */
export function isUnbuiltDraft(project: Pick<Project, 'preview_url' | 'source' | 'workspace_path'>): boolean {
  return !project.preview_url && project.source !== 'existing' && !project.workspace_path
}
