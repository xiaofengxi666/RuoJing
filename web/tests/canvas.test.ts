import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  NODE_SPECS, SIDE_MAX, SIDE_MIN, alignRects, applyProposal, clampSide, connectionError, createNode, directChanges, emptyDoc, insertOnEdge,
  isPreviewSize, layoutDrafts, markAllSynced, markSynced, minimapFrame, organize, pendingChanges, pendingCount, previewEffect, projectGameNode, rememberRemoved,
  restoreTuningValues, rewriteAnchor, snapMove, syncPrompt, zoomAt,
} from '../src/canvas.ts'
import type { CanvasDoc, CanvasItem, CanvasNode } from '../src/types.ts'
import { createTilemap, fillRect } from '../src/canvas-tilemap.ts'

const speed: CanvasItem = { id: 'speed', key: 'speed', label: '移动速度', kind: 'number', value: 420, unit: '像素/秒', binding: { file: 'src/main.js', anchor: 'speed: 420' } }
const lives: CanvasItem = { id: 'lives', key: '', label: '生命', kind: 'number', value: 3, binding: null }

function syncedDoc(): CanvasDoc {
  const ship = createNode('entity', 0, 0, '飞船', { description: '玩家', items: [speed, lives] })
  const rule = createNode('rule', 400, 0, '碰撞', { when: '撞到流星', then: '游戏结束', enabled: true })
  const game = createNode('game', 800, 0, '流星', { summary: '躲避', goal: '坚持' })
  return { ...emptyDoc(), nodes: markAllSynced([ship, rule, game]), edges: [] }
}
const edit = (doc: CanvasDoc, i: number, fn: (n: CanvasNode) => CanvasNode) => ({ ...doc, nodes: doc.nodes.map((n, j) => j === i ? fn(n) : n) })

test('a freshly read game has nothing to sync', () => {
  assert.equal(pendingChanges(syncedDoc()).length, 0)
})

test('undo rebases only the bound tuning fields and keeps edits made during synchronization', () => {
  const binding = { file: 'tuning.json', parameter: 'range', expected: 1 } as const
  const param = { ...speed, id: 'range', key: 'renamed', value: 1, binding }
  const legacy = { ...speed, id: 'old', key: 'range', value: 1, binding: { file: 'tuning.json', anchor: '"value": 1' } }
  const other = { ...speed, key: 'range' }
  const [node] = markAllSynced([createNode('params', 0, 0, '玩法参数', { items: [param, legacy, other] })])
  if (node.type !== 'params') throw Error('fixture type')
  node.data.items[0] = { ...param, value: 2 }
  const fresh = createNode('params', 0, 0, '手绘数值', { items: [param] })
  const [restored, untouched] = restoreTuningValues([node, fresh], [{ id: 'range', name: '滑距', value: 9, min: 1, max: 9, step: 1, unit: '格' }])
  assert.equal(untouched, fresh)
  if (restored.type !== 'params') throw Error('fixture type')
  assert.deepEqual(restored.data.items.map(item => item.value), [2, 9, 420])
  assert.deepEqual(restored.synced?.items.map(item => item.value), [9, 9, 420])
  assert.deepEqual(restored.data.items[1].binding, { file: 'tuning.json', anchor: '"value": 9' })
  assert.equal(restored.data.items[2], node.data.items[2])
  assert.deepEqual(directChanges(pendingChanges({ ...emptyDoc(), nodes: [restored] })), [
    { id: restored.id + '.range', kind: 'number', value: 2, ...binding, expected: 9 },
  ])
})

test('the project game node carries the brief within canvas limits and preserves whole characters', () => {
  const name = '星'.repeat(39) + '🚀'
  const summary = '航'.repeat(1999) + '🚀'
  const game = projectGameNode({ name: name + '结尾', description: ' ' + summary + '结尾' }, 80, 120)
  assert.equal(game.type, 'game')
  assert.equal(game.name, name)
  assert.deepEqual(game.data, { summary, goal: '' })
  assert.deepEqual([game.x, game.y], [80, 120])
  assert.equal(game.synced, null)
  assert.equal(game.source_key, 'game')
  const blank = projectGameNode({ name: '空项目', description: '   ' })
  assert.equal(blank.name, '空项目')
  assert.deepEqual(blank.data, { summary: '', goal: '' })
})

