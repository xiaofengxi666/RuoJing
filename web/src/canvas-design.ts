import type {
  CanvasCharacter, CanvasCharacterRole, CanvasDoc, CanvasNode, CanvasQuest, CanvasQuestStatus, CanvasRecipe
} from './types.ts'

export type DesignDoc = Pick<CanvasDoc, 'nodes' | 'edges' | 'removed'>
export type DesignEditor = (change: (doc: DesignDoc) => DesignDoc, key?: string) => void

/** Keep design links pointing at their copied nodes, or remove links outside the retained graph. */
export function remapDesign(node: CanvasNode, resolve: (id: string) => string | undefined): CanvasNode {
  if (node.type === 'level' && node.data.location) {
    const location = node.data.location
    const quest_id = location.quest_id ? resolve(location.quest_id) ?? null : null
    const map_id = location.map_id ? resolve(location.map_id) : undefined
    if (quest_id === location.quest_id && map_id === location.map_id) return node
    const { map_id: _, ...retained } = location
    return { ...node, data: { ...node.data, location: { ...retained, quest_id, ...(map_id && { map_id }) } } }
  }
  if (node.type === 'rule' && node.data.quest) {
    const quest = node.data.quest
    const next = quest.next.flatMap((id) => resolve(id) ?? [])
    if (next.length === quest.next.length && next.every((id, i) => id === quest.next[i])) return node
    return { ...node, data: { ...node.data, quest: { ...quest, next } } }
  }
  if (node.type !== 'entity' || !node.data.character) return node
  const card = node.data.character
  const portrait = card.portrait ? (resolve(card.portrait) ?? null) : null
  const relations = card.relations.flatMap((r) => {
    const target = resolve(r.target)
    return target ? [{ ...r, target }] : []
  })
  if (
    portrait === card.portrait &&
    relations.length === card.relations.length &&
    relations.every((r, i) => r.target === card.relations[i].target)
  )
    return node
  return { ...node, data: { ...node.data, character: { ...card, portrait, relations } } }
}

export function recipeText(recipe: CanvasRecipe) {
  const amount = (i: CanvasRecipe['product']) => i.quantity + ' × ' + i.name
  return recipe.ingredients.map(amount).join(' + ') + ' → ' + amount(recipe.product)
}

export const questLanes = { main: '主线', side: '支线', hidden: '隐藏' } as const

export function reconcilePortraits(before: DesignDoc, after: DesignDoc): DesignDoc {
  if (before.edges === after.edges) return after
  const images = new Set(after.nodes.filter((n) => n.type === 'image').map((n) => n.id))
  const previous = new Set(before.edges.filter((e) => e.kind !== 'dependency').map((e) => e.from + ':' + e.to))
  const inputs = new Map<string, string[]>()
  for (const edge of after.edges)
    if (edge.kind !== 'dependency' && images.has(edge.from)) {
      const list = inputs.get(edge.to) ?? []
      list.push(edge.from)
      inputs.set(edge.to, list)
    }
  return {
    ...after,
    nodes: after.nodes.map((n) => {
      if (n.type !== 'entity' || !n.data.character) return n
      const card = n.data.character,
        sources = inputs.get(n.id) ?? []
      const portrait =
        card.portrait && sources.includes(card.portrait)
          ? card.portrait
          : (sources.find((id) => !previous.has(id + ':' + n.id)) ?? null)
      return portrait === card.portrait ? n : { ...n, data: { ...n.data, character: { ...card, portrait } } }
    })
  }
}

// ---- 角色定位 / 任务进度 ------------------------------------------------------------------------

export const characterRoles: Record<CanvasCharacterRole, string> = {
  protagonist: '主角', deuteragonist: '第二主角', supporting: '配角', mentor: '导师', ally: '盟友', antagonist: '反派', npc: 'NPC', faction: '势力'
}
export const questStatuses: Record<CanvasQuestStatus, string> = { draft: '草案', writing: '编写中', implemented: '已实装' }

export const roleOf = (card: Pick<CanvasCharacter, 'role'>): CanvasCharacterRole => card.role ?? 'supporting'
export const questStatusOf = (quest: Pick<CanvasQuest, 'status'>): CanvasQuestStatus => quest.status ?? 'draft'

