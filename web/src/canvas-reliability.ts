import { TERMINAL_RUN_STATUSES, type CanvasDoc, type Run, type RunStatus } from './types.ts'

export type SaveState = 'saved' | 'pending' | 'saving' | 'error' | 'conflict'
export type MergeConflict = { path: string; base: unknown; local: unknown; incoming: unknown }
export type MergeChoices = Record<string, 'local' | 'incoming'>
const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)
export function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => same(v, b[i]))
  if (object(a) && object(b)) {
    const keys = new Set([...Object.keys(a), ...Object.keys(b)])
    return [...keys].every(k => same(a[k], b[k]))
  }
  return false
}

/** Three-way merge. Stable item IDs keep additions, deletions and edits independent. */
export function mergeValues<T>(base: T, local: T, incoming: T, choices: MergeChoices = {}, path = ''): { value: T; conflicts: MergeConflict[] } {
  const conflicts: MergeConflict[] = []
  function merge(b: unknown, l: unknown, r: unknown, p: string): unknown {
    if (same(l, r) || same(b, r)) return l
    if (same(b, l)) return r
    if (object(b) && object(l) && object(r)) {
      const value: Record<string, unknown> = {}
      for (const k of new Set([...Object.keys(b), ...Object.keys(l), ...Object.keys(r)])) {
        const v = merge(b[k], l[k], r[k], p ? `${p}.${k}` : k)
        if (v !== undefined) value[k] = v
      }
      return value
    }
    const identified = (a: unknown): a is { id: string }[] => Array.isArray(a) && a.every(v => object(v) && typeof v.id === 'string')
    if (identified(b) && identified(l) && identified(r)) {
      const bm = new Map(b.map(v => [v.id, v])), lm = new Map(l.map(v => [v.id, v])), rm = new Map(r.map(v => [v.id, v]))
      return [...new Set([...lm.keys(), ...rm.keys()])].flatMap(id => {
        const v = merge(bm.get(id), lm.get(id), rm.get(id), `${p}.${id}`)
        return v === undefined ? [] : [v]
      })
    }
    conflicts.push({ path: p, base: b, local: l, incoming: r })
    return choices[p] === 'incoming' ? r : l
  }
  return { value: structuredClone(merge(base, local, incoming, path)) as T, conflicts }
}

export function mergeDocuments(base: CanvasDoc, local: CanvasDoc, incoming: CanvasDoc, choices: MergeChoices = {}) {
  const result = mergeValues(base, local, incoming, choices)
  const ids = new Set(result.value.nodes.map(n => n.id))
  result.value.edges = result.value.edges.filter(e => ids.has(e.from) && ids.has(e.to))
  // Choosing to keep a node must also cancel the other window's pending deletion.
  result.value.removed = result.value.removed.filter(r => !r.id || !ids.has(r.id))
  return result
}

export type CanvasDraft = { version: 1; pid: string; writer: string; updatedAt: number; revision: string | null; base: CanvasDoc; doc: CanvasDoc }
export function hasDesignEdits(draft: CanvasDraft) {
  return !same(draft.base.nodes, draft.doc.nodes) || !same(draft.base.edges, draft.doc.edges) || !same(draft.base.removed, draft.doc.removed)
}
const draftPrefix = (pid: string) => `ruojing.canvasDraft:${encodeURIComponent(pid)}:`
export const draftKey = (pid: string, writer: string) => draftPrefix(pid) + writer

export function readDrafts(storage: Storage, pid: string): CanvasDraft[] {
  const drafts: CanvasDraft[] = []
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i)
    if (!key?.startsWith(draftPrefix(pid))) continue
    try {
      const d = JSON.parse(storage.getItem(key) || '') as CanvasDraft
      const valid = (v: CanvasDoc) => v?.version === 1 && Array.isArray(v.nodes) && Array.isArray(v.edges) && Array.isArray(v.removed)
      if (d.version === 1 && d.pid === pid && typeof d.writer === 'string' && Number.isFinite(d.updatedAt) && valid(d.base) && valid(d.doc)) drafts.push(d)
    } catch { /* Keep unreadable drafts on disk; never overwrite another window's copy. */ }
  }
  return drafts.sort((a, b) => b.updatedAt - a.updatedAt)
}

