import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { createMotionProbe } from '../../core/ruojing/modeling/vendor/motion-metrics.mjs'
import { motionReviewer, poseClip, type MotionReport } from '../src/motion-review.ts'
import { rememberTransforms } from '../src/model-transforms.ts'

function rig(geometry: THREE.BufferGeometry = new THREE.PlaneGeometry(1, 1).translate(0, .5, 0)) {
  const count = geometry.attributes.position.count
  const weights = new THREE.Float32BufferAttribute(new Float32Array(4 * count), 4)
  for (let index = 0; index < count; index++) weights.setX(index, 1)
  geometry.setAttribute('skinWeight', weights)
  geometry.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(new Uint16Array(4 * count), 4))
  const mesh = new THREE.SkinnedMesh(geometry), hips = new THREE.Bone(), hand = new THREE.Bone()
  mesh.name = 'Body'; hips.name = 'Hips'; hand.name = 'Hand'
  mesh.add(hips); hips.add(hand); mesh.bind(new THREE.Skeleton([hips, hand]))
  mesh.updateMatrixWorld(true)
  return { mesh, hips, hand, geometry }
}

function checked(report: MotionReport) {
  if (!report.available) assert.fail(report.reason)
  return report
}

test('unique edges, rigid motion and unskinned props share the capture pass without changing its bounds', () => {
  const { mesh, hips } = rig()
  const prop = new THREE.Mesh(new THREE.PlaneGeometry())
  const probe = createMotionProbe([mesh, prop], 2)
  hips.position.set(12, 0, -3); hips.rotation.y = 1.4; mesh.updateMatrixWorld(true)
  const bounds = new THREE.Box3()
  probe.sample(0, 0, point => { bounds.expandByPoint(point); point.multiplyScalar(10) })
  assert.equal(bounds.min.x, -.5); assert.ok(bounds.max.x > 12)
  assert.deepEqual(probe.finishClip(), { available: true, edges: 5, samples: 1, torso_checked: false, peaks: [] })
  hips.position.y = -.1; mesh.updateMatrixWorld(true); probe.sample(0, 0)
  const floor = checked(probe.finishClip()).peaks[0]
  assert.equal(floor.below_floor_pct, 10)
  assert.deepEqual(floor.signals, [{ kind: 'floor', bone: 'Hips' }])
})

test('three independent peaks retain exact clip times, merge coincident signals, and reset between clips', () => {
  const { mesh, hips } = rig(new THREE.PlaneGeometry().translate(0, .5, 0).toNonIndexed())
  const probe = createMotionProbe([mesh], 5)
  for (const [index, scale] of [1, 2, .3, 1].entries()) {
    hips.scale.setScalar(scale); hips.position.y = index === 3 ? -.2 : 0
    mesh.updateMatrixWorld(true); probe.sample(index, index / 12)
  }
  const report = checked(probe.finishClip())
  assert.equal(report.edges, 6)
  assert.deepEqual(report.peaks.map(peak => [peak.signals[0].kind, peak.time_seconds]),
    [['stretch', 1 / 12], ['compression', 2 / 12], ['floor', 3 / 12]])
  hips.scale.setScalar(.25); mesh.updateMatrixWorld(true); probe.sample(0, 0)
  const merged = checked(probe.finishClip()).peaks
  assert.equal(merged.length, 1)
  assert.deepEqual(merged[0].signals.map(signal => signal.kind), ['compression', 'floor'])
})

test('a rigid hand entering a moving torso is flagged without edge stretch; ambiguous rest overlap is skipped', () => {
  const trunk = new THREE.BoxGeometry(.8, .9, .6).translate(0, 1.4, 0)
  const palm = new THREE.BoxGeometry(.1, .1, .1).translate(1, 1.4, 0)
  const foot = new THREE.BoxGeometry(.25, .1, .25).translate(0, .05, 0)
  const { mesh, hand, hips, geometry } = rig(mergeGeometries([trunk, palm, foot]))
  const chest = new THREE.Bone(); chest.name = 'Chest'; hips.add(chest)
  mesh.bind(new THREE.Skeleton([hips, hand, chest]))
  for (let index = 0; index < 48; index++) geometry.attributes.skinIndex.setX(index, index < 24 ? 2 : 1)
  mesh.updateMatrixWorld(true)
  const probe = createMotionProbe([mesh], 2)
  hips.rotation.y = 1.1; hips.position.x = 5; mesh.updateMatrixWorld(true); probe.sample(0, 0)
  hand.position.x = -1; mesh.updateMatrixWorld(true); probe.sample(1, .2)
  const report = checked(probe.finishClip())
  assert.equal(report.torso_checked, true); assert.equal(report.peaks.length, 1)
  assert.equal(report.peaks[0].column, 1); assert.equal(report.peaks[0].p99, 1)
  assert.deepEqual(report.peaks[0].signals, [{ kind: 'torso', bone: 'Hand', inside: 24, tested: 24 }])
  const ambiguous = createMotionProbe([mesh], 1); ambiguous.sample(0, 0)
  assert.equal(checked(ambiguous.finishClip()).torso_checked, false)
})

