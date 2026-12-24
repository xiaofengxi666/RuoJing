import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { WorldLink, WorldModel, WorldNode } from '../src/types.ts'
import { initialWorldNode, sourceDraft, type StepSource, worldActionSummary, worldDraft, worldImpact, worldMatches } from '../src/world-model.ts'

const node = (id: string, kind: WorldNode['kind'], name = id): WorldNode => ({ id, kind, name, detail: '', canvas_id: null })
const link = (source: string, target: string, kind: WorldLink['kind'], label = ''): WorldLink =>
  ({ source, target, kind, label, count: 0, samples: [] })
const model: WorldModel = {
  revision: 'a'.repeat(64), canvas_revision: null, routes: [], warnings: [],
  action_stats: { 'key:ArrowDown': { attempt_count: 10, no_op_count: 8, outcome_counts: { win: 1, loss: 1, no_op: 8 } } },
  nodes: [node('key:ArrowDown', 'input'), node('state:phase', 'state', 'phase'), node('lock', 'baseline', '失败路线'), node('rule', 'rule', '进门')],
  links: [link('key:ArrowDown', 'lock', 'requirement', '路线使用'), link('rule', 'key:ArrowDown', 'design'), link('key:ArrowDown', 'rule', 'binding'),
    { ...link('key:ArrowDown', 'state:phase', 'observed'), count: 2, samples: [
      { route: 'pt_one', step: 3, duration_ms: 110, outcome_type: 'loss', before: 'playing', after: 'lost', context: { x: 1 } },
      { route: 'pt_two', step: 5, duration_ms: 110, outcome_type: 'win', before: 'playing', after: 'won', context: { x: 2 } },
    ] },
    link('state:phase', 'lock', 'requirement', 'equals lost')],
  decision: { fork_step: 3, first_difference: 3, original: 'key:ArrowRight', alternate: 'key:ArrowDown',
    outcomes: [{ path: 'phase', original: 'won', alternate: 'lost' }] },
}

test('decision outcome opens first, and world filters match field IDs regardless of case', () => {
  assert.equal(initialWorldNode(model), 'state:phase')
  assert.deepEqual(worldMatches(model.nodes, 'state', ' PHASE '), [model.nodes[1]])
  assert.deepEqual(worldMatches(model.nodes, 'rule', 'phase'), [])
  assert.equal(initialWorldNode({ ...model, nodes: [], links: [], decision: null }), '')
})

test('attempts survive without a change edge and unknown attempts stay separate', () => {
  const stats = { attempt_count: 4, no_op_count: 3, outcome_counts: { unknown: 1, no_op: 3 } }
  const quiet = { ...model, nodes: [model.nodes[3], model.nodes[0]], links: [], decision: null,
    action_stats: { 'key:ArrowDown': stats }, warnings: ['1 次状态观测有裁剪，请核对路径及原始报告。'] }
  assert.equal(initialWorldNode(quiet), 'key:ArrowDown')
  assert.equal(worldActionSummary(stats), '尝试 4 次 · 未见变化 3 次 · 无法判断 1 次')
  const draft = worldDraft(quiet, model.nodes[0], '')
  assert.match(draft, /尝试 4 次.*未见变化 3 次.*无法判断 1 次/)
  assert.match(draft, /状态观测有裁剪/)
  assert.doesNotMatch(draft, /命中率|成功率/)
})

test('impact traversal resists cycles, prioritizes state assertions and never follows incoming links', () => {
  const [path] = worldImpact(model, 'rule')
  assert.deepEqual(path.map(edge => edge.target), ['key:ArrowDown', 'state:phase', 'lock'])
  assert.deepEqual(worldImpact(model, 'lock'), [])
  const chain = Array.from({ length: 5 }, (_, index) => link(`${index}`, `${index + 1}`, 'binding'))
  assert.deepEqual(worldImpact({ ...model, links: [...chain, link('5', 'lock', 'requirement')] }, '0'), [])
})

