type PendingStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

/** Keep the identity of an unacknowledged submission across retries and page reloads.
 * Storage contains only a digest and a request ID; prompts and attachments stay out of it.
 */
export class RunSubmissions {
  private pending = new Map<string, string>()
  private active = new Map<string, Promise<unknown>>()
  private confirmed = new Map<string, string>()
  private storage: () => PendingStorage | undefined

  constructor(storage: () => PendingStorage | undefined = () => undefined) {
    this.storage = storage
  }

  async submit<T, B extends object>(scope: string, body: B, send: (body: B & { request_id: string }) => Promise<T>, requestId?: string): Promise<T> {
    // JSON's handling of undefined matches the actual HTTP payload. Object key order
    // must not turn an identical retry into a new run; array order remains significant.
    const canonical = JSON.stringify(requestId ? [scope, body, requestId] : [scope, body], (_key, value) =>
      value && typeof value === 'object' && !Array.isArray(value)
        ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value)
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonical))
    const key = 'ruojing.pendingRun.v1:' + Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('')
    const active = this.active.get(key)
    if (active) return active as Promise<T>

    let storage: PendingStorage | undefined
    let id = requestId ?? this.pending.get(key)
    try {
      storage = this.storage()
      const saved = storage?.getItem(key)
      if (!id && saved && saved !== this.confirmed.get(key) && /^[A-Za-z0-9_-]{1,120}$/.test(saved)) id = saved
    } catch { /* Memory still protects retries when browser storage is unavailable. */ }
    id ??= crypto.randomUUID()
    this.pending.set(key, id)
    try { storage?.setItem(key, id) } catch { /* Keep the in-memory identity. */ }
    const submittedId = id
    const task = Promise.resolve().then(() => send({ ...body, request_id: submittedId })).then(result => {
      this.pending.delete(key)
      this.confirmed.set(key, submittedId)
      try { storage?.removeItem(key) } catch { /* The confirmed request remains safe to retry. */ }
      return result
    }).finally(() => { this.active.delete(key) })
    this.active.set(key, task)
    return task
  }
}
