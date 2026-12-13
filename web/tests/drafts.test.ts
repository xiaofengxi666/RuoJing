import assert from 'node:assert/strict'
import test from 'node:test'
import { blankChatDraft, blankPlaytestDraft, draftKey, DraftStore, isChatDraft, isPlaytestDraft, isSteeringDraft, sameDraftValue,
  type DraftBackend, type DraftRecord } from '../src/drafts.ts'
import { rememberPermissionMode, savedPermissionMode } from '../src/permission-preference.ts'

class MemoryBackend implements DraftBackend {
  rows = new Map<string, DraftRecord>()
  async read(key: string) { return structuredClone(this.rows.get(key)) }
  async write(key: string, record: DraftRecord) { this.rows.set(key, structuredClone(record)) }
  async removeIfUnchanged(key: string, id: string) { if (this.rows.get(key)?.id === id) this.rows.delete(key) }
}
const key = draftKey('http://localhost:8765', 'project', 'chat', 'conversation')

test('drafts survive a fresh store with the local File bytes and feedback source intact', async () => {
  const backend = new MemoryBackend(), first = new DraftStore(backend)
  const file = new File(['参考资料\n草稿内容'], 'reference.txt', { type: 'text/plain', lastModified: 123 })
  first.write(key, { prompt: '保留触屏并降低难度', feedbackId: 'feedback-one', attachments: [{ key: 'upload:stable-id', kind: 'upload', name: file.name, file }] })
  await first.settled(key)
  const remounted = new DraftStore(backend)
  await remounted.load(key)
  const value = remounted.state(key).record?.value
  assert.ok(isChatDraft(value)); assert.equal(value.prompt, '保留触屏并降低难度'); assert.equal(value.feedbackId, 'feedback-one')
  const attachment = value.attachments[0]
  assert.equal(attachment.kind, 'upload')
  if (attachment.kind === 'upload') {
    assert.ok(attachment.file instanceof File); assert.equal(await attachment.file.text(), '参考资料\n草稿内容')
    assert.equal(attachment.file.lastModified, 123)
  }
})

test('server, project, chat and playtest revisions have independent identities', async () => {
  const backend = new MemoryBackend(), store = new DraftStore(backend)
  const keys = [key, draftKey('http://localhost:8766', 'project', 'chat', 'conversation'),
    draftKey('http://localhost:8765', 'other-project', 'chat', 'conversation'),
    draftKey('http://localhost:8765', 'project', 'chat', 'other-chat'),
    draftKey('http://localhost:8765', 'project', 'playtest', 'version-a'),
    draftKey('http://localhost:8765', 'project', 'playtest', 'version-b')]
  assert.equal(new Set(keys).size, keys.length)
  assert.equal(draftKey('http://localhost:8765/', 'project', 'chat', 'conversation'), key)
  for (const [index, identity] of keys.entries()) store.write(identity, index)
  await Promise.all(keys.map(identity => store.settled(identity)))
  const reopened = new DraftStore(backend)
  await Promise.all(keys.map(identity => reopened.load(identity)))
  assert.deepEqual(keys.map(identity => reopened.state(identity).record?.value), [0, 1, 2, 3, 4, 5])
})

test('late storage restoration cannot overwrite a newly typed or externally supplied draft', async () => {
  let restore!: (record: DraftRecord) => void
  const backend = new MemoryBackend()
  backend.read = () => new Promise(resolve => { restore = resolve })
  const store = new DraftStore(backend), loading = store.load(key)
  store.write(key, { ...blankChatDraft(), prompt: '来自试玩页的新修复请求' })
  restore({ version: 1, id: 'older', value: { ...blankChatDraft(), prompt: '旧草稿' } })
  await loading; await store.settled(key)
  assert.equal((store.state(key).record?.value as { prompt: string }).prompt, '来自试玩页的新修复请求')
})

test('unavailable browser storage retains edits in this window and exposes the memory fallback', async () => {
  const unavailable = async () => { throw new Error('blocked storage') }
  const store = new DraftStore({ read: unavailable, write: unavailable, removeIfUnchanged: unavailable })
  await store.load(key)
  assert.equal(store.state(key).ready, true); assert.equal(store.state(key).status, 'memory')
  store.write(key, { ...blankChatDraft(), prompt: '仍在当前窗口中' })
  await store.settled(key)
  assert.equal(store.state(key).status, 'memory')
  await store.load(key)
  assert.equal((store.state(key).record?.value as { prompt: string }).prompt, '仍在当前窗口中')
})

test('an earlier successful submission cannot erase edits made after its composer remounted', async () => {
  const backend = new MemoryBackend(), store = new DraftStore(backend)
  const submitted = store.write(key, { ...blankChatDraft(), prompt: '本次发送的要求' })
  const next = store.write(key, { ...blankChatDraft(), prompt: '切回来后正在写的下一项' })
  assert.equal(store.clearIfUnchanged(key, submitted), false)
  assert.equal(store.clearMatching(key, submitted.value), false)
  assert.equal(store.state(key).record?.id, next.id)
  await store.settled(key)
  assert.equal(backend.rows.get(key)?.id, next.id)
})