test('a soft skirt sway is not a defect, but a single wrong-bound vertex is located despite a normal P99', () => {
  const { mesh, hand, geometry } = rig(new THREE.PlaneGeometry(1, 1, 40, 40).translate(0, .5, 0))
  hand.name = 'Skirt'
  const { position, skinIndex, skinWeight } = geometry.attributes
  for (let index = 0; index < position.count; index++) {
    const height = position.getY(index)
    skinIndex.setY(index, 1); skinWeight.setXY(index, height, 1 - height)
  }
  const skirt = createMotionProbe([mesh], 3)
  for (const [index, amount] of [-.12, 0, .12].entries()) {
    hand.position.x = amount; mesh.updateMatrixWorld(true); skirt.sample(index, index / 6)
  }
  assert.deepEqual(checked(skirt.finishClip()).peaks, [])
  hand.position.x = 0; hand.name = 'Hand'; mesh.updateMatrixWorld(true)
  for (let index = 0; index < position.count; index++) skinWeight.setXY(index, 1, 0)
  const wrong = 840
  skinWeight.setXY(wrong, 0, 1)
  const probe = createMotionProbe([mesh], 1)
  hand.position.x = .5; mesh.updateMatrixWorld(true); probe.sample(0, 0)
  const peak = checked(probe.finishClip()).peaks[0]
  assert.equal(peak.p99, 1)
  assert.deepEqual(peak.signals, [{ kind: 'stretch', count: 6, vertex: wrong, mesh: 'Body', bone: 'Hand' }])
})

test('malformed, degenerate and over-budget inputs are unavailable, not clean; capture can still visit vertices', () => {
  const { mesh, geometry, hips } = rig()
  const skipped = createMotionProbe([mesh], 5_000_000)
  let visited = 0
  skipped.sample(0, 0, () => visited++)
  assert.equal(visited, 4); assert.equal(skipped.finishClip().available, false)
  const probe = createMotionProbe([mesh], 1)
  hips.position.x = NaN; mesh.updateMatrixWorld(true); probe.sample(0, 0)
  assert.equal(probe.finishClip().available, false)
  hips.position.x = 0; mesh.updateMatrixWorld(true)
  geometry.attributes.skinIndex.setX(0, 3)
  assert.match(JSON.stringify(createMotionProbe([mesh], 1).finishClip()), /骨骼索引无效/)
  geometry.attributes.skinIndex.setX(0, 0); geometry.attributes.skinWeight.setX(0, 0)
  assert.match(JSON.stringify(createMotionProbe([mesh], 1).finishClip()), /未归一化/)
  geometry.attributes.skinWeight.setX(0, 1); geometry.setIndex([0, 0, 0])
  assert.equal(createMotionProbe([mesh], 1).available, false)
})

test('review isolates the current pose, handles unnamed tracks, and seeking the terminal sample does not wrap', async () => {
  const { mesh, hips } = rig()
  hips.name = ''
  const clip = new THREE.AnimationClip('exaggerated', 1, [new THREE.VectorKeyframeTrack(`${hips.uuid}.scale`, [0, 1], [1, 1, 1, 2, 2, 2])])
  const review = motionReviewer(mesh, rememberTransforms(mesh), [clip])
  hips.scale.setScalar(1.75); hips.position.x = 3; mesh.updateMatrixWorld(true)
  const result = checked(await review(0, new AbortController().signal, () => {}))
  assert.deepEqual(hips.scale.toArray(), [1.75, 1.75, 1.75]); assert.equal(hips.position.x, 3)
  assert.equal(result.peaks[0].time_seconds, 1); assert.equal(result.peaks[0].p99, 2)
  const mixer = new THREE.AnimationMixer(mesh)
  mixer.clipAction(clip).play(); poseClip(mixer, clip, 1); assert.equal(hips.scale.x, 2)
  poseClip(mixer, clip, 0); assert.equal(hips.scale.x, 1)
  const controller = new AbortController()
  await assert.rejects(review(0, controller.signal, () => controller.abort()), { name: 'AbortError' })
})

test('meadow walk filters normal gait and locates an isolated forearm spike at 13/30 seconds', async () => {
  const glb = readFileSync(new URL('../../core/ruojing/game_starters/tpl_00000000ead0/game/assets/hero-rig.glb', import.meta.url))
  const end = 20 + glb.readUInt32LE(12), document = JSON.parse(glb.toString('utf8', 20, end))
  for (const mesh of document.meshes) for (const primitive of mesh.primitives) delete primitive.material
  glb.fill(32, 20, end); glb.write(JSON.stringify(document), 20, end - 20)
  const { scene, animations } = await new GLTFLoader().parseAsync(glb.buffer.slice(glb.byteOffset, glb.byteOffset + glb.byteLength), '')
  const walk = animations.find(clip => clip.name === 'Walk')!
  const stretched = walk.clone()
  const index = stretched.tracks.findIndex(track => track.name === 'ForearmL.scale')
  assert.ok(index >= 0)
  stretched.tracks[index] = new THREE.VectorKeyframeTrack('ForearmL.scale', [1, 10, 13, 16, 25].map(frame => frame / 30),
    [1, 1, 1, 1, 1, 1, 1, 1.8, 1, 1, 1, 1, 1, 1, 1])
  const review = motionReviewer(scene, rememberTransforms(scene), [walk, stretched])
  const signal = new AbortController().signal
  const control = checked(await review(0, signal, () => {}))
  assert.equal(control.torso_checked, true)
  assert.deepEqual(control.peaks, [])
  const result = checked(await review(1, signal, () => {}))
  assert.equal(result.edges, 102479); assert.equal(result.edges, control.edges)
  const peak = result.peaks[0]
  assert.equal(peak.time_seconds, 13 / 30); assert.ok(peak.p99 > 1.7 && peak.stretched > 1900)
  assert.deepEqual(peak.signals, [{ kind: 'stretch', bone: 'ForearmL' }])
})
