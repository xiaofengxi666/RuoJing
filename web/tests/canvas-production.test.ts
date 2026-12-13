import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNode, emptyDoc } from '../src/canvas.ts'
import { canvasGameInputs, canvasGameRequest } from '../src/canvas-production.ts'
import { createTilemap, fillRect } from '../src/canvas-tilemap.ts'
import type { Asset, CanvasDoc, CanvasNode } from '../src/types.ts'

const image = { id: 'selected_image', kind: 'image', name: 'Chosen portrait' } as Asset
const sound = { id: 'selected_audio', kind: 'audio', name: '金币音效', path: 'assets/audio/coin.wav' } as Asset
const fixture = () => {
  const game = createNode('game', 800, 0), text = createNode('text', 0, 0), portrait = createNode('image', 400, 0)
  if (game.type !== 'game' || text.type !== 'text' || portrait.type !== 'image') throw Error('fixture type')
  game.data.summary = 'Collect five gems and win'; game.data.goal = 'Show victory after the fifth gem'
  text.data.output_text = 'Full reference text beyond the node summary. '.repeat(14)
  portrait.data.asset_id = image.id; portrait.data.candidates = ['newer_unselected_image', image.id]
  const doc: CanvasDoc = { ...emptyDoc(), nodes: [game, text, portrait], edges: [
    { id: 'text_game', from: text.id, to: game.id, kind: 'influence' },
    { id: 'image_game', from: portrait.id, to: game.id },
  ] }
  return { game, text, portrait, doc }
}

test('game composition follows incoming links and passes full outputs with the currently selected asset', () => {
  const { game, text, portrait, doc } = fixture()
  const unrelated = createNode('text', 0, 400), dependency = createNode('text', 0, 800)
  if (unrelated.type !== 'text' || dependency.type !== 'text') throw Error('fixture type')
  unrelated.data.output_text = 'DISCONNECTED_MUST_NOT_APPEAR'
  dependency.data.output_text = 'DEPENDENCY_IS_NOT_A_MATERIAL'
  doc.nodes.push(unrelated, dependency)
  doc.edges.push({ id: 'dependency', from: dependency.id, to: portrait.id, kind: 'dependency' })
  const body = canvasGameRequest(doc, game.id, [image])
  assert.ok(body.prompt.includes(text.data.output_text))
  assert.match(body.prompt, /Show victory after the fifth gem/)
  assert.ok(body.prompt.includes(`${portrait.name} → ${game.name}`))
  assert.ok(!body.prompt.includes('newer_unselected_image'))
  assert.ok(!body.prompt.includes('DISCONNECTED_MUST_NOT_APPEAR'))
  assert.ok(!body.prompt.includes('DEPENDENCY_IS_NOT_A_MATERIAL'))
  assert.deepEqual(body.attachments, [{ kind: 'asset', ref: image.id }])
  assert.deepEqual(body.nodeIds, [game.id])
  doc.edges = doc.edges.filter(edge => edge.from !== portrait.id)
  assert.deepEqual(canvasGameRequest(doc, game.id, [image]).attachments, [])
})

test('audio linked through a gameplay rule is packaged as an asset and playtest is excluded', () => {
  const game = createNode('game', 800, 0, '金币收集')
  const audio = createNode('audio', 0, 0, '金币音效')
  const rule = createNode('rule', 400, 0, '拾取金币')
  const playtest = createNode('playtest', 1200, 0, '桌面与手机验收')
  if (game.type !== 'game' || audio.type !== 'audio' || rule.type !== 'rule' || playtest.type !== 'playtest') throw Error('fixture type')
  game.data.summary = '收集金币并达到目标分数'
  audio.data.asset_id = sound.id
  audio.data.audio_kind = 'sfx'
  rule.data.when = '玩家拾取金币'
  rule.data.then = '分数加一并播放金币音效'
  const doc: CanvasDoc = { ...emptyDoc(), nodes: [game, audio, rule, playtest], edges: [
    { id: 'audio_rule', from: audio.id, to: rule.id, kind: 'influence' },
    { id: 'rule_game', from: rule.id, to: game.id, kind: 'influence' },
    { id: 'game_playtest', from: game.id, to: playtest.id, kind: 'influence' },
  ] }
  const result = canvasGameRequest(doc, game.id, [sound])
  assert.deepEqual(result.attachments, [{ kind: 'asset', ref: sound.id }])
  assert.match(result.prompt, /金币音效；用途参考：游戏音效/)
  assert.match(result.prompt, /拾取金币/)
  assert.ok(!result.designNodeIds.includes(playtest.id))
  assert.ok(!result.nodeIds.includes(playtest.id))
  assert.deepEqual(result.nodeIds, [game.id, rule.id])
})

