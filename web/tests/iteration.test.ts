import assert from 'node:assert/strict'
import { test } from 'node:test'
import { briefError, emptyBrief, normalizeBrief } from '../src/iteration.ts'

test('an omitted card stays omitted; incomplete or excessive scopes cannot be submitted', () => {
  assert.equal(normalizeBrief(null), null)
  assert.ok(briefError(emptyBrief()))
  const valid = { ...emptyBrief(), question: '验证选择', features: ['收集资源'], keep_if: '主动重玩', change_if: '不理解目标' }
  assert.equal(briefError(valid), '')
  assert.ok(briefError({ ...valid, features: ['选择一', '选择二', '选择三', '选择四'] }))
  assert.ok(briefError({ ...valid, features: ['资源', ' 资源 '] }))
  assert.ok(briefError({ ...valid, max_tokens: 0 }))
  assert.ok(briefError({ ...valid, max_tokens: 1.5 }))
  assert.equal(briefError({ ...valid, max_tokens: 1 }), '')
  assert.deepEqual(normalizeBrief({ ...valid, features: ['  收集资源  ', ''] })?.features, ['收集资源'])
  assert.throws(() => normalizeBrief(emptyBrief()))
})
