import test from 'node:test'
import assert from 'node:assert/strict'
import { expectedState, nearbyValue, replayInput, tuningDraft } from '../src/tuning-impact.ts'
import { isChatDraft } from '../src/drafts.ts'
import type { TuningImpact } from '../src/types.ts'

const parameter = { id: 'gravity', name: '重力', min: 0.1, max: 1, step: 0.1, value: 0.2, unit: 'm/s²' }
const report: TuningImpact = {
  revision: 'a'.repeat(64), canvas_revision: null, snapshot: 'b'.repeat(64), parameter, proposed: 0.3,
  warnings: ['未完成'], baseline_count: 1, design: [], reads: [],
  checks: [{ baseline_id: 'a', revision: 2, name: '首跳', device: 'mobile', step: 1, field: 'player.y',
    input_label: '按键 Space', duration_ms: 300, seed: 0,
    operator: 'less_than', value: 0, label: '空格', threshold_changed: false }],
  decisions: [{ id: 'one', text: '作者决定原文不写入草稿', revision: 1 }],
}

test('the suggestion stays within range on either end of a decimal scale', () => {
  assert.equal(nearbyValue(parameter), '0.3')
  assert.equal(nearbyValue({ ...parameter, value: 1 }), '0.9')
  assert.equal(expectedState(report.checks[0]), 'player.y < 0')
  assert.equal(replayInput(report.checks[0]), '按键 Space 300 ms')
  assert.equal(expectedState({ ...report.checks[0], value: false, operator: 'equals' }), 'player.y = false')
})

test('editable review carries only the versioned change and creator intent', () => {
  const draft = tuningDraft(report, '维持首跳')
  assert.match(draft.text, /维持首跳/)
  assert.doesNotMatch(draft.text, /作者决定|未完成/)
  const stored = { prompt: draft.text, attachments: [], tuningReview: draft.tuning_review }
  assert.ok(isChatDraft(stored))
  assert.equal(stored.tuningReview?.expected_canvas_revision, null)
  assert.equal(stored.tuningReview?.value, 0.3)
  assert.ok(!isChatDraft({ ...stored, feedbackId: 'another' }))
  for (const patch of [{ expected_revision: '' }, { snapshot: 'bad' }, { expected_canvas_revision: undefined },
    { parameter: 'bad/name' }, { value: Infinity }]) {
    assert.ok(!isChatDraft({ ...stored, tuningReview: { ...stored.tuningReview, ...patch } }))
  }
})
