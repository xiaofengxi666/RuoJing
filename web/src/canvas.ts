// 游戏规则画布：节点目录、连线、视口几何，以及“画布改了什么 → 怎样同步进游戏”。
// 不依赖 React，node --test 直接测（tests/canvas.test.ts）。
// 视口、连线曲线与交互手感参考若灵的节点画布。
import { TERMINAL_RUN_STATUSES } from './types.ts'
import { tilemapSummary, tilemapText } from './canvas-tilemap.ts'
import { characterRoles } from './canvas-design.ts'
import { mergeValues, same, type MergeChoices, type MergeConflict } from './canvas-reliability.ts'
import { DEFAULT_CANVAS_EFFECT } from './canvas-effects.ts'
import type {
  CanvasApplyInput, CanvasBinding, CanvasDoc, CanvasDraftNode, CanvasEdge, CanvasGenerationNode, CanvasGenerationType, CanvasItem, CanvasNode, CanvasNodeData, CanvasNodeType, CanvasProposal, CanvasRemoved, CanvasTilemap, CanvasViewport,
  GameTuningParameter, Project, RunStatus,
} from './types.ts'

export type NodeSpec = { label: string; desc: string; input: boolean; output: boolean; width: number }
/** 新连线区分玩法影响与专家依赖；未标记的旧连线兼容原有语义。 */
export const NODE_SPECS: Record<CanvasNodeType, NodeSpec> = {
  image: { label: '图片生成', desc: '生成图片、上传参考图，连接到视频或 3D 节点', input: true, output: true, width: 320 },
  text: { label: '文本生成', desc: '编写故事、脚本与提示词，为其他节点提供灵感', input: true, output: true, width: 320 },
  video: { label: '视频生成', desc: '从文字或首帧图片生成视频，在画布中播放', input: true, output: true, width: 340 },
  model3d: { label: '3D 生成', desc: '文字或图片生成模型，进入独立 3D 工作台', input: true, output: true, width: 340 },
  effect: { label: '特效', desc: 'AI 制作新特效、手动编辑图层与时间线，预览并导出像素、2D 与 3D 动画', input: true, output: true, width: 320 },
  audio: { label: '音频', desc: '生成配音、音效和音乐，上传试听并连接玩法', input: true, output: true, width: 320 },
  input: { label: '输入映射', desc: '把键盘、鼠标、手柄和触屏操作映射到游戏动作', input: false, output: true, width: 320 },
  animation: { label: '动画', desc: '连接模型或横向精灵图，预览动作并设置状态切换', input: true, output: true, width: 340 },
  game: { label: '游戏', desc: '连接素材与规则，填写玩法和胜负条件后开始制作', input: true, output: true, width: 288 },
  playtest: { label: '试玩验收', desc: '连接游戏，重放项目场景并查看断言与截图', input: true, output: false, width: 340 },
  params: { label: '数值表', desc: '全局数值：时长、上限、分数等', input: false, output: true, width: 288 },
  entity: { label: '角色 / 道具', desc: '玩家、敌人、道具的属性', input: true, output: true, width: 288 },
  level: { label: '关卡', desc: '关卡与难度曲线', input: true, output: true, width: 288 },
  rule: { label: '规则', desc: '一条玩法规则：当…则…', input: true, output: true, width: 300 },
  note: { label: '便签', desc: '记录想法，不会同步到游戏', input: false, output: false, width: 240 },
  blockout: { label: '白膜场景', desc: 'AI 搭出灰模场景，逐个灰盒检索内置资产替换成成品', input: true, output: true, width: 320 },
  component: { label: '游戏组件', desc: '已安装的 UI 组件：实时预览，直接调整挂载参数', input: false, output: true, width: 340 },
  page: { label: '页面拼装', desc: '按屏幕尺寸摆放 UI 组件，生成页面布局代码', input: true, output: true, width: 340 },
}
export const NODE_TYPES = Object.keys(NODE_SPECS) as CanvasNodeType[]
export const GENERATION_TYPES: CanvasGenerationType[] = ['image', 'text', 'video', 'model3d', 'audio']
export const CREATION_TYPES: CanvasNodeType[] = [...GENERATION_TYPES, 'effect']
export const isGenerationNode = (node: CanvasNode): node is CanvasGenerationNode => GENERATION_TYPES.includes(node.type as CanvasGenerationType)
export const hasItems = (node: CanvasNode): node is Extract<CanvasNode, { type: 'params' | 'entity' | 'level' }> =>
  node.type === 'params' || node.type === 'entity' || node.type === 'level'

// 端口行紧贴标题下方，连线端点不随节点内容高度变化。
export const HEADER_H = 42
export const PORT_ROW = 26
export const inputAnchor = (node: CanvasNode) => ({ x: node.x, y: node.y + HEADER_H + PORT_ROW / 2 })
export const outputAnchor = (node: CanvasNode) => ({ x: node.x + NODE_SPECS[node.type].width, y: node.y + HEADER_H + PORT_ROW / 2 })
export const hasPorts = (type: CanvasNodeType) => NODE_SPECS[type].input || NODE_SPECS[type].output
/** The dependency graph has ports on every executable node, including parameter tables. */
export function nodePorts(type: CanvasNodeType, kind: CanvasEdge['kind'] = 'influence') {
  if (kind === 'dependency') {
    const executable = type !== 'note' && type !== 'game' && type !== 'playtest'
    return { input: executable, output: executable }
  }
  return { input: NODE_SPECS[type].input, output: NODE_SPECS[type].output }
}

export function connectionNodeTypes(nodes: CanvasNode[], edges: CanvasEdge[], from: string, kind: CanvasEdge['kind']) {
  return NODE_TYPES.filter(type => {
    const candidate = createNode(type, 0, 0)
    return !connectionError([...nodes, candidate], edges, from, candidate.id, kind)
  })
}
export function estimateHeight(node: CanvasNode) {
  if (node.frame && !node.collapsed) return node.frame.height
  const ports = hasPorts(node.type) ? PORT_ROW : 0
  if (node.collapsed) return HEADER_H + ports + 34
  if (hasItems(node)) {
    const thumbnailHeight = node.type === 'level' && node.data.tilemap ? 110 : 0
    return HEADER_H + ports + 90 + thumbnailHeight + node.data.items.length * 40
  }
  return HEADER_H + ports + ({ game: 210, playtest: 240, audio: 350, input: 260, animation: 420, rule: 170, note: 110, image: 420, text: 350, video: 460, model3d: 600, effect: 490, blockout: 230, component: 420, page: 420 } satisfies Partial<Record<CanvasNodeType, number>> as Record<string, number>)[node.type]
}

let counter = 0
/** 满足后端 id 规则 ^[A-Za-z0-9_-]{1,48}$。 */
export function newId(prefix = 'n') {
  counter = (counter + 1) % 1296
  return prefix + Date.now().toString(36).slice(-5) + counter.toString(36).padStart(2, '0') + Math.random().toString(36).slice(2, 5)
}

