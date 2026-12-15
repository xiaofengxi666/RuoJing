import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { approvedReplay, demoBaseline, demoTiming, displayValue, explainField, firstDifference, fusionChanges, fusionDraft, fusionWarnings, liveDraft, nextInput, nextSetting,
  orderedPaths, readSample, seedNumber, takeDemo, validSetting, type LiveTrace } from '../src/parallel-play.ts'
import type { CoPlayVariants, FusionResult, FusionTrial, GameTuningParameter } from '../src/types.ts'
import { inspectPoint, inspectionDraft, pickedPoint, relatedRequirements } from '../src/parallel-inspection.ts'
import { isChatDraft } from '../src/drafts.ts'

const energy = { id: 'energy', name: '充能', value: 2, min: 1, max: 5, step: 1, unit: '点' }
const target = { id: 'target', name: '目标', value: 6, min: 4, max: 10, step: 1, unit: '' }
const build: CoPlayVariants = { revision: 'original', guard_count: 0, parameter: energy,
  versions: [2, 1, 3].map(value => ({ value, url: 'http://preview/p/private-' + value })) }
const start = nextInput([], { kind: 'click', selector: '#start' })
const light = nextInput([start], { kind: 'key', code: 'Space', duration_ms: 300 })
const trace = (points: number): LiveTrace => ({
  events: [start, light], samples: [
    readSample({ state: { phase: 'menu', score: 0 } }),
    readSample({ state: { phase: 'playing', score: 0 } }),
    readSample({ state: { phase: 'playing', score: points } }),
  ],
})

test('preview path sampling matches scalar limits and excludes volatile event history and unsupported keys', () => {
  const data = readSample({ state: {
    phase: 'menu', hp: false, time: 32, event_seq: 88, events: [1], 'fake.path': 1, nan: NaN,
    long: 'a'.repeat(121), entities: [{ hp: 0, body: { y: 1, more: { x: 10 } } }], score: Infinity,
  }, text: 'ignored' })
  assert.deepEqual({ ...data.fields }, { phase: 'menu', hp: false, 'entities.0.hp': 0, 'entities.0.body.y': 1 })
  assert.equal(data.text, '')
  assert.equal(Object.keys(readSample({ state: { levels: Array(68).fill(1) } }).fields).length, 48)
  assert.equal(readSample({ text: '  ' + 'x'.repeat(820) }).text.length, 600)
  assert.equal(displayValue({}, 'constructor'), '未观测')
  assert.equal(displayValue(data.fields, 'hp'), 'false')
  assert.deepEqual(orderedPaths([{ x: 1, score: 3, phase: 'playing' }, { phase: 'won', score: 5 }]), ['phase', 'score', 'x'])
})

test('first divergence includes step zero, requires comparable observations and identical actions up to the decision', () => {
  const left = trace(2), right = trace(3)
  assert.equal(firstDifference(left, right), 2)
  assert.equal(firstDifference(left, trace(2)), null)
  right.events[1] = { ...light, code: 'KeyD' }
  assert.equal(firstDifference(left, right), undefined)
  right.samples[0] = readSample({ state: { phase: 'menu', score: false } })
  assert.equal(firstDifference(left, right), 0)
  left.samples[0] = readSample({ text: '开局' })
  assert.equal(firstDifference(left, right), undefined)
  right.samples[0] = readSample({ text: '准备' })
  assert.equal(firstDifference(left, right), 0)
  left.samples[0] = readSample({})
  assert.equal(firstDifference(left, right), undefined)
  assert.equal(firstDifference(trace(2), { ...trace(2), samples: trace(2).samples.slice(0, 2) }), undefined)
})

test('a demonstration carries the selected input prefix, seed zero and viewport, never a grant URL or computed outcome', () => {
  const take = takeDemo(build, 0, trace(3), 2, 1)
  assert.deepEqual(take, { demo: { events: [start], seed: 0, width: 800, height: 640 }, edit: { id: 'energy', value: 3 } })
  assert.equal(takeDemo(build, 0, trace(3), 0, 1), null)
  assert.equal(takeDemo(build, 0, trace(3), 2, 0), null)
  assert.equal(takeDemo(build, 0, trace(3), 2, 3), null)
  assert.deepEqual(demoTiming([start, light]), { ms: 700, steps: 2, canFuse: true })
  assert.equal(light.t, 200)
  const draft = liveDraft(build, [trace(2), trace(1), trace(3)], 0, 2, '保留路线')
  assert.match(draft, /保留路线[\s\S]*种子 0[\s\S]*score=3/)
  assert.doesNotMatch(draft, /private-|http:/)
})

