import assert from 'node:assert/strict'
import { test } from 'node:test'
import { artScores, previousVisualEvidence, previousVisualFrame, regressionLabel, visualIssues, matchingPixelComparison, RECHECK_VERDICT_LABEL, unreferencedAssets, drawingFactsSummary, lpipsSummary, formatRange, temporalFlags, temporalStrip } from '../src/visual-review.ts'
import type { PlaytestEvidence } from '../src/types.ts'

const entry = (id: string, revision: string, seed = 1): PlaytestEvidence => ({
  id, revision, device: 'desktop', name: '开始', ok: true, report_url: '/report', screenshots: [], checks: [], errors: [],
  scenario: { name: '开始', device: 'desktop', steps: [{ action: 'click', label: '开始' }], seed },
})

test('art comparison links its advice only to the reviewed in-game frame and aspect', () => {
  const item = { frame: 'turn.png', reason: '轮廓完整', score: 4 }
  const region = { x: .3, y: .4, width: .2, height: .1 }
  const review = {
    observations: '局内', issues: [], limitations: '静帧', frames: [{ file: item.frame, url: '/turn' }],
    art_reference: { titles: ['潮痕防线', '灯港'], sha256: 'board' },
    art_rubric: { composition: item, materials: { ...item, region, score: 2 }, lighting: item, depth: item, finish: item },
    art_gap: { aspect: 'materials' as const, frame: item.frame, contrast: '地面缺少厚度', fix: '加深切面' },
  }
  const scores = artScores(review)
  assert.deepEqual(scores.map(row => row.label), ['构图', '材质', '光影', '空间层次', '视觉完成度'])
  assert.equal(scores.filter(row => row.gap).length, 1)
  assert.equal(scores[1].gap?.fix, '加深切面')
  assert.equal(scores[1].region, region)
  assert.equal(artScores({ ...review, art_reference: undefined })[1].gap, undefined)
  review.art_gap.frame = 'board.jpg'
  assert.equal(artScores(review)[1].gap, undefined)
  assert.deepEqual(artScores({ ...review, frames: [] }), [])
  assert.deepEqual(artScores(), [])
})

test('regression labels use only actual receipts bound to this evidence', () => {
  const receipts = {
    previous: { source: 'previous_task', reason: '' }, current: { source: 'current_task', reason: '' },
    replayed: { source: 'fresh', reason: '工程版本已变' },
  } as const
  assert.equal(regressionLabel(undefined, 'previous'), '')
  assert.equal(regressionLabel(receipts, 'unrelated'), '')
  assert.equal(regressionLabel(receipts, 'previous'), ' · 复用先前任务的记录')
  assert.equal(regressionLabel(receipts, 'current'), ' · 复用本任务的记录')
  assert.equal(regressionLabel(receipts, 'replayed'), ' · 自动重跑（工程版本已变）')
})

test('before/after comparisons require the same scenario, device, seed and a different revision', () => {
  const current = entry('now', 'new')
  const first = entry('first', 'old1'), latest = entry('latest', 'old2')
  latest.scenario!.steps = [{ label: '开始', action: 'click' }]
  assert.equal(previousVisualEvidence(current, [first, latest, entry('wrongSeed', 'old3', 2)]), latest)
  assert.equal(previousVisualEvidence(current, [{ ...latest, device: 'mobile' }]), undefined)
  assert.equal(previousVisualEvidence(current, [entry('sameRevision', 'new')]), undefined)
  assert.equal(previousVisualEvidence({ ...current, scenario: undefined }, [latest]), undefined)
  const preset = entry('preset', 'old')
  preset.scenario!.visual_setup = { scene: 'level_1', state: 'hurt', camera: 'front', time_ms: 300 }
  assert.equal(previousVisualEvidence(current, [preset]), undefined)
  assert.equal(previousVisualEvidence({ ...current, scenario: { ...current.scenario!, visual_setup: preset.scenario!.visual_setup } }, [preset]), preset)
})

test('legacy findings stay visible and modern issue status and location survive rendering normalization', () => {
  const data = entry('now', 'new')
  data.visual_review = { observations: '观察', limitations: '静态截图', issues: ['按钮遮挡', {
    id: 'vi_a', severity: 'minor', owner: 'artist', detail: '配色建议', kind: 'suggestion', status: 'dismissed',
    region: { x: 0, y: 0, width: .2, height: .1 }, resolution: { reason: '与用户要求一致', review_id: 'vr_a' },
  }] }
  const normalized = visualIssues(data)
  assert.equal(normalized[0].severity, 'major')
  assert.equal(normalized[0].detail, '按钮遮挡')
  assert.equal(normalized[1].status, 'dismissed')
  assert.equal(normalized[1].region?.width, .2)
})

test('repeated labels compare the same action checkpoint and ambiguous legacy frames are not paired', () => {
  const previous = entry('old', 'before')
  previous.screenshots = [
    { file: 'one.png', label: '菜单', url: '/one', step_index: 1 },
    { file: 'two.png', label: '菜单', url: '/two', step_index: 4 },
  ]
  assert.equal(previousVisualFrame({ file: 'now.png', label: '菜单', url: '/now', step_index: 4 }, previous)?.file, 'two.png')
  assert.equal(previousVisualFrame({ file: 'now.png', label: '菜单', url: '/now' }, previous), undefined)
})