test('bound numbers are written directly, everything else goes to the expert prompt', () => {
  let doc = syncedDoc()
  doc = edit(doc, 0, n => ({ ...n, data: { ...n.data, items: [{ ...speed, value: 520 }, { ...lives, value: 5 }] } }) as CanvasNode)
  doc = edit(doc, 1, n => ({ ...n, data: { ...n.data, then: '扣一条命' } }) as CanvasNode)
  doc = { ...doc, nodes: [...doc.nodes, createNode('rule', 0, 300, '连击', { when: '连续躲避 10 颗', then: '分数翻倍', enabled: true })] }
  const pending = pendingChanges(doc)
  assert.equal(pendingCount(pending), 4)
  const direct = directChanges(pending)
  assert.deepEqual(direct.map(d => [d.anchor, d.value]), [['speed: 420', 520]])
  const prompt = syncPrompt('流星', pending, new Set(direct.map(d => d.id)))
  assert.match(prompt, /「生命」从 3 改为 5/)
  assert.match(prompt, /结果：「游戏结束」→「扣一条命」/)
  assert.match(prompt, /新增规则「连击」：当 连续躲避 10 颗，则 分数翻倍/)
  assert.doesNotMatch(prompt, /移动速度/)
})

test('tilemap edits produce a 地图图块 diff and sync the full grid', () => {
  const map = markAllSynced([createNode('level', 0, 0, '世界地图', { items: [], description: '', tilemap: createTilemap(8, 8) })])[0]
  if (map.type !== 'level') throw Error('fixture type')
  const edited: CanvasNode = { ...map, data: { ...map.data, tilemap: fillRect(map.data.tilemap!, { x: 0, y: 0 }, { x: 2, y: 2 }, 'w') } }
  const pending = pendingChanges({ ...emptyDoc(), nodes: [edited] })
  const diffs = pending.flatMap(p => p.kind === 'node' ? p.diffs : [])
  const tile = diffs.find(d => d.kind === 'text' && d.field === 'tilemap')
  assert.equal(tile?.label, '地图图块')
  assert.equal(tile && 'to' in tile ? tile.to : '', '8×8 · 水面 9 格')
  const prompt = syncPrompt('流星', pending, new Set())
  assert.match(prompt, /图块地图「世界地图」8×8/)
  assert.match(prompt, /~~~\.\.\.\.\./)
  // 新增的整张地图也随同步说明进入游戏。
  const fresh = createNode('level', 0, 0, '世界地图', { items: [], description: '', tilemap: createTilemap(8, 8) })
  const added = pendingChanges({ ...emptyDoc(), nodes: [fresh] })
  assert.match(syncPrompt('流星', added, new Set()), /图块地图「世界地图」8×8/)
})

test('marking synced keeps anchors in step with the source', () => {
  let doc = syncedDoc()
  doc = edit(doc, 0, n => ({ ...n, data: { ...n.data, items: [{ ...speed, value: 520 }, { ...lives, value: 5 }] } }) as CanvasNode)
  const [direct] = directChanges(pendingChanges(doc))
  // 只写入了速度：生命仍待同步。
  const partial = markSynced(doc, { [direct.id]: 'speed: 520' }, false)
  assert.deepEqual(pendingChanges(partial).flatMap(p => p.kind === 'node' ? p.diffs.map(d => d.kind === 'value' && d.item.id) : []), ['lives'])
  assert.equal((partial.nodes[0].data as { items: CanvasItem[] }).items[0].binding?.anchor, 'speed: 520')
  // 其余交给专家后，带锚点但未写入的数值按目标值预改锚点。
  const failed = markSynced(doc, {}, true)
  assert.equal(pendingChanges(failed).length, 0)
  assert.equal((failed.nodes[0].data as { items: CanvasItem[] }).items[0].binding?.anchor, 'speed: 520')
})

