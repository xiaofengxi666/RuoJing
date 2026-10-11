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
Object.assign(globalThis, { fetch: async (url: string, options: RequestInit) => {
  calls.push({ url, options })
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

test('invalid session clears the credential and returns the UI to pairing', async () => {
  Object.assign(globalThis, { fetch: async () => new Response(JSON.stringify({ detail: 'expired' }), { status: 401 }) })
  await assert.rejects(api.getSettings())
  assert.deepEqual(accessHeaders(), {})
  assert.equal(expired, true)
})
