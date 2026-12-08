import { canonical, emptyFrame, fold, parseEvent, REPLAY_SPEEDS, replayTimestamp, type ReplayFrame } from './replay.ts'
import { MAX_FEED } from './feed.ts'
import type { ReplayManifest, ReplayMetadata, ReplayPage, ReplayRange, RuoEvent } from './types.ts'

const PAGE_BYTES = 512 * 1024
const PAGE_EVENTS = 512
const STATE_EVENTS = new Set(['run.status', 'run.budget', 'plan.created', 'plan.proposed', 'task.status', 'subagent.status', 'task.execution_plan'])
type ReadRange = (range: ReplayRange, signal?: AbortSignal) => Promise<ArrayBuffer>
export type ReplayView = { frame: ReplayFrame; event?: RuoEvent; time: number }

function upperBound(ends: number[], value: number) {
  let low = 0, high = ends.length
  while (low < high) {
    const mid = Math.floor((low + high) / 2)
    if (ends[mid] <= value) low = mid + 1
    else high = mid
  }
  return low
}

function remember<K, V>(cache: Map<K, V>, key: K, value: V, limit: number) {
  cache.delete(key)
  cache.set(key, value)
  if (cache.size > limit) cache.delete(cache.keys().next().value!)
}

/** Rebuild state from complete exchanges across pages. Cache a bounded number of historical frames. */
export class PagedReplay {
  readonly manifest: ReplayManifest
  readonly duration: number
  private read: ReadRange
  private ends: number[] = []
  private times: number[]
  private pages = new Map<number, { events: RuoEvent[]; times: number[] }>()
  private checkpoints = new Map<number, ReplayView>()
  private last: ReplayView = { frame: emptyFrame, time: 0 }

  constructor(manifest: ReplayManifest, read: ReadRange) {
    this.manifest = manifest
    this.read = read
    for (const page of manifest.pages) this.ends.push((this.ends.at(-1) ?? 0) + page.count)
    this.times = manifest.pages.map(page => page.end_time)
    this.duration = this.times.at(-1) ?? 0
  }

  private async page(index: number, signal?: AbortSignal) {
    signal?.throwIfAborted()
    const saved = this.pages.get(index)
    if (saved) return saved
    const page = this.manifest.pages[index]
    const decoder = new TextDecoder('utf-8', { fatal: true })
    const parts: string[] = []
    let nextOffset: number | undefined
    for (const range of page.ranges) {
      if (nextOffset !== undefined && range[0] !== nextOffset) parts.push(decoder.decode(), '\n')
      const bytes = await this.read(range, signal)
      signal?.throwIfAborted()
      parts.push(decoder.decode(bytes, { stream: true }))
      nextOffset = range[0] + range[1]
    }
    parts.push(decoder.decode())
    const events: RuoEvent[] = [], times: number[] = []
    let elapsed = this.times[index - 1] ?? 0
    for (const line of parts.join('').split('\n')) {
      if (!line.trim()) continue
      const event = parseEvent(line)
      if (!event || event.run_id !== this.manifest.run.id || event.project_id !== this.manifest.run.project_id) {
        throw Error('回放分页与日志目录不一致，请重新读取。')
      }
      elapsed = Math.max(elapsed, replayTimestamp(event.ts) - this.manifest.start_ms)
      times.push(elapsed)
      events.push(event)
    }
    if (events.length !== page.count || elapsed !== page.end_time) throw Error('回放分页不完整，请重新读取。')
    const result = { events, times }
    remember(this.pages, index, result, 4)
    return result
  }

  async cursorAt(time: number, signal?: AbortSignal) {
    const index = upperBound(this.times, time)
    if (index === this.ends.length) return this.manifest.total
    const page = await this.page(index, signal)
    return (this.ends[index - 1] ?? 0) + upperBound(page.times, time)
  }

