import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CanvasSaver, canvasRunProgress, draftKey, mergeDocuments, readDrafts, same, type CanvasDraft } from '../src/canvas-reliability.ts'
import { acknowledgeSync, applyProposal, createNode, directChanges, emptyDoc, markAllSynced, pendingChanges, rememberRemoved } from '../src/canvas.ts'
import type { CanvasDoc, CanvasNode, CanvasProposal } from '../src/types.ts'

const fixture = (): CanvasDoc => ({ ...emptyDoc(), nodes: markAllSynced([
  createNode('rule', 0, 0, '碰撞', { when: '碰撞', then: '结束', enabled: true }),
  createNode('entity', 400, 0, '飞船', { description: '玩家', items: [
    { id: 'speed', label: '速度', key: 'SPEED', kind: 'number', value: 10, binding: { file: 'main.js', anchor: 'SPEED = 10' } },
    { id: 'lives', label: '生命', kind: 'number', value: 3 },
  ] }),
]) })
const change = (doc: CanvasDoc, then: string) => ({ ...doc, nodes: doc.nodes.map((n, i) => i === 0 ? { ...n, data: { ...n.data, then } } as CanvasNode : n) })
const deferred = <T>() => { let resolve!: (v: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }

test('immediate execution flushes debounce and waits for in-flight edits with the new revision', async () => {
  const initial = fixture(), first = change(initial, '扣血'), latest = change(initial, '护盾')
  const response = deferred<{ revision: string }>()
  const calls: { doc: CanvasDoc; revision: string | null }[] = []
  const saver = new CanvasSaver(initial, 'r0', async (doc, revision) => {
    calls.push({ doc, revision }); return calls.length === 1 ? response.promise : { revision: 'r2' }
  }, () => {}, () => {})
  saver.update(first)
  const running = saver.flush()
  await Promise.resolve()
  saver.update(latest)
  assert.equal(saver.flush(), running)
  assert.equal(calls.length, 1)
  response.resolve({ revision: 'r1' })
  assert.deepEqual(await running, { doc: latest, revision: 'r2' })
  assert.deepEqual(calls.map(c => c.revision), ['r0', 'r1'])
  assert.equal(saver.state, 'saved')
  saver.stop()
})

test('save failure aborts execution, keeps a draft, and retries the latest edit', async () => {
  const initial = fixture()
  let fail = true, executed = false, draft: CanvasDoc | null = null
  const saver = new CanvasSaver(initial, 'r0', async () => {
    if (fail) throw Error('offline')
    return { revision: 'r1' }
  }, () => {}, (doc, base) => { draft = same(doc, base) ? null : doc })
  saver.update(change(initial, '扣血'))
  await assert.rejects(async () => { await saver.flush(); executed = true }, /offline/)
  assert.equal(executed, false); assert.ok(draft); assert.equal(saver.state, 'error')
  const latest = change(initial, '保留编辑')
  saver.update(latest); fail = false
  assert.deepEqual((await saver.flush()).doc, latest)
  assert.equal(draft, null)
  saver.stop()
})

test('multi-window conflicts never retry by overwriting the remote revision', async () => {
  const initial = fixture(), local = change(initial, '本地规则')
  let calls = 0
  const saver = new CanvasSaver(initial, 'r0', async (_, revision) => {
    calls++
    if (revision !== 'remote') throw Object.assign(Error('conflict'), { status: 409 })
    return { revision: 'merged' }
  }, () => {}, () => {})
  saver.update(local)
  await assert.rejects(saver.flush())
  await assert.rejects(saver.flush())
  assert.equal(calls, 1); assert.equal(saver.state, 'conflict')
  const remote = structuredClone(initial); remote.nodes[0].x = 350
  const merged = mergeDocuments(initial, local, remote)
  assert.equal(merged.conflicts.length, 0)
  assert.equal(merged.value.nodes[0].x, 350)
  assert.equal((merged.value.nodes[0].data as { then: string }).then, '本地规则')
  saver.rebase(remote, 'remote', merged.value)
  assert.equal((await saver.flush()).revision, 'merged')
  saver.stop()
})

test('AI suggestions merge by field and item id without replacing later edits, layout or bindings', () => {
  const base = fixture(), node = base.nodes[1]
  assert.equal(node.type, 'entity')
  if (node.type !== 'entity') return
  const proposed = structuredClone(node)
  proposed.data.items[0].value = 20
  const proposal = { summary: '', changes: [{ id: node.id, name: node.name, data: proposed.data }], new_nodes: [], base: { [node.id]: node } }
  const local = structuredClone(base), current = local.nodes[1]
  if (current.type !== 'entity') return
  current.x = 900; current.data.description = '手工说明'; current.data.items[1].value = 8
  const result = applyProposal(local, proposal, { x: 0, y: 0 })
  assert.equal(result.conflicts.length, 0)
  const merged = result.doc.nodes[1]
  if (merged.type !== 'entity') return
  assert.equal(merged.x, 900); assert.equal(merged.data.description, '手工说明')
  assert.deepEqual(merged.data.items.map(i => i.value), [20, 8])
  current.data.items[0].value = 30
  const conflict = applyProposal(local, proposal, { x: 0, y: 0 })
  assert.equal(conflict.conflicts.length, 1)
  assert.equal(conflict.conflicts[0].path, `${node.id}.data.items.speed.value`)
  assert.equal((conflict.doc.nodes[1].data as typeof node.data).items[0].value, 30)
  const chosen = applyProposal(local, proposal, { x: 0, y: 0 }, { [conflict.conflicts[0].path]: 'incoming' })
  assert.equal((chosen.doc.nodes[1].data as typeof node.data).items[0].value, 20)
})

test('AI cannot silently restore a deleted node or item', () => {
  const base = fixture(), node = base.nodes[0]
  const proposal: CanvasProposal & { base: Record<string, CanvasNode> } = {
    summary: '', changes: [{ id: node.id, name: node.name, data: { when: '碰撞', then: 'AI规则', enabled: true } }], new_nodes: [], base: { [node.id]: node },
  }
  const result = applyProposal({ ...base, nodes: base.nodes.slice(1) }, proposal, { x: 0, y: 0 })
  assert.equal(result.doc.nodes.length, 1); assert.equal(result.conflicts[0].path, node.id)
  const local = structuredClone(base), remote = structuredClone(base)
  if (local.nodes[1].type !== 'entity' || remote.nodes[1].type !== 'entity') return
  local.nodes[1].data.items.shift(); remote.nodes[1].data.items[0].value = 99
  const merged = mergeDocuments(base, local, remote)
  assert.equal(merged.conflicts.length, 1)
  assert.equal((merged.value.nodes[1].data as { items: unknown[] }).items.length, 1)
})

test('successful execution acknowledges its snapshot and leaves subsequent edits pending', () => {
  const base = fixture(), submitted = change(base, '扣血'), latest = change(base, '复活')
  const result = acknowledgeSync(latest, submitted, {}, undefined, true)
  assert.equal((result.nodes[0].synced as { then: string }).then, '扣血')
  assert.equal((result.nodes[0].data as { then: string }).then, '复活')
  assert.equal(pendingChanges(result).length, 1)
  const partial = acknowledgeSync(submitted, submitted, {}, new Set([submitted.nodes[1].id]))
  assert.equal(pendingChanges(partial).length, 1, 'failed node stays pending')
})

test('direct write acknowledgements use submitted values and preserve edits made during the request', () => {
  const submitted = fixture()
  if (submitted.nodes[1].type !== 'entity') return
  submitted.nodes[1].data.items[0].value = 20
  const latest = structuredClone(submitted)
  if (latest.nodes[1].type !== 'entity') return
  latest.nodes[1].data.items[0].value = 30
  const result = acknowledgeSync(latest, submitted, { [`${submitted.nodes[1].id}.speed`]: 'SPEED = 20' })
  const node = result.nodes[1]
  if (node.type !== 'entity') return
  assert.equal(node.data.items[0].value, 30)
  assert.equal(node.synced?.items[0].value, 20)
  assert.equal(node.data.items[0].binding?.anchor, 'SPEED = 20')
  assert.equal(pendingChanges(result).length, 1)
})

test('a second DSL edit uses the first receipt as its expected value', () => {
  const binding = { file: 'actors.rj', target: 'Player.speed', expected: 6 }
  const node = createNode('entity', 0, 0, 'Player', { description: '', items: [
    { id: 'speed', label: '速度', key: 'speed', kind: 'number', value: 6, binding },
  ] })
  const submitted = { ...emptyDoc(), nodes: markAllSynced([node]) }
  const entity = submitted.nodes[0]
  assert.ok(entity.type === 'entity')
  entity.data.items[0].value = 0
  const [first] = directChanges(pendingChanges(submitted))
  assert.deepEqual(first, { ...binding, id: entity.id + '.speed', kind: 'number', value: 0 })
  const latest = structuredClone(submitted)
  const next = latest.nodes[0]
  assert.ok(next.type === 'entity')
  next.data.items[0].value = 12
  const result = acknowledgeSync(latest, submitted, { [first.id]: { ...binding, expected: 0 } })
  assert.deepEqual(directChanges(pendingChanges(result)), [{ ...first, expected: 0, value: 12 }])
})

test('deleting a newly submitted node during execution schedules its removal after success', () => {
  const submitted = fixture(); submitted.nodes[0].synced = null
  const current = { ...submitted, nodes: submitted.nodes.slice(1) }
  const next = acknowledgeSync(current, submitted, {}, undefined, true)
  assert.equal(next.removed.length, 1)
  assert.equal(next.removed[0].name, submitted.nodes[0].name)
})

test('draft recovery is scoped to project and writer; malformed entries do not erase other drafts', () => {
  const data = new Map<string, string>()
  const storage = { get length() { return data.size }, key: (i: number) => [...data.keys()][i] ?? null,
    getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => { data.set(k, v) }, removeItem: (k: string) => { data.delete(k) }, clear: () => data.clear() }
  const base = fixture()
  for (const [pid, writer, updatedAt] of [['p1', 'one', 1], ['p1', 'two', 2], ['p2', 'one', 3]] as const) {
    storage.setItem(draftKey(pid, writer), JSON.stringify({ version: 1, pid, writer, updatedAt, revision: 'r0', base, doc: change(base, writer) } satisfies CanvasDraft))
  }
  storage.setItem(draftKey('p1', 'broken'), '{')
  assert.deepEqual(readDrafts(storage, 'p1').map(d => d.writer), ['two', 'one'])
  storage.removeItem(draftKey('p1', 'two'))
  assert.equal(readDrafts(storage, 'p1').length, 1)
  assert.equal(readDrafts(storage, 'p2').length, 1)
})

test('accepting an AI restoration cancels only that node deletion, including identical labels', () => {
  const base = fixture(), node = base.nodes[0]
  const twin = { ...structuredClone(node), id: 'twin' }
  base.nodes.push(twin)
  const deleted = { ...base, nodes: base.nodes.slice(1, 2), removed: rememberRemoved(base, new Set([node.id, twin.id])) }
  const proposal = { summary: '', changes: [{ id: node.id, name: 'AI规则', data: { ...node.data, then: '复活' } }], new_nodes: [], base: { [node.id]: node } }
  const restored = applyProposal(deleted, proposal, { x: 0, y: 0 }, { [node.id]: 'incoming' }).doc
  assert.equal(restored.nodes.find(n => n.id === node.id)?.name, 'AI规则')
  assert.deepEqual(restored.removed.map(r => r.id), [twin.id])
  assert.equal(pendingChanges(restored).filter(p => p.kind === 'removed').length, 1)
  assert.equal(deleted.removed.length, 2, 'the undo snapshot stays intact')
})

test('keeping a locally edited node during remote deletion also cancels its deletion request', () => {
  const base = fixture(), id = base.nodes[0].id, local = change(base, '保留的规则')
  const remote = { ...base, nodes: base.nodes.slice(1), removed: rememberRemoved(base, new Set([id])) }
  const result = mergeDocuments(base, local, remote, { [`nodes.${id}`]: 'local' })
  assert.equal(result.conflicts.length, 1)
  assert.equal(result.value.nodes.length, 2)
  assert.deepEqual(result.value.removed, [])
  assert.equal(pendingChanges(result.value).length, 1)
})

test('replayed completion does not duplicate a deletion made during execution', () => {
  const submitted = change(fixture(), '执行提交的规则'), id = submitted.nodes[0].id
  const latest = change(submitted, '删除前的新规则')
  const current = { ...latest, nodes: latest.nodes.slice(1), removed: rememberRemoved(latest, new Set([id])) }
  const once = acknowledgeSync(current, submitted, {}, undefined, true)
  const twice = acknowledgeSync(once, submitted, {}, undefined, true)
  assert.equal(twice.removed.length, 1)
  assert.deepEqual(twice, once)
})

test('resuming the editor restores a cancelled autosave timer', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const initial = fixture()
  let writes = 0
  const saver = new CanvasSaver(initial, 'r0', async () => { writes++; return { revision: 'r1' } }, () => {}, () => {})
  saver.update(change(initial, '恢复自动保存'))
  saver.stop()
  t.mock.timers.tick(1000)
  assert.equal(writes, 0)
  saver.resume()
  t.mock.timers.tick(700)
  await Promise.resolve()
  await Promise.resolve()
  assert.equal(writes, 1)
  assert.equal(saver.state, 'saved')
  saver.stop()
})

