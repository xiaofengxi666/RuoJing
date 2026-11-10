import assert from 'node:assert/strict'
import test from 'node:test'
import { mergeRunSummaries, RunHistoryPages } from '../src/run-history.ts'
import type { RunPage, RunSummary } from '../src/types.ts'

const row = (id: string) => ({ id, created_at: '2026-01-01', status: 'completed' } as RunSummary)
const page = (ids: string[], cursor: string | null = null): RunPage => ({ items: ids.map(row), next_cursor: cursor })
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
