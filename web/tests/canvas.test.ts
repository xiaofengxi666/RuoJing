import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  SIDE_MAX, SIDE_MIN, applyProposal, clampSide, connectionError, createNode, directChanges, emptyDoc, isPreviewSize, layoutDrafts,
  markAllSynced, markSynced, pendingChanges, pendingCount, previewEffect, rememberRemoved, rewriteAnchor, syncPrompt, zoomAt,
} from '../src/canvas.ts'
import type { CanvasDoc, CanvasItem, CanvasNode } from '../src/types.ts'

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