export function defaultData<T extends CanvasNodeType>(type: T): CanvasNodeData[T] {
  const generation = { prompt: '', provider: '', asset_id: null, candidates: [], output_text: '', job_id: null, applied_job_id: null }
  const data: CanvasNodeData = {
    text: { ...generation },
    audio: { ...generation, audio_kind: 'sfx', seconds: 4 },
    playtest: { baseline_id: null },
    input: { actions: [] },
    animation: { columns: 1, states: [], transitions: [] },
    image: { ...generation, size: '1024x1024' },
    video: { ...generation, size: '1280x720', seconds: 8, reference_asset_id: null },
    model3d: { ...generation, mode: 'image', reference_asset_id: null, workbench: { view: 'perspective', wireframe: false, grid: true, auto_rotate: false, exposure: 1 } },
    effect: DEFAULT_CANVAS_EFFECT,
    game: { summary: '', goal: '' },
    params: { items: [] },
    entity: { description: '', items: [] },
    level: { description: '', items: [] },
    rule: { when: '', then: '', enabled: true },
    note: { text: '' },
    blockout: { prompt: '', scene: null, library: '/asset-library/catalog.json', selected_slot: null },
    component: { component_id: '', params: {} },
    page: { slug: 'main', title: '', screen: { preset: 'phone-portrait', width: 375, height: 667 }, background: '#101018', slots: [], selected_slot: null, exported: null },
  }
  return structuredClone(data[type])
}

export function createNode(type: CanvasNodeType, x: number, y: number, name?: string, data?: CanvasNodeData[CanvasNodeType]): CanvasNode {
  return { id: newId(), type, name: Array.from(name || NODE_SPECS[type].label).slice(0, 40).join(''), x: Math.round(x), y: Math.round(y),
    data: structuredClone(data ?? defaultData(type)), synced: null } as CanvasNode
}

export function newItem(kind: CanvasItem['kind'] = 'number'): CanvasItem {
  return { id: newId('i'), key: '', label: '新数值', kind, value: kind === 'number' ? 1 : kind === 'boolean' ? false : '', unit: '', binding: null }
}

export const emptyDoc = (): CanvasDoc => ({ version: 1, nodes: [], edges: [], viewport: null, removed: [] })

export function projectGameNode(project: Pick<Project, 'name' | 'description'>, x = 0, y = 0): CanvasNode {
  const summary = Array.from((project.description ?? '').trim()).slice(0, 2000).join('')
  return { ...createNode('game', x, y, project.name, { summary, goal: '' }), source_key: 'game' }
}

/** 新游戏的起点：一个游戏节点 + 一张数值表 + 一条规则，演示工作流的样子。 */
export function starterGraph(cx: number, cy: number, title: string): { nodes: CanvasNode[]; edges: CanvasEdge[] } {
  const params = createNode('params', cx - 680, cy - 220, '基础数值', { items: [
    { ...newItem(), label: '每局时长', key: 'ROUND_SECONDS', value: 60, unit: '秒', min: 10, max: 300, step: 5 },
    { ...newItem(), label: '初始生命', key: 'START_LIVES', value: 3, min: 1, max: 9, step: 1 },
  ] })
  const rule = createNode('rule', cx - 320, cy - 160, '得分', { when: '玩家收集到一个金币', then: '分数 +10，并播放收集音效', enabled: true })
  const game = createNode('game', cx + 60, cy - 160, title, { summary: '', goal: '' })
  return { nodes: [params, rule, game], edges: [{ id: newId('e'), from: params.id, to: rule.id, kind: 'influence' }, { id: newId('e'), from: rule.id, to: game.id, kind: 'influence' }] }
}

// --- 连线 ---------------------------------------------------------------------------------------
export function connectionError(nodes: CanvasNode[], edges: CanvasEdge[], from: string, to: string, kind: CanvasEdge['kind'] = 'legacy'): string | null {
  const source = nodes.find(n => n.id === from), target = nodes.find(n => n.id === to)
  if (!source || !target) return '节点不存在'
  if (from === to) return '不能连接到自身'
  if (target.type === 'playtest') {
    if (source.type !== 'game' || kind === 'dependency') return '试玩验收只接收游戏的验收连线'
    if (edges.some(edge => edge.to === to)) return '这个试玩验收已连接游戏'
    return null
  }
  if (source.type === 'game') return '游戏不能作为连线起点连接此节点，请连到试玩验收'
  if (source.type === 'playtest') return '试玩验收没有输出端口'
  if (target.type === 'audio' && source.type !== 'text') return '音频生成接收文本节点的输出'
  if (isGenerationNode(target)) {
    if (!['text', 'image'].includes(source.type)) return '生成节点接收文本或图片节点的输出'
  }
  if (kind === 'dependency') {
    if (['note', 'game'].includes(source.type) || ['note', 'game'].includes(target.type)) return '任务依赖只能连接可执行节点'
  } else {
    if (target.type === 'animation' && !['model3d', 'image'].includes(source.type)) return '动画接收模型或精灵图'
    if (target.type === 'animation' && edges.some(e => e.to === to && e.kind !== 'dependency')) return '动画已连接素材，请先移除原连线'
    if (!NODE_SPECS[source.type].output) return `「${NODE_SPECS[source.type].label}」不能作为连线起点`
    if ((target.type === 'entity' || target.type === 'level') && !isGenerationNode(source) && source.type !== 'effect') return '角色与关卡的参考输入接收素材节点'
    if (target.type === 'blockout' && !['text', 'image'].includes(source.type)) return '白膜场景接收文本或图片节点作为场景参考'
    if (target.type === 'page' && source.type !== 'component') return '页面拼装接收游戏组件节点'
    if (!NODE_SPECS[target.type].input) return `「${NODE_SPECS[target.type].label}」不接收连线，请连到规则或游戏节点`
  }
  if (edges.some(e => e.from === from && e.to === to && (e.kind ?? 'legacy') === kind)) return '已经连接'
  if (kind === 'influence') return null
  // 目标已能沿连线走回来源即成环。
  const seen = new Set<string>()
  const stack = [to]
  while (stack.length) {
    const id = stack.pop()!
    if (id === from) return '不能创建循环连接'
    if (seen.has(id)) continue
    seen.add(id)
    for (const e of edges) if (e.from === id && e.kind !== 'influence') stack.push(e.to)
  }
  return null
}

/** 水平切线的三次贝塞尔：输出在右，输入在左。 */
export function edgePath(sx: number, sy: number, tx: number, ty: number) {
  const dx = Math.abs(tx - sx), dist = Math.hypot(tx - sx, ty - sy)
  const bend = Math.max(Math.min(36, dist / 2), Math.min(240, dx * 0.5, dist * 0.5))
  return `M ${sx} ${sy} C ${sx + bend} ${sy}, ${tx - bend} ${ty}, ${tx} ${ty}`
}