  async at(cursor: number, signal?: AbortSignal): Promise<ReplayView> {
    const target = Math.min(this.manifest.total, Math.max(0, Math.trunc(cursor) || 0))
    let view = this.last.frame.cursor <= target ? this.last : { frame: emptyFrame, time: 0 }
    for (const [end, saved] of this.checkpoints) {
      if (end <= target && end > view.frame.cursor) view = saved
    }
    // A contiguous stretch of independent appends completely replaces the bounded feed.
    // Streams and tool replies can update older rows in place, so they interrupt the stretch.
    let feedStart = 0, growth = 0
    for (let i = upperBound(this.ends, target) - 1; i >= 0 && this.ends[i] > view.frame.cursor; i--) {
      const page = this.manifest.pages[i]
      growth = page.plain_feed ? growth + page.count : 0
      if (growth >= MAX_FEED) { feedStart = this.ends[i - 1] ?? 0; break }
    }
    while (view.frame.cursor < target) {
      const index = upperBound(this.ends, view.frame.cursor)
      const start = this.ends[index - 1] ?? 0
      const info = this.manifest.pages[index]
      if (start === view.frame.cursor && this.ends[index] <= feedStart && !info.has_state) {
        view = { frame: { ...view.frame, cursor: this.ends[index], feed: [], modelCalls: view.frame.modelCalls + info.model_calls },
          time: this.times[index] }
        continue
      }
      const page = await this.page(index, signal)
      signal?.throwIfAborted()
      const end = Math.min(target, this.ends[index])
      let frame = view.frame
      while (frame.cursor < end) frame = fold(frame, page.events[frame.cursor - start])
      view = { frame, event: page.events[end - start - 1], time: page.times[end - start - 1] }
      // Spread checkpoints across the entire timeline, including when the first seek jumps to the end.
      if (end === this.ends[index] && (!feedStart || end === target)
          && (index + 1) % Math.ceil(this.ends.length / 24) === 0) {
        remember(this.checkpoints, end, view, 24)
      }
    }
    signal?.throwIfAborted()
    this.last = view
    return view
  }

  async advance(time: number, elapsed: number, speed: number, signal?: AbortSignal): Promise<ReplayView> {
    const next = Math.min(this.duration, time + Math.max(0, elapsed) * (REPLAY_SPEEDS.includes(speed as 1) ? speed : 1))
    return { ...await this.at(await this.cursorAt(next, signal), signal), time: next }
  }
}

type LocalEntry = { offset: number; length: number; ms: number; line: number; type: string }

