import type { DraftAttachment } from './components/team/ComposerAttachments'
import type { IterationFeedbackInput, SkillInputValues, SteeringMemoryScope, TuningReview } from './types'

export type DraftRecord<T = unknown> = { version: 1; id: string; value: T }
export type DraftState = { record: DraftRecord | null; ready: boolean; status: 'loading' | 'saving' | 'saved' | 'memory' }
export interface DraftBackend {
  read(key: string): Promise<unknown>
  write(key: string, record: DraftRecord): Promise<void>
  removeIfUnchanged(key: string, id: string): Promise<void>
}

/** The server origin, project and conversation/content revision all belong to the identity. */
export function draftKey(server: string, projectId: string, kind: 'chat' | 'playtest' | 'steering' | 'canvas' | 'file', identity: string): string {
  return JSON.stringify([server.replace(/\/+$/, ''), projectId, kind, identity])
}

export type ChatDraft = { prompt: string; attachments: DraftAttachment[]; feedbackId?: string; tuningReview?: TuningReview; skill?: SkillInputValues }
export const blankChatDraft = (): ChatDraft => ({ prompt: '', attachments: [] })
export type SteeringDraft = { text: string; target: string; attachments?: DraftAttachment[]; memoryScope?: SteeringMemoryScope }
export const blankSteeringDraft = (): SteeringDraft => ({ text: '', target: '' })
export type PlaytestDraft = Omit<IterationFeedbackInput, 'request_id' | 'expected_revision' | 'confirmed'>
export const blankPlaytestDraft = (): PlaytestDraft => ({ reviewer: '', player: 'self', understanding: 'unknown', replay: 'unknown',
  observations: '', highlights: '', decision: 'adjust', reason: '', next_change: '' })

const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object'
const text = (value: unknown, limit: number): value is string => typeof value === 'string' && value.length <= limit
const revision = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
function validReview(value: unknown) {
  return object(value) && revision(value.expected_revision) && revision(value.snapshot)
    && (value.expected_canvas_revision === null || revision(value.expected_canvas_revision))
    && text(value.parameter, 40) && /^[a-z][a-z0-9_]*$/.test(value.parameter) && Number.isFinite(value.value)
}
export function isChatDraft(value: unknown): value is ChatDraft {
  return object(value) && text(value.prompt, 8000) && validAttachments(value.attachments)
    && (value.feedbackId === undefined || text(value.feedbackId, 200))
    && (value.tuningReview === undefined || (value.feedbackId === undefined && validReview(value.tuningReview)))
    && (value.skill === undefined || (object(value.skill) && text(value.skill.skill_id, 200)
      && typeof value.skill.version === 'number' && Number.isSafeInteger(value.skill.version) && value.skill.version > 0
      && object(value.skill.values) && !Array.isArray(value.skill.values)
      && Object.values(value.skill.values).every(item => text(item, 1000))))
}
function validAttachments(items: unknown): items is DraftAttachment[] {
  if (!Array.isArray(items) || items.length > 10) return false
  const keys = new Set<string>()
  return items.every(item => {
    if (!object(item) || !text(item.key, 500) || !text(item.name, 1000) || keys.has(item.key)) return false
    keys.add(item.key)
    if (item.effectUsage !== undefined && !text(item.effectUsage, 240)) return false
    if (item.kind === 'upload') return typeof File !== 'undefined' && item.file instanceof File && item.file.size <= 20 * 1024 * 1024
      && (item.pixelEffect === undefined || object(item.pixelEffect) && item.pixelEffect.format === 'pixelfx-spritesheet' && item.pixelEffect.version === 1)
    return text(item.ref, 4000) && (item.kind === 'file' || item.kind === 'asset' && ['image', 'model', 'video', 'audio', 'file'].includes(String(item.assetKind))
      && (item.effect === undefined || item.effect === true && item.assetKind === 'image'))
  })
}
export function isPlaytestDraft(value: unknown): value is PlaytestDraft {
  return object(value) && text(value.reviewer, 80) && text(value.observations, 2000) && text(value.highlights, 1000)
    && text(value.reason, 1000) && text(value.next_change, 1000) && ['self', 'other'].includes(String(value.player))
    && ['unknown', 'yes', 'with_help', 'no'].includes(String(value.understanding))
    && ['unknown', 'yes', 'no'].includes(String(value.replay)) && ['keep', 'adjust', 'stop'].includes(String(value.decision))
    && !('confirmed' in value)
}
export function isSteeringDraft(value: unknown): value is SteeringDraft {
  return object(value) && text(value.text, 4000) && text(value.target, 200)
    && (value.memoryScope === undefined || value.memoryScope === 'auto' || value.memoryScope === 'run' || value.memoryScope === 'project')
    && (value.attachments === undefined || validAttachments(value.attachments) && value.attachments.every(item =>
      item.kind === 'upload' ? /\.(?:png|jpe?g|webp|gif)$/i.test(item.file.name) : item.kind === 'asset' && item.assetKind === 'image'))
}

/** File objects are immutable; their draft attachment key also changes for every local selection. */
export function sameDraftValue(left: unknown, right: unknown): boolean {
  const canonical = (value: unknown) => JSON.stringify(value, (_key, item) => {
    if (typeof File !== 'undefined' && item instanceof File) return { file: true, name: item.name, size: item.size, type: item.type, lastModified: item.lastModified }
    return object(item) && !Array.isArray(item) ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item
  })
  return canonical(left) === canonical(right)
}

const EMPTY: DraftState = { record: null, ready: false, status: 'loading' }
const storedRecord = (value: unknown): value is DraftRecord => object(value) && value.version === 1 && text(value.id, 200) && 'value' in value

