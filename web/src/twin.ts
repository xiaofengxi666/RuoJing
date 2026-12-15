import type { components } from './generated/creator-api'
import type { RecordedPlayEvent } from './types'
import { gameKey } from './parallel-play.ts'
import { MAX_TIMELINE_EVENTS } from './playtest-recorder-utils.ts'

// Matches the five bins sampled by ruojing.twin_search.
const holdBins = [80, 150, 300, 500, 800]
const gapBins = [0, 150, 350, 700, 1200]
const nearest = (value: number, bins: number[]) => bins.reduce((best, item, index) =>
  Math.abs(value - item) < Math.abs(value - bins[best]) ? index : best, 0)

export function histogram(events: RecordedPlayEvent[], viewport: { width?: number; height?: number }) {
  if (!events.length || events.length > MAX_TIMELINE_EVENTS) return
  const actions: Record<string, number> = {}
  const action_holds: Record<string, number[]> = {}
  const holds = [0, 0, 0, 0, 0], gaps = [0, 0, 0, 0, 0]
  let previous = '', repeats = 0, end = 0
  for (const input of [...events].sort((a, b) => a.t - b.t)) {
    if (!Number.isFinite(input.t) || input.t < 0 || !Number.isFinite(input.duration_ms) || input.duration_ms < 0) return
    let action: string
    if (input.kind === 'key' && gameKey.test(input.code)) action = input.code
    else if (input.kind === 'click' && viewport.width && viewport.height) {
      if (![viewport.width, viewport.height, input.x, input.y].every(Number.isFinite) || viewport.width < 1 || viewport.height < 1 ||
        input.x < 0 || input.y < 0 || input.x >= viewport.width || input.y >= viewport.height) return
      const x = Math.min(11, Math.floor(input.x * 12 / viewport.width))
      const y = Math.min(7, Math.floor(input.y * 8 / viewport.height))
      action = 'cell-' + (y * 12 + x)
    } else return
    actions[action] = (actions[action] ?? 0) + 1
    const bin = nearest(input.duration_ms, holdBins)
    const row = action_holds[action] ??= [0, 0, 0, 0, 0]
    row[bin]++
    holds[bin]++
    if (previous) gaps[nearest(Math.max(0, input.t - end), gapBins)]++
    if (previous === action) repeats++
    previous = action
    end = Math.max(end, input.t + input.duration_ms)
  }
  return { actions, holds, gaps, repeats, action_holds }
}

export const profiles = { curious: '画面探索', calibrated: '样本校准', unsteady: '操作不稳' }
export const outcomes = { unknown: '结局未知', won: '本轮胜利', lost: '本轮失败' }
export function twinAction(action: string) {
  if (!action.startsWith('cell-')) return action
  const cell = Number(action.slice(5))
  return '点击 ' + (cell % 12 + 1) + ' 列 ' + (Math.floor(cell / 12) + 1) + ' 行'
}

export function timingSummary(counts: number[], kind: 'holds' | 'gaps' = 'holds') {
  const bins = kind === 'holds' ? holdBins : gapBins
  return counts.flatMap((n, i) => n ? [bins[i] + ' ms × ' + n] : []).join('、')
}

export function timingRows(habits: components['schemas']['Habits'], trials: components['schemas']['Session'][]) {
  const sessions = trials.filter(trial => trial.profile === 'calibrated' && trial.samples === habits.samples)
  return Object.entries(habits.action_holds ?? {}).map(([key, counts]) => {
    const simulated = holdBins.map(ms => sessions.reduce((sum, trial) => sum +
      trial.steps.filter(s => s.action === key && s.hold_ms === ms).length, 0))
    return { key, count: counts.reduce((a, b) => a + b, 0), observed: timingSummary(counts), simulated: timingSummary(simulated) }
  }).sort((a, b) => b.count - a.count)
}

export function twinFindings(items: components['schemas']['Session'][]) {
  if (!items.length) return []
  const reports: string[] = []
  const unchanged = new Map<string, number>()
  const losses = new Map<number, number>()
  let longest = 0, stalled = 0, repeats = 0
  for (const { steps, outcome } of items) {
    let idle = 0
    for (let i = 0; i < steps.length; i++) {
      const step = steps[i]
      idle = step.changed ? 0 : idle + 1
      longest = Math.max(longest, idle)
      if (!step.changed) {
        unchanged.set(step.action, (unchanged.get(step.action) ?? 0) + 1)
        if (i && steps[i - 1].action === step.action) repeats++
      }
    }
    const last = steps.at(-1)
    if (last && outcome === 'lost') losses.set(last.screen, (losses.get(last.screen) ?? 0) + 1)
    if (idle >= 3) stalled++
  }
  const frequent = [...losses].sort((a, b) => b[1] - a[1])[0]
  if (frequent?.[1] >= 2) reports.push(frequent[1] + ' 轮失败停在同类画面，建议检查此处的目标和重试入口。')
  const quiet = [...unchanged].sort((a, b) => b[1] - a[1])[0]
  if (quiet?.[1] >= 2) reports.push(twinAction(quiet[0]) + ' 有 ' + quiet[1] + ' 次未测到视听变化，建议核对按键说明和即时反馈。')
  if (stalled || longest >= 3) reports.push('最长连续 ' + longest + ' 步未测到变化。' + (repeats ? '重复上一步且无变化共 ' + repeats + ' 次。' : ''))
  if (items.length > 1) {
    const recent = items[0].steps.filter(x => x.novel).length
    const previous = items[1].steps.filter(x => x.novel).length
    reports.push('最近两轮发现的新画面由 ' + previous + ' 类变为 ' + recent + ' 类。' +
      (items[0].profile !== items[1].profile ? '两轮策略不同。' : ''))
  }
  return reports
}

export function twinsDraft(items: components['schemas']['Session'][]) {
  return ['请根据这些模拟试玩找出没有反馈的操作，检查目标是否清楚，并用真实输入重新验证。不要据此推算真人留存率。',
    ...twinFindings(items), ...items.map(item => profiles[item.profile] + ' · 种子 ' + item.seed + ' · ' + outcomes[item.outcome] + '\n' +
      item.steps.map((step, i) => (i + 1) + '. ' + twinAction(step.action) + ' ' + step.hold_ms + 'ms' +
        (step.changed ? ' 有视听变化' : ' 未检测到视听变化')).join(' / '))].join('\n')
}
