import assert from 'node:assert/strict'
import test from 'node:test'
import { mergeRunSummaries, RunActivityHistory, RunHistoryPages } from '../src/run-history.ts'
import type { RuoEvent, RunPage, RunSummary } from '../src/types.ts'

const row = (id: string) => ({ id, created_at: '2026-01-01', status: 'completed' } as RunSummary)
const page = (ids: string[], cursor: string | null = null): RunPage => ({ items: ids.map(row), next_cursor: cursor })
const event = (seq: number, type: string, data: RuoEvent['data']): RuoEvent => ({
  seq, type, data, project_id: 'p', run_id: 'r', task_id: 't', agent: 'a', ts: '2026-01-01',
})

test('older event pages pair tool calls and retain new live events without duplicates', () => {
  const history = new RunActivityHistory()
  const title = () => '测试'
  const end = event(4, 'tool.completed', { call_id: 'c', tool: 'read', ok: true, output: 'result' })
  history.merge([end], 4, title)
  assert.equal(history.append(end, title), false)
  history.append(event(6, 'agent.delta', { text: '新消息' }), title)
  history.merge([event(2, 'tool.started', { call_id: 'c', tool: 'read', arguments: 'args' }), end], null, title)
  assert.deepEqual(history.items.map(it => it.id), ['2', '6'])
  const tool = history.items[0]
  assert.ok(tool.kind === 'tool' && tool.done && tool.arguments === 'args' && tool.output === 'result')
  assert.equal(history.before, null)
})

test('explicit history can include more than 2000 visible records', () => {
  const history = new RunActivityHistory()
  const title = () => ''
  history.readingHistory = true
  history.merge(Array.from({ length: 2100 }, (_, i) => event(i + 2, 'log', { message: 'entry' })), 2, title)
  history.append(event(2102, 'log', { message: 'live' }), title)
  history.merge([event(1, 'log', { message: 'first' })], null, title)
  assert.equal(history.items[0].id, '1')
  assert.equal(history.items.length, 2102)
})

test('trimming a long live stream preserves the full pending response and history paging deduplicates its prefix', () => {
  const history = new RunActivityHistory()
  const title = () => ''
  const chunks = Array.from({ length: 2601 }, (_, i) => `part-${i};`)
  chunks.forEach((text, i) => history.append(event(i + 1, 'agent.delta', { text }), title))
  const [stream] = history.items
  assert.ok(stream?.kind === 'text' && stream.streaming)
  assert.equal(stream.text, chunks.join(''))

  history.readingHistory = true
  history.merge(Array.from({ length: 500 }, (_, i) => event(i + 1, 'agent.delta', { text: chunks[i] })), 1, title)
  const [afterPage] = history.items
  assert.ok(afterPage?.kind === 'text' && afterPage.streaming)
  assert.equal(afterPage.text, chunks.join(''))
})
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

test('refresh discards a delayed older page and duplicate load-more requests', async () => {
  const older = deferred<RunPage>()
  let requests = 0
  const pages = new RunHistoryPages(async cursor => { requests++; return cursor ? older.promise : page(['run_z'], 'cursor') })
  await pages.load(true)
  const pending = pages.load()
  assert.equal(await pages.load(), undefined)
  assert.equal(requests, 2)
  await pages.load(true)
  older.resolve(page(['run_old']))
  assert.equal(await pending, undefined)
  assert.equal(pages.cursor, 'cursor')
})

test('a failed page can be retried without losing its cursor', async () => {
  let fail = true
  const pages = new RunHistoryPages(async cursor => {
    if (!cursor) return page(['run_z'], 'cursor')
    if (fail) { fail = false; throw new Error('temporary') }
    return page(['run_old'])
  })
  await pages.load(true)
  await assert.rejects(pages.load(), /temporary/)
  assert.equal(pages.cursor, 'cursor')
  assert.equal((await pages.load())?.items[0].id, 'run_old')
  assert.equal(pages.cursor, null)
})

test('a selected run outside the page survives merges without duplicates', () => {
  const selected = row('run_a')
  const list = mergeRunSummaries([selected], page(['run_z', 'run_y']).items)
  const merged = mergeRunSummaries(list, [{ ...selected, status: 'interrupted' }, row('run_b')])
  assert.deepEqual(merged.map(run => run.id), ['run_z', 'run_y', 'run_b', 'run_a'])
  assert.equal(merged.at(-1)?.status, 'interrupted')
})

test('unmount/project change suppresses a late result or error', async () => {
  const response = deferred<RunPage>()
  const pages = new RunHistoryPages(() => response.promise)
  const pending = pages.load(true)
  pages.invalidate()
  response.reject(new Error('old project'))
  assert.equal(await pending, undefined)
})

test('chat turns retain submission order when timestamps match', () => {
  const turns = [
    { ...row('run_z'), conversation_id: 'chat_one', conversation_sequence: 1 },
    { ...row('run_a'), conversation_id: 'chat_one', conversation_sequence: 2 },
  ]
  assert.deepEqual(mergeRunSummaries([], turns).map(run => run.id), ['run_a', 'run_z'])
})

test('switching chats cannot merge a delayed page from the previous chat', async () => {
  const previous = deferred<RunPage>()
  const oldPages = new RunHistoryPages(() => previous.promise)
  const loading = oldPages.load(true)
  oldPages.invalidate()
  const newPages = new RunHistoryPages(async () => page(['run_new_chat']))
  const selected = await newPages.load(true)
  previous.resolve(page(['run_old_chat'], 'old-cursor'))
  assert.equal(await loading, undefined)
  assert.deepEqual(selected?.items.map(run => run.id), ['run_new_chat'])
  assert.equal(newPages.cursor, null)
})
