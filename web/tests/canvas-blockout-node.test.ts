import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNode, diffData, markAllSynced, nodeSummary, pendingChanges, emptyDoc, NODE_TYPES } from '../src/canvas.ts'
import { replaceSlot, sceneFromBlender } from '../src/canvas-blockout-scene.ts'
import type { CanvasNode } from '../src/types.ts'

const scene = sceneFromBlender('客厅', [{ name: 'chair.01', world_bounding_box: [[0, 0, 0], [0.5, 0.9, 0.5]] }])
const slotId = scene.slots[0].id

test('blockout is a canvas node type with empty defaults', () => {
  assert.ok(NODE_TYPES.includes('blockout'))
  const node = createNode('blockout', 0, 0)
  assert.equal(node.name, '白膜场景')
  assert.deepEqual(node.data, { prompt: '', scene: null, library: '/asset-library/catalog.json', selected_slot: null })
})

test('nodeSummary tells the AI which boxes were replaced', () => {
  const node = createNode('blockout', 0, 0, '客厅', { prompt: '一间客厅', scene: replaceSlot(scene, slotId, 'chair-wood'), library: '/asset-library/catalog.json', selected_slot: null })
  const text = nodeSummary(node)
  assert.match(text, /白膜场景/)
  assert.match(text, /chair\.01→chair-wood/)
  assert.ok(text.includes(slotId))
})

test('replacing a box is a pending change, selecting one is not', () => {
  const base = createNode('blockout', 0, 0, '客厅', { prompt: '客厅', scene, library: '/asset-library/catalog.json', selected_slot: null })
  const [synced] = markAllSynced([base]) as Extract<CanvasNode, { type: 'blockout' }>[]
  const selected = { ...synced, data: { ...synced.data, selected_slot: slotId } }
  assert.equal(pendingChanges({ ...emptyDoc(), nodes: [selected] }).length, 0, 'selection is editor state only')
  const replaced = { ...synced, data: { ...synced.data, scene: replaceSlot(scene, slotId, 'chair-wood') } }
  const diffs = diffData(synced.synced!, replaced.data)
  assert.equal(diffs.length, 1)
  assert.equal(diffs[0].kind === 'text' && diffs[0].to, '1 个灰盒 · 已替换 1')
})

test('a blockout node has a finite layout height, so viewport maths never turns NaN', async () => {
  const { estimateHeight } = await import('../src/canvas.ts')
  const height = estimateHeight(createNode('blockout', 0, 0))
  assert.ok(Number.isFinite(height) && height > 100)
})