test('anchor rewriting matches the backend', () => {
  assert.equal(rewriteAnchor('const TRIAL_SECONDS = 30', 'number', 45), 'const TRIAL_SECONDS = 45')
  assert.equal(rewriteAnchor('gravity: 9.8', 'number', 10), 'gravity: 10.0')
  assert.equal(rewriteAnchor('ratio = 0.5', 'number', 0.25), 'ratio = 0.25')
  assert.equal(rewriteAnchor('ENABLED = True', 'boolean', false), 'ENABLED = False')
})

test('deleting a synced node asks the expert to remove it; notes never sync', () => {
  const doc = syncedDoc()
  const removed = rememberRemoved(doc, new Set([doc.nodes[1].id]))
  assert.equal(removed[0].name, '碰撞')
  const next = { ...doc, nodes: [...doc.nodes.filter(n => n.id !== doc.nodes[1].id), createNode('note', 0, 0)], removed }
  const prompt = syncPrompt('流星', pendingChanges(next), new Set())
  assert.match(prompt, /删除规则「碰撞」/)
  assert.equal(pendingChanges(next).length, 1)
})

test('connections flow into rules and the game without cycles', () => {
  const a = createNode('params', 0, 0), r1 = createNode('rule', 0, 0), r2 = createNode('rule', 0, 0), g = createNode('game', 0, 0), note = createNode('note', 0, 0)
  const nodes = [a, r1, r2, g, note]
  const edges = [{ id: 'e1', from: r1.id, to: r2.id }]
  assert.equal(connectionError(nodes, edges, a.id, r1.id), null)
  assert.match(connectionError(nodes, edges, r1.id, a.id)!, /不接收连线/)
  assert.match(connectionError(nodes, edges, g.id, r1.id)!, /不能作为连线起点/)
  assert.match(connectionError(nodes, edges, r2.id, r1.id)!, /循环/)
  assert.match(connectionError(nodes, edges, note.id, g.id)!, /不能作为连线起点/)
})

test('audio can flow through a gameplay rule to a dedicated playtest node', () => {
  const audio = createNode('audio', 0, 0), rule = createNode('rule', 0, 0), game = createNode('game', 0, 0)
  const playtest = createNode('playtest', 0, 0), other = createNode('entity', 0, 0)
  const nodes = [audio, rule, game, playtest, other]
  const edges = [
    { id: 'audio_rule', from: audio.id, to: rule.id, kind: 'influence' as const },
    { id: 'rule_game', from: rule.id, to: game.id, kind: 'influence' as const },
    { id: 'game_playtest', from: game.id, to: playtest.id, kind: 'influence' as const },
  ]
  assert.equal(connectionError(nodes, edges, audio.id, rule.id), null)
  assert.equal(connectionError(nodes, edges, rule.id, game.id), null)
  assert.equal(connectionError(nodes, edges.slice(0, 2), game.id, playtest.id), null)
  assert.match(connectionError(nodes, edges, other.id, playtest.id)!, /只接收游戏/)
  assert.match(connectionError(nodes, edges, game.id, other.id)!, /试玩验收/)
  assert.match(connectionError(nodes, edges, playtest.id, rule.id)!, /没有输出端口/)
  assert.match(connectionError(nodes, [...edges, { id: 'other_test', from: game.id, to: playtest.id, kind: 'influence' }], game.id, playtest.id)!, /已连接/)
  assert.match(connectionError(nodes, edges, game.id, playtest.id, 'dependency')!, /只接收游戏/)
})

test('extracted drafts are laid out left to right with the game last', () => {
  const { nodes, edges } = layoutDrafts([
    { type: 'game', name: '游戏', data: { summary: '', goal: '' } },
    { type: 'params', name: '数值', data: { items: [] } },
    { type: 'rule', name: '规则', data: { when: 'a', then: 'b', enabled: true } },
  ], [[1, 2], [2, 0]])
  assert.ok(nodes[1].x < nodes[2].x && nodes[2].x < nodes[0].x)
  assert.deepEqual(edges.map(e => [e.from, e.to]), [[nodes[1].id, nodes[2].id], [nodes[2].id, nodes[0].id]])
})