const ROLE_WORDS: [CanvasCharacterRole, string[]][] = [
  ['deuteragonist', ['deuteragonist', '第二主角', '第二主人公']],
  ['protagonist', ['protagonist', '主角', '主人公']],
  ['antagonist', ['antagonist', '反派', '敌人', '宿敌', 'boss']],
  ['mentor', ['mentor', '导师', '师父', '师傅', '老师', '长老']],
  ['ally', ['ally', '盟友', '伙伴', '同伴', '旅伴', '宠物']],
  ['faction', ['faction', '势力', '阵营', '组织', '公会', '城市']],
  ['npc', ['npc', '路人', '商人']],
  ['supporting', ['supporting', '配角']]
]

/** 文档里的「定位：女主角 / 导师 / 反派 / 公会」等写法转成角色定位；无法识别时按配角处理。 */
export function characterRoleOf(text: string | undefined): CanvasCharacterRole {
  const value = (text ?? '').trim().toLowerCase()
  if (!value) return 'supporting'
  return ROLE_WORDS.find(([, words]) => words.some((w) => value.includes(w)))?.[0] ?? 'supporting'
}

/** 角色卡墙上的一句话简介：依次取身份、动机、描述的第一行。 */
export function characterTagline(card: Pick<CanvasCharacter, 'identity' | 'motivation'>, description = ''): string {
  for (const text of [card.identity, card.motivation, description]) {
    const line = (text ?? '').trim().split('\n')[0].trim()
    if (line) return line
  }
  return ''
}

// ---- 关系色调 -----------------------------------------------------------------------------------

export type RelationTone = 'rival' | 'bond' | 'kin' | 'other'
export const relationTones: Record<RelationTone, string> = { kin: '亲缘', bond: '羁绊', rival: '敌对', other: '其他' }

// 先判敌对、再判羁绊，避免「师父」被「父」误判为亲缘。
const TONE_WORDS: [RelationTone, string[]][] = [
  ['rival', ['敌', '仇', '对手', '背叛', '追杀', '竞争', '憎']],
  ['bond', ['友', '搭档', '盟', '伙伴', '旅伴', '同伴', '守护', '导师', '师', '徒', '恋', '爱', '信任', '委托', '会长', '部下', '上司']],
  ['kin', ['父', '母', '爸', '妈', '兄', '弟', '姐', '妹', '哥', '女儿', '儿子', '家', '亲', '故乡', '祖', '爷', '奶', '叔', '姑', '舅', '姨', '夫', '妻']]
]

/** 按关系名称给连线分色：亲缘 / 羁绊 / 敌对，认不出的归为其他。 */
export function relationTone(label: string): RelationTone {
  const value = label.trim()
  return TONE_WORDS.find(([, words]) => words.some((w) => value.includes(w)))?.[0] ?? 'other'
}

/** 添加关系时的常用名称建议。 */
export const RELATION_SUGGESTIONS = ['父亲', '母亲', '故乡', '朋友', '搭档', '盟友', '旅伴', '导师', '守护', '宿敌', '对手']

// ---- 任务流程图 ---------------------------------------------------------------------------------

type QuestLike = { id: string; data: { quest?: CanvasQuest } }
export type QuestLane = CanvasQuest['lane']
export interface QuestPlacement { id: string; lane: QuestLane; column: number; row: number }
export interface QuestBoard {
  placements: QuestPlacement[]
  columns: number
  laneRows: Record<QuestLane, number>
  /** 自身能沿后续任务回到自己的任务（剧情死循环）。 */
  cyclic: Set<string>
  /** 每个任务的前置任务。 */
  previous: Map<string, string[]>
}

function successors(q: QuestLike, ids: Set<string>) {
  return (q.data.quest?.next ?? []).filter((t) => t !== q.id && ids.has(t))
}

/**
 * 泳道流程图布局：列 = 从起点任务出发的最长步数（跨主线/支线/隐藏统一计算，分支自然落在后一列），
 * 行 = 同一泳道同一列里的先后顺序。存在循环时按原顺序依次落位，保证结果确定且不会死循环。
 */
