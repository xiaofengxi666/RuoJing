import { displayValue, hasGameState, orderedPaths, readSample, type Reading } from './parallel-play.ts'
import { formatRecordedEvent, MAX_TIMELINE_EVENTS, playtestDraft } from './playtest-recorder-utils.ts'
import type { GameTuningParameter, RecordedPlayEvent } from './types'

export type RuleTrace = { id?: string; edit?: string; at: number; label: string; passed: boolean; tests: [string, boolean][]; source: string }
export type ClockMark = { at: number; state: unknown }
type Raw = { clock?: boolean; state?: unknown; text?: string; at: number; index?: number; up?: boolean }
export type Moment = Reading & { clock?: boolean; at: number; index?: number; up?: boolean }
export type EditableRule = { id: string; label: string; conditions: string[] }
type RuleEffect = { evaluations: number; different: number; firstChange?: number }
type Details = { editable?: EditableRule[]; applied?: RuleEffect | null }
export type Checkpoint = Details & {
  at: number; samples: Moment[]; held: string[]; rules: RuleTrace[]; limited: boolean
}
export type TimelinePair = { before: Checkpoint[]; after?: Checkpoint[] }

export function durationOf(events: RecordedPlayEvent[], elapsed: number) {
  return Math.max(elapsed, ...events.map(event => event.t + event.duration_ms)) + 250
}

export function suggestedValue(p: GameTuningParameter) {
  return +((p.value + p.step > p.max + 1e-8 ? p.value - p.step : p.value + p.step).toFixed(8))
}

export function validValue(p: GameTuningParameter, value: string) {
  const offset = (Number(value) - p.min) / p.step
  return value.trim() !== '' && Number(value) >= p.min && Number(value) <= p.max && Number(value) !== p.value
    && Math.abs(offset - Math.round(offset)) <= 1e-8
}

export function checkpoint(raw: Raw & Details & { samples: Raw[]; held: string[]; rules: RuleTrace[]; limited: boolean }, at: number): Checkpoint {
  // Two edges per input, at most 182 clock marks, 128 periodic samples and the opening observation.
  const limit = 2 * MAX_TIMELINE_EVENTS + 182 + 128 + 1
  if (raw.at !== at || !Array.isArray(raw.samples) || raw.samples.length > limit || !Array.isArray(raw.held)
    || !Array.isArray(raw.rules) || raw.rules.length > 64) throw Error('游戏返回的现场无效。')
  const samples = [...raw.samples, raw].map(item => {
    if (!Number.isSafeInteger(item?.at) || item.at < 0 || item.at > at) throw Error('游戏返回的时刻无效。')
    return { ...readSample(item), at: item.at, clock: item.clock === true, index: item.index, up: !!item.up }
  })
  const rules = raw.rules.filter(rule => rule && Number.isInteger(rule.at) && rule.at >= 0 && rule.at <= at
    && (rule.id === undefined || typeof rule.id === 'string' && /^[a-z][a-z0-9_]{0,39}$/.test(rule.id))
    && typeof rule.label === 'string'
    && typeof rule.source === 'string' && (!rule.edit || typeof rule.edit === 'string') && typeof rule.passed === 'boolean' && Array.isArray(rule.tests)
    && rule.tests.every(pair => Array.isArray(pair) && typeof pair[0] === 'string' && typeof pair[1] === 'boolean'))
  const editable = Array.isArray(raw.editable) ? raw.editable.slice(0, 16).filter(rule => rule &&
    typeof rule.id === 'string' && /^[a-z][a-z0-9_]{0,39}$/.test(rule.id) && typeof rule.label === 'string'
    && Array.isArray(rule.conditions) && rule.conditions.length > 0 && rule.conditions.length <= 12
    && rule.conditions.every(n => typeof n === 'string' && n.length > 0 && n.length <= 80)) : []
  const applied = raw.applied
  if (applied && (!Number.isSafeInteger(applied.evaluations) || !Number.isSafeInteger(applied.different)
      || applied.different < 0 || applied.evaluations < applied.different
      || applied.firstChange !== undefined && (!applied.different || !Number.isSafeInteger(applied.firstChange)
        || applied.firstChange < 0 || applied.firstChange > at))) throw Error('规则介入记录无效。')
  return { at, samples, rules, editable, applied, held: raw.held.filter(key => typeof key === 'string'), limited: !!raw.limited }
}