// --- 视口 ---------------------------------------------------------------------------------------
export const MIN_ZOOM = 0.25
export const MAX_ZOOM = 3
export const WHEEL_STEP = 1.08
export const BUTTON_STEP = 1.25
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
export const screenToWorld = (v: CanvasViewport, sx: number, sy: number) => ({ x: (sx - v.x) / v.zoom, y: (sy - v.y) / v.zoom })
/** 以 (fx, fy) 为中心缩放，光标下的世界坐标保持不动。 */
export function zoomAt(v: CanvasViewport, next: number, fx: number, fy: number): CanvasViewport {
  const zoom = clamp(next, MIN_ZOOM, MAX_ZOOM)
  const wx = (fx - v.x) / v.zoom, wy = (fy - v.y) / v.zoom
  return { x: fx - wx * zoom, y: fy - wy * zoom, zoom }
}
export type Rect = { x: number; y: number; w: number; h: number }
export const intersects = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
export function normalizeRect(x1: number, y1: number, x2: number, y2: number): Rect {
  return { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1) }
}
export function unionRects(rects: Rect[]): Rect | null {
  if (!rects.length) return null
  const left = Math.min(...rects.map(r => r.x)), top = Math.min(...rects.map(r => r.y))
  const right = Math.max(...rects.map(r => r.x + r.w)), bottom = Math.max(...rects.map(r => r.y + r.h))
  return { x: left, y: top, w: right - left, h: bottom - top }
}
/** 把内容居中放进屏幕区域；小图最多放大到 100%，保持可读。 */
export function fitBounds(bounds: Rect | null, target: Rect): CanvasViewport {
  if (!bounds || target.w <= 0 || target.h <= 0) return { x: target.x + target.w / 2, y: target.y + target.h / 2, zoom: 1 }
  const zoom = clamp(Math.min(target.w / Math.max(1, bounds.w), target.h / Math.max(1, bounds.h)), MIN_ZOOM, 1)
  return { x: target.x + target.w / 2 - (bounds.x + bounds.w / 2) * zoom, y: target.y + target.h / 2 - (bounds.y + bounds.h / 2) * zoom, zoom }
}
/** 点阵间距：屏幕上过密时加倍。 */
export function gridStep(base: number, zoom: number, minPx: number) {
  let step = base
  while (step * zoom < minPx) step *= 2
  return step * zoom
}
export const ZOOM_PRESETS = [0.25, 0.5, 0.75, 1, 1.5, 2]

// --- 对齐、整理与小地图（交互设计参考 Dify 工作流画布，未复制代码） ------------------------------------
/** 辅助线：vertical 为竖线（x = at），from/to 是线段在另一轴上的起止。 */
export type Guide = { vertical: boolean; at: number; from: number; to: number }
export const SNAP_PX = 6
const xs = (r: Rect) => [r.x, r.x + r.w / 2, r.x + r.w]
const ys = (r: Rect) => [r.y, r.y + r.h / 2, r.y + r.h]
/**
 * 拖动吸附：移动框的左/中/右（上/中/下）与其他节点最近的对齐位置相差不超过 threshold 时，
 * 修正位移，并给出与之对齐的辅助线。端口在标题下方固定高度，顶边对齐即连线水平。
 */
export function snapMove(box: Rect, others: Rect[], threshold: number): { dx: number; dy: number; guides: Guide[] } {
  const nearest = (mine: number[], pick: (r: Rect) => number[]) => {
    let delta = Infinity
    for (const o of others) for (const a of pick(o)) for (const m of mine) if (Math.abs(a - m) < Math.abs(delta)) delta = a - m
    return Math.abs(delta) <= threshold ? delta : 0
  }
  const dx = nearest(xs(box), xs), dy = nearest(ys(box), ys)
  const moved = { ...box, x: box.x + dx, y: box.y + dy }
  const guides: Guide[] = []
  const collect = (vertical: boolean) => {
    const pick = vertical ? xs : ys
    for (const at of pick(moved)) {
      const hits = others.filter(o => pick(o).some(v => Math.abs(v - at) < 1))
      if (!hits.length) continue
      const span = [moved, ...hits].map(r => vertical ? [r.y, r.y + r.h] : [r.x, r.x + r.w])
      guides.push({ vertical, at, from: Math.min(...span.map(s => s[0])), to: Math.max(...span.map(s => s[1])) })
    }
  }
  collect(true); collect(false)
  return { dx, dy, guides }
}

export type AlignMode = 'left' | 'center' | 'right' | 'top' | 'middle' | 'bottom' | 'distribute-x' | 'distribute-y'
/** 多选对齐 / 等距分布，返回需要移动的节点新坐标。分布至少需要 3 个节点。 */
export function alignRects(items: { id: string; rect: Rect }[], mode: AlignMode): Record<string, { x: number; y: number }> {
  const out: Record<string, { x: number; y: number }> = {}
  const box = unionRects(items.map(i => i.rect))
  if (!box || items.length < 2) return out
  if (mode === 'distribute-x' || mode === 'distribute-y') {
    if (items.length < 3) return out
    const h = mode === 'distribute-x'
    const sorted = [...items].sort((a, b) => h ? a.rect.x - b.rect.x : a.rect.y - b.rect.y)
    const used = sorted.reduce((n, i) => n + (h ? i.rect.w : i.rect.h), 0)
    const gap = ((h ? box.w : box.h) - used) / (sorted.length - 1)
    let at = h ? box.x : box.y
    for (const { id, rect } of sorted) {
      out[id] = h ? { x: Math.round(at), y: rect.y } : { x: rect.x, y: Math.round(at) }
      at += (h ? rect.w : rect.h) + gap
    }
    return out
  }
  for (const { id, rect } of items) {
    const x = mode === 'left' ? box.x : mode === 'center' ? box.x + (box.w - rect.w) / 2 : mode === 'right' ? box.x + box.w - rect.w : rect.x
    const y = mode === 'top' ? box.y : mode === 'middle' ? box.y + (box.h - rect.h) / 2 : mode === 'bottom' ? box.y + box.h - rect.h : rect.y
    out[id] = { x: Math.round(x), y: Math.round(y) }
  }
  return out
}

/**
 * 一键整理：有连线的节点按最长依赖路径分列（游戏节点固定在最右列），列内按上游的平均次序排，
 * 减少交叉；没有连线的节点（含便签）排在下方一行。整体保持原来的左上角，视野不会跳走。
 */
