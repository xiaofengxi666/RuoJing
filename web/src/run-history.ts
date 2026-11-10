import type { RunPage, RunSummary } from './types.ts'
import { byCreatedDesc } from './feed.ts'

export function mergeRunSummaries(current: RunSummary[], incoming: RunSummary[]): RunSummary[] {
  const records = new Map(current.map(run => [run.id, run]))
  incoming.forEach(run => records.set(run.id, run))
  return [...records.values()].sort((a, b) => {
    if (a.conversation_id && a.conversation_id === b.conversation_id) {
      const sequence = (b.conversation_sequence ?? 0) - (a.conversation_sequence ?? 0)
      if (sequence) return sequence
    }
    return byCreatedDesc(a, b)
  })
}

/** Serializes load-more and discards responses invalidated by refresh/project changes. */
export class RunHistoryPages {
  private version = 0
  private loading = false
  private fetchPage: (cursor?: string | null) => Promise<RunPage>
  cursor: string | null = null
  constructor(fetchPage: (cursor?: string | null) => Promise<RunPage>) { this.fetchPage = fetchPage }

  invalidate() { this.version++; this.loading = false }

  async load(reset = false): Promise<RunPage | undefined> {
    if (!reset && (this.loading || !this.cursor)) return
    const version = reset ? ++this.version : this.version
    this.loading = true
    try {
      const page = await this.fetchPage(reset ? null : this.cursor)
      if (version !== this.version) return
      this.cursor = page.next_cursor
      return page
    } catch (error) {
      if (version === this.version) throw error
    } finally {
      if (version === this.version) this.loading = false
    }
  }
}
