import type { CoPlayVariants, PlaytestRegression, RecordedScenario } from './types'
import { actionSelector, displayValue, liveDraft, orderedPaths, slots, type LiveTrace, type Reading } from './parallel-play.ts'
import { formatRecordedEvent } from './playtest-recorder-utils.ts'

export type TargetInfo = { label?: unknown; selector?: unknown; entityType?: unknown; entityId?: unknown }
export type PickedPoint = { lane: number; x: number; y: number; target: string; entity?: string }

function name(value: unknown, max: number) {
  return typeof value === 'string' ? value.replace(/\s+/g, ' ').trim().slice(0, max) : ''
}

export function pickedPoint(lane: number, x: number, y: number, data: TargetInfo): PickedPoint {
  const selector = typeof data.selector === 'string' && actionSelector.test(data.selector) ? data.selector : ''
  const type = name(data.entityType, 120), id = data.entityId
  const entity = type && typeof id === 'number' && Number.isSafeInteger(id) && id > 0 ? type + ' #' + id : undefined
  return { lane, x, y, target: [name(data.label, 60), selector].filter(Boolean).join(' · ') || '画面位置', entity }
}

// A button order can identify a related requirement, even on a different device.
// It never certifies the timing, viewport, seed or actual outcome of that test.
export function relatedRequirements(items: PlaytestRegression['items'], trace: LiveTrace) {
  const matches: string[] = []
  const count = trace.events.length
  if (!count) return matches
  const match = (step: RecordedScenario['steps'][number], index: number) => {
    const event = trace.events[index]
    if (step.hold?.length || step.allow_blocked || step.end_x != null || step.end_y != null) return false
    if (event.kind === 'key') return step.action === 'key' && step.key === event.code
    return event.kind === 'click' && !!event.selector && (step.action === 'click' || step.action === 'touch')
      && step.selector === event.selector && step.selector_index == null && step.button !== 'right'
  }
  for (const { scenario } of items) {
    if (scenario.visual_setup || (scenario.entry && scenario.entry !== 'index.html') || scenario.steps.length < count
      || !scenario.steps.slice(0, count).every(match)) continue
    const { label, expect } = scenario.steps[count - 1]
    if (!expect || (expect.source && expect.source !== 'state') || expect.operator !== 'equals'
      || !['string', 'boolean', 'number'].includes(typeof expect.value)) continue
    const device = scenario.device === 'mobile' ? '手机' : '桌面'
    const actual = displayValue(trace.samples[count]?.fields, expect.path)
    matches.push(`${scenario.name} · ${device} · 第 ${count} 步「${label}」要求 ${expect.path} = ${JSON.stringify(expect.value)}，本次操作后为 ${actual}。`)
  }
  return matches
}

// The paused game may have continued to change since the last input sample.
// Never substitute these readings into an adoption, comparison or experience lock.
export function inspectPoint(point: PickedPoint, paused: Reading[], lanes: LiveTrace[], independent: boolean, field = '') {
  const { lane, x, y, target, entity } = point
  const trace = lanes[lane], step = trace.events.length
  const current = paused[lane].fields
  const previous = trace.samples.at(-2)?.fields
  const recorded = trace.samples.at(-1)?.fields
  const paths = orderedPaths([current, previous ?? current]).filter(path => Object.hasOwn(current, path))
  const path = paths.includes(field) ? field : paths[0]
  const position = `${slots[lane]} 版 · (${x}, ${y}) · ${target}`
  const last = step ? `第 ${step} 步 ${formatRecordedEvent(trace.events[step - 1])}` : '尚未操作'
  const lines: string[] = []
  if (path) {
    const at = displayValue(current, path), after = displayValue(recorded, path)
    if (step) lines.push(`${last}，${path} 操作前后为 ${displayValue(previous, path)} → ${after}。`)
    else lines.push(`${last}，${path} 初始值为 ${after}。`)
    if (at !== after) lines.push(`暂停时 ${path} 为 ${at}，与上次采样不同。请检查计时或自动变化。`)
    if (!independent) {
      const comparison = paused.map(({ fields }, index) => `${slots[index]} = ${displayValue(fields, path)}`)
      lines.push(`暂停时 ${path} · ${comparison.join('，')}。`)
    }
  } else {
    const text = paused[lane].text
    lines.push(last + (text ? '，暂停时页面文字为 ' + JSON.stringify(text.slice(0, 180)) : '，没有可读状态。'))
  }
  if (independent) lines.push('各版操作可能不同，仅展示所选版本。')
  return { position, entity, step, path, paths, lines }
}

export function inspectionDraft(build: CoPlayVariants, traces: LiveTrace[], seed: number, independent: boolean,
  intent: string, detail: ReturnType<typeof inspectPoint>, requirements: string[] = []) {
  const question = intent.trim() || '请解释为什么这里会出现这个结果，指出可以验证的规则和代码位置。'
  const notes = [
    `请用 read_project(world_focus="tuning:${build.parameter.id}") 核对原版参数，区分设计关系、回归要求和实测变化。`,
    '先核对工程与操作，区分实测、规则依据和推测。点选位置只用于定位，不是游戏输入，也不证明因果。',
    '以下是暂停时的游戏数据。' + detail.position + (detail.entity ? ' · 游戏报告对象 ' + detail.entity : ' · 未识别到具体实体'),
    ...detail.lines,
    ...(requirements.length ? ['以下回归要求仅按按键和按钮顺序关联，需按原设备、种子和时间独立复验。', ...requirements] : []),
  ]
  return liveDraft(build, traces, seed, detail.step, '', independent, { question, notes })
}