export function organize(nodes: CanvasNode[], edges: CanvasEdge[], sizeOf: (n: CanvasNode) => { w: number; h: number },
  gap = { x: 96, y: 40 }): Record<string, { x: number; y: number }> {
  const out: Record<string, { x: number; y: number }> = {}
  if (!nodes.length) return out
  const ids = new Set(nodes.map(n => n.id))
  const live = edges.filter(e => ids.has(e.from) && ids.has(e.to))
  const linked = nodes.filter(n => live.some(e => e.from === n.id || e.to === n.id))
  const loose = nodes.filter(n => !linked.includes(n)).sort((a, b) => a.x - b.x || a.y - b.y)
  const parents = (id: string) => live.filter(e => e.to === id).map(e => e.from)
  const layer = new Map<string, number>()
  const depth = (id: string, path: Set<string>): number => {
    if (layer.has(id)) return layer.get(id)!
    if (path.has(id)) return 0
    path.add(id)
    const ps = parents(id)
    const d = ps.length ? 1 + Math.max(...ps.map(p => depth(p, path))) : 0
    path.delete(id)
    layer.set(id, d)
    return d
  }
  for (const n of linked) depth(n.id, new Set())
  const last = Math.max(0, ...linked.filter(n => n.type !== 'game' && n.type !== 'playtest').map(n => layer.get(n.id)! + 1))
  for (const n of linked) if (n.type === 'game') layer.set(n.id, Math.max(last, layer.get(n.id)!))
  for (const n of linked) if (n.type === 'playtest') layer.set(n.id, 1 + Math.max(last, ...parents(n.id).map(id => layer.get(id)!)))
  const columns: CanvasNode[][] = Array.from({ length: Math.max(-1, ...layer.values()) + 1 }, () => [])
  for (const n of linked) columns[layer.get(n.id)!].push(n)
  const order = new Map<string, number>()
  columns.forEach((col, c) => {
    const key = (n: CanvasNode) => {
      const ps = parents(n.id).filter(p => order.has(p))
      return c === 0 || !ps.length ? n.y / 1e4 : ps.reduce((s, p) => s + order.get(p)!, 0) / ps.length
    }
    col.sort((a, b) => key(a) - key(b) || a.y - b.y)
    col.forEach((n, i) => order.set(n.id, i))
  })
  const left = Math.min(...nodes.map(n => n.x)), top = Math.min(...nodes.map(n => n.y))
  const heights = columns.map(col => col.reduce((s, n) => s + sizeOf(n).h, 0) + Math.max(0, col.length - 1) * gap.y)
  const tallest = Math.max(0, ...heights)
  let x = left
  columns.forEach((col, c) => {
    if (!col.length) return
    let y = top + (tallest - heights[c]) / 2
    for (const n of col) { out[n.id] = { x: Math.round(x), y: Math.round(y) }; y += sizeOf(n).h + gap.y }
    x += Math.max(...col.map(n => sizeOf(n).w)) + gap.x
  })
  let lx = left
  const ly = top + (linked.length ? tallest + gap.y * 2 : 0)
  for (const n of loose) { out[n.id] = { x: Math.round(lx), y: Math.round(ly) }; lx += sizeOf(n).w + gap.y }
  return out
}

/**
 * 在连线中间插入节点（默认一条规则）：拆成 来源 → 新节点 → 目标。两端间距不够时，
 * 把目标及其下游整体右移，给新节点让出位置；落点被其他节点占用时向下避让。
 */
export function insertOnEdge(doc: Pick<CanvasDoc, 'nodes' | 'edges'>, edgeId: string,
  rectOf: (n: CanvasNode) => Rect = n => ({ x: n.x, y: n.y, w: NODE_SPECS[n.type].width, h: estimateHeight(n) }), type: CanvasNodeType = 'rule', gap = 64):
  { nodes: CanvasNode[]; edges: CanvasEdge[]; node: CanvasNode } | null {
  const edge = doc.edges.find(e => e.id === edgeId)
  const from = edge && doc.nodes.find(n => n.id === edge.from), to = edge && doc.nodes.find(n => n.id === edge.to)
  if (!edge || !from || !to || !NODE_SPECS[type].input || !NODE_SPECS[type].output) return null
  if (from.type === 'game' || to.type === 'playtest') return null
  const width = NODE_SPECS[type].width
  const room = to.x - (from.x + NODE_SPECS[from.type].width)
  const shift = Math.max(0, width + gap * 2 - room)
  const downstream = new Set<string>()
  if (shift) {
    const stack = [to.id]
    while (stack.length) {
      const id = stack.pop()!
      if (downstream.has(id) || id === from.id) continue
      downstream.add(id)
      for (const e of doc.edges) if (e.from === id) stack.push(e.to)
    }
  }
  const nodes = doc.nodes.map(n => downstream.has(n.id) ? { ...n, x: n.x + shift } : n)
  const s = outputAnchor(from), t = inputAnchor({ ...to, x: to.x + shift })
  const node = createNode(type, (s.x + t.x - width) / 2, (s.y + t.y) / 2 - HEADER_H - PORT_ROW / 2)
  const others = nodes.map(rectOf), h = estimateHeight(node), margin = 24
  for (let i = 0; i < nodes.length; i++) {
    const hit = others.find(r => intersects({ x: node.x - margin, y: node.y - margin, w: width + margin * 2, h: h + margin * 2 }, r))
    if (!hit) break
    node.y = Math.round(hit.y + hit.h + margin + 1)
  }
  const edges = [...doc.edges.filter(e => e.id !== edgeId), { id: newId('e'), from: from.id, to: node.id, kind: edge.kind }, { id: newId('e'), from: node.id, to: to.id, kind: edge.kind }]
  return { nodes: [...nodes, node], edges, node }
}

/** 小地图：把内容与当前视野一起缩放进 box，mini = world * scale + offset。 */
export function minimapFrame(content: Rect | null, view: Rect, box: { w: number; h: number }) {
  const b = unionRects(content ? [content, view] : [view])!
  const pad = Math.max(b.w, b.h) * 0.06
  const bounds = { x: b.x - pad, y: b.y - pad, w: b.w + pad * 2, h: b.h + pad * 2 }
  const scale = Math.min(box.w / bounds.w, box.h / bounds.h)
  return { scale, ox: (box.w - bounds.w * scale) / 2 - bounds.x * scale, oy: (box.h - bounds.h * scale) / 2 - bounds.y * scale }
}

// --- 从游戏读取 / AI 建议落到画布 ------------------------------------------------------------------
/** 自左向右分层：数值与角色在左，规则居中，游戏在右；有连线时按依赖深度分列。 */
export function layoutDrafts(drafts: CanvasDraftNode[], edges: [number, number][], origin = { x: 0, y: 0 }): { nodes: CanvasNode[]; edges: CanvasEdge[] } {
  const depth = (index: number, seen: Set<number> = new Set()): number => {
    if (seen.has(index)) return 0
    seen.add(index)
    const parents = edges.filter(([, b]) => b === index).map(([a]) => a)
    return parents.length ? 1 + Math.max(...parents.map(p => depth(p, new Set(seen)))) : 0
  }
  const base: Record<CanvasNodeType, number> = { params: 0, entity: 0, level: 0, note: 0, rule: 1, game: 2, playtest: 3, text: 0, image: 1, video: 2, model3d: 2, audio: 1, effect: 1, blockout: 2, component: 0, page: 1, input: 0, animation: 2 }
  const columns = drafts.map((d, i) => d.type === 'game' || d.type === 'playtest' ? -1 : Math.min(3, Math.max(base[d.type], depth(i))))
  const gameColumn = Math.max(1, ...columns.filter(col => col >= 0)) + 1
  const rows: Record<number, number> = {}
  const nodes = drafts.map((d, i) => {
    const col = d.type === 'game' ? gameColumn : d.type === 'playtest' ? gameColumn + 1 : columns[i]
    const node = createNode(d.type, 0, 0, d.name, d.data)
    const y = rows[col] ?? 0
    rows[col] = y + estimateHeight(node) + 36
    node.x = Math.round(origin.x + col * 380)
    node.y = Math.round(origin.y + y)
    return node
  })
  // 游戏节点位于验收前一列，验收节点放在游戏之后。
  const tallest = Math.max(...Object.values(rows), 0)
  for (const node of nodes) if (node.type === 'game') node.y = Math.round(origin.y + Math.max(0, tallest / 2 - 120))
  const game = nodes.find(node => node.type === 'game')
  for (const node of nodes) if (node.type === 'playtest' && game)
    node.y = Math.round(game.y + (estimateHeight(game) - estimateHeight(node)) / 2)
  return { nodes, edges: edges.map(([a, b]) => ({ id: newId('e'), from: nodes[a].id, to: nodes[b].id, kind: 'influence' })) }
}

