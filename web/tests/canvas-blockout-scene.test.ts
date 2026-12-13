import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  sceneFromBlender, getSlot, replaceSlot, clearSlot, sceneProgress,
  slotSize, slotCenter, slotFloor, matchAssets, fitTransform,
} from '../src/canvas-blockout-scene.ts'
import type { BlenderObject, BlockoutSlot, CatalogAsset } from '../src/canvas-blockout-scene.ts'

const objects: BlenderObject[] = [
  { name: 'chair.01', world_bounding_box: [[0, 0, 0], [0.5, 0.9, 0.5]] },
  { name: 'table', world_bounding_box: [[2, 0, 0], [3.4, 0.75, 0.8]] },
]
const catalog: CatalogAsset[] = [
  { id: 'chair-wood', name: '木椅', tags: ['chair', 'seat', '椅子'], category: 'furniture', anchor: 'floor', bbox_size: [0.44, 0.92, 0.44], footprint: [0.44, 0.44], model: 'models/chair-wood.glb', thumb: 'thumbs/chair-wood.webp' },
  { id: 'table-dining', name: '餐桌', tags: ['table', 'desk', '桌子'], category: 'furniture', anchor: 'floor', bbox_size: [1.4, 0.77, 0.8], footprint: [1.4, 0.8], model: 'models/table-dining.glb', thumb: 'thumbs/table-dining.webp' },
  { id: 'streetlamp', name: '路灯', tags: ['lamp', 'light', '路灯'], category: 'prop', anchor: 'floor', bbox_size: [0.83, 3.2, 0.26], footprint: [0.83, 0.26], model: 'models/streetlamp.glb', thumb: 'thumbs/streetlamp.webp' },
]

test('sceneFromBlender derives tags from object names before the dot', () => {
  const scene = sceneFromBlender('客厅', objects)
  assert.equal(scene.slots.length, 2)
  assert.equal(scene.slots[0].tag, 'chair')
  assert.equal(scene.slots[1].tag, 'table')
  assert.match(scene.slots[0].id, /^slot_[a-f0-9]+$/)
  assert.deepEqual(scene.slots[0].bbox, [[0, 0, 0], [0.5, 0.9, 0.5]])
})

test('slot geometry helpers', () => {
  const scene = sceneFromBlender('x', objects)
  assert.deepEqual(slotSize(scene.slots[0]), [0.5, 0.9, 0.5])
  assert.deepEqual(slotCenter(scene.slots[0]), [0.25, 0.45, 0.25])
  assert.equal(slotFloor(scene.slots[0]), 0)
})

test('replace / clear are immutable and tracked by progress', () => {
  const scene = sceneFromBlender('x', objects)
  assert.deepEqual(sceneProgress(scene), { replaced: 0, total: 2 })
  const id = scene.slots[0].id
  const after = replaceSlot(scene, id, 'chair-wood')
  assert.equal(getSlot(scene, id)?.replacedWith, undefined, 'original untouched')
  assert.equal(getSlot(after, id)?.replacedWith, 'chair-wood')
  assert.deepEqual(sceneProgress(after), { replaced: 1, total: 2 })
  const cleared = clearSlot(after, id)
  assert.equal(getSlot(cleared, id)?.replacedWith, undefined)
})

test('matchAssets ranks the right tag first for a chair slot', () => {
  const scene = sceneFromBlender('x', objects)
  const ranked = matchAssets(scene.slots[0], catalog)
  assert.equal(ranked[0].asset.id, 'chair-wood')
  assert.ok(ranked[0].score > ranked[1].score)
  assert.ok(ranked[0].reasons.includes('标签命中'))
})

test('matchAssets ranks the table for a wide low slot', () => {
  const scene = sceneFromBlender('x', objects)
  const ranked = matchAssets(scene.slots[1], catalog)
  assert.equal(ranked[0].asset.id, 'table-dining')
})

