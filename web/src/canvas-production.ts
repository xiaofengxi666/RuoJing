import { characterRoles, questLanes, questStatuses, questStatusOf, recipeText, roleOf } from './canvas-design.ts'
import { pinCell, tilemapText } from './canvas-tilemap.ts'
import { isGenerationNode } from './canvas.ts'
import type { Asset, AttachmentRef, CanvasDoc, CanvasNode } from './types.ts'

export type CanvasMaterial = { id: string; name: string; text?: string; asset?: Asset; usage: string }

/** Use actual outputs selected on the canvas, including a manually chosen historical asset. */
export function canvasMaterials(nodes: CanvasNode[], assets: Asset[]): CanvasMaterial[] {
  const byId = new Map(assets.map(asset => [asset.id, asset]))
  return nodes.flatMap<CanvasMaterial>(node => {
    if (node.type === 'text') return node.data.output_text.trim()
      ? [{ id: node.id, name: node.name, text: node.data.output_text, usage: '玩法与风格参考' }] : []
    if (!isGenerationNode(node) && node.type !== 'effect') return []
    const asset = byId.get(node.data.asset_id ?? '')
    if (!asset) return []
    return [{ id: node.id, name: node.name, asset, usage: node.type === 'model3d' ? '游戏模型'
      : node.type === 'video' ? '过场与演出参考' : node.type === 'effect' ? '游戏特效' : '角色或场景参考' }]
  })
}

/** Follow incoming composition links. Task dependencies never select game materials. */
export function canvasGameInputs(doc: CanvasDoc, gameId: string) {
  const game = doc.nodes.find(node => node.id === gameId)
  if (game?.type !== 'game') throw new Error('游戏节点已不存在。')
  const byId = new Map(doc.nodes.map(node => [node.id, node]))
  const incoming = new Map<string, string[]>()
  function include(id: string, related: string) {
    const list = incoming.get(id) ?? []
    list.push(related)
    incoming.set(id, list)
  }
  for (const edge of doc.edges) if (edge.kind !== 'dependency') include(edge.to, edge.from)
  // Both ends of a story branch or character relationship belong to the same design.
  const maps = doc.nodes.filter((node) => node.type === 'level' && node.data.tilemap)
  for (const node of doc.nodes) {
    if (node.type === 'level' && node.data.location?.quest_id) include(node.id, node.data.location.quest_id)
    if (node.type === 'level' && node.data.location && !node.data.tilemap) {
      const owner = node.data.location.map_id
      for (const map of maps) if (!owner || owner === map.id) include(map.id, node.id)
      if (owner && maps.some(m => m.id === owner)) include(node.id, owner)
    }
    const links = node.type === 'rule' ? node.data.quest?.next
      : node.type === 'entity' ? node.data.character?.relations.map(r => r.target) : undefined
    for (const id of links ?? []) {
      const other = byId.get(id)
      const characterPlace = node.type === 'entity' && other?.type === 'level' && other.data.location && !other.data.tilemap
      if (other?.type !== node.type && !characterPlace) continue
      include(node.id, id)
      include(id, node.id)
    }
  }
  const ids = new Set<string>([gameId]), stack = [gameId]
  while (stack.length) {
    for (const id of incoming.get(stack.pop()!) ?? []) {
      const node = byId.get(id)
      if (!node || node.type === 'game' || ids.has(id)) continue
      ids.add(id); stack.push(id)
    }
  }
  return { game, nodes: doc.nodes.filter(node => ids.has(node.id)),
    edges: doc.edges.filter(edge => edge.kind !== 'dependency' && ids.has(edge.from) && ids.has(edge.to)) }
}