/** 读取的节点代表游戏现状，所以直接视为已同步。 */
export function markAllSynced(nodes: CanvasNode[]): CanvasNode[] {
  return nodes.map(n => n.type === 'note' ? n : { ...n, synced: structuredClone(n.data) } as CanvasNode)
}

/** 采纳 AI 建议：改动选中节点，新节点放在选区右侧并接到游戏节点。 */
export function applyProposal(doc: CanvasDoc, proposal: CanvasProposal & { base: Record<string, CanvasNode> }, at: { x: number; y: number }, choices: MergeChoices = {}): { doc: CanvasDoc; added: string[]; conflicts: MergeConflict[] } {
  const nodes = [...doc.nodes]
  const removed = [...doc.removed]
  const conflicts: MergeConflict[] = []
  for (const change of proposal.changes) {
    const base = proposal.base[change.id]
    if (!base) continue
    const index = nodes.findIndex(n => n.id === change.id)
    const current = index < 0 ? undefined : nodes[index]
    const incoming = { ...base, name: change.name || base.name, data: change.data } as CanvasNode
    const result = mergeValues<CanvasNode | undefined>(base, current, incoming, choices, change.id)
    conflicts.push(...result.conflicts)
    if (result.value) {
      if (index < 0) {
        nodes.push(result.value)
        const deletion = removed.findIndex(r => r.id ? r.id === change.id
          : r.type === base.type && r.name === base.name && r.summary === nodeSummary(base).slice(0, 600))
        if (deletion >= 0) removed.splice(deletion, 1)
      } else nodes[index] = result.value
    }
  }
  const occupied = nodes.filter(n => !n.frame).map(n => ({ x:n.x, y:n.y, w:NODE_SPECS[n.type].width, h:estimateHeight(n) }))
  const created = proposal.new_nodes.map(d => {
    const node = createNode(d.type, at.x, at.y, d.name, d.data)
    const bounds = { x:node.x, y:node.y, w:NODE_SPECS[node.type].width, h:estimateHeight(node) }
    // Move monotonically below collisions; preview and acceptance use the same placement.
    for (;;) {
      const collisions = occupied.filter(r => intersects({ x:bounds.x - 24, y:bounds.y - 24, w:bounds.w + 48, h:bounds.h + 48 }, r))
      if (!collisions.length) break
      bounds.y = Math.max(...collisions.map(r => r.y + r.h)) + 40
    }
    node.y = bounds.y; occupied.push(bounds)
    return node
  })
  const game = nodes.find(n => n.type === 'game')
  const edges: CanvasEdge[] = [...doc.edges, ...(game ? created.filter(n => NODE_SPECS[n.type].output).map(n => ({ id: newId('e'), from: n.id, to: game.id, kind: 'influence' as const })) : [])]
  return { doc: { ...doc, nodes: [...nodes, ...created], edges, removed }, added: created.map(n => n.id), conflicts }
}

// --- 改动检测与同步 ----------------------------------------------------------------------------------
export type Diff =
  | { kind: 'value'; item: CanvasItem; from: CanvasItem['value'] }
  | { kind: 'item-added'; item: CanvasItem }
  | { kind: 'item-removed'; item: CanvasItem }
  | { kind: 'text'; field: string; label: string; from: string; to: string }
export type CanvasEditSource = 'user' | 'ai'
export type CanvasEditSources = Record<string, Record<string, CanvasEditSource>>

export function editSourceKey(diff: Diff): string {
  return diff.kind === 'text' ? `field:${diff.field}` : `item:${diff.item.id}`
}

const TEXT_FIELDS: Record<string, string> = { summary: '核心玩法', goal: '胜负条件', description: '说明', when: '触发条件', then: '结果', enabled: '是否启用' }

