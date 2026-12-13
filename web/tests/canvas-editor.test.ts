import test from 'node:test'
import assert from 'node:assert/strict'
import { connectionNodeTypes, createNode, emptyDoc, newItem, nodePorts } from '../src/canvas.ts'
import { reconcilePortraits, remapDesign } from '../src/canvas-design.ts'
import { canvasCheckKey, canvasProblems, currentCanvasTasks, dependencyIsRunning } from '../src/canvas-diagnostics.ts'
import { canvasRunProgress } from '../src/canvas-reliability.ts'
import type { CanvasEdge, Run, Task } from '../src/types.ts'

test('drag-to-create respects the selected graph semantics, including parameter dependencies', () => {
  const source = createNode('rule', 0, 0)
  assert.deepEqual(connectionNodeTypes([source], [], source.id, 'influence'), ['effect', 'game', 'rule'])
  // 白膜场景、组件与页面和特效一样会编译进游戏任务，可作为任务依赖目标；影响连线只接收各自的参考输入。
  assert.deepEqual(connectionNodeTypes([source], [], source.id, 'dependency'), ['effect', 'input', 'animation', 'params', 'entity', 'level', 'rule', 'blockout', 'component', 'page'])
  const image = createNode('image', 0, 0)
  for (const type of ['entity', 'level'] as const) assert.ok(connectionNodeTypes([image], [], image.id, 'influence').includes(type))
  const game = createNode('game', 0, 0)
  assert.deepEqual(connectionNodeTypes([game], [], game.id, 'dependency'), [])
  for (const type of ['params', 'entity', 'level'] as const) {
    assert.equal(nodePorts(type, 'dependency').input, true)
    assert.equal(nodePorts(type, 'influence').input, type !== 'params')
  }
  assert.deepEqual(nodePorts('game', 'dependency'), { input: false, output: false })
})

test('local problems locate incomplete rules and invalid values without treating unbound values as failures', () => {
  const rule = createNode('rule', 0, 0)
  const values = createNode('params', 0, 0, '参数', { items: [{ ...newItem(), label: '速度', min: 1, max: 5, value: 10 }] })
  const doc = { ...emptyDoc(), nodes: [rule, values] }
  const issues = canvasProblems(doc)
  assert.equal(issues.length, 3)
  assert.deepEqual(issues.filter(i => i.nodeId === rule.id).map(i => i.field), ['触发条件', '规则结果'])
  assert.equal(issues.find(i => i.nodeId === values.id)?.severity, 'error')
  if (rule.type === 'rule') rule.data.enabled = false
  if (values.type === 'params') values.data.items[0].value = 3
  assert.deepEqual(canvasProblems(doc), [])
})

test('diagnostics identify an impossible dependency within a task group and distinguish influence cycles', () => {
  const a = createNode('rule', 0, 0, 'A', { when: 'start', then: 'notify', enabled: true })
  const b = createNode('rule', 0, 0, 'B', { when: 'start', then: 'notify', enabled: true })
  const edge: CanvasEdge = { id: 'ab', from: a.id, to: b.id, kind: 'dependency' }
  a.exec = { group: 'same' }; b.exec = { group: 'same' }
  assert.match(canvasProblems({ ...emptyDoc(), nodes: [a, b], edges: [edge] })[0].message, /同一任务分组/)
  const edges: CanvasEdge[] = [{ ...edge, kind: 'influence' }, { id: 'ba', from: b.id, to: a.id, kind: 'influence' }]
  assert.deepEqual(canvasProblems({ ...emptyDoc(), nodes: [a, b], edges }), [])
})

test('moving and folding nodes preserve diagnostics, while content and dependency changes invalidate them', () => {
  const doc = { ...emptyDoc(), nodes: [createNode('rule', 0, 0)] }
  const before = canvasCheckKey(doc)
  doc.nodes[0].x = 400; doc.nodes[0].collapsed = true
  assert.equal(canvasCheckKey(doc), before)
  doc.nodes[0].name = 'New name'
  assert.notEqual(canvasCheckKey(doc), before)
})

const task = (id: string, node: string, status: Task['status'], depends_on: string[] = []): Task =>
  ({ id, canvas_node_ids: [node], status, depends_on } as Task)
const run = (tasks: Task[], status: Run['status'] = 'running'): Run => ({ id: 'synthetic-ui-test', status, tasks } as Run)
const edge: CanvasEdge = { id: 'edge', from: 'a', to: 'b', kind: 'dependency' }

