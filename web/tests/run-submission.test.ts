import assert from 'node:assert/strict'
import { test } from 'node:test'
import { RunSubmissions } from '../src/run-submission.ts'

const memory = () => {
  const values = new Map<string, string>()
  return { values, getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value) },
    removeItem: (key: string) => { values.delete(key) } }
}

test('an unacknowledged run keeps its ID after reload; an acknowledged new submission gets a new ID', async () => {
  const storage = memory()
  const body = { prompt: 'private game idea', mode: 'auto', attachments: [{ kind: 'asset', ref: 'asset_one' }] }
  let firstId = ''
  await assert.rejects(new RunSubmissions(() => storage).submit('project/one', body, async request => {
    firstId = request.request_id
    throw new TypeError('Response lost after the run was saved')
  }))
  assert.equal(storage.values.size, 1)
  assert.ok(!JSON.stringify([...storage.values]).includes(body.prompt))
  const restarted = new RunSubmissions(() => storage)
  const result = await restarted.submit('project/one', { attachments: body.attachments, mode: 'auto', prompt: body.prompt }, async request => {
    assert.equal(request.request_id, firstId)
    return { id: 'the-original-run' }
  })
  assert.equal(result.id, 'the-original-run')
  assert.equal(storage.values.size, 0)
  await restarted.submit('project/one', body, async request => { assert.notEqual(request.request_id, firstId) })
})

test('concurrent clicks share one request while distinct projects and payloads remain independent', { timeout: 3000 }, async () => {
  const submissions = new RunSubmissions()
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let calls = 0
  let started!: () => void
  const allStarted = new Promise<void>(resolve => { started = resolve })
  const ids: string[] = []
  const send = async (request: { request_id: string }) => {
    calls++; ids.push(request.request_id)
    if (calls === 3) started()
    await gate
    return 'accepted'
  }
  const first = submissions.submit('project/one', { prompt: 'test' }, send)
  const duplicate = submissions.submit('project/one', { prompt: 'test', optional: undefined }, send)
  const changed = submissions.submit('project/one', { prompt: 'changed' }, send)
  const other = submissions.submit('project/two', { prompt: 'test' }, send)
  // Wait until the three independent sends have reached their shared gate.
  await allStarted
  release()
  assert.deepEqual(await Promise.all([first, duplicate, changed, other]), ['accepted', 'accepted', 'accepted', 'accepted'])
  assert.equal(calls, 3)
  assert.equal(new Set(ids).size, 3)
})

test('blocked browser storage still protects in-page retries', async () => {
  const submissions = new RunSubmissions(() => { throw new Error('storage unavailable') })
  let first = ''
  await assert.rejects(submissions.submit('one', { prompt: 'retry' }, async request => {
    first = request.request_id
    throw new TypeError('offline')
  }))
  await submissions.submit('one', { prompt: 'retry' }, async request => { assert.equal(request.request_id, first) })
})

test('a durable creation request keeps its identity after browser session storage is lost', async () => {
  const ids: string[] = []
  for (let restart = 0; restart < 2; restart++) await new RunSubmissions().submit('one', { prompt: 'same saved task' }, async body => {
    ids.push(body.request_id)
  }, 'saved_creation_request')
  assert.deepEqual(ids, ['saved_creation_request', 'saved_creation_request'])
})

test('a failed storage cleanup cannot reuse an acknowledged run for the next deliberate submission', async () => {
  const storage = memory()
  storage.removeItem = () => { throw new Error('cleanup unavailable') }
  const submissions = new RunSubmissions(() => storage)
  let first = ''
  await submissions.submit('one', { prompt: 'same idea' }, async request => { first = request.request_id })
  await submissions.submit('one', { prompt: 'same idea' }, async request => { assert.notEqual(request.request_id, first) })
})
