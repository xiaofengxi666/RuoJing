import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

const intervals = new Map<number, () => void>()
const timeouts = new Map<number, () => void>()
let timerId = 0
Object.assign(globalThis, { window: {
  location: { origin: 'http://127.0.0.1:8765' },
  setInterval: (fn: () => void) => { intervals.set(++timerId, fn); return timerId },
  clearInterval: (id: number) => intervals.delete(id),
  setTimeout: (fn: () => void) => { timeouts.set(++timerId, fn); return timerId },
  clearTimeout: (id: number) => timeouts.delete(id),
} })

class Socket {
  static OPEN = 1
  static all: Socket[] = []
  readyState = 0
  onopen: (() => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  onmessage: ((message: { data: string }) => void) | null = null
  sent: string[] = []
  url: string
  constructor(url: string) { this.url = url; Socket.all.push(this) }
  open() { this.readyState = 1; this.onopen?.() }
  message(data: unknown) { this.onmessage?.({ data: JSON.stringify(data) }) }
  send(data: string) { this.sent.push(data) }
  close() { this.readyState = 3; this.onclose?.() }
}
Object.assign(globalThis, { WebSocket: Socket })
const { EventSocket, wsUrl } = await import('../src/api.ts')
let grants = 0
Object.assign(globalThis, { fetch: async (request: Request) => {
  const { path } = await request.json()
  const url = new URL(path, 'http://127.0.0.1:8765')
  url.protocol = 'ws:'; url.searchParams.set('__ticket', 'fixture-' + (++grants))
  return new Response(JSON.stringify({ url: url.href, expires_in: 30 }), { status: 200 })
} })
const settled = () => new Promise(resolve => setImmediate(resolve))
const eventFrame = { ts: '2026-01-01T00:00:00Z', project_id: 'prj_one', run_id: null, task_id: null, agent: null, data: {} }

beforeEach(() => { intervals.clear(); timeouts.clear(); Socket.all = [] })

test('heartbeats detect a stalled connection and reconnect with a fresh ticket for the same project', async () => {
  const status: boolean[] = []
  const client = new EventSocket('prj_one', () => {}, (ready) => status.push(ready))
  await settled()
  const first = Socket.all[0]
  first.open()
  const tick = [...intervals.values()][0]
  tick()
  assert.deepEqual(JSON.parse(first.sent[0]), { type: 'ping' })
  tick() // no pong: the old connection must close
  assert.deepEqual(status, [true, false])
  assert.equal(intervals.size, 0)
  assert.equal(timeouts.size, 1)
  const retry = [...timeouts.values()][0]
  timeouts.clear()
  retry()
  await settled()
  const second = Socket.all[1]
  const granted = new URL(second.url)
  granted.searchParams.delete('__ticket')
  assert.equal(granted.searchParams.get('replay'), 'true')
  granted.searchParams.delete('replay')
  assert.equal(granted.href, wsUrl('prj_one'))
  assert.notEqual(second.url, first.url)
  second.open()
  assert.deepEqual(status, [true, false, true])
  client.close()
  assert.equal(intervals.size, 0)
  assert.equal(timeouts.size, 0)
})

test('resumes with the last delivered sequence and refreshes once only when a snapshot is required', async () => {
  const seen: string[] = []
  const client = new EventSocket('prj_one', event => seen.push(event.type))
  await settled()
  const first = Socket.all[0]
  first.open()
  first.message({ type: 'connection.ready', instance: 'first', cursor: 7, refresh: 'initial' })
  first.message({ ...eventFrame, seq: 12, type: 'asset.created' })
  first.close()
  ;[...timeouts.values()][0]()
  await settled()
  const next = Socket.all[1]
  const params = new URL(next.url).searchParams
  assert.equal(params.get('after'), '12')
  assert.equal(params.get('instance'), 'first')
  next.open()
  next.message({ type: 'connection.ready', instance: 'first', cursor: 12, refresh: null })
  next.message({ ...eventFrame, seq: 12, type: 'asset.created' })
  next.message({ ...eventFrame, seq: 15, type: 'run.status' })
  assert.deepEqual(seen, ['connection.restored', 'asset.created', 'run.status'])
  next.close()
  ;[...timeouts.values()].at(-1)!()
  await settled()
  const restarted = Socket.all[2]
  restarted.open()
  restarted.message({ type: 'connection.ready', instance: 'new', cursor: 3, refresh: 'instance_changed' })
  restarted.message({ ...eventFrame, seq: 4, type: 'run.status' })
  assert.deepEqual(seen.slice(3), ['connection.restored', 'run.status'])
  client.close()
})

test('pong acknowledges liveness and events continue to arrive', async () => {
  const received: unknown[] = []
  const client = new EventSocket('prj_one', (event) => received.push(event))
  await settled()
  const socket = Socket.all[0]
  socket.open()
  const tick = [...intervals.values()][0]
  tick()
  socket.message({ type: 'pong' })
  tick()
  assert.equal(socket.readyState, 1)
  const event = { ...eventFrame, seq: 1, type: 'run.status', data: { status: 'completed' } }
  socket.message(event)
  assert.deepEqual(received, [event])
  client.close()
})

test('overflow requests a snapshot refresh without disconnecting or discarding later events', async () => {
  const received: unknown[] = []
  const statuses: boolean[] = []
  const client = new EventSocket('prj_one', event => received.push(event), ready => statuses.push(ready))
  await settled()
  const socket = Socket.all[0]
  socket.open()
  const marker = { ...eventFrame, seq: 9, type: 'connection.resync',
    data: { reason: 'subscriber_overflow' } }
  socket.message(marker)
  const next = { ...eventFrame, seq: 10, type: 'run.status', data: { status: 'completed' } }
  socket.message(next)
  assert.deepEqual(received, [{ ...marker, type: 'connection.restored' }, next])
  assert.deepEqual(statuses, [true])
  assert.equal(timeouts.size, 0)
  client.close()
})

test('closing a connecting socket ignores queued callbacks and leaves no retry timers', async () => {
  const status: boolean[] = []
  const client = new EventSocket('prj_one', () => assert.fail('event after disposal'), (ready) => status.push(ready))
  await settled()
  const socket = Socket.all[0]
  const queuedOpen = socket.onopen
  const queuedMessage = socket.onmessage
  client.close()
  queuedOpen?.()
  queuedMessage?.({ data: JSON.stringify({ type: 'run.status' }) })
  assert.deepEqual(status, [])
  assert.equal(intervals.size + timeouts.size, 0)
})

test('disposing while the authentication ticket is pending never opens a socket', async () => {
  const client = new EventSocket('prj_one', () => assert.fail('disposed event'))
  client.close()
  await settled()
  assert.equal(Socket.all.length, 0)
  assert.equal(intervals.size + timeouts.size, 0)
})