export function questBoard(quests: QuestLike[]): QuestBoard {
  const ids = new Set(quests.map((q) => q.id))
  const byId = new Map(quests.map((q) => [q.id, q]))
  const previous = new Map<string, string[]>(quests.map((q) => [q.id, []]))
  for (const q of quests) for (const t of successors(q, ids)) previous.get(t)!.push(q.id)
  const waiting = new Map(quests.map((q) => [q.id, previous.get(q.id)!.length]))
  const depth = new Map<string, number>()
  const queue: string[] = quests.filter((q) => waiting.get(q.id) === 0).map((q) => q.id)
  const drain = () => {
    while (queue.length) {
      const id = queue.shift()!
      if (depth.has(id)) continue
      depth.set(id, Math.max(0, ...previous.get(id)!.filter((p) => depth.has(p)).map((p) => depth.get(p)! + 1)))
      for (const t of successors(byId.get(id)!, ids)) {
        if (depth.has(t)) continue
        waiting.set(t, waiting.get(t)! - 1)
        if (waiting.get(t)! <= 0) queue.push(t)
      }
    }
  }
  drain()
  const leftover = quests.filter((q) => !depth.has(q.id)).map((q) => q.id)
  for (const id of leftover) if (!depth.has(id)) { queue.push(id); drain() }
  const cyclic = new Set<string>()
  for (const id of leftover) {
    const seen = new Set<string>(), stack = successors(byId.get(id)!, ids)
    while (stack.length) {
      const v = stack.pop()!
      if (v === id) { cyclic.add(id); break }
      if (seen.has(v)) continue
      seen.add(v)
      stack.push(...successors(byId.get(v)!, ids))
    }
  }
  const slots = new Map<string, number>()
  const laneRows: Record<QuestLane, number> = { main: 1, side: 1, hidden: 1 }
  const placements = quests.map((q) => {
    const lane = q.data.quest?.lane ?? 'main', column = depth.get(q.id) ?? 0
    const key = lane + ':' + column, row = slots.get(key) ?? 0
    slots.set(key, row + 1)
    laneRows[lane] = Math.max(laneRows[lane], row + 1)
    return { id: q.id, lane, column, row }
  })
  const columns = Math.max(1, ...placements.map((p) => p.column + 1))
  return { placements, columns, laneRows, cyclic, previous }
}

/**
 * 把 to 接为 from 的后续任务。自连、重复、目标不是任务或已达 100 条上限时原样返回同一个 doc，
 * 调用方据此不产生多余的撤销步骤。
 */
export function linkQuest<D extends Pick<DesignDoc, 'nodes'>>(doc: D, from: string, to: string): D {
  if (from === to || !doc.nodes.some((n) => n.id === to && n.type === 'rule' && n.data.quest)) return doc
  const source = doc.nodes.find((n) => n.id === from)
  if (source?.type !== 'rule' || !source.data.quest) return doc
  const quest = source.data.quest
  if (quest.next.includes(to) || quest.next.length >= 100) return doc
  const linked = { ...source, data: { ...source.data, quest: { ...quest, next: [...quest.next, to] } } }
  return { ...doc, nodes: doc.nodes.map((n) => (n.id === from ? linked : n)) }
}

type QuestRule = Extract<CanvasNode, { type: 'rule' }>
export interface QuestIssue { id: string; text: string }

/** 设计检查：缺触发条件/结果、剧情循环、没有接入任何任务链的孤立任务。 */
export function questIssues(quests: QuestRule[], board = questBoard(quests)): QuestIssue[] {
  const issues: QuestIssue[] = []
  for (const q of quests) {
    if (!q.data.when.trim()) issues.push({ id: q.id, text: '未填写触发条件' })
    if (!q.data.then.trim()) issues.push({ id: q.id, text: '未填写任务结果' })
    if (board.cyclic.has(q.id)) issues.push({ id: q.id, text: '后续任务绕回了自己，玩家可能无法推进' })
    const linked = !!board.previous.get(q.id)?.length || !!q.data.quest?.next.length
    if (quests.length > 1 && !linked) issues.push({ id: q.id, text: '尚未接入任何任务链' })
  }
  return issues
}

type LevelLike = Extract<CanvasNode, { type: 'level' }>
export interface RoutePoint { id: string; name: string; x: number; y: number }