test('execution flow requires an actual dependency from a completed task to a running task in the same run', () => {
  const current = run([task('first', 'a', 'completed'), task('second', 'b', 'running', ['first'])])
  assert.equal(dependencyIsRunning(edge, [current]), true)
  assert.equal(dependencyIsRunning({ ...edge, kind: 'influence' }, [current]), false)
  current.tasks[1].status = 'pending'
  assert.equal(dependencyIsRunning(edge, [current]), false)
  current.tasks[1].status = 'running'; current.status = 'interrupted'
  assert.equal(dependencyIsRunning(edge, [current]), false)
  current.status = 'running'; current.tasks[0].superseded = true
  assert.equal(dependencyIsRunning(edge, [current]), false)
  assert.equal(dependencyIsRunning(edge, [run([task('first', 'a', 'completed')]), run([task('second', 'b', 'running', ['first'])])]), false)
})

test('a running workflow does not label waiting, unmapped or superseded node tasks as running', () => {
  const current = run([task('first', 'a', 'running'), task('second', 'b', 'pending', ['first']), { ...task('old', 'b', 'running'), superseded: true }])
  const progress = canvasRunProgress(current, ['a', 'b', 'unmapped'], false)
  assert.deepEqual(progress.states, { a: 'running', b: 'pending', unmapped: 'pending' })
  assert.equal(progress.done.size, 0)
  current.tasks[0].status = 'completed'; current.tasks[1].status = 'running'
  assert.deepEqual(canvasRunProgress(current, ['a', 'b'], false).states, { a: 'completed', b: 'running' })
  current.status = 'interrupted'
  assert.deepEqual(canvasRunProgress(current, ['a', 'b'], false).states, { a: 'interrupted', b: 'interrupted' })
})

test('a successful node retry removes its previous failure from current diagnostics', () => {
  const a = createNode('rule', 0, 0), b = createNode('rule', 0, 0)
  const oldRun = run([task('first', a.id, 'completed'), task('second', b.id, 'failed')], 'failed')
  a.evidence = { run_id: oldRun.id, task_ids: ['first'] }
  b.evidence = { run_id: 'new-run', task_ids: ['retry'] }
  const doc = { ...emptyDoc(), nodes: [a, b] }
  assert.deepEqual(currentCanvasTasks(oldRun, doc).map(t => t.id), ['first'])
  delete b.evidence
  assert.deepEqual(currentCanvasTasks(oldRun, doc).map(t => t.id), ['first', 'second'])
})


test('map copies remap the associated quest and retain coordinates when detaching it', () => {
  const level = createNode('level', 0, 0, '港口', { items: [], description: '', location: {x: 70, y: 30, quest_id: 'beacon'} })
  const copy = remapDesign(level, id => id === 'beacon' ? 'copied_beacon' : undefined)
  const detached = remapDesign(copy, () => undefined)
  assert.ok(copy.type === 'level' && copy.data.location?.quest_id === 'copied_beacon')
  assert.ok(detached.type === 'level')
  assert.deepEqual(detached.data.location, { x: 70, y: 30, quest_id: null })
})

test('portrait binding and narrative links survive graph copies and detach on disconnect', () => {
  const image = createNode('image', 0, 0)
  const actor = createNode('entity', 0, 0)
  const quest = createNode('rule', 0, 0)
  if (actor.type !== 'entity' || quest.type !== 'rule') throw Error('fixture type')
  actor.data.character = { identity: '信使', motivation: '寻路', portrait: null, relations: [{ target:'ally', label:'盟友' }] }
  quest.data.quest = { lane:'side', next:['vault'] }
  const doc = { ...emptyDoc(), nodes: [image, actor, quest] }
  const edge = { id:'portrait', from:image.id, to:actor.id, kind:'influence' as const }
  const linked = reconcilePortraits(doc, { ...doc, edges:[edge] })
  const card = linked.nodes[1]
  assert.ok(card.type === 'entity' && card.data.character?.portrait === image.id)
  const copy = remapDesign(card, id => id === 'ally' ? 'copied_ally' : undefined)
  assert.ok(copy.type === 'entity' && copy.data.character?.portrait === null)
  assert.deepEqual(copy.data.character.relations, [{ target:'copied_ally', label:'盟友' }])
  const detached = reconcilePortraits(linked, { ...linked, edges:[] }).nodes[1]
  assert.ok(detached.type === 'entity' && detached.data.character?.portrait === null)
  const branch = remapDesign(quest, () => 'copied_vault')
  assert.ok(branch.type === 'rule' && branch.data.quest?.next[0] === 'copied_vault')
})