test('draft names the exact expert lookup and separates measured transitions from regression requirements', () => {
  const text = worldDraft(model, model.nodes[1], '改进失败提示')
  assert.match(text, /^改进失败提示\n.*read_project\(world_focus="state:phase"\)/)
  assert.match(text, /实测：.*pt_one.*第 3 步.*playing.*lost/)
  assert.match(text, /操作前 x=1.*lost.*操作前 x=2.*won/)
  assert.match(text, /尝试 10 次.*进入胜利 1 次.*进入失败 1 次.*未见变化 8 次/)
  assert.match(text, /重点复验：失败路线/)
  assert.match(text, /不证明因果/)
})

test('ordinary play keeps its diagnostic label when a draft leaves the graph', () => {
  const routes: WorldModel['routes'] = [{ id: 'pt_one', source: 'diagnostic', device: 'desktop',
    name: '普通试玩', seed: 1, report_url: '/report' }]
  const text = worldDraft({ ...model, routes }, model.nodes[1], '核对失败条件')
  assert.match(text, /普通试玩 · 仅诊断 · pt_one 报告第 3 步/)
  assert.match(text, /重点复验：失败路线/)
})

test('only the affected rule or field carries a discrepancy into a draft', () => {
  const adjusted = { ...model, rule_differences: [
    { rule: 'scoreRule', field: 'canvasState.stats.score', before: 0, expected: 1, actual: 2, route: 'pt_one', step: 3 },
  ] }
  assert.match(worldDraft(adjusted, node('canvas:scoreRule', 'rule'), ''), /预期 1，实测 2（pt_one 第 3 步）/)
  assert.doesNotMatch(worldDraft(adjusted, model.nodes[1], ''), /预期 1，实测 2/)
})

test('source draft carries evidence and exact positions without copying script text or presenting a verdict', () => {
  const traced: StepSource = {
    revision: model.revision, route_id: 'pt_source', step: 2, field: 'score', action: '按键 Space',
    duration_ms: 140, device: 'desktop', seed: 0, before: 0, after: 1, idle: 0, before_frame: null, after_frame: null,
    status: 'matched', shared: 3, matched: 1, candidates: [{ path: 'main.js', line: 12, column: 7,
      symbol: 'earn', text: 'PRIVATE_SOURCE_TEXT', calls: 1, idle_calls: 1, references: [], displays_output: false, input_event: 'keydown',
      write_site: { path: 'main.js', line: 16, column: 2, text: 'PRIVATE_SOURCE_TEXT' } }],
  }
  const draft = sourceDraft(traced, '核对得分')
  assert.ok(draft.startsWith('核对得分'))
  assert.ok(draft.includes(model.revision) && draft.includes('read_project(world_focus="state:score")'))
  assert.match(draft, /pt_source.*"step":2.*"seed":0.*"after":1.*"idle":0.*"line":12,"column":7/)
  assert.match(draft, /goto_references/)
  const dsl = sourceDraft({ ...traced, dsl: true, candidates: [{ ...traced.candidates[0],
    path: 'export/web/src/main.js', author: { path: 'main.rj', line: 6, column: 4 } }] }, '')
  assert.match(dsl, /main.rj.*"line":6/)
  assert.doesNotMatch(dsl, /goto_references|PRIVATE_SOURCE_TEXT/)
  assert.match(draft, /"input_event":"keydown"/)
  assert.match(draft, /都会执行的绘制代码/)
  assert.doesNotMatch(draft, /未看到同名写入/)
  assert.match(sourceDraft({ ...traced, candidates: [], status: 'no_match' }, ''), /生成新状态的返回值/)
  assert.doesNotMatch(sourceDraft({ ...traced, candidates: [], status: 'also_idle' }, ''), /未看到/)
  assert.match(draft, /"write_line":16/)
  assert.doesNotMatch(draft, /PRIVATE_SOURCE_TEXT/)
  assert.match(draft, /不计入验收/)
  const automatic = sourceDraft({ ...traced, candidates: [], status: 'also_idle', idle: 1 }, '')
  assert.match(automatic, /等待也得到相同结果/)
  assert.doesNotMatch(automatic, /goto_references/)
})
