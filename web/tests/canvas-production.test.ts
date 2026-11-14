import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNode, emptyDoc } from '../src/canvas.ts'
import { canvasGameInputs, canvasGameRequest } from '../src/canvas-production.ts'
import type { Asset, CanvasDoc, CanvasNode } from '../src/types.ts'

const image = { id: 'selected_image', kind: 'image', name: 'Chosen portrait' } as Asset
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