test('indirect composition preserves roles and rules, terminates cycles and stops at other games', () => {
  const { game, portrait, doc } = fixture()
  const player = createNode('entity', 600, 0, 'Player character'), rule = createNode('rule', 600, 400, 'Gem collection')
  const other = createNode('game', 1000, 0), ignored = createNode('text', 1300, 0)
  if (player.type !== 'entity' || rule.type !== 'rule' || ignored.type !== 'text') throw Error('fixture type')
  player.data.description = 'Use the linked portrait as the player texture'
  rule.data.when = 'Player touches a gem'; rule.data.then = 'Increase score and play collection sound'
  ignored.data.output_text = 'OTHER_GAME_MATERIAL'
  doc.nodes.push(player, rule, other, ignored)
  doc.edges = [
    { id: 'portrait_player', from: portrait.id, to: player.id, kind: 'influence' },
    { id: 'player_rule', from: player.id, to: rule.id, kind: 'influence' },
    { id: 'rule_player', from: rule.id, to: player.id, kind: 'influence' },
    { id: 'rule_game', from: rule.id, to: game.id, kind: 'influence' },
    { id: 'other_game', from: other.id, to: game.id, kind: 'influence' },
    { id: 'other_material', from: ignored.id, to: other.id, kind: 'influence' },
  ]
  assert.equal(canvasGameInputs(doc, game.id).nodes.length, 4)
  const body = canvasGameRequest(doc, game.id, [image])
  assert.match(body.prompt, /Use the linked portrait as the player texture/)
  assert.match(body.prompt, /Increase score and play collection sound/)
  assert.ok(!body.prompt.includes('OTHER_GAME_MATERIAL'))
  assert.deepEqual(body.nodeIds, [game.id, player.id, rule.id])
})

test('a connected node without an available output blocks submission instead of silently dropping it', () => {
  const { game, text, portrait, doc } = fixture()
  assert.throws(() => canvasGameRequest(doc, game.id, []), /没有可用结果/)
  text.data.output_text = ''
  assert.throws(() => canvasGameRequest(doc, game.id, [image]), /没有可用结果/)
  doc.edges = doc.edges.filter(edge => edge.from !== text.id && edge.from !== portrait.id)
  assert.deepEqual(canvasGameRequest(doc, game.id, []).attachments, [])
  game.data.summary = ''
  assert.throws(() => canvasGameRequest(doc, game.id, []), /核心玩法/)
})

test('character relationships include the named map location and its design text in game production', () => {
  const { game, doc } = fixture()
  const port = createNode('level', 0, 0, '云海港', { items: [], description: '浮在云层上的码头', location: { x: 20, y: 70, quest_id: null } })
  const hero = createNode('entity', 0, 0, '信使', { items: [], description: '', character: {
    identity: '', motivation: '', portrait: null, relations: [{ target: port.id, label: '故乡' }]
  } })
  doc.nodes.push(hero, port)
  doc.edges.push({ id: 'hero_game', from: hero.id, to: game.id, kind: 'influence' })
  const request = canvasGameRequest(doc, game.id, [image])
  assert.ok(request.designNodeIds.includes(port.id))
  assert.match(request.prompt, /信使 → 云海港（故乡）/)
  assert.match(request.prompt, /浮在云层上的码头/)
})