/** Serial, drainable autosave. A failed request never acknowledges or drops edits. */
export class CanvasSaver {
  doc: CanvasDoc
  base: CanvasDoc
  revision: string | null
  state: SaveState = 'saved'
  private flight: Promise<{ doc: CanvasDoc; revision: string | null }> | null = null
  private timer: ReturnType<typeof setTimeout> | undefined
  private stopped = false
  private write: (doc: CanvasDoc, revision: string | null) => Promise<{ revision: string }>
  private changed: (state: SaveState, error?: unknown) => void
  private checkpoint: (doc: CanvasDoc, base: CanvasDoc, revision: string | null) => void
  private delay: number
  constructor(initial: CanvasDoc, revision: string | null,
    write: (doc: CanvasDoc, revision: string | null) => Promise<{ revision: string }>,
    changed: (state: SaveState, error?: unknown) => void,
    checkpoint: (doc: CanvasDoc, base: CanvasDoc, revision: string | null) => void,
    delay = 700) {
    this.write = write; this.changed = changed; this.checkpoint = checkpoint; this.delay = delay
    this.doc = this.base = structuredClone(initial)
    this.revision = revision
  }
  private status(state: SaveState, error?: unknown) { this.state = state; if (!this.stopped) this.changed(state, error) }
  update(doc: CanvasDoc) {
    if (same(doc, this.doc)) return
    this.doc = structuredClone(doc)
    this.checkpoint(this.doc, this.base, this.revision)
    clearTimeout(this.timer)
    if (this.state === 'conflict') return
    this.status('pending')
    this.timer = setTimeout(() => { void this.flush().catch(() => {}) }, this.delay)
  }
  flush(): Promise<{ doc: CanvasDoc; revision: string | null }> {
    clearTimeout(this.timer)
    if (this.flight) return this.flight
    if (this.state === 'conflict') return Promise.reject(new Error('请先比较并合并其他窗口的修改'))
    this.flight = (async () => {
      // Allow flight to be assigned even if the document is already saved.
      await Promise.resolve()
      try {
        while (!same(this.doc, this.base)) {
          this.status('saving')
          const payload = structuredClone(this.doc)
          const result = await this.write(payload, this.revision)
          this.base = payload
          this.revision = result.revision
          this.checkpoint(this.doc, this.base, this.revision)
        }
        this.checkpoint(this.doc, this.base, this.revision)
        this.status('saved')
        return { doc: structuredClone(this.base), revision: this.revision }
      } catch (e) {
        this.status((e as { status?: number }).status === 409 ? 'conflict' : 'error', e)
        throw e
      } finally { this.flight = null }
    })()
    return this.flight
  }
  rebase(base: CanvasDoc, revision: string | null, merged: CanvasDoc) {
    if (this.flight) throw new Error('请等待当前保存结束')
    this.base = structuredClone(base); this.revision = revision
    this.doc = structuredClone(base)
    this.status('saved')
    this.update(merged)
    this.checkpoint(this.doc, this.base, this.revision)
  }
  blockConflict(error: unknown) { clearTimeout(this.timer); this.status('conflict', error) }
  stop() { clearTimeout(this.timer); this.stopped = true }
  resume() {
    this.stopped = false
    if (!this.flight && this.state !== 'conflict' && !same(this.doc, this.base)) {
      clearTimeout(this.timer)
      this.timer = setTimeout(() => { void this.flush().catch(() => {}) }, this.delay)
    }
  }
}

export type CanvasNodeRunState = RunStatus | 'pending' | 'skipped'

/** Interrupted runs stay recoverable and never acknowledge submitted canvas edits. */
export function canvasRunProgress(run: Pick<Run, 'status' | 'tasks'>, ids: string[], allNodes: boolean) {
  const suspended = run.status === 'interrupted'
  const settled = !suspended && TERMINAL_RUN_STATUSES.includes(run.status)
  const tasks = run.tasks ?? []
  const states = Object.fromEntries(ids.map(id => {
    const related = tasks.filter(task => !task.superseded && task.canvas_node_ids?.includes(id))
    const failure = related.find(task => ['failed', 'incomplete', 'cancelled', 'skipped'].includes(task.status))?.status as CanvasNodeRunState | undefined
    const status: CanvasNodeRunState = suspended ? 'interrupted' : allNodes ? run.status
      : related.length > 0 && related.every(task => task.status === 'completed') ? 'completed'
        : failure ?? (settled ? 'failed'
          : related.some(task => task.status === 'running') ? 'running'
            : related.length > 0 ? (run.status === 'awaiting_approval' ? 'awaiting_approval' : 'pending')
              : run.status === 'running' ? 'pending' : run.status)
    return [id, status]
  })) as Record<string, CanvasNodeRunState>
  const done = new Set(settled ? ids.filter(id => states[id] === 'completed') : [])
  return { states, settled, suspended, done, acknowledgeAll: settled && allNodes && run.status === 'completed' }
}