test('interrupted execution stays recoverable and acknowledges nothing until final completion', () => {
  const ids = ['rule', 'entity']
  const interrupted = canvasRunProgress({ status: 'interrupted', tasks: [] }, ids, true)
  assert.equal(interrupted.suspended, true)
  assert.equal(interrupted.settled, false)
  assert.equal(interrupted.acknowledgeAll, false)
  assert.equal(interrupted.done.size, 0)
  assert.deepEqual(interrupted.states, { rule: 'interrupted', entity: 'interrupted' })
  const queued = canvasRunProgress({ status: 'queued', tasks: [] }, ids, false)
  assert.equal(queued.settled, false)
  assert.deepEqual(queued.states, { rule: 'queued', entity: 'queued' })
  const completed = canvasRunProgress({ status: 'completed', tasks: [] }, ids, true)
  assert.equal(completed.settled, true)
  assert.equal(completed.acknowledgeAll, true)
  assert.deepEqual([...completed.done], ids)
})

test('ordinary expert failure is scoped to nodes that were actually pending', () => {
  const submitted = change(fixture(), '等待专家执行')
  const unchangedId = submitted.nodes[1].id
  const ids = pendingChanges(submitted).flatMap(item => item.kind === 'removed' ? [] : [item.node.id])
  assert.deepEqual(ids, [submitted.nodes[0].id])
  const failed = canvasRunProgress({ status: 'failed', tasks: [] }, ids, true)
  assert.equal(failed.acknowledgeAll, false)
  assert.equal(failed.done.size, 0)
  assert.deepEqual(failed.states, { [submitted.nodes[0].id]: 'failed' })
  assert.equal(Object.hasOwn(failed.states, unchangedId), false)
  assert.equal(pendingChanges(submitted).length, 1)
})
