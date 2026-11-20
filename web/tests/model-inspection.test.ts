import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as THREE from 'three'
import { ModelViewerSync, adjustmentHistory, playbackTime } from '../src/model-viewer-state.ts'
import { applyProportions, rememberTransforms } from '../src/model-transforms.ts'

test('slow playback, paused seeking, and different clip durations share the same phase', () => {
  const state = { clip: 'walk', playing: true, speed: .5, time: .25, duration: 2, started: 1000 }
  assert.equal(playbackTime(state, 2000), .75)
  assert.equal(playbackTime(state, 2000, 4), 1.5)
  assert.equal(playbackTime({ ...state, playing: false }, 9000), .25)
  assert.equal(playbackTime({ ...state, duration: 0 }, 9000), 0)
})

test('comparison uses common metre bounds and releases unmounted participants', () => {
  const sync = new ModelViewerSync(), events: string[] = []
  const off = sync.subscribe((source, kind) => events.push(source + ':' + kind))
  sync.setSize('head', [.5, .5, .5]); sync.setSize('body', [.7, 1.7, .4])
  assert.deepEqual(sync.size, [.7, 1.7, .5])
  const pose = { position: [1, 2, 3] as [number, number, number], target: [0, 1, 0] as [number, number, number], up: [0, 1, 0] as [number, number, number], zoom: 2 }
  sync.setCamera('body', pose); assert.deepEqual(sync.camera, pose)
  sync.remove('body'); assert.deepEqual(sync.size, [.5, .5, .5])
  off(); sync.setSkeleton('head', true)
  assert.equal(events.at(-1), 'body:bounds')
})

test('proportion drafts preserve the source transforms and apply a measured grounded height', () => {
  const root = new THREE.Group()
  const body = new THREE.Mesh(new THREE.BoxGeometry(.6, 1.4, .3)); body.name = 'Body'; body.position.y = .7
  const head = new THREE.Mesh(new THREE.BoxGeometry(.4, .4, .4)); head.name = 'Head'; head.position.y = 1.6
  root.add(body, head)
  const original = rememberTransforms(root)
  const edit = { part_names: ['Head'], scale: .8, offset: [.05, 0, 0] as [number, number, number], height_m: 2 }
  const bounds = applyProportions(root, original, edit)
  assert.ok(Math.abs(bounds.min.y) < 1e-6)
  assert.ok(Math.abs(bounds.max.y - 2) < 1e-6)
  const first = head.matrixWorld.clone()
  applyProportions(root, original, edit)
  assert.ok(first.equals(head.matrixWorld), 're-rendering must not accumulate transforms')
  const restored = applyProportions(root, original)
  assert.ok(Math.abs(restored.max.y - 1.8) < 1e-6)
  assert.equal(head.scale.x, 1)
})

test('editing after undo discards only the redo branch', () => {
  const next = adjustmentHistory({ values: [1, 2, 3], index: 1 }, 4)
  assert.deepEqual(next, { values: [1, 2, 4], index: 2 })
})

test('tiny positive heights normalize exactly; a flat mesh has no editable height', () => {
  const edit = { part_names: [], scale: 1, offset: [0, 0, 0] as [number, number, number], height_m: 1.85 }
  for (const height of [1e-7, 0]) {
    const root = new THREE.Mesh(new THREE.BoxGeometry(.1, height, .1))
    const bounds = applyProportions(root, rememberTransforms(root), edit)
    assert.ok(Math.abs(bounds.max.y - bounds.min.y - (height ? 1.85 : 0)) < 1e-6)
  }
})