test('accepting an AI proposal edits the selection and links new nodes to the game', () => {
  const doc = syncedDoc()
  const ship = doc.nodes[0]
  const { doc: next, added } = applyProposal(doc, {
    base: { [ship.id]: ship },
    summary: '', changes: [{ id: ship.id, name: '快速飞船', data: { description: '玩家', items: [{ ...speed, value: 600 }, lives] } }],
    new_nodes: [{ type: 'rule', name: '护盾', data: { when: '吃到护盾', then: '免疫一次碰撞', enabled: true } }],
  }, { x: 0, y: 500 })
  assert.equal(next.nodes[0].name, '快速飞船')
  assert.equal(added.length, 1)
  assert.ok(next.edges.some(e => e.from === added[0] && e.to === doc.nodes[2].id))
  assert.equal(pendingCount(pendingChanges(next)), 2)
})

test('zooming keeps the point under the cursor fixed', () => {
  const v = zoomAt({ x: 10, y: 20, zoom: 1 }, 2, 100, 100)
  assert.deepEqual(v, { x: -80, y: -60, zoom: 2 })
})

test('the preview reloads on direct edits but waits for a running expert', () => {
  const ev = (type: string, data: Record<string, unknown> = {}) => ({ type, data })
  assert.equal(previewEffect(ev('file.updated', { path: 'src/main.js' }), false), 'reload')
  assert.equal(previewEffect(ev('project.restored'), false), 'reload')
  assert.equal(previewEffect(ev('file.updated'), true), 'stale')
  assert.equal(previewEffect(ev('file.changed', { path: 'src/main.js' }), true), 'stale')
  assert.equal(previewEffect(ev('run.status', { status: 'running' }), true), null)
  for (const status of ['completed', 'failed', 'cancelled', 'incomplete', 'interrupted']) {
    assert.equal(previewEffect(ev('run.status', { status }), false), 'reload')
  }
  assert.equal(previewEffect(ev('connection.restored'), false), null)
  assert.equal(previewEffect(ev('project.version'), false), null)
  assert.equal(previewEffect(ev('project.version', { kind: 'game_tuning_undo' }), false), 'reload')
  assert.equal(previewEffect(ev('project.version', { kind: 'game_tuning' }), true), 'stale')
})

test('preview options and the side panel width stay in range', () => {
  assert.ok(isPreviewSize('portrait'))
  assert.ok(!isPreviewSize('toString'))
  assert.ok(!isPreviewSize(null))
  assert.equal(clampSide(100, 1600), SIDE_MIN)
  assert.equal(clampSide(2000, 1600), SIDE_MAX)
  // 画布至少保留 360px；空间不够时退到最小宽度。
  assert.equal(clampSide(600, 800), 440)
  assert.equal(clampSide(600, 500), SIDE_MIN)
})

test('dragging snaps to the nearest edge or centre and reports the guide', () => {
  const other = { x: 0, y: 0, w: 200, h: 100 }
  const near = snapMove({ x: 4, y: 300, w: 200, h: 80 }, [other], 6)
  assert.equal(near.dx, -4)
  assert.equal(near.dy, 0)
  assert.ok(near.guides.some(g => g.vertical && g.at === 0 && g.from === 0 && g.to === 380))
  const centre = snapMove({ x: 500, y: 13, w: 100, h: 70 }, [other], 6)
  assert.equal(centre.dy, 2)
  assert.ok(centre.guides.some(g => !g.vertical && g.at === 50))
  assert.deepEqual(snapMove({ x: 30, y: 300, w: 120, h: 80 }, [other], 6), { dx: 0, dy: 0, guides: [] })
})