test('pixel diagnostics only appear alongside the exact compared evidence and image hashes', () => {
  const current = entry('now', 'new'), before = entry('old', 'old')
  const frame = { file: 'new.png', label: '开始', url: '/new', sha256: 'new-hash', step_index: 1 }
  before.screenshots = [{ file: 'old.png', label: '开始', url: '/old', sha256: 'old-hash', step_index: 1 }]
  current.visual_review = { observations: '检查', issues: [], limitations: '像素不代表质量', pixel_comparisons: [{
    available: true, frame: 'new.png', before_evidence_id: 'old', before_revision: 'old', before_frame: 'old.png',
    before_sha256: 'old-hash', current_sha256: 'new-hash', changed_ratio: .01,
    heatmap: { file: 'delta.png', url: '/delta' },
  }] }
  assert.equal(matchingPixelComparison(current, frame, before)?.changed_ratio, .01)
  assert.equal(matchingPixelComparison(current, { ...frame, sha256: 'replaced' }, before), undefined)
  assert.equal(matchingPixelComparison(current, frame, { ...before, id: 'other' }), undefined)
  assert.equal(matchingPixelComparison(current, frame, { ...before, revision: 'another' }), undefined)
})

test('recheck five-state labels and static asset facts format cleanly', () => {
  assert.equal(RECHECK_VERDICT_LABEL.fixed, '已确认修复')
  assert.equal(RECHECK_VERDICT_LABEL.fixed_incidentally, '顺带修复')
  assert.equal(RECHECK_VERDICT_LABEL.failed, '修复后仍存在')
  assert.equal(RECHECK_VERDICT_LABEL.not_attempted, '本轮未处理')
  assert.equal(RECHECK_VERDICT_LABEL.unobserved, '未触达/待复验')
  const facts = {
    engine: 'web', source_files: 2, total_lines: 120,
    images: { total: 3, referenced: 2, unreferenced: ['assets/orphan.png'], unreferenced_count: 1 },
    audio: { total: 1, referenced: 1, unreferenced: [], unreferenced_count: 0 },
    models: { total: 0, referenced: 0, unreferenced: [], unreferenced_count: 0 },
    drawing: { primitive_calls: 6, authored_calls: 4, authored_ratio: 0.4 },
    enums: {},
  }
  const unused = unreferencedAssets(facts)
  assert.equal(unused.length, 1)
  assert.equal(unused[0].kind, '图片')
  assert.deepEqual(unused[0].samples, ['assets/orphan.png'])
  assert.equal(drawingFactsSummary(facts), '绘制调用：自制素材 4 次 / 几何图元 6 次（自制素材占比 40%）')
  assert.equal(drawingFactsSummary(undefined), '')
})

test('LPIPS shows the distance with its setup, or why it is unavailable', () => {
  assert.equal(lpipsSummary(undefined), '')
  assert.match(lpipsSummary({ available: false, reason: '未安装 lpips 包：ModuleNotFoundError' }), /^LPIPS 不可用：未安装 lpips 包/)
  const text = lpipsSummary({ available: true, distance: 0.123456, net: 'alex', device: 'cpu', input_size: [512, 288], version: '0.1.4' })
  assert.match(text, /0.1235/)
  assert.match(text, /512×288/)
  assert.match(text, /不代表好坏/)
})

test('temporal flags are time ordered and the strip prefers the frames the reviewer saw', () => {
  const data = entry('rec', 'new')
  const frames = Array.from({ length: 30 }, (_, index) => ({ file: `rec-${String(index).padStart(3, '0')}.jpg`, url: `/r/${index}`, label: '录制·第1步', elapsed_ms: index * 100, step_index: 0, sha256: 'x' }))
  data.recording = { fps: 10, max_seconds: 20, truncated: false, duration_ms: 2900, frames, steps: [], facts: {
    flicker: [{ start_ms: 1200, end_ms: 1400, frames: ['rec-012.jpg', 'rec-013.jpg', 'rec-014.jpg'] }],
    jumps: [{ start_ms: 300, end_ms: 400, mad: 42.5, frames: ['rec-003.jpg', 'rec-004.jpg'] }],
    unchanged_inputs: [{ start_ms: 2000, end_ms: 2300, label: '按空格', frames: ['rec-020.jpg'] }], limitation: '像素事实' } }
  assert.deepEqual(temporalFlags(data).map(flag => [flag.kind, flag.start_ms]), [['jump', 300], ['flicker', 1200], ['unchanged_input', 2000]])
  assert.match(temporalFlags(data)[0].label, /42.5/)
  const sample = temporalStrip(data)
  assert.equal(sample.length, 12)
  assert.equal(sample[0].file, 'rec-000.jpg')
  assert.equal(sample[11].file, 'rec-029.jpg')
  data.visual_review = { observations: '观察', limitations: '录制', issues: [], temporal: { review_id: 'vr_t', frames: ['rec-004.jpg', 'rec-013.jpg'],
    facts: { frames: 30, duration_ms: 2900, truncated: false, unchanged_inputs: [], flicker: [], jumps: [], raf: {} } } }
  assert.deepEqual(temporalStrip(data).map(frame => frame.file), ['rec-004.jpg', 'rec-013.jpg'])
  assert.equal(formatRange(1200, 1400), '1.20 s–1.40 s')
  assert.equal(formatRange(500, 500), '0.50 s')
  assert.equal(formatRange(null, 10), '')
  assert.deepEqual(temporalFlags(entry('plain', 'new')), [])
})
