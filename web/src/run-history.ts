import type { RuoEvent, RunPage, RunSummary } from './types.ts'
import { byCreatedDesc, reduceFeed, type FeedItem } from './feed.ts'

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
export class RunHistoryPages<Page extends { next_cursor: string | null } = RunPage> {
  private version = 0
  private loading = false
  private fetchPage: (cursor?: string | null) => Promise<Page>
  cursor: string | null = null
  constructor(fetchPage: (cursor?: string | null) => Promise<Page>) { this.fetchPage = fetchPage }

  invalidate() { this.version++; this.loading = false }

  async load(reset = false): Promise<Page | undefined> {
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

/** The selected run owns its events. Folding across a page boundary pairs tool outputs with earlier starts. */
export class RunActivityHistory {
  private events = new Map<number, RuoEvent>()
  private streamPrefixes: Extract<RuoEvent, { type: 'agent.delta' }>[] = []
  private trimmedThrough = -1
  private latest = -1
  readingHistory = false
  before: number | null = null
  items: FeedItem[] = []

  merge(events: RuoEvent[], before: number | null, title: (id: string) => string) {
    for (const ev of events) {
      // Imported histories can include delta frames already represented in a compacted prefix.
      if (ev.type === 'agent.delta' && ev.seq <= this.trimmedThrough && this.streamPrefixes.some(prefix =>
        prefix.seq <= ev.seq && prefix.task_id === ev.task_id && prefix.data.subagent_id === ev.data.subagent_id)) continue
      this.events.set(ev.seq, ev)
    }
    this.before = before
    this.rebuild(title)
  }

  append(ev: RuoEvent, title: (id: string) => string) {
    if (this.events.has(ev.seq) || ev.seq <= this.trimmedThrough || (this.before !== null && ev.seq < this.before)) return false
    this.events.set(ev.seq, ev)
    if (!this.readingHistory && this.events.size > 2500) {
      const ordered = [...this.events.values()].sort((a, b) => a.seq - b.seq)
      const displaced = ordered.slice(0, -2000)
      // Live token deltas aren't on disk. Fold each still-open task/subagent stream into one frame.
      const prefix = displaced.reduce<FeedItem[]>((items, frame) => reduceFeed(items, frame, title), [])
      this.streamPrefixes = []
      for (const item of prefix) {
        if (item.kind !== 'text' || !item.streaming) continue
        const frame = this.events.get(Number(item.id))
        if (frame?.type !== 'agent.delta') continue
        this.streamPrefixes.push({ ...frame, data: { ...frame.data, text: item.text } })
      }
      for (const frame of displaced) this.events.delete(frame.seq)
      for (const frame of this.streamPrefixes) this.events.set(frame.seq, frame)
      this.trimmedThrough = displaced[displaced.length - 1].seq
      if (displaced.some(frame => frame.type !== 'agent.delta')) this.before = ordered[displaced.length].seq
      this.rebuild(title)
    } else if (ev.seq < this.latest) {
      this.rebuild(title)
    } else {
      this.latest = ev.seq
      this.items = reduceFeed(this.items, ev, title, (items, item) => [...items, item])
    }
    return true
  }

  private rebuild(title: (id: string) => string) {
    let items: FeedItem[] = []
    const events = [...this.events.values()].sort((a, b) => a.seq - b.seq)
    // This array is private until the complete projection is ready to render.
    const append = (list: FeedItem[], item: FeedItem) => { list.push(item); return list }
    for (const ev of events) items = reduceFeed(items, ev, title, append)
    this.latest = events.at(-1)?.seq ?? -1
    this.items = items
  }
}
