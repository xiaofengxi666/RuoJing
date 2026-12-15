import assert from 'node:assert/strict'
import { test } from 'node:test'
import { lessonLines, mixedExample, toggleLessonGene } from '../src/lesson-plan.ts'

test('lesson genes modify one lesson while inheriting its declared family', () => {
  const sequence = '第一关滑行，第二关等待且有两条路线，第三关翻灯＋斜向共振；基础操作。'
  const rows = lessonLines(sequence, 'trail')
  assert.deepEqual(rows.map(row => row.family), ['ice', 'ice', 'lights', 'lights'])
  const next = toggleLessonGene(rows, 1, '时间回溯')
  assert.equal(next, '滑行\n等待且有两条路线 + 时间回溯\n翻灯 + 斜向共振\n基础操作')
  assert.deepEqual(lessonLines(toggleLessonGene(lessonLines(next, 'trail'), 1, '时间回溯'), 'trail'), rows)
  assert.deepEqual(lessonLines('滑行 + 换轨成本\n入门', 'trail').map(r => r.family), ['ice', 'ice'])
})

test('a six-lesson example crosses four game families', () => {
  const plan = lessonLines(mixedExample, 'trail')
  assert.deepEqual(plan.map(r => r.family), ['ice', 'ice', 'trail', 'lights', 'pulse', 'pulse'])
  assert.deepEqual(plan[1].extras, ['时间回溯'])
  assert.deepEqual(plan[5].extras, ['换轨成本'])
  assert.equal(lessonLines('', 'pulse').length, 0)
})