test('align and distribute selected nodes', () => {
  const items = [
    { id: 'a', rect: { x: 0, y: 0, w: 100, h: 50 } },
    { id: 'b', rect: { x: 300, y: 40, w: 100, h: 90 } },
    { id: 'c', rect: { x: 120, y: 200, w: 100, h: 50 } },
  ]
  assert.deepEqual(alignRects(items, 'top'), { a: { x: 0, y: 0 }, b: { x: 300, y: 0 }, c: { x: 120, y: 0 } })
  assert.deepEqual(alignRects(items, 'right'), { a: { x: 300, y: 0 }, b: { x: 300, y: 40 }, c: { x: 300, y: 200 } })
  assert.equal(alignRects(items, 'middle').b.y, 80)
  // 左右两端不动，中间的移到等距位置。
  assert.deepEqual(alignRects(items, 'distribute-x'), { a: { x: 0, y: 0 }, c: { x: 150, y: 200 }, b: { x: 300, y: 40 } })
  assert.deepEqual(alignRects(items.slice(0, 2), 'distribute-x'), {})
})

test('organize lays the graph out left to right with the game last', () => {
  const params = createNode('params', 900, 500), entity = createNode('entity', 50, 40)
  const rule = createNode('rule', 10, 10), game = createNode('game', 0, 900), note = createNode('note', 3000, 3000)
  const edges = [
    { id: 'e1', from: params.id, to: rule.id }, { id: 'e2', from: rule.id, to: game.id }, { id: 'e3', from: entity.id, to: game.id },
  ]
  const size = (n: { type: keyof typeof NODE_SPECS }) => ({ w: NODE_SPECS[n.type].width, h: 200 })
  const pos = organize([params, entity, rule, game, note], edges, size)
  assert.equal(pos[params.id].x, 0)
  assert.equal(pos[entity.id].x, 0)
  assert.equal(pos[rule.id].x, 288 + 96)
  assert.equal(pos[game.id].x, 288 + 96 + 300 + 96)
  // 同列按原来的上下顺序；便签不参与连线，放在图下方。
  assert.ok(pos[entity.id].y < pos[params.id].y)
  assert.ok(pos[note.id].y > pos[params.id].y + 200)
  assert.equal(Math.min(...Object.values(pos).map(p => p.y)), 10)
})

test('inserting a rule on an edge splits it and makes room downstream', () => {
  const params = createNode('params', 0, 0), game = createNode('game', 400, 0), after = createNode('note', 900, 0)
  const doc = { nodes: [params, game, after], edges: [{ id: 'e1', from: params.id, to: game.id }] }
  const result = insertOnEdge(doc, 'e1')!
  assert.equal(result.node.type, 'rule')
  assert.deepEqual(result.edges.map(e => [e.from, e.to]), [[params.id, result.node.id], [result.node.id, game.id]])
  const moved = result.nodes.find(n => n.id === game.id)!
  assert.equal(moved.x - 288, 300 + 64 * 2)
  assert.ok(result.node.x > 288 && result.node.x + 300 < moved.x)
  assert.equal(result.node.y, 0)
  assert.equal(result.nodes.find(n => n.id === after.id)!.x, 900)
  assert.equal(insertOnEdge(doc, 'missing'), null)
})

test('the minimap fits content and the viewport together', () => {
  const f = minimapFrame({ x: 0, y: 0, w: 1000, h: 500 }, { x: 800, y: 0, w: 1000, h: 500 }, { w: 200, h: 100 })
  const map = (x: number, y: number) => [x * f.scale + f.ox, y * f.scale + f.oy]
  const [l, t] = map(-108, -108), [r, b] = map(1908, 608)
  assert.ok(l >= -0.01 && t >= -0.01 && r <= 200.01 && b <= 100.01)
  assert.ok(Math.abs(r - l - 200) < 0.01 || Math.abs(b - t - 100) < 0.01)
})

test('an inserted node steps down past nodes already in the way', () => {
  const params = createNode('params', 0, 0), blocker = createNode('rule', 400, -40), game = createNode('game', 1200, 0)
  const doc = { nodes: [params, blocker, game], edges: [{ id: 'e1', from: params.id, to: game.id }] }
  const size = (n: { x: number; y: number; type: keyof typeof NODE_SPECS }) => ({ x: n.x, y: n.y, w: NODE_SPECS[n.type].width, h: 240 })
  const { node, nodes } = insertOnEdge(doc, 'e1', size)!
  assert.equal(nodes.find(n => n.id === game.id)!.x, 1200)
  assert.ok(node.y >= -40 + 240 + 24)
})