test('a connected tile map feeds its grid once and pulls pinned locations in by cell', () => {
  const { game, doc } = fixture()
  const map = createNode('level', 0, 800, '世界地图', { items: [], description: '', tilemap: createTilemap(32, 20) })
  const harbor = createNode('level', 400, 800, '港口', { items: [], description: '', location: { x: 70, y: 30, quest_id: null } })
  doc.nodes.push(map, harbor)
  doc.edges.push({ id: 'map_game', from: map.id, to: game.id, kind: 'influence' })
  const body = canvasGameRequest(doc, game.id, [image])
  // 图块文本只出现一次；原始 tiles 字符串不进入提示词。
  assert.equal(body.prompt.split('图块地图「世界地图」32×20').length - 1, 1)
  assert.ok(!body.prompt.includes('gggggggg'))
  assert.ok(body.prompt.includes('地图地点：港口（70%, 30%；第 22 列第 6 行）'))
  assert.ok(body.nodeIds.includes(harbor.id))
  // 地图节点本身不输出“地图地点”行。
  assert.ok(!body.prompt.includes('地图地点：世界地图'))
})

test('locations and grid coordinates follow their own map across different board sizes', () => {
  const { game, doc } = fixture()
  const map = (name: string, size: number) => createNode('level', 0, 0, name, { items: [], description: '', tilemap: createTilemap(size, size) })
  const first = map('海岸', 8), second = map('群山', 16)
  const place = (name: string, map_id?: string) => createNode('level', 0, 0, name, {
    items: [], description: '', location: { x: 50, y: 50, quest_id: null, ...(map_id && { map_id }) },
  })
  const pier = place('石桥', first.id), peak = place('观星台', second.id), shared = place('转移点')
  doc.nodes.push(first, second, pier, peak, shared)
  doc.edges.push({ id: 'map_game', from: second.id, to: game.id, kind: 'influence' })
  const one = canvasGameRequest(doc, game.id, [image])
  assert.ok(!one.nodeIds.includes(pier.id) && !one.nodeIds.includes(first.id))
  assert.match(one.prompt, /地图地点：观星台（50%, 50%；第 8 列第 8 行） · 地图：群山/)
  doc.edges.push({ id: 'other_game', from: pier.id, to: game.id, kind: 'influence' })
  const both = canvasGameRequest(doc, game.id, [image])
  assert.match(both.prompt, /地图地点：转移点（50%, 50%；第 4 列第 4 行） · 地图：海岸/)
  assert.match(both.prompt, /地图地点：转移点（50%, 50%；第 8 列第 8 行） · 地图：群山/)
})

test('a large map still fits the production prompt cap', () => {
  const { game, doc } = fixture()
  const map = createNode('level', 0, 800, '世界地图', { items: [], description: '', tilemap: fillRect(createTilemap(48, 30), { x: 0, y: 0 }, { x: 47, y: 14 }, 'w') })
  doc.nodes.push(map)
  doc.edges.push({ id: 'map_game', from: map.id, to: game.id, kind: 'influence' })
  const body = canvasGameRequest(doc, game.id, [image])
  assert.ok(body.prompt.includes('图块地图「世界地图」48×30'))
  assert.ok(body.prompt.length <= 7900)
})

test('oversized text and excessive assets are rejected; multiple connected uses of an asset attach it once', () => {
  const { game, text, doc } = fixture()
  text.data.output_text = 'x'.repeat(8000)
  assert.throws(() => canvasGameRequest(doc, game.id, [image]), /过长/)
  const nodes: CanvasNode[] = Array.from({ length: 11 }, (_, index) => {
    const node = createNode('image', 0, index * 400)
    if (node.type !== 'image') throw Error('fixture type')
    node.data.asset_id = `asset_${index}`
    return node
  })
  doc.nodes = [game, ...nodes]
  doc.edges = nodes.map((node, index) => ({ id: `edge_${index}`, from: node.id, to: game.id }))
  const assets = nodes.map((_, index) => ({ ...image, id: `asset_${index}` }))
  assert.throws(() => canvasGameRequest(doc, game.id, assets), /10/)
  if (nodes[10].type === 'image') nodes[10].data.asset_id = assets[0].id
  assert.equal(canvasGameRequest(doc, game.id, assets).attachments.length, 10)
})