/** 某条任务线按流程顺序经过的地图地点，用于在地图上画剧情路线；同一地点连续出现只记一次。 */
export function questRoute(quests: QuestLike[], levels: LevelLike[], lane: QuestLane = 'main'): RoutePoint[] {
  const order = questBoard(quests).placements
    .filter((p) => p.lane === lane)
    .sort((a, b) => a.column - b.column || a.row - b.row)
  const points: RoutePoint[] = []
  for (const p of order)
    for (const level of levels) {
      const loc = level.data.location
      if (!loc || loc.quest_id !== p.id || points.at(-1)?.id === level.id) continue
      points.push({ id: level.id, name: level.name, x: loc.x, y: loc.y })
    }
  return points
}

/** 任务 id → 标注了该任务的地点名称。 */
export function questPlaces(levels: LevelLike[]): Map<string, string[]> {
  const places = new Map<string, string[]>()
  for (const level of levels) {
    const id = level.data.location?.quest_id
    if (id) places.set(id, [...(places.get(id) ?? []), level.name])
  }
  return places
}

// ---- 角色关系网 ---------------------------------------------------------------------------------

/**
 * 放射状关系图坐标（0–100 的视图坐标）：选中角色居中，其余角色均匀排在外圈；
 * 超过 10 人时先排内圈 8 人、其余排外圈，保证名字不挤在一起。
 */
export function relationLayout(ids: string[], center?: string): Map<string, { x: number; y: number }> {
  const pos = new Map<string, { x: number; y: number }>()
  if (!ids.length) return pos
  const middle = center && ids.includes(center) ? center : ids[0]
  pos.set(middle, { x: 50, y: 50 })
  const others = ids.filter((id) => id !== middle)
  const rings = others.length > 10 ? [others.slice(0, 8), others.slice(8)] : [others]
  rings.forEach((ring, r) => {
    const radius = rings.length === 1 ? 36 : r === 0 ? 24 : 42
    ring.forEach((id, i) => {
      const start = ring.length <= 2 ? Math.PI : -Math.PI / 2
      const angle = start + (2 * Math.PI * i) / ring.length + (r ? Math.PI / ring.length : 0)
      pos.set(id, {
        x: Math.round((50 + radius * Math.cos(angle)) * 10) / 10,
        y: Math.round((50 + radius * Math.sin(angle)) * 10) / 10
      })
    })
  })
  return pos
}

// ---- 合成配方树 ---------------------------------------------------------------------------------

type RecipeLike = { id: string; name: string; data: { recipe?: CanvasRecipe } }
export interface RecipeTiers {
  /** 只作为材料出现、没有配方产出的物品。 */
  raw: string[]
  /** 既由配方产出、又是其他配方材料的物品。 */
  intermediate: string[]
  /** 只被产出、不再参与合成的物品。 */
  final: string[]
  /** 物品 → 产出它的配方 id。 */
  makers: Map<string, string[]>
  /** 物品 → 用到它的配方 id。 */
  uses: Map<string, string[]>
}

/** 按「原材料 → 中间产物 → 最终产物」三层整理全部配方；物品名去掉首尾空格后比较。 */
export function recipeTiers(recipes: RecipeLike[]): RecipeTiers {
  const makers = new Map<string, string[]>(),
    uses = new Map<string, string[]>(),
    order: string[] = []
  const note = (map: Map<string, string[]>, name: string, id: string) => {
    const key = name.trim()
    if (!key) return
    if (!makers.has(key) && !uses.has(key)) order.push(key)
    const list = map.get(key) ?? []
    if (!list.includes(id)) list.push(id)
    map.set(key, list)
  }
  for (const r of recipes) {
    if (!r.data.recipe) continue
    for (const i of r.data.recipe.ingredients) note(uses, i.name, r.id)
    note(makers, r.data.recipe.product.name, r.id)
  }
  return {
    raw: order.filter((n) => uses.has(n) && !makers.has(n)),
    intermediate: order.filter((n) => uses.has(n) && makers.has(n)),
    final: order.filter((n) => makers.has(n) && !uses.has(n)),
    makers,
    uses
  }
}

// ---- 开发路线图 ---------------------------------------------------------------------------------

