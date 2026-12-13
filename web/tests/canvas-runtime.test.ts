import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { createNode, diffData, emptyDoc } from '../src/canvas.ts'
import { dialogueTemplate } from '../src/canvas-dialogue.ts'
import { canvasGameRequest } from '../src/canvas-production.ts'
import { appendGraph } from '../src/canvas-workbench.ts'
import { runtimeReferences } from '../src/canvas-rules.ts'

test('dialogue copies retain internal bindings, rule chains and transitions across independent inserts', () => {
  const source = dialogueTemplate()
  const ref = { node_id: 'dialogue', item_id: 'asked' }
  const component = createNode('component', 0, 0, '回复', { component_id: 'mini-game-lobby', params: { soundEnabled: { $ref: ref }, onStart: { $rule: 'askRule' } } })
  const animation = createNode('animation', 0, 0, '表情', { columns: 1, states: [], transitions: [
    { from_state: 'talk', to_state: 'idle', condition: { field_ref: ref, operator: '==', value: 'true' } }] })
  source.nodes.push(component, animation)
  const once = appendGraph(emptyDoc(), source, { x: 0, y: 0 })
  const twice = appendGraph(once, source, { x: 1700, y: 0 })
  for (const nodes of [once.nodes, twice.nodes.slice(once.nodes.length)]) {
    const owners = new Set(nodes.map(n => n.id))
    for (const n of nodes) assert.ok(runtimeReferences(n).every(id => owners.has(id)))
    const stats = nodes.find(n => n.type === 'params')!, rule = nodes.find(n => n.name === '询问渡口')!
    assert.ok(rule.type === 'rule' && stats.type === 'params')
    const asked = stats.data.items.find(i => i.key === 'asked')!
    const bound = { node_id: stats.id, item_id: asked.id }
    assert.deepEqual(rule.data.structure?.conditions[0].field_ref, bound)
    assert.equal(rule.data.structure?.else_actions?.[0].target_ref?.node_id, stats.id)
    const ui = nodes.find(n => n.type === 'component')!, anim = nodes.find(n => n.type === 'animation')!
    assert.deepEqual(ui.data.params.soundEnabled, { $ref: bound })
    assert.deepEqual(ui.data.params.onStart, { $rule: rule.id })
    assert.ok('condition' in anim.data.transitions[0])
    assert.deepEqual(anim.data.transitions[0].condition.field_ref, bound)
    const request = canvasGameRequest({ ...twice, nodes: twice.nodes }, nodes.find(n => n.type === 'game')!.id, [])
    assert.ok(request.usesRuntime && request.nodeIds.every(id => owners.has(id)))
    assert.match(request.prompt, /createCanvasRuntime/)
    assert.ok(request.nodeIds.includes(nodes.find(n => n.name === '记住相遇')!.id))
  }
  const isolated = appendGraph(source, { ...emptyDoc(), nodes: [component] }, { x: 0, y: 0 }).nodes.at(-1)!
  assert.ok(runtimeReferences(isolated).every(id => id.startsWith('missing')))
  const item = { id: 'coins', key: 'coins', label: '金币', kind: 'number' as const, value: 1 }
  assert.equal(diffData({ items: [item] }, { items: [{ ...item, runtime: true, persist: true }] })[0].kind, 'text')
})

test('large input mappings are available in the exported module while the Web production prompt fits a run', () => {
  const doc = dialogueTemplate()
  for (let i = 0; i < 4; i++) {
    const node = createNode('input', 0, 0, '动作组 ' + i, { actions: Array.from({ length: 24 }, (_, n) =>
      ({ id: 'act' + n, label: '触屏动作 ' + n, key: '', touch: true, gamepad: null, mouse: null })) })
    doc.nodes.push(node)
    doc.edges.push({ id: 'extra' + i, from: node.id, to: 'story', kind: 'influence' })
  }
  const request = canvasGameRequest(doc, 'story', [])
  assert.ok(request.prompt.length < 7900)
  assert.match(request.prompt, /design.controls/)
  assert.ok(doc.nodes.filter(n => n.type === 'input').every(n => request.designNodeIds.includes(n.id)))
})

test('gamepad samples share edge detection, checkpoint saves restore typed fields, destroy cancels delayed actions', async () => {
  const control = { node_id: 'pad', id: 'jump', label: '跳跃', key: 'Space', gamepad: 0 }
  const ref = { node_id: 'stats', item_id: 'coins' }, jump = { node_id: 'pad', item_id: 'jump' }
  const design = { scope: 'project/game', save_on: 'checkpoint', controls: [control], animations: [], fields: [
    { node_id: 'stats', id: 'coins', kind: 'number', value: 1, runtime: true, persist: true },
    { node_id: 'stats', id: 'limit', kind: 'number', value: 9, runtime: false },
    { node_id: 'stats', id: 'speed', kind: 'number', value: 3, runtime: true },
  ], rules: { award: { event: { kind: 'input', input_ref: jump }, conditions: [], actions: [
    { kind: 'add', target_ref: ref, value: '1' }, { kind: 'notify', delay_ms: 10 },
  ] } } }
  const source = await readFile(new URL('../../core/ruojing/canvas_runtime.mjs', import.meta.url), 'utf8')
  const { createCanvasRuntime } = await import('data:text/javascript;base64,' + Buffer.from('const design=' + JSON.stringify(design) + ';\n' + source).toString('base64'))
  const items = new Map<string, string>()
  const storage = { getItem: (k: string) => items.get(k), setItem: (k: string, v: string) => items.set(k, v) }
  let effects = 0, held = false, tick = () => {}
  const runtime = createCanvasRuntime({ storage, onAction: () => effects++ })
  const win = Object.assign(new EventTarget(), { navigator: { getGamepads: () => [{ connected: true, index: 0, buttons: [{ pressed: held }] }] },
    requestAnimationFrame: (cb: () => void) => { tick = cb; return 1 }, cancelAnimationFrame() {} })
  const surface = Object.assign(new EventTarget(), { ownerDocument: { defaultView: win, hasFocus: () => true }, dataset: {} })
  runtime.mountInputs(surface); held = true; tick(); tick()
  assert.equal(runtime.inspect().canvasInputs.pad.jump, 1)
  assert.equal(runtime.get(ref), 2)
  runtime.input(jump, true, 'Space'); held = false; tick()
  assert.equal(runtime.isHeld(jump), true)
  runtime.input(jump, false, 'Space')
  assert.equal(runtime.isHeld(jump), false)
  assert.equal(runtime.set({ ...ref, item_id: 'limit' }, 2), false)
  runtime.set({ ...ref, item_id: 'speed' }, 5)
  assert.equal(items.size, 0)
  assert.equal(runtime.checkpoint(), true)
  runtime.destroy()
  await new Promise(resolve => setTimeout(resolve, 20))
  assert.equal(effects, 0)
  const restored = createCanvasRuntime({ storage })
  assert.equal(restored.get(ref), 2)
  assert.equal(restored.get({ ...ref, item_id: 'speed' }), 3)
  restored.destroy()
  const key = [...items.keys()][0]
  items.set(key, JSON.stringify({ version: 1, values: { 'stats/coins': '2' } }))
  assert.equal(createCanvasRuntime({ storage }).get(ref), 1)
})