/** 两份同类型 data 的差异；只看会影响游戏的内容（标签、范围等编辑辅助信息不算）。 */
export function diffData(before: CanvasNodeData[CanvasNodeType], after: CanvasNodeData[CanvasNodeType]): Diff[] {
  const diffs: Diff[] = []
  const a = before as Record<string, unknown>, b = after as Record<string, unknown>
  for (const [field, label] of Object.entries({ actions: '输入映射', states: '动画状态', transitions: '动画切换', columns: '图集列数', save_on: '存档时机' })) {
    if (!same(a[field] ?? null, b[field] ?? null)) diffs.push({ kind: 'text', field, label, from: JSON.stringify(a[field] ?? null), to: JSON.stringify(b[field] ?? null) })
  }
  if ('effect_id' in b) for (const [field, label] of [['effect_id', '特效'], ['options', '特效参数'], ['composition', '特效工程'], ['asset_id', '特效资产']] as const) {
    if (!same(a[field] ?? null, b[field] ?? null)) diffs.push({ kind: 'text', field, label,
      from: typeof a[field] === 'object' && a[field] ? JSON.stringify(a[field]) : String(a[field] ?? '未保存'),
      to: typeof b[field] === 'object' && b[field] ? JSON.stringify(b[field]) : String(b[field] ?? '未保存') })
  }
  if (!same(a.quest, b.quest)) diffs.push({ kind: 'text', field: 'quest', label: '剧情分支', from: JSON.stringify(a.quest ?? null), to: JSON.stringify(b.quest ?? null) })
  if (!same(a.tilemap ?? null, b.tilemap ?? null)) diffs.push({ kind: 'text', field: 'tilemap', label: '地图图块',
    from: a.tilemap ? tilemapSummary(a.tilemap as CanvasTilemap) : '无', to: b.tilemap ? tilemapSummary(b.tilemap as CanvasTilemap) : '无' })
  const oldCard = 'character' in before ? before.character : undefined
  const card = 'character' in after ? after.character : undefined
  if (!same(oldCard, card)) for (const [key, label] of [['role','定位'],['identity','身份'],['personality','性格'],['motivation','动机'],['portrait','立绘'],['relations','角色关系']] as const) {
    const old = oldCard?.[key], value = card?.[key]
    const show = (v: unknown) => typeof v === 'string' ? v : v ? JSON.stringify(v) : ''
    if (!same(old, value)) diffs.push({ kind:'text', field:key, label, from:show(old), to:show(value) })
  }
  if ('scene' in b && 'library' in b) {
    const scene = (v: unknown) => {
      const value = v as { slots: { replacedWith?: string }[] } | null | undefined
      return value ? `${value.slots.length} 个灰盒 · 已替换 ${value.slots.filter(s => s.replacedWith).length}` : '尚未生成'
    }
    if ((a.prompt ?? '') !== (b.prompt ?? '')) diffs.push({ kind: 'text', field: 'prompt', label: '场景描述', from: String(a.prompt ?? ''), to: String(b.prompt ?? '') })
    if (!same(a.scene ?? null, b.scene ?? null)) diffs.push({ kind: 'text', field: 'scene', label: '白膜场景', from: scene(a.scene), to: scene(b.scene) })
  }
  if ('component_id' in b) {
    if (a.component_id !== b.component_id) diffs.push({ kind: 'text', field: 'component_id', label: '组件', from: String(a.component_id ?? ''), to: String(b.component_id ?? '') })
    if (!same(a.params ?? {}, b.params ?? {})) diffs.push({ kind: 'text', field: 'params', label: '组件参数', from: JSON.stringify(a.params ?? {}), to: JSON.stringify(b.params ?? {}) })
  }
  if ('slots' in b && 'screen' in b) {
    const screen = (v: unknown) => { const s = v as { width: number; height: number } | undefined; return s ? `${s.width}×${s.height}` : '' }
    const slots = (v: unknown) => ((v as { name: string; component_id: string }[] | undefined) ?? []).map(s => `${s.name}(${s.component_id})`).join('、') || '无'
    if (!same(a.screen, b.screen)) diffs.push({ kind: 'text', field: 'screen', label: '设计屏幕', from: screen(a.screen), to: screen(b.screen) })
    if (!same(a.slots ?? [], b.slots ?? [])) diffs.push({ kind: 'text', field: 'slots', label: '页面布局', from: slots(a.slots), to: slots(b.slots) })
    if (!same(a.exported ?? null, b.exported ?? null)) diffs.push({ kind: 'text', field: 'exported', label: '布局代码',
      from: (a.exported as { path?: string } | null)?.path ?? '未生成', to: (b.exported as { path?: string } | null)?.path ?? '未生成' })
  }
  if (!same(a.structure ?? null, b.structure ?? null)) diffs.push({ kind: 'text', field: 'structure', label: '事件 / 条件 / 动作', from: a.structure ? JSON.stringify(a.structure) : '文字规则', to: b.structure ? JSON.stringify(b.structure) : '文字规则' })
  for (const field of Object.keys(TEXT_FIELDS)) {
    if (!(field in b) || a[field] === b[field]) continue
    const show = (v: unknown) => typeof v === 'boolean' ? (v ? '启用' : '停用') : String(v ?? '')
    diffs.push({ kind: 'text', field, label: TEXT_FIELDS[field], from: show(a[field]), to: show(b[field]) })
  }
  if (Array.isArray(b.items)) {
    const old = new Map(((a.items as CanvasItem[]) ?? []).map(i => [i.id, i]))
    for (const item of b.items as CanvasItem[]) {
      const prev = old.get(item.id)
      if (!prev) diffs.push({ kind: 'item-added', item })
      else if (prev.value !== item.value) diffs.push({ kind: 'value', item, from: prev.value })
      if (prev && ((prev.runtime ?? null) !== (item.runtime ?? null) || !!prev.persist !== !!item.persist)) {
        const mode = (i: CanvasItem) => i.persist ? '局内状态（存档）' : i.runtime ? '局内状态' : i.runtime === false ? '静态配置' : '自动'
        diffs.push({ kind: 'text', field: 'runtime:' + item.id, label: item.label + ' · 状态用途', from: mode(prev), to: mode(item) })
      }
      old.delete(item.id)
    }
    for (const item of old.values()) diffs.push({ kind: 'item-removed', item })
  }
  return diffs
}

export type Pending =
  | { kind: 'node'; node: CanvasNode; diffs: Diff[] }
  | { kind: 'added'; node: CanvasNode }
  | { kind: 'removed'; removed: CanvasRemoved }

export function pendingChanges(doc: CanvasDoc): Pending[] {
  const out: Pending[] = []
  for (const node of doc.nodes) {
    if (node.type === 'note' || node.type === 'playtest' || isGenerationNode(node)) continue
    if (!node.synced) { out.push({ kind: 'added', node }); continue }
    const diffs = diffData(node.synced, node.data)
    if (diffs.length) out.push({ kind: 'node', node, diffs })
  }
  for (const removed of doc.removed) out.push({ kind: 'removed', removed })
  return out
}
export const pendingCount = (pending: Pending[]) => pending.reduce((n, p) => n + (p.kind === 'node' ? p.diffs.length : 1), 0)

export const bindingText = (binding: CanvasBinding) => 'anchor' in binding ? binding.anchor : 'parameter' in binding ? binding.parameter : binding.target
export type WrittenBindings = Record<string, string | Exclude<CanvasBinding, { anchor: string }>>
export type DirectChange = CanvasApplyInput['changes'][number]
export function directChanges(pending: Pending[]): DirectChange[] {
  const out: DirectChange[] = []
  for (const p of pending) {
    if (p.kind !== 'node') continue
    for (const d of p.diffs) {
      if (d.kind !== 'value' || !d.item.binding || (d.item.kind !== 'number' && d.item.kind !== 'boolean') || typeof d.from !== typeof d.item.value) continue
      const id = `${p.node.id}.${d.item.id}`
      const binding = d.item.binding
      if ('expected' in binding) {
        if (d.item.kind === 'number' && typeof d.item.value === 'number') {
          out.push({ ...binding, id, kind: 'number', value: d.item.value })
        }
      } else {
        out.push({ ...binding, id, kind: d.item.kind, value: d.item.value as number | boolean })
      }
    }
  }
  return out
}

/** 与后端 replace_in_anchor 一致：改写锚点里最后一个数字 / 布尔字面量。 */
export function rewriteAnchor(anchor: string, kind: 'number' | 'boolean', value: number | boolean): string {
  const pattern = kind === 'number' ? /-?\d+(?:\.\d+)?/g : /\b(?:true|false|True|False)\b/g
  const matches = [...anchor.matchAll(pattern)]
  const last = matches.at(-1)
  if (!last || last.index === undefined) return anchor
  let text: string
  if (kind === 'boolean') text = last[0][0] === last[0][0].toUpperCase() ? (value ? 'True' : 'False') : String(value)
  else {
    const n = Number(value)
    text = Number.isInteger(n) && !last[0].includes('.') ? String(n) : (() => { const t = n.toFixed(6).replace(/0+$/, ''); return t.endsWith('.') ? t + '0' : t })()
  }
  return anchor.slice(0, last.index) + text + anchor.slice(last.index + last[0].length)
}

/**
 * 标记已同步。仅用于已确认写入的快照；all 只能在专家成功完成后传入。
 */
