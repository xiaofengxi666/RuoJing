import assert from 'node:assert/strict'
import { test } from 'node:test'
import { annotationPrompt, markBadge, markBounds, markCrop, type Mark } from '../src/play-annotation.ts'

const player: Mark = {
  id: 'player', tool: 'pin', points: [{ x: 0.5, y: 0.5 }],
  entity: { type: 'Player', id: 3 }, comment: '  加一个落地动作  ',
}
const goal: Mark = {
  id: 'goal', tool: 'ellipse', points: [{ x: 0.9, y: 0.75 }, { x: 0.7, y: 0.4 }], comment: '终点亮起来',
}

test('annotation thumbnails frame the mark and stay inside wide and tall images', () => {
  const centered = markCrop(player, 800, 600)
  assert.equal(centered.left + centered.size / 2, 400)
  assert.equal(centered.top + centered.size / 2, 300)
  const corner = markCrop({ ...player, points: [{ x: 1, y: 0 }] }, 360, 800)
  assert.equal(corner.left + corner.size, 360)
  assert.equal(corner.top, 0)
  const area = markCrop(goal, 800, 600)
  assert.ok(area.left <= 560 && area.left + area.size >= 720)
  assert.ok(area.top <= 240 && area.top + area.size >= 450)
})

test('per-mark instructions stay with the correct position and entity after renumbering', () => {
  const prompt = annotationPrompt(' ', [goal, player], 'revision', 800, 600)
  assert.doesNotMatch(prompt, /整体要求：/)
  assert.match(prompt, /标记 1（70\.0%，40\.0% 至 90\.0%，75\.0%），批注：终点亮起来/)
  assert.match(prompt, /标记 2（50\.0%，50\.0%），中心命中实体 Player #3，批注：加一个落地动作/)
  const remaining = annotationPrompt('不改布局', [player], 'revision', 800, 600)
  assert.match(remaining, /整体要求：不改布局/)
  assert.match(remaining, /标记 1.*Player #3，批注：加一个落地动作/)
  assert.doesNotMatch(remaining, /终点亮起来|标记 2/)
})

test('global instructions still work for a brush mark without a comment at the screen edge', () => {
  const brush: Mark = { id: 'sky', tool: 'brush', points: [{ x: 0.3, y: 0.1 }, { x: 0, y: 0 }, { x: 0.1, y: 0.2 }], comment: ' ' }
  const bounds = markBounds(brush)
  assert.deepEqual(bounds, { left: 0, top: 0, right: 0.3, bottom: 0.2 })
  const badge = markBadge(bounds, 1280, 720)
  assert.equal(badge.x, badge.radius)
  assert.equal(badge.y, badge.radius)
  const prompt = annotationPrompt('改成夜空', [brush], 'version', 1280, 720)
  assert.match(prompt, /整体要求：改成夜空/)
  assert.doesNotMatch(prompt, /批注：/)
})
