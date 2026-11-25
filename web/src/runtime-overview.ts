export type RuntimeOverview = {
  checked_at: string
  counts: { running: number; queued: number; awaiting_action: number; pending_reports: number }
  items: { project_id: string; project_name: string; run_id: string; title: string; kind: string;
    label: string; detail: string; created_at: string }[]
  completed: { project_id: string; project_name: string; run_id: string; title: string; finished_at: string }[]
  problems: { kind: string; detail: string; project_id?: string; project_name?: string }[]
  scheduler: { running: boolean; last_tick_at: string | null }
}

type Receipts = { known: string[]; unread: string[] }

/** Keep only run IDs on this device. The first snapshot establishes the existing history. */
export class CompletionReceipts {
  private state: Receipts | null = null
  private lastStored: string | null = null
  private key: string
  private storage: () => Pick<Storage, 'getItem' | 'setItem'>

  constructor(key: string, storage: () => Pick<Storage, 'getItem' | 'setItem'>) {
    this.key = key
    this.storage = storage
  }

  unread() {
    try {
      const raw = this.storage().getItem(this.key)
      if (raw !== this.lastStored) {
        this.lastStored = raw
        if (!raw) { this.state = null; return new Set<string>() }
        const saved = JSON.parse(raw)
        if ([saved?.known, saved?.unread].every(ids => Array.isArray(ids) && ids.every(id => typeof id === 'string'))) this.state = saved
      }
    } catch { /* Memory covers restricted browser storage. */ }
    return new Set(this.state?.unread ?? [])
  }

  observe(ids: string[]) {
    const unread = this.unread()
    const previous = this.state
    const known = new Set(previous?.known)
    for (const id of ids) if (previous && !known.has(id)) unread.add(id)
    const kept = [...new Set([...ids, ...known])].slice(0, 500)
    return this.save({ known: kept, unread: kept.filter(id => unread.has(id)) })
  }

  markRead(ids: string[]) {
    const unread = this.unread()
    for (const id of ids) unread.delete(id)
    return this.save({ known: this.state?.known ?? [], unread: [...unread] })
  }

  private save(next: Receipts) {
    const value = JSON.stringify(next)
    if (value !== JSON.stringify(this.state)) {
      this.state = next
      try { this.storage().setItem(this.key, value); this.lastStored = value } catch { /* Retain this device's in-memory receipts. */ }
    }
    return new Set(next.unread)
  }
}