/** Synchronous memory owns current edits; IndexedDB only restores before the first local edit. */
export class DraftStore {
  private states = new Map<string, DraftState>()
  private epochs = new Map<string, number>()
  private loads = new Map<string, Promise<void>>()
  private pending = new Map<string, Promise<void>>()
  private listeners = new Map<string, Set<() => void>>()
  private backend: DraftBackend

  constructor(backend: DraftBackend) { this.backend = backend }
  get writing(): boolean { return this.pending.size > 0 }
  state(key: string): DraftState { return this.states.get(key) ?? EMPTY }
  subscribe(key: string, listener: () => void): () => void {
    const listeners = this.listeners.get(key) ?? new Set()
    this.listeners.set(key, listeners); listeners.add(listener)
    return () => { listeners.delete(listener); if (!listeners.size) this.listeners.delete(key) }
  }
  private publish(key: string, state: DraftState) {
    this.states.set(key, state)
    this.listeners.get(key)?.forEach(listener => listener())
  }
  private epoch(key: string) { return this.epochs.get(key) ?? 0 }
  private persist(key: string, action: () => Promise<void>) {
    const epoch = this.epoch(key)
    const task = (this.pending.get(key) ?? Promise.resolve()).then(action).then(() => {
      if (this.epoch(key) === epoch) this.publish(key, { ...this.state(key), status: 'saved' })
    }, () => {
      if (this.epoch(key) === epoch) this.publish(key, { ...this.state(key), status: 'memory' })
    })
    this.pending.set(key, task)
    void task.then(() => { if (this.pending.get(key) === task) this.pending.delete(key) })
  }
  load(key: string): Promise<void> {
    if (this.state(key).ready) return Promise.resolve()
    const pending = this.loads.get(key)
    if (pending) return pending
    const epoch = this.epoch(key)
    const task = this.backend.read(key).then(record => {
      if (this.epoch(key) === epoch) this.publish(key, { record: storedRecord(record) ? record : null, ready: true, status: 'saved' })
    }, () => {
      if (this.epoch(key) === epoch) this.publish(key, { ...this.state(key), ready: true, status: 'memory' })
    })
    this.loads.set(key, task)
    void task.then(() => this.loads.delete(key))
    return task
  }
  write<T>(key: string, value: T): DraftRecord<T> {
    const record: DraftRecord<T> = { version: 1, id: crypto.randomUUID(), value }
    this.epochs.set(key, this.epoch(key) + 1)
    this.publish(key, { record, ready: true, status: 'saving' })
    this.persist(key, async () => {
      const latest = this.state(key).record
      // A newer write supersedes this value. A queued clear still needs its record ID.
      if (!latest || latest.id === record.id) await this.backend.write(key, record)
    })
    return record
  }
  clearIfUnchanged(key: string, expected: DraftRecord): boolean {
    if (this.state(key).record?.id !== expected.id) return false
    this.epochs.set(key, this.epoch(key) + 1)
    this.publish(key, { record: null, ready: true, status: 'saving' })
    this.persist(key, () => this.backend.removeIfUnchanged(key, expected.id))
    return true
  }
  clearMatching(key: string, submitted: unknown): boolean {
    const current = this.state(key).record
    return !!current && sameDraftValue(current.value, submitted) && this.clearIfUnchanged(key, current)
  }
  settled(key: string): Promise<void> { return this.pending.get(key) ?? Promise.resolve() }
}

/** File values use structured clone, so a refresh can retain local attachments without base64 copies. */
class IndexedDraftBackend implements DraftBackend {
  private open(): Promise<IDBDatabase> {
    return new Promise((resolve, reject) => {
      let done = false
      const request = indexedDB.open('ruojing.drafts.v1', 1)
      const timer = setTimeout(() => { done = true; reject(new Error('草稿存储连接超时')) }, 5000)
      const fail = (error: Error) => { if (!done) { done = true; clearTimeout(timer); reject(error) } }
      request.onupgradeneeded = () => { if (!request.result.objectStoreNames.contains('drafts')) request.result.createObjectStore('drafts') }
      request.onsuccess = () => { if (done) { request.result.close(); return }; done = true; clearTimeout(timer); resolve(request.result) }
      request.onerror = () => fail(request.error ?? new Error('无法连接草稿存储'))
      request.onblocked = () => fail(new Error('草稿存储正在被其他窗口升级'))
    })
  }
  private async transaction<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore, result: (value: T) => void) => void): Promise<T> {
    const db = await this.open()
    return new Promise((resolve, reject) => {
      const tx = db.transaction('drafts', mode)
      let result: T
      const timer = setTimeout(() => { tx.abort() }, 5000)
      tx.oncomplete = () => { clearTimeout(timer); db.close(); resolve(result) }
      tx.onerror = tx.onabort = () => { clearTimeout(timer); db.close(); reject(tx.error ?? new Error('无法保存草稿')) }
      action(tx.objectStore('drafts'), value => { result = value })
    })
  }
  read(key: string): Promise<unknown> {
    return this.transaction('readonly', (store, result) => { const request = store.get(key); request.onsuccess = () => result(request.result) })
  }
  write(key: string, record: DraftRecord): Promise<void> {
    return this.transaction('readwrite', store => { store.put(record, key) })
  }
  removeIfUnchanged(key: string, id: string): Promise<void> {
    return this.transaction('readwrite', store => {
      const request = store.get(key)
      request.onsuccess = () => { if (request.result?.id === id) store.delete(key) }
    })
  }
}

export const draftStore = new DraftStore(new IndexedDraftBackend())