export function canvasGameRequest(doc: CanvasDoc, gameId: string, assets: Asset[]): {
  prompt: string; attachments: AttachmentRef[]; nodeIds: string[]; designNodeIds: string[]
} {
  const { game, nodes, edges } = canvasGameInputs(doc, gameId)
  if (game.data.summary.trim().length < 2) throw new Error('请在游戏节点填写核心玩法。')
  const sources = nodes.filter(node => isGenerationNode(node) || node.type === 'effect')
  const materials = canvasMaterials(sources, assets)
  const ready = new Set(materials.map(item => item.id))
  const missing = sources.filter(node => !ready.has(node.id))
  if (missing.length) throw new Error('连入的节点还没有可用结果，请先生成或导入：' + missing.map(node => node.name).join('、'))
  const attachments: AttachmentRef[] = [...new Set(materials.flatMap(item => item.asset ? [item.asset.id] : []))]
    .map(ref => ({ kind: 'asset', ref }))
  if (attachments.length > 10) throw new Error('一次最多使用 10 份不同素材，请减少连入的素材。')
  const byId = new Map(nodes.map(node => [node.id, node]))
  const design = nodes.filter(node => node.id !== gameId && !isGenerationNode(node) && node.type !== 'note' && node.type !== 'effect')
  const mapNodes = design.filter((n): n is Extract<CanvasNode, { type: 'level' }> => n.type === 'level' && !!n.data.tilemap)
  const prompt = [
    '请按游戏节点及其连入的素材与规则制作可玩的游戏。先检查当前项目：已有游戏就在现有工程中接入，空项目则完成首个可玩版本。',
    '沿连线理解素材的用途，保留节点当前选定的版本。素材无法使用时说明具体原因。完成后实际检查操作、胜负流程和资源加载。',
    '', `游戏：${game.name}`, '核心玩法：', game.data.summary.trim(), '胜负条件：', game.data.goal.trim() || '请补全与玩法相符的胜负流程。',
    '', '连入的玩法与数值：', ...design.map(node => `[${node.type}] ${node.name}：${JSON.stringify(node.data, (key, value) =>
      key === 'tilemap' && value ? `${value.cols}×${value.rows} 图块地图（见下）` : value)}`),
    ...design.flatMap(n => n.type === 'rule' && n.data.quest ? [`[${questLanes[n.data.quest.lane]}] ${n.name} · 触发：${n.data.when} · 结果：${n.data.then} · 后续：${n.data.quest.next.map(id => byId.get(id)?.name ?? '缺少任务').join('、') || '无'}${n.data.quest.status ? ' · 进度：' + questStatuses[questStatusOf(n.data.quest)] : ''}`] : []),
    ...design.flatMap(n => n.type === 'entity' && n.data.character && (n.data.character.role || n.data.character.personality) ? [`角色档案：${n.name}（${characterRoles[roleOf(n.data.character)]}）${n.data.character.personality ? ' · 性格：' + n.data.character.personality : ''}`] : []),
    ...design.flatMap(n => n.type === 'entity' && n.data.character ? n.data.character.relations.map(r => `人物关系：${n.name} → ${byId.get(r.target)?.name ?? '缺少角色'}（${r.label}）`) : []),
    ...design.flatMap(n => {
      if (n.type !== 'level' || !n.data.location || n.data.tilemap) return []
      const loc = n.data.location
      const maps = mapNodes.filter(m => !loc.map_id || m.id === loc.map_id)
      const task = loc.quest_id ? ' · 关联任务：' + (byId.get(loc.quest_id)?.name ?? '缺少任务') : ''
      if (!maps.length) return [`地图地点：${n.name}（${loc.x}%, ${loc.y}%）${task}`]
      return maps.map(m => {
        const cell = pinCell(m.data.tilemap!, loc)
        const scope = loc.map_id || maps.length > 1 ? ' · 地图：' + m.name : ''
        return `地图地点：${n.name}（${loc.x}%, ${loc.y}%；第 ${cell.x} 列第 ${cell.y} 行）${scope}${task}`
      })
    }),
    ...mapNodes.map(n => tilemapText(n.name, n.data.tilemap!)),
    ...design.flatMap(n => n.type === 'rule' && n.data.recipe ? [`合成配方：${recipeText(n.data.recipe)}`] : []),
    '', '沿连线引用的已有素材：',
    ...materials.map((item, index) => `${index + 1}. ${item.name}；用途参考：${item.usage}\n`
      + (item.asset ? `项目资产 ${item.asset.id}（${item.asset.kind}）：${item.asset.name}` : `文本内容：\n${item.text}`)),
    ...nodes.filter(node => node.type === 'effect').map(node => `特效「${node.name}」使用说明：${node.data.description || '按连线所指的玩法使用。'}`),
    '', '节点连接关系：', ...edges.map(edge => `${byId.get(edge.from)!.name} → ${byId.get(edge.to)!.name}`),
  ].join('\n')
  if (prompt.length > 7900) throw new Error('连入的文本与玩法要求过长，请减少连入节点或精简文本内容。')
  return { prompt, attachments, designNodeIds: nodes.map(n => n.id), nodeIds: nodes.filter(node => node.type !== 'note' && !isGenerationNode(node)).map(node => node.id) }
}