export function markSynced(doc: CanvasDoc, anchors: WrittenBindings, all: boolean): CanvasDoc {
  const nodes = doc.nodes.map(node => {
    if (node.type === 'note') return node
    if (!hasItems(node)) return all ? { ...node, synced: structuredClone(node.data) } as CanvasNode : node
    const synced = node.synced as CanvasNodeData['params'] | null | undefined
    const items = node.data.items.map(item => {
      const receipt = anchors[`${node.id}.${item.id}`]
      if (receipt && item.binding) return { ...item, binding: typeof receipt === 'string' ? { file: item.binding.file, anchor: receipt } : receipt }
      const before = synced?.items.find(i => i.id === item.id)
      if (all && item.binding && 'anchor' in item.binding && before && before.value !== item.value && (item.kind === 'number' || item.kind === 'boolean'))
        return { ...item, binding: { ...item.binding, anchor: rewriteAnchor(item.binding.anchor, item.kind, item.value as number | boolean) } }
      return item
    })
    const data = { ...node.data, items }
    if (all || !synced) return all ? { ...node, data, synced: structuredClone(data) } as CanvasNode : { ...node, data } as CanvasNode
    // 只同步了部分数值：已写入的项在 synced 中更新为当前值，其余保持待同步。
    const syncedItems = synced.items.map(s => {
      const current = items.find(i => i.id === s.id)
      return current && anchors[`${node.id}.${s.id}`] ? { ...s, value: current.value, binding: current.binding } : s
    })
    return { ...node, data, synced: { ...synced, items: syncedItems } } as CanvasNode
  })
  return { ...doc, nodes, removed: all ? [] : doc.removed }
}

/** Acknowledge the submitted values, keeping edits made while execution was in flight pending. */
export function acknowledgeSync(current: CanvasDoc, submitted: CanvasDoc, anchors: WrittenBindings, completed?: Set<string>, all = false): CanvasDoc {
  const acknowledged = markSynced(submitted, anchors, all || !!completed)
  const nodes = current.nodes.map(node => {
    const before = submitted.nodes.find(n => n.id === node.id)
    const applied = acknowledged.nodes.find(n => n.id === node.id)
    if (!before || !applied || node.type === 'note' || (completed && !completed.has(node.id))) return node
    let data = node.data
    if (hasItems(node) && hasItems(before) && hasItems(applied)) {
      data = { ...node.data, items: node.data.items.map(item => {
        const old = before.data.items.find(i => i.id === item.id)
        const next = applied.data.items.find(i => i.id === item.id)
        return old && next && same(item.binding, old.binding) ? { ...item, binding: next.binding } : item
      }) }
    }
    return { ...node, data, synced: applied.synced } as CanvasNode
  })
  // Multiset subtraction preserves deletions made after submission, even with identical labels.
  const toRemove = all ? [...submitted.removed] : []
  const removed = current.removed.filter(r => {
    const i = toRemove.findIndex(s => same(s, r))
    if (i < 0) return true
    toRemove.splice(i, 1); return false
  })
  for (const node of submitted.nodes) {
    if (node.type === 'note' || (!all && !completed?.has(node.id)) || current.nodes.some(n => n.id === node.id)) continue
    const entry = { id: node.id, type: node.type, name: node.name, summary: nodeSummary(node).slice(0, 600) }
    if (!removed.some(r => r.id ? r.id === node.id : r.type === entry.type && r.name === entry.name && r.summary === entry.summary)) removed.push(entry)
  }
  return { ...current, nodes, removed }
}

/** Rebase only synced tuning fields. Edits made while the undo request was in flight stay pending. */
export function restoreTuningValues(nodes: CanvasNode[], parameters: GameTuningParameter[]): CanvasNode[] {
  const values = new Map(parameters.map(p => [p.id, p.value]))
  return nodes.map(node => {
    if (!hasItems(node) || !node.synced) return node
    const restored = new Map<string, CanvasItem>()
    const synced = node.synced.items.map(item => {
      const binding = item.binding
      if (item.kind !== 'number' || binding?.file !== 'tuning.json' || 'target' in binding) return item
      const value = values.get('parameter' in binding ? binding.parameter : item.key)
      if (value === undefined) return item
      const next = { ...item, value, binding: 'parameter' in binding ? { ...binding, expected: value }
        : { ...binding, anchor: rewriteAnchor(binding.anchor, 'number', value) } }
      restored.set(item.id, next)
      return next
    })
    if (!restored.size) return node
    const previous = new Map(node.synced.items.map(i => [i.id, i]))
    const items = node.data.items.map(item => {
      const next = restored.get(item.id), old = previous.get(item.id)
      if (!next || !old || !same(item.binding, old.binding)) return item
      return { ...item, binding: next.binding, value: item.value === old.value ? next.value : item.value }
    })
    return { ...node, data: { ...node.data, items }, synced: { ...node.synced, items: synced } } as CanvasNode
  })
}

const fmt = (item: CanvasItem, value: CanvasItem['value'] = item.value) =>
  typeof value === 'boolean' ? (value ? '开启' : '关闭') : `${value}${item.unit ? ' ' + item.unit : ''}`
const where = (item: CanvasItem) => item.binding ? `（${item.binding.file} 中的 \`${bindingText(item.binding)}\`）` : item.key ? `（源码名 ${item.key}）` : ''

/** 节点的一行说明，供 AI 理解上下文。 */
export function nodeSummary(node: CanvasNode): string {
  const d = node.data as Record<string, unknown>
  const items = hasItems(node) ? node.data.items.map(i => `${i.label}=${fmt(i)}`).join('，') : ''
  const text = isGenerationNode(node) ? `${node.data.prompt} ${node.data.output_text || ''}${node.data.asset_id ? ` · 资产 ${node.data.asset_id}` : ''}`
    : node.type === 'playtest' ? `试玩场景 · ${node.data.baseline_id ?? '全部项目场景'}`
    : node.type === 'input' ? node.data.actions.map(a => a.label + ' ' + [a.key, a.mouse, a.gamepad == null ? '' : '手柄 ' + a.gamepad, a.touch && '触屏'].filter(Boolean).join('/')).join('、')
    : node.type === 'animation' ? node.data.states.map(s => s.name).join('、') + ' · ' + node.data.transitions.length + ' 个转换'
    : node.type === 'effect' ? `${node.data.effect_id} · ${JSON.stringify(node.data.options)}${node.data.composition ? ` · 自制工程 ${JSON.stringify(node.data.composition)}` : ''}${node.data.asset_id ? ` · 资产 ${node.data.asset_id}` : ' · 尚未保存精灵图'} ${node.data.description}`
    : node.type === 'rule' ? `当 ${node.data.when} 则 ${node.data.then}${node.data.enabled ? '' : '（已停用）'}`
    : node.type === 'entity' && node.data.character ? [node.data.character.role ? characterRoles[node.data.character.role] : '',node.data.description,node.data.character.identity,node.data.character.personality,node.data.character.motivation].filter(Boolean).join(' · ')
    : node.type === 'level' ? `${node.data.description}${node.data.tilemap ? ` · 图块地图 ${node.data.tilemap.cols}×${node.data.tilemap.rows}` : ''}`
    : node.type === 'game' ? `${node.data.summary} ${node.data.goal}`
    : node.type === 'blockout' ? `${node.data.prompt}${node.data.scene ? ` · 白膜 ${node.data.scene.slots.length} 个灰盒：${node.data.scene.slots.map(s =>
      `${s.label}${s.replacedWith ? '→' + s.replacedWith : ''} [${[s.id, s.role, s.fittedAssetId, s.check_id].filter(Boolean).join(', ')}]`
    ).join('、')}` : ' · 尚未生成白膜'}`
    : node.type === 'component' ? `组件 ${node.data.component_id || '（未选择）'} · 参数 ${JSON.stringify(node.data.params)}`
    : node.type === 'page' ? `${node.data.title || node.data.slug} · 屏幕 ${node.data.screen.width}×${node.data.screen.height} · ${node.data.slots.map(s => `${s.name}(${s.component_id}) @${Math.round(s.x)},${Math.round(s.y)} ${Math.round(s.width)}×${Math.round(s.height)}`).join('、') || '尚未摆放组件'}${node.data.exported ? ` · 已生成 ${node.data.exported.path}` : ''}`
    : String(d.description ?? d.text ?? '')
  return `[${NODE_SPECS[node.type].label}] ${node.name}：${[text.trim(), items].filter(Boolean).join('；')}`.slice(0, 400)
}

