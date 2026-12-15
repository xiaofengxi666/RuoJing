import assert from 'node:assert/strict'
import { test } from 'node:test'
import { exportRecipe, matchingIdea, readRecipe, type Recipe } from '../src/mechanic-recipe.ts'

const project = 'a'.repeat(64)
const hash = 'b'.repeat(64)
const genes = [{ id: 'delay', families: ['ice', 'trail'] }, { id: 'shield', families: ['pulse'] }]
const defaults: Recipe = { expected_revision: project, mode: 'compose', genes: ['delay'], family: 'ice', intent: '',
  seed: 4294967295, limit: 10, period: 2, delay: 2, seconds: 30 }

test('recipes can be reused without project revision, game URL or solutions', () => {
  for (const input of [defaults, { ...defaults, mode: 'invent' as const, genes: [], intent: '单键，差一步成功' },
    { ...defaults, mode: 'teach' as const, genes: [], intent: '冰面滑行\n必须等待 + 时间回溯' }]) {
    const withExtra = { ...input, url: 'http://example.invalid/', solution: 'UW' }
    const text = exportRecipe(withExtra, hash)
    assert(!text.includes(project) && !text.includes('expected_revision') && !text.includes('example.invalid') && !text.includes('UW'))
    const data = readRecipe(text, input.mode === 'teach', genes)
    const { expected_revision, ...rest } = input
    assert.deepEqual(data.recipe, rest)
    assert.equal(data.gameplay_revision, hash)
    assert.throws(() => readRecipe(text, input.mode !== 'teach', genes), /导入/)
  }
})

test('re-solving picks the matching candidate if the list order changes', () => {
  const results = [project, hash].map(gameplay_revision => ({ gameplay_revision }))
  assert.equal(matchingIdea(results, hash), 1)
  assert.equal(matchingIdea(results.reverse(), hash), 0)
  assert.equal(matchingIdea(results, 'c'.repeat(64)), -1)
  assert.equal(matchingIdea(results), -1)
})

test('reject invalid files and out-of-range controls before editing the draft', () => {
  const doc = JSON.parse(exportRecipe(defaults, hash))
  for (const patch of [{ genes: ['shield'] }, { genes: ['bogus'] }, { genes: ['delay','delay'] }, { genes: null },
    { delay: false }, { seed: 4294967296 }, { period: '2' }, { limit: 3 }, { seconds: 121 }, { intent: 'hidden' },
    { expected_revision: project }, { mode: 'teach', intent: 'ice' }, { mode: 'invent', intent: '', genes: [] }]) {
    assert.throws(() => readRecipe(JSON.stringify({ ...doc, recipe: { ...doc.recipe, ...patch } }), false, genes))
  }
  for (const invalid of ['null', '[]', '{', '字'.repeat(5500), JSON.stringify({ ...doc, format: 'v0' }),
    JSON.stringify({ ...doc, gameplay_revision: 'abc' }), JSON.stringify({ ...doc, url: 'ignored' })]) {
    assert.throws(() => readRecipe(invalid, false, genes))
  }
})
