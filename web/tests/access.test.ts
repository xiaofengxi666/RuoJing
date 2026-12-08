import assert from 'node:assert/strict'
import { test } from 'node:test'

const token = 'test-only-creator-token-0123456789'
let expired = false
Object.assign(globalThis, { window: {
  location: { origin: 'http://127.0.0.1:8765' },
  ruojing: { coreUrl: 'http://127.0.0.1:8765', authToken: token },
  dispatchEvent: () => { expired = true },
} })
const { api, resourceUrl } = await import('../src/api.ts')
const { accessHeaders } = await import('../src/access.ts')
const calls: { url: string; options: RequestInit }[] = []
Object.assign(globalThis, { fetch: async (input: string | Request, options: RequestInit) => {
  if (input instanceof Request) {
    calls.push({ url: input.url, options: { headers: input.headers, method: input.method,
      body: input.body ? await input.text() : undefined } })
  } else calls.push({ url: input, options })
  return new Response(JSON.stringify({ url: 'http://127.0.0.1:8765/files/p/file.png?__ticket=limited', expires_in: 300 }), { status: 200 })
} })

test('creator API uses a header; resource URLs contain only a limited ticket', async () => {
  await api.getSettings()
  assert.equal(new Headers(calls[0].options.headers).get('Authorization'), 'Bearer ' + token)
  assert.ok(!calls[0].url.includes(token))
  const resource = await resourceUrl('/files/p/file.png')
  assert.equal(calls[1].url, 'http://127.0.0.1:8765/api/access/url')
  assert.deepEqual(JSON.parse(String(calls[1].options.body)), { path: '/files/p/file.png' })
  assert.ok(!resource.url.includes(token))
  const count = calls.length
  await resourceUrl('https://external.example/image.png')
  assert.equal(calls.length, count, 'external content receives no creator credential')
  await assert.rejects(resourceUrl('javascript:alert(1)'))
})

test('resume forwards an explicitly selected total without changing ordinary recovery', async () => {
  await api.resumeRun('budget-run', [], 2000)
  assert.equal(calls.at(-1)?.url, 'http://127.0.0.1:8765/api/runs/budget-run/resume')
  assert.deepEqual(JSON.parse(String(calls.at(-1)?.options.body)), { resolutions: [], max_run_tokens: 2000 })
  await api.resumeRun('ordinary-run', [{ session_id: 'task:one', key: '1:0', decision: 'skip' }])
  assert.deepEqual(JSON.parse(String(calls.at(-1)?.options.body)), {
    resolutions: [{ session_id: 'task:one', key: '1:0', decision: 'skip' }],
  })
})

test('replay reads an authenticated snapshot without a body or mutation', async () => {
  const before = calls.length
  await api.runReplay('run_replay')
  assert.equal(calls.length, before + 1)
  const { url, options } = calls.at(-1)!
  assert.equal(url, 'http://127.0.0.1:8765/api/runs/run_replay/replay?paged=true')
  assert.equal(options.method, 'GET')
  assert.equal(options.body, undefined)
  assert.equal(new Headers(options.headers).get('Authorization'), 'Bearer ' + token)
})

test('task diff reads are authenticated, escaped and read only', async () => {
  await api.taskChanges('run_diff', 'task:one')
  const { url, options } = calls.at(-1)!
  assert.equal(url, 'http://127.0.0.1:8765/api/runs/run_diff/tasks/task%3Aone/changes')
  assert.equal(options.method, 'GET')
  assert.equal(options.body, undefined)
  assert.equal(new Headers(options.headers).get('Authorization'), 'Bearer ' + token)
})

test('invalid session clears the credential and returns the UI to pairing', async () => {
  Object.assign(globalThis, { fetch: async () => new Response(JSON.stringify({ detail: 'expired' }), { status: 401 }) })
  await assert.rejects(api.getSettings())
  assert.deepEqual(accessHeaders(), {})
  assert.equal(expired, true)
})