function describeDiff(d: Diff): string {
  if (d.kind === 'value') return `把「${d.item.label}」从 ${fmt(d.item, d.from)} 改为 ${fmt(d.item)}${where(d.item)}`
  if (d.kind === 'item-added') return `新增数值「${d.item.label}」= ${fmt(d.item)}${d.item.hint ? `，${d.item.hint}` : ''}`
  if (d.kind === 'item-removed') return `移除数值「${d.item.label}」${where(d.item)}的作用`
  return `${d.label}：「${d.from || '（空）'}」→「${d.to || '（空）'}」`
}

/** 把待同步的改动写成给专家的任务说明；excluded 是已经直接写入源码的项。 */
export function syncPrompt(gameName: string, pending: Pending[], excluded: Set<string>, extra = ''): string {
  const lines: string[] = []
  for (const p of pending) {
    if (p.kind === 'added') {
      const n = p.node
      if (n.type === 'rule') lines.push(`新增规则「${n.name}」：当 ${n.data.when || '（未写）'}，则 ${n.data.then || '（未写）'}${n.data.enabled ? '' : '（先不启用）'}${n.data.structure ? '\n结构化事件/条件/动作（以此为准）：' + JSON.stringify(n.data.structure) : ''}`)
      else if (hasItems(n)) lines.push(`新增「${n.name}」（${NODE_SPECS[n.type].label}）${'description' in n.data && n.data.description ? '：' + n.data.description : ''}，数值：${n.data.items.map(i => `${i.label}=${fmt(i)}`).join('，') || '无'}`)
      else lines.push(`新增：${nodeSummary(n)}`)
      if (n.type === 'entity' && n.data.character) lines.push('角色卡：' + JSON.stringify(n.data.character))
      if (n.type === 'rule' && n.data.quest) lines.push('剧情分支：' + JSON.stringify(n.data.quest))
      if (n.type === 'animation' || n.type === 'input') lines.push('节点 ' + n.id + ' 的配置：' + JSON.stringify(n.data))
      if (hasItems(n) && n.data.items.some(i => i.runtime != null)) lines.push('状态定义：' + JSON.stringify(n.data.items.filter(i => i.runtime != null).map(i => ({ node_id: n.id, item_id: i.id, kind: i.kind, runtime: i.runtime, persist: !!i.persist }))))
      if (n.type === 'level' && n.data.tilemap) lines.push(tilemapText(n.name, n.data.tilemap))
    } else if (p.kind === 'removed') {
      lines.push(`删除${NODE_SPECS[p.removed.type].label}「${p.removed.name}」${p.removed.summary ? `（原内容：${p.removed.summary}）` : ''}`)
    } else {
      const diffs = p.diffs.filter(d => !(d.kind === 'value' && excluded.has(`${p.node.id}.${d.item.id}`)))
      if (!diffs.length) continue
      lines.push(`「${p.node.name}」（${NODE_SPECS[p.node.type].label}）：\n${diffs.map(d => '   - ' + describeDiff(d)).join('\n')}`)
      if (p.node.type === 'level' && p.node.data.tilemap && diffs.some(d => d.kind === 'text' && d.field === 'tilemap'))
        lines.push(tilemapText(p.node.name, p.node.data.tilemap))
    }
  }
  if (!lines.length) return ''
  const prompt = [
    `请按「规则画布」上的修改调整游戏「${gameName}」。`,
    '只做下面清单里的改动，其余玩法、手感和界面保持不变；数值请写在原来的位置（不要拆成新的配置文件），改完自测确保游戏可正常运行。',
    '',
    ...lines.map((l, i) => `${i + 1}. ${l}`),
    ...(extra.trim() ? ['', `补充要求：${extra.trim()}`] : []),
  ].join('\n')
  if (prompt.length > 7900) throw Error('修改内容超过普通专家单次上限，请选择画布工作流或分批同步')
  return prompt
}

// --- 预览台 ---------------------------------------------------------------------------------------
export type PreviewSize = 'fill' | 'landscape' | 'portrait' | 'square'
/** ratio 为宽高比；fill 铺满侧栏，交给游戏自己适配。 */
export const PREVIEW_SIZES: Record<PreviewSize, { label: string; ratio: number | null }> = {
  fill: { label: '铺满', ratio: null },
  landscape: { label: '横屏 16:9', ratio: 16 / 9 },
  portrait: { label: '竖屏 9:16', ratio: 9 / 16 },
  square: { label: '方形 1:1', ratio: 1 },
}
export const isPreviewSize = (v: unknown): v is PreviewSize => typeof v === 'string' && Object.hasOwn(PREVIEW_SIZES, v)

export const SIDE_MIN = 280
export const SIDE_MAX = 760
export const SIDE_DEFAULT = 320
export const SIDE_WIDE = 520
/** 侧栏宽度：至少留给画布 360px。 */
export const clampSide = (w: number, viewport: number) => Math.round(clamp(w, SIDE_MIN, Math.max(SIDE_MIN, Math.min(SIDE_MAX, viewport - 360))))

/**
 * 项目事件对预览台的影响。用户直写数值、恢复版本后立即刷新；专家运行中的写入先记为待刷新，
 * 等运行结束（任意终态）统一刷新一次，避免玩到一半的游戏被反复重载。
 */
export function previewEffect(ev: { type: string; data: Record<string, unknown> }, running: boolean): 'reload' | 'stale' | null {
  if (ev.type === 'file.changed') return 'stale'
  const tuningChanged = ev.type === 'project.version' && (ev.data.kind === 'game_tuning' || ev.data.kind === 'game_tuning_undo')
  if (ev.type === 'file.updated' || ev.type === 'project.restored' || tuningChanged) return running ? 'stale' : 'reload'
  if (ev.type === 'run.status' && TERMINAL_RUN_STATUSES.includes(ev.data.status as RunStatus)) return 'reload'
  return null
}

/** 删除节点时记下已进入游戏的那些，下次同步告诉专家移除。 */
export function rememberRemoved(doc: CanvasDoc, ids: Set<string>): CanvasRemoved[] {
  const gone = doc.nodes.filter(n => ids.has(n.id) && n.synced && n.type !== 'note' && n.type !== 'playtest' && !isGenerationNode(n))
    .map(n => ({ id: n.id, type: n.type, name: n.name, summary: nodeSummary(n).slice(0, 600) }))
  return [...doc.removed, ...gone].slice(-100)
}