test('a tall thin slot with no tag still prefers a shape-matching asset', () => {
  const slot: BlockoutSlot = { id: 's', label: 'pole', tag: '', bbox: [[0, 0, 0], [0.3, 3, 0.3]], anchor: 'floor', rotationY: 0 }
  const ranked = matchAssets(slot, catalog)
  assert.equal(ranked[0].asset.id, 'streetlamp', 'tall thin shape wins without tag help')
})

test('fitTransform scales uniformly within the slot and lands on the floor', () => {
  const slot: BlockoutSlot = { id: 's', label: 'c', tag: 'chair', bbox: [[0, 0, 0], [1, 2, 1]], anchor: 'floor', rotationY: 0 }
  const t = fitTransform(slot, [0.5, 0.5, 0.5]) // cube; tightest dim gives scale 2
  assert.equal(t.scale, 2)
  // scaled height 0.5*2 = 1, floor at y=0, so centre y = 0.5
  assert.deepEqual(t.position, [0.5, 0.5, 0.5])
})

test('fitTransform never exceeds the slot on any axis', () => {
  const slot: BlockoutSlot = { id: 's', label: 'c', tag: 'x', bbox: [[0, 0, 0], [1, 3, 0.5]], anchor: 'floor', rotationY: 0 }
  const t = fitTransform(slot, [2, 2, 2])
  const size = slotSize(slot)
  for (let i = 0; i < 3; i++) assert.ok(2 * t.scale <= size[i] + 1e-9, `axis ${i} fits`)
})

test('ceiling anchor hangs the asset from the top of the slot', () => {
  const slot: BlockoutSlot = { id: 's', label: 'lamp', tag: 'lamp', bbox: [[0, 0, 0], [1, 2, 1]], anchor: 'ceiling', rotationY: 0 }
  const t = fitTransform(slot, [1, 1, 1]) // scale 1, height 1, top at y=2 → centre 1.5
  assert.equal(t.position[1], 1.5)
})

test('replaceSlot records the Blender-fitted asset and a later pick drops the stale one', () => {
  const scene = sceneFromBlender('x', objects)
  const id = scene.slots[0].id
  const fitted = replaceSlot(scene, id, 'chair-wood', 'ast_1')
  assert.equal(getSlot(fitted, id)?.fittedAssetId, 'ast_1')
  const repicked = replaceSlot(fitted, id, 'bench-park')
  assert.equal(getSlot(repicked, id)?.replacedWith, 'bench-park')
  assert.equal(getSlot(repicked, id)?.fittedAssetId, undefined, 'old fitted GLB no longer matches the pick')
})

test('clearSlot removes both the pick and the fitted asset', () => {
  const base = sceneFromBlender('x', objects), id = base.slots[0].id
  const scene = replaceSlot(base, id, 'chair-wood', 'ast_1')
  const slot = getSlot(clearSlot(scene, id), id)!
  assert.ok(!('replacedWith' in slot) && !('fittedAssetId' in slot))
})

test('legacy slot survives reorder and rename by explicit Blender ID, with a stale fit removed on resize', () => {
  const base = sceneFromBlender('x', objects)
  Object.assign(base.slots[0], { id: 'slot-0', check_id: 'reach_chair', replacedWith: 'chair-wood', fittedAssetId: 'ast_1' })
  const renamed = { ...objects[0], ruojing_slot_id: 'slot-0', ruojing_label: '书椅', ruojing_role: 'goal' as const }
  const changed = sceneFromBlender('y', [objects[1], renamed], base)
  assert.deepEqual(changed.slots.map(s => s.id), [base.slots[1].id, 'slot-0'])
  assert.equal(changed.slots[1].fittedAssetId, 'ast_1')
  const resized = sceneFromBlender('z', [{ ...renamed, world_bounding_box: [[0,0,0],[2,2,2]] }], changed).slots[0]
  assert.deepEqual([resized.check_id, resized.replacedWith, resized.fittedAssetId, resized.role], ['reach_chair','chair-wood',undefined,'goal'])
  assert.throws(() => sceneFromBlender('z', [renamed, renamed]), /重复/)
})