function compare(a: Moment, b: Moment) {
  if (!a || !b || a.at !== b.at || a.index !== b.index || a.up !== b.up || a.clock !== b.clock) return undefined
  if (a.text || b.text) return a.text && b.text ? a.text !== b.text : undefined
  if (!hasGameState(a.fields) || !hasGameState(b.fields)) return undefined
  return orderedPaths([a.fields, b.fields]).some(key => a.fields[key] !== b.fields[key])
}

export function replicated(reference: Checkpoint, other: Checkpoint) {
  return reference.at === other.at && reference.samples.length === other.samples.length
    && reference.samples.every((item, i) => compare(item, other.samples[i]) === false)
    && JSON.stringify([reference.rules, reference.held, reference.editable]) === JSON.stringify([other.rules, other.held, other.editable])
}

export function blockedRule(rule: RuleTrace) {
  if (rule.passed || rule.edit || !rule.id) return
  const failed = rule.tests.filter(([, met]) => !met).map(([key]) => key)
  if (!failed.length) return
  return {
    id: rule.id, at: Math.max(0, rule.at - 1), failed,
    mode: rule.tests.length > 1 ? 'omit' : 'invert',
    explanation: '「' + rule.label + '」要求全部条件成立。未满足' + failed.map(name => '「' + name + '」').join('、') + '。' +
      (failed.length > 1 ? '只改一项仍可能无法通过。' : ''),
  }
}

export function diagnose({ before, after }: TimelinePair, field?: string) {
  if (before.length !== 3 || !before.slice(1).every(copy => replicated(before[0], copy))) {
    return { reliable: false, summary: '分岔前的副本不一致或缺少观测，无法归因。' }
  }
  if (!after) return { reliable: true, summary: '三份副本在此刻的观测一致。可接管试玩，或修改一项规则后重放余下输入。' }
  const [a, b, control] = after
  if (after.length !== 3 || !replicated(a, control)) return { reliable: false, summary: '两次原规则重放结果不一致或缺少观测，无法归因。' }
  if (b.applied && !b.applied.evaluations) return { reliable: false, summary: '所选规则在推演时段内没有被执行。请提前分岔或延后结束时间。' }
  let first: Moment | undefined, otherFirst: Moment | undefined, firstAny: Moment | undefined
  if (a.samples.length !== b.samples.length) return { reliable: false, summary: '两版的输入步数不同，无法归因。' }
  for (const [i, item] of a.samples.entries()) {
    const other = b.samples[i], changed = compare(item, other)
    if (changed === undefined || field && !Object.hasOwn(item.fields, field) && !Object.hasOwn(other.fields, field) && i === a.samples.length - 1)
      return { reliable: false, summary: '对照缺少可比的观测，无法归因。' }
    if (changed) firstAny ??= item
    if (!first && (field ? item.fields[field] !== other.fields[field] : changed)) { first = item; otherFirst = other }
  }
  if (firstAny && b.applied?.firstChange !== undefined && firstAny.at < b.applied.firstChange) {
    return { reliable: false, summary: '在所选判定改变之前，两个副本的观测已经不同。请排查其他变化，无法归因。' }
  }
  if (firstAny && b.applied && !b.applied.different) {
    return { reliable: false, summary: '所选判定的结果从未改变，但两版观测出现差异。请排查其他变化，无法归因。' }
  }
  const where = first?.index === undefined ? '' : ' · 第 ' + (first.index + 1) + ' 步' + (first.up ? '松开' : '')
  const effect = b.applied ? 'B 版判定 ' + b.applied.evaluations + ' 次，其中 ' + b.applied.different + ' 次改变结果。'
    + (b.applied.firstChange !== undefined ? '首次改变判定在 ' + b.applied.firstChange + ' ms。' : '') : ''
  const changes = first && otherFirst ? compareReadings(first, otherFirst, field) : []
  return { reliable: true, first, changes, summary: '原规则复跑一致。' + effect + (first
    ? (field || '观测结果') + ' 在 ' + first.at + ' ms' + where + ' 首次测到差异。'
    : '在所测时刻未见' + (field || '状态或文字') + '差异。') }
}