export interface RoadmapTodo {
  id: string
  name: string
  text: string
  area: 'quest' | 'character' | 'place'
}
export interface DesignProgress {
  quests: { total: number; byStatus: Record<CanvasQuestStatus, number>; byLane: Record<QuestLane, { total: number; implemented: number }> }
  characters: { total: number; complete: number }
  places: { total: number; linked: number }
  recipes: number
  maps: number
  /** 任务实装度：已实装算 1、编写中算 0.5。 */
  questScore: number | null
  /** 角色完整度：身份、性格、动机、立绘四项的填写比例。 */
  characterScore: number | null
  /** 地点关联度：已关联任务的地点比例。 */
  placeScore: number | null
  /** 以上有数据的指标的平均值，0–100 的整数；画布还没有设计内容时为 null。 */
  percent: number | null
  todo: RoadmapTodo[]
}

const CHARACTER_FIELDS: [keyof CanvasCharacter, string][] = [
  ['identity', '身份'], ['personality', '性格'], ['motivation', '动机'], ['portrait', '立绘']
]

export function designProgress(doc: Pick<DesignDoc, 'nodes'>): DesignProgress {
  const quests = doc.nodes.filter((n): n is QuestRule => n.type === 'rule' && !!n.data.quest)
  const cards = doc.nodes.filter((n): n is Extract<CanvasNode, { type: 'entity' }> => n.type === 'entity' && !!n.data.character)
  const levels = doc.nodes.filter((n): n is LevelLike => n.type === 'level')
  const places = levels.filter((n) => !n.data.tilemap)
  const questIds = new Set(quests.map((q) => q.id))
  const byStatus: Record<CanvasQuestStatus, number> = { draft: 0, writing: 0, implemented: 0 }
  const byLane: Record<QuestLane, { total: number; implemented: number }> = {
    main: { total: 0, implemented: 0 }, side: { total: 0, implemented: 0 }, hidden: { total: 0, implemented: 0 }
  }
  for (const q of quests) {
    const status = questStatusOf(q.data.quest!)
    byStatus[status]++
    byLane[q.data.quest!.lane].total++
    if (status === 'implemented') byLane[q.data.quest!.lane].implemented++
  }
  const todo: RoadmapTodo[] = questIssues(quests).map((i) => ({
    id: i.id, name: quests.find((q) => q.id === i.id)!.name, text: i.text, area: 'quest' as const
  }))
  let filled = 0,
    complete = 0
  for (const c of cards) {
    const card = c.data.character!
    const missing = CHARACTER_FIELDS.filter(([key]) => {
      const v = card[key]
      return typeof v === 'string' ? !v.trim() : !v
    }).map(([, label]) => label)
    filled += CHARACTER_FIELDS.length - missing.length
    if (!missing.length) complete++
    else todo.push({ id: c.id, name: c.name, text: '待补充' + missing.join('、'), area: 'character' })
  }
  const linked = places.filter((n) => n.data.location?.quest_id && questIds.has(n.data.location.quest_id)).length
  for (const n of places)
    if (!n.data.location) todo.push({ id: n.id, name: n.name, text: '尚未在地图上标注', area: 'place' })
    else if (!n.data.location.quest_id || !questIds.has(n.data.location.quest_id))
      todo.push({ id: n.id, name: n.name, text: '尚未关联任务', area: 'place' })
  const ratio = (part: number, whole: number) => (whole ? part / whole : null)
  const questScore = ratio(byStatus.implemented + byStatus.writing / 2, quests.length)
  const characterScore = ratio(filled, cards.length * CHARACTER_FIELDS.length)
  const placeScore = ratio(linked, places.length)
  const scores = [questScore, characterScore, placeScore].filter((v): v is number => v !== null)
  return {
    quests: { total: quests.length, byStatus, byLane },
    characters: { total: cards.length, complete },
    places: { total: places.length, linked },
    recipes: doc.nodes.filter((n) => n.type === 'rule' && !!n.data.recipe).length,
    maps: levels.length - places.length,
    questScore, characterScore, placeScore,
    percent: scores.length ? Math.round((100 * scores.reduce((a, b) => a + b, 0)) / scores.length) : null,
    todo
  }
}