test('fusion timing includes compressed waits, key and click limits, and the per-step allowance', () => {
  assert.deepEqual(demoTiming([{ kind: 'click', selector: '#start' }]), { ms: 300, steps: 1, canFuse: true })
  assert.deepEqual(demoTiming([start, { ...light, t: 380 }]), { ms: 700, steps: 2, canFuse: true })
  assert.deepEqual(demoTiming([start, { ...light, t: 381 }]), { ms: 1131, steps: 3, canFuse: true })
  assert.deepEqual(demoTiming([{ ...start, duration_ms: 3000 }, { ...light, t: 8000, duration_ms: 4000 }]),
    { ms: 4950, steps: 3, canFuse: true })
  const full = Array.from({ length: 40 }, (_, i) => ({ ...light, t: 450 * i, duration_ms: 350 }))
  assert.deepEqual(demoTiming(full), { ms: 20000, steps: 40, canFuse: true })
  assert.equal(demoTiming([...full, start]).canFuse, false)
  assert.equal(demoTiming(full.map(step => ({ ...step, duration_ms: 351 }))).canFuse, false)
  assert.equal(demoTiming([]).canFuse, false)
})

test('independent drafts preserve each route and its own final reading', () => {
  const long = trace(3)
  const short = { events: [start], samples: long.samples.slice(0, 2) }
  const draft = liveDraft(build, [short, long, trace(5)], 0, 1, '', true)
  assert.match(draft, /分开试玩/)
  assert.match(draft, /A · 2 · 点击 #start · .*score=0/)
  assert.match(draft, /C · 3 · 点击 #start → 按键 Space.*score=5/)
})

test('pause picks are context only, keep step readings intact, and identify later changes', () => {
  const lanes = [trace(2), trace(1), trace(3)]
  const snapshot = [2, 2, 4].map(score => readSample({ state: { phase: 'playing', score } }))
  const point = pickedPoint(2, 37, 98, { label: '  星灯\n按钮 ', selector: '#light', entityType: 'star', entityId: 2 })
  const result = inspectPoint(point, snapshot, lanes, false, 'score')
  assert.equal(result.position, 'C 版 · (37, 98) · 星灯 按钮 · #light')
  assert.equal(result.entity, 'star #2')
  assert.equal(result.step, 2)
  assert.match(result.lines.join(' '), /0 → 3.*暂停时 score 为 4.*A = 2，B = 2，C = 4/)
  const prompt = inspectionDraft(build, lanes, 0, false, '为何变化？', result)
  assert.match(prompt, /为何变化？[\s\S]*游戏报告对象 star #2[\s\S]*种子 0[\s\S]*score=3/)
  assert.doesNotMatch(prompt, /点击 #light|private-|http:/)
  assert.deepEqual(takeDemo(build, 0, lanes[2], 2, 2)?.demo.events, [start, light])
  assert.equal(lanes[2].samples[2].fields.score, 3)
})

test('missing entity or state stays unknown, and independent pauses do not claim a matched comparison', () => {
  const point = pickedPoint(0, 0, 1, { selector: 'canvas div', entityType: 'role', entityId: -1 })
  assert.equal(point.target, '画面位置')
  assert.equal(point.entity, undefined)
  const initial = readSample({ text: '选择关卡' })
  const atStart = inspectPoint(point, [initial], [{ events: [], samples: [initial] }], false)
  assert.equal(atStart.step, 0)
  assert.match(atStart.lines[0], /尚未操作.*选择关卡/)
  const paused = inspectPoint(point, [trace(1).samples[2]], [trace(1)], true, 'unknown')
  assert.equal(paused.path, 'score')
  assert.match(paused.lines.join(' '), /0 → 1.*仅展示所选版本/)
  assert.doesNotMatch(paused.lines.join(' '), /A =/)
})

test('a paused trace links only named actions in the same order and never issues a regression verdict', () => {
  const route = trace(0)
  const input = { action: 'click', label: '开始', selector: '#start' }
  const expect = { source: 'state', path: 'score', operator: 'equals', value: 2 }
  const last = { action: 'key', key: 'Space', label: '触发充能', expect }
  const scenario = { name: '充能路线', device: 'desktop', steps: [input, last] }
  const entry = { id: 'id', revision: 1, scenario }
  const [line] = relatedRequirements([entry], route)
  assert.match(line, /充能路线 · 桌面 · 第 2 步.*score = 2，本次操作后为 0/)
  assert.doesNotMatch(line, /通过|冲突|未通过/)
  const other = [
    { ...scenario, steps: [input, { ...last, key: 'Enter' }] },
    { ...scenario, steps: [{ ...input, selector: '#restart' }, last] },
    { ...scenario, steps: [{ ...input, selector_index: 0 }, last] },
    { ...scenario, steps: [input, { ...last, hold: ['KeyD'] }] },
    { ...scenario, steps: [input, { ...last, expect: { ...expect, source: 'event' } }] },
    { ...scenario, steps: [input, { ...last, expect: { ...expect, operator: 'less_than' } }] },
    { ...scenario, entry: 'bonus.html' },
  ]
  assert.deepEqual(relatedRequirements(other.map(item => ({ ...entry, scenario: item })), route), [])
  const phone = { ...scenario, device: 'mobile', steps: [{ ...input, action: 'touch', expect }] }
  const firstOnly = { events: [start], samples: route.samples.slice(0, 2) }
  assert.match(relatedRequirements([{ ...entry, scenario: phone }], firstOnly)[0], /手机/)
  assert.deepEqual(relatedRequirements([{ ...entry, scenario: phone }],
    { ...firstOnly, events: [{ ...start, selector: '' }] }), [])
})

test('long paused demonstrations fit the composer and keep the question, each version, readings and caveats', () => {
  const events = Array.from({ length: 40 }, (_, i) => ({ ...start, selector: '#' + 'x'.repeat(55) + i, t: i * 200 }))
  const lanes = [1, 2, 3].map(score => ({
    events, samples: Array.from({ length: 41 }, () => readSample({ state: { score, phase: 'lost' } })),
  }))
  const paused = lanes.map(lane => lane.samples[40])
  const detail = inspectPoint(pickedPoint(1, 30, 80, {}), paused, lanes, false, 'score')
  const question = '如何保持挑战？' + '🧩'.repeat(245)
  const checks = Array.from({ length: 6 }, (_, i) => `要求${i}` + '🍓'.repeat(400) + ` · 步骤${i}`)
  const draft = inspectionDraft(build, lanes, 0, false, question, detail, checks)
  assert.ok(isChatDraft({ prompt: draft, attachments: [] }))
  const goal = '完整'.repeat(250)
  const shared = liveDraft(build, lanes, 0, 40, goal, true)
  assert.ok(shared.includes(goal) && isChatDraft({ prompt: shared, attachments: [] }))
  assert.ok(draft.startsWith(question))
  assert.match(draft, /〔省略〕/)
  assert.doesNotMatch(draft, /[\ud800-\udfff]/u)
  assert.match(draft, /要求0.*步骤0[\s\S]*要求5.*步骤5/)
  assert.match(draft, /工程 original.*种子 0[\s\S]*A · 2 .*score=1[\s\S]*B · 1 .*score=2[\s\S]*C · 3 .*score=3[\s\S]*交付验收/)
  assert.equal(lanes[1].events.length, 40)
  assert.equal(lanes[1].events.at(-1)?.selector, '#' + 'x'.repeat(55) + '39')
})

test('field comparison separates a combined change from a single change and refuses incomplete evidence', () => {
  const trials = (['A','B','C','D'] as const).map((slot, i): FusionTrial => ({
    slot, states: [{ flag: i === 1 ? false : 0 }, { phase: 'playing', score: 0 }, { phase: i === 1 ? 'won' : 'lost', score: i === 3 ? 1 : 0 }],
    frames: {}, id: 'pt_' + slot, report_url: '/', comparable: true, first_difference: i ? 2 : null, problem: null,
  }))
  const read = (path: string, step: number) => explainField(trials, path, step, '错放上限', '入罐目标')
  assert.equal(read('flag', 0)?.first, 0)
  assert.equal(read('phase', 1)?.first, 2)
  assert.match(read('phase', 2)!.text, /错放上限.*失败.*通关.*入罐目标.*回到失败/)
  assert.match(read('score', 2)!.text, /两项一起改.*1/)
  assert.equal(read('constructor', 1), null)
  assert.equal(read('phase', 0), null)
  trials[0].comparable = false
  assert.equal(read('phase', 2), null)
})

test('the bound glider proof identifies the impossible pair independently from the two feasible changes', () => {
  const raw = JSON.parse(readFileSync(new URL('../../core/ruojing/tuning_guides/tpl_000000001003.json', import.meta.url), 'utf8'))
  const parameters: GameTuningParameter[] = raw.parameters
  const guide = { axes: parameters.map(item => item.id), choices: raw.choices, presets: raw.presets,
    routes: raw.rows.map((row: { actions: string[] } | null) => row?.actions ?? []) }
  const tuning = { parameters: [...parameters].reverse(), guide, current_revision: 'test', can_undo: false }
  const edits = { left: { id: 'route_length', value: 4 }, right: { id: 'lift_goal', value: 6 } }
  const lines = fusionWarnings(tuning, edits)
  assert.equal(lines.length, 1)
  assert.match(lines[0], /D 版已证无解.*4 点气流.*6 点/)
  assert.deepEqual(fusionWarnings({ ...tuning, guide: null }, edits), [])
  assert.deepEqual(fusionWarnings(tuning, { ...edits, right: { ...edits.right, value: 3 } }), [])
})

test('default comparison settings honor bounds, signed fractional grids and the zero seed', () => {
  const parameter: GameTuningParameter = { ...energy, value: 0.3, min: -0.2, max: 0.3, step: 0.1 }
  assert.equal(nextSetting(parameter, 1), 0.2)
  assert.equal(nextSetting({ ...parameter, value: -0.2 }, -1), -0.1)
  for (const raw of ['', '1', '0.3', '0.25', 'NaN']) assert.equal(validSetting(parameter, raw), false)
  for (const raw of ['-0.1', '0', '0.2']) assert.equal(validSetting(parameter, raw), true)
  assert.equal(seedNumber('0'), 0)
  assert.equal(seedNumber('4294967295'), 4294967295)
  for (const raw of ['', '4294967296', '42.0', '-1']) assert.equal(seedNumber(raw), null)
})

test('locks use the selected revision and exact scalar, with no game-supplied state in the replay', () => {
  const demo = { width: 800, height: 500, seed: 0, events: [{ ...start, state: { phase: 'won' } }, light] }
  const lock = { revision: 'adopted', fields: { flag: false, lives: 0 }, demo }
  const payload = demoBaseline(lock, 'flag', '  保留失败  ')!
  assert.equal(payload.name, '保留失败')
  assert.equal(payload.expected_revision, 'adopted')
  assert.equal(payload.expect?.value, false)
  assert.equal(payload.seed, 0)
  assert.deepEqual(payload.events, [start, light])
  assert.equal(demoBaseline(lock, 'lives', '')?.expect?.value, 0)
  assert.equal(demoBaseline(lock, 'unknown', ''), null)
  assert.equal(demoBaseline({ ...lock, demo: { ...demo, events: [] } }, 'flag', ''), null)
})

test('only the chosen candidate with a complete, current review submits its independent replay ID', () => {
  const trial = (slot: FusionTrial['slot']): FusionTrial => ({
    slot, states: [{ score: 0 }, { score: slot === 'D' ? 3 : 2 }], frames: {}, id: 'pt_' + slot,
    report_url: '/', comparable: true, first_difference: slot === 'A' ? null : 1, problem: null,
  })
  const trials = (['A','B','C','D'] as const).map(trial)
  const review = { slot: 'D' as const, passed: true, replay_id: 'pt_review',
    checks: ['A', 'D', '胜局'].map(name => ({ name, device: 'desktop' as const, report_url: '/', problem: null })) }
  const result: FusionResult = { request: { expected_revision: 'original', route_id: 'pt_source',
    left: { id: 'energy', value: 3 }, right: { id: 'target', value: 5 } },
    device: 'desktop', source_name: '现场示范', seed: 0, actions: ['充能'], trials, guard_count: 1, review }
  assert.equal(approvedReplay(result, trials[3], 'original'), 'pt_review')
  for (const item of trials.slice(0,3)) assert.equal(approvedReplay(result, item, 'original'), null)
  assert.equal(approvedReplay(result, trials[3], 'stale'), null)
  assert.equal(approvedReplay({ ...result, guard_count: 2 }, trials[3], 'original'), null)
  assert.equal(approvedReplay({ ...result, review: null }, trials[3], 'original'), null)
  assert.equal(approvedReplay({ ...result, review: { ...review, passed: false } }, trials[3], 'original'), null)
  assert.deepEqual(fusionChanges(result.request, 'D', [energy, target]), ['充能 2 → 3点', '目标 6 → 5'])
  assert.match(fusionDraft(result, 1, [energy,target]), /pt_A[\s\S]*pt_D[\s\S]*胜局/)
  assert.match(fusionDraft(result, 1, [energy,target], 'score'), /复查第 1 步的 score.*两项一起改/)
  const long = fusionDraft({ ...result, actions: Array(40).fill('x'.repeat(218)) }, 1, [energy, target], 'score')
  assert.ok(isChatDraft({ prompt: long, attachments: [] }))
  assert.match(long, /省略[\s\S]*pt_A .*score=2[\s\S]*pt_B .*score=2[\s\S]*pt_C .*score=2[\s\S]*pt_D .*score=3[\s\S]*胜局[\s\S]*体验锁/)
})