/** File objects are immutable. Index local UTF-8 byte positions, keeping only one input chunk and line at a time. */
export async function openReplayFile(file: Blob, signal?: AbortSignal): Promise<PagedReplay> {
  const entries = new Map<number, LocalEntry>()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let identity: ReplayMetadata | undefined, firstSeq = Infinity, startsQueued = false
  let previous = 0, reordered = false, duplicates = 0, invalid = 0, line = 0
  const badLines: number[] = []

  async function accept(raw: Uint8Array, offset: number) {
    line++
    let event: RuoEvent | null = null
    try {
      const text = decoder.decode(raw)
      if (!text.trim()) return
      event = parseEvent(text)
    } catch { /* Report invalid UTF-8 with its original physical line. */ }
    if (!event) {
      invalid++
      if (badLines.length < 8) badLines.push(line)
      return
    }
    identity ??= { id: event.run_id!, project_id: event.project_id }
    if (event.run_id !== identity.id || event.project_id !== identity.project_id) {
      throw Error('第 ' + line + ' 行属于另一运行；请导入单次运行的 events.jsonl。')
    }
    const prior = entries.get(event.seq)
    if (prior) {
      const original = await file.slice(prior.offset, prior.offset + prior.length).text()
      if (canonical(event) !== canonical(parseEvent(original))) {
        throw Error('事件序号 ' + event.seq + ' 存在冲突（第 ' + prior.line + '、' + line + ' 行），无法确定回放顺序。')
      }
      duplicates++
      return
    }
    entries.set(event.seq, { offset, length: raw.length, ms: replayTimestamp(event.ts), line, type: event.type })
    reordered ||= event.seq < previous
    previous = event.seq
    if (event.seq < firstSeq) {
      firstSeq = event.seq
      startsQueued = event.type === 'run.status' && event.data.status === 'queued'
    }
  }

  let fragments: Uint8Array[] = [], pending = 0, offset = 0
  const finish = async (tail: Uint8Array) => {
    let raw = tail
    if (pending) {
      raw = new Uint8Array(pending + tail.length)
      let pos = 0
      for (const part of fragments) { raw.set(part, pos); pos += part.length }
      raw.set(tail, pos)
    }
    await accept(raw, offset)
    offset += raw.length
    fragments = []
    pending = 0
  }
  for (let pos = 0; pos < file.size; pos += PAGE_BYTES) {
    signal?.throwIfAborted()
    const chunk = new Uint8Array(await file.slice(pos, pos + PAGE_BYTES).arrayBuffer())
    let start = 0, lf: number
    while ((lf = chunk.indexOf(10, start)) !== -1) {
      await finish(chunk.subarray(start, lf + 1))
      start = lf + 1
    }
    if (start < chunk.length) {
      fragments.push(chunk.subarray(start))
      pending += chunk.length - start
    }
  }
  if (pending) await finish(new Uint8Array())
  signal?.throwIfAborted()
  const warnings: string[] = []
  if (invalid) warnings.push('已跳过 ' + invalid + ' 行损坏或格式不符的记录（第 ' + badLines.join('、')
    + (invalid > badLines.length ? ' 等' : '') + ' 行），回放可能不完整。')
  if (!identity) throw Error('未找到有效的运行事件，请选择 UTF-8 格式的 events.jsonl。' + warnings.join(''))
  if (duplicates) warnings.push('已合并 ' + duplicates + ' 条完全相同的重复事件。')
  if (reordered) warnings.push('日志行存在乱序，已按事件序号排列。')
  const startMs = entries.get(firstSeq)!.ms
  const pages: ReplayPage[] = []
  let page: ReplayPage | undefined, bytes = 0, elapsed = 0, reversedClock = false
  for (const seq of [...entries.keys()].sort((a, b) => a - b)) {
    const entry = entries.get(seq)!
    if (!page || page.count >= PAGE_EVENTS || bytes + entry.length > PAGE_BYTES) {
      page = { count: 0, end_time: 0, ranges: [], has_state: false, model_calls: 0, plain_feed: true }
      pages.push(page)
      bytes = 0
    }
    const last = page.ranges.at(-1)
    if (last && last[0] + last[1] === entry.offset && last[1] + entry.length <= PAGE_BYTES) last[1] += entry.length
    else {
      let rangeOffset = entry.offset, remaining = entry.length
      while (remaining) {
        const length = Math.min(PAGE_BYTES, remaining)
        page.ranges.push([rangeOffset, length])
        rangeOffset += length
        remaining -= length
      }
    }
    reversedClock ||= entry.ms - startMs < elapsed
    elapsed = Math.max(elapsed, entry.ms - startMs)
    page.end_time = elapsed
    page.count++
    page.has_state ||= STATE_EVENTS.has(entry.type)
    page.model_calls += Number(entry.type === 'agent.model_call')
    page.plain_feed &&= ['log', 'agent.model_call', 'file.changed'].includes(entry.type)
    bytes += entry.length
  }
  if (reversedClock) warnings.push('记录时间曾回退，时间线按事件顺序对齐。')
  if (!startsQueued) warnings.push('日志可能缺少开头，仅展示已记录的状态。')
  return new PagedReplay({ version: 2, source: 'events.jsonl', run: identity, boundary: file.size, total: entries.size,
    pages, start_ms: startMs, warnings }, ([pos, length]) => file.slice(pos, pos + length).arrayBuffer())
}