test('rapid edits skip older queued drafts while a write is in progress', async () => {
  const backend = new MemoryBackend()
  const write = backend.write.bind(backend)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const written: unknown[] = []
  backend.write = async (key, record) => {
    written.push(record.value)
    await gate
    await write(key, record)
  }
  const store = new DraftStore(backend)
  store.write(key, 'first')
  await Promise.resolve()
  store.write(key, 'intermediate')
  const latest = store.write(key, 'latest')
  assert.equal(store.writing, true)
  release()
  await store.settled(key)
  assert.equal(store.writing, false)
  assert.deepEqual(written, ['first', 'latest'])
  assert.equal(backend.rows.get(key)?.id, latest.id)
})

test('matching submitted content clears after upload normalization, and a later write remains durable', async () => {
  const backend = new MemoryBackend(), store = new DraftStore(backend)
  const sent = { prompt: '发送带参考图的要求', attachments: [{ key: 'asset:uploaded', kind: 'asset', name: 'image.png', ref: 'uploaded', assetKind: 'image' }] }
  store.write(key, sent)
  assert.equal(store.clearMatching(key, structuredClone(sent)), true)
  const later = store.write(key, { ...blankChatDraft(), prompt: '发送成功后继续写' })
  await store.settled(key)
  assert.equal(backend.rows.get(key)?.id, later.id)
})

test('conditional durable deletion preserves a newer draft written by another window', async () => {
  const backend = new MemoryBackend(), first = new DraftStore(backend), second = new DraftStore(backend)
  const old = first.write(key, { ...blankChatDraft(), prompt: '窗口一已发送' })
  await first.settled(key)
  const newer = second.write(key, { ...blankChatDraft(), prompt: '窗口二未发送' })
  await second.settled(key)
  assert.equal(first.clearIfUnchanged(key, old), true)
  await first.settled(key)
  assert.equal(backend.rows.get(key)?.id, newer.id)
})

test('playtest drafts retain an old version without carrying its observation or confirmation to a new one', async () => {
  const backend = new MemoryBackend(), store = new DraftStore(backend)
  const oldKey = draftKey('local', 'game', 'playtest', 'version-a'), nextKey = draftKey('local', 'game', 'playtest', 'version-b')
  const value = { ...blankPlaytestDraft(), observations: '旧版本手机按钮被挡住', reason: '无法继续', next_change: '移动按钮' }
  store.write(oldKey, value); await store.settled(oldKey); await store.load(nextKey)
  assert.equal(store.state(nextKey).record, null)
  assert.ok(isPlaytestDraft(store.state(oldKey).record?.value))
  assert.equal(isPlaytestDraft({ ...value, confirmed: true }), false)
  assert.equal(isPlaytestDraft({ ...value, confirmed: false }), false)
  assert.equal('confirmed' in blankPlaytestDraft(), false)
})

test('restored malformed attachments are rejected and file identity is not reduced to an empty object', () => {
  assert.equal(isChatDraft({ ...blankChatDraft(), attachments: [{ kind: 'upload', key: 'one', name: 'bad', file: {} }] }), false)
  const file = new File(['a'], 'one.txt', { lastModified: 1 }), other = new File(['a'], 'two.txt', { lastModified: 1 })
  assert.equal(sameDraftValue({ file }, { file: structuredClone(file) }), true)
  assert.equal(sameDraftValue({ file }, { file: other }), false)
})

test('steering restores old text drafts and image-only drafts with their original submission identity', async () => {
  assert.ok(isSteeringDraft({ text: '调整对比度', target: 'design' }))
  assert.ok(isSteeringDraft({ text: '调整对比度', target: 'design', memoryScope: 'run' }))
  assert.equal(isSteeringDraft({ text: '调整对比度', target: '', memoryScope: 'global' }), false)
  const backend = new MemoryBackend(), first = new DraftStore(backend)
  const key = draftKey('local', 'game', 'steering', 'run-one')
  const image = new File(['pixels'], 'phone.png', { type: 'image/png' })
  const record = first.write(key, { text: '', target: 'design', attachments: [
    { key: 'upload:screenshot', kind: 'upload', name: image.name, file: image },
    { key: 'asset:original', kind: 'asset', name: '原图', ref: 'original', assetKind: 'image' },
  ] })
  await first.settled(key)
  const restored = new DraftStore(backend)
  await restored.load(key)
  const draft = restored.state(key).record
  assert.equal(draft?.id, record.id)
  assert.ok(isSteeringDraft(draft?.value))
  assert.equal(draft.value.attachments?.length, 2)
  const wrong = { key: 'asset:sound', kind: 'asset', name: '音频', ref: 'sound', assetKind: 'audio' }
  assert.equal(isSteeringDraft({ ...draft.value, attachments: [wrong] }), false)
})

test('full access is never restored after a new composer mount, including legacy saved full preferences', () => {
  let stored: string | null = 'full'
  const storage = () => ({ getItem: () => stored, setItem: (_key: string, value: string) => { stored = value } })
  assert.equal(savedPermissionMode(storage), 'auto')
  rememberPermissionMode('full', storage)
  assert.equal(stored, 'auto'); assert.equal(savedPermissionMode(storage), 'auto')
  rememberPermissionMode('ask', storage)
  assert.equal(savedPermissionMode(storage), 'ask')
  assert.equal(savedPermissionMode(() => { throw Error('blocked storage') }), 'auto')
})