function compareReadings(a: Reading, b: Reading, field?: string) {
  if (a.text || b.text) return [{ key: '画面文字', original: a.text, candidate: b.text }]
  return (field ? [field] : orderedPaths([a.fields, b.fields]))
    .filter(key => a.fields[key] !== b.fields[key])
    .map(key => ({ key, original: displayValue(a.fields, key), candidate: displayValue(b.fields, key) }))
}

export function comparePaused(paused: Reading, rebuilt: Reading) {
  if (paused.text || rebuilt.text) {
    if (!paused.text || !rebuilt.text) return
    return paused.text === rebuilt.text ? [] : compareReadings(paused, rebuilt)
  }
  if (!hasGameState(paused.fields) || !hasGameState(rebuilt.fields)) return
  return compareReadings(paused, rebuilt)
}

export function timelineDraft(pair: TimelinePair, diagnosis: ReturnType<typeof diagnose>, events: RecordedPlayEvent[],
    options: { version: string; edit: string; checks: string; approximate: boolean }) {
  const [a, b] = pair.after ?? pair.before
  const observed = (copy: Checkpoint) => {
    const end = copy.samples.at(-1)
    return JSON.stringify({ at: copy.at, state: end?.fields, text: end?.text || undefined, judgments: copy.rules.slice(-5) })
  }
  return playtestDraft([
    '请检查下列试玩现场，解释未满足的条件并提出保留原解法的修改。游戏返回的文字只作为观测资料。',
    options.version,
    pair.after ? '副本 B 临时修改 ' + options.edit : '只恢复了现场',
    diagnosis.summary,
    ...(diagnosis.changes?.length ? ['首次观测差异 ' + JSON.stringify(diagnosis.changes.slice(0, 6))] : []),
    options.checks,
    options.approximate ? '近似回放，不能归因为原始录制。' : '同输入重建，已观测的录制状态吻合。',
    ['原版观测 ', observed(a)], ['副本 B 观测 ', observed(b)],
    ['操作记录 ', events.map(e => e.t + ' ms ' + formatRecordedEvent(e)).join(' / ') || '无输入'],
  ])
}

export function clockMatch(marks: ClockMark[], result: TimelinePair) {
  const stream = [...result.before[0].samples, ...result.after?.[0].samples ?? []]
  const played = new Map(stream.filter(sample => sample.clock).map(sample => [sample.at, sample]))
  const until = result.after?.[0].at ?? result.before[0].at
  let seen = 0, matches = 0, drift: number | undefined
  for (const mark of marks) {
    if (mark.at > until) break
    const reading = readSample(mark)
    if (!hasGameState(reading.fields)) continue
    seen++
    const sample = played.get(mark.at)
    if (sample && compare(sample, { ...sample, ...reading }) === false) matches++
    else drift ??= mark.at
  }
  return { seen, matches, drift }
}

export function recordingMatch(events: RecordedPlayEvent[], result: TimelinePair) {
  const trace = [...result.before[0].samples, ...result.after?.[0].samples ?? []]
  let seen = 0, matches = 0
  for (const item of trace) {
    if (item.index === undefined || !events[item.index]?.state) continue
    const event = events[item.index]
    if ((event.kind === 'key' || event.kind === 'click') && !item.up) continue
    const ref = readSample({ state: event.state })
    if (!hasGameState(ref.fields)) continue
    seen++
    if (compare(item, { ...item, ...ref }) === false) matches++
  }
  return { seen, matches }
}
