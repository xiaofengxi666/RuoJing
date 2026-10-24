import assert from 'node:assert/strict'
import { test } from 'node:test'
import { previousVisualEvidence, previousVisualFrame, visualIssues, matchingPixelComparison } from '../src/visual-review.ts'
import type { PlaytestEvidence } from '../src/types.ts'

const entry = (id: string, revision: string, seed = 1): PlaytestEvidence => ({
  id, revision, device: 'desktop', name: '开始', ok: true, report_url: '/report', screenshots: [], checks: [], errors: [],
  scenario: { name: '开始', device: 'desktop', steps: [{ action: 'click', label: '开始' }], seed },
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
