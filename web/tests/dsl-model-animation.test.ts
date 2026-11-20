import test from 'node:test'
import assert from 'node:assert/strict'
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { RJ3D } from '../../dsl/src/gen/rjcore.ts'

function animatedGLB() {
  const chunks: Buffer[] = [], views: object[] = [], accessors: object[] = []
  function accessor(values: number[], type: string, width: number, componentType = 5126) {
    const data = Buffer.alloc(values.length * (componentType === 5126 ? 4 : 2))
    values.forEach((v, i) => componentType === 5126 ? data.writeFloatLE(v, i * 4) : data.writeUInt16LE(v, i * 2))
    const offset = chunks.reduce((n, b) => n + b.length, 0)
    chunks.push(data, Buffer.alloc((4 - data.length % 4) % 4))
    views.push({ buffer: 0, byteOffset: offset, byteLength: data.length })
    accessors.push({ bufferView: views.length - 1, componentType, count: values.length / width, type,
      ...(type === 'SCALAR' ? { min: [0], max: [1] } : type === 'VEC3' ? { min: [-.2, 0, 0], max: [.2, 1.7, 0] } : {}) })
    return accessors.length - 1
  }
  const position = accessor([-.2, 0, 0, .2, 0, 0, 0, 1.7, 0], 'VEC3', 3)
  const joints = accessor(new Array(12).fill(0), 'VEC4', 4, 5123)
  const weights = accessor([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], 'VEC4', 4)
  const times = accessor([0, 1], 'SCALAR', 1)
  const rotation = accessor([0, 0, 0, 1, 0, Math.SQRT1_2, 0, Math.SQRT1_2], 'VEC4', 4)
  const doc = { asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0, 1] }],
    nodes: [{ name: 'hips' }, { name: 'body', mesh: 0, skin: 0 }], skins: [{ joints: [0] }],
    meshes: [{ primitives: [{ attributes: { POSITION: position, JOINTS_0: joints, WEIGHTS_0: weights } }] }],
    animations: ['idle', 'walk'].map(name => ({ name, samplers: [{ input: times, output: rotation }], channels: [{ sampler: 0, target: { node: 0, path: 'rotation' } }] })),
    buffers: [{ byteLength: chunks.reduce((n, b) => n + b.length, 0) }], bufferViews: views, accessors }
  let json = Buffer.from(JSON.stringify(doc))
  json = Buffer.concat([json, Buffer.alloc((4 - json.length % 4) % 4, 32)])
  const binary = Buffer.concat(chunks), header = Buffer.alloc(20), binHeader = Buffer.alloc(8)
  header.write('glTF'); header.writeUInt32LE(2, 4); header.writeUInt32LE(28 + json.length + binary.length, 8)
  header.writeUInt32LE(json.length, 12); header.writeUInt32LE(0x4e4f534a, 16)
  binHeader.writeUInt32LE(binary.length); binHeader.writeUInt32LE(0x004e4942, 4)
  const file = Buffer.concat([header, json, binHeader, binary])
  return file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength)
}

const runtime = await import('data:text/javascript,' + encodeURIComponent(RJ3D))
async function entity() {
  const gltf = await new GLTFLoader().parseAsync(animatedGLB(), '')
  const root = new THREE.Group()
  root.add(gltf.scene)
  root.userData.rjModel = { mixer: new THREE.AnimationMixer(gltf.scene), clips: gltf.animations, applied: null, action: null,
    loopRepeat: THREE.LoopRepeat, loopOnce: THREE.LoopOnce }
  return { obj: root, dead: false, gltf, modelRequest: undefined as unknown }
}

test('named model animation advances a real GLB skeleton after asynchronous load', async () => {
  const E = { dead: false, obj: null as unknown, modelRequest: undefined as unknown }
  runtime.modelAnim.play(E, 'walk', true, 1)
  assert.equal(runtime.modelAnim.on(E, 'walk'), false)
  runtime.stepModel(E, .25)
  const loaded = await entity()
  E.obj = loaded.obj
  runtime.stepModel(E, .5)
  const hips = loaded.gltf.scene.getObjectByName('hips')!
  assert.ok(hips.quaternion.y > .3, 'actual skeletal rotation must change')
  assert.equal(runtime.modelAnim.on(E, 'walk'), true)
  const before = hips.quaternion.y
  runtime.modelAnim.play(E, 'walk', true, 1)
  runtime.stepModel(E, .1)
  assert.ok(hips.quaternion.y > before, 'repeating the request must continue from the current time')
  runtime.modelAnim.stop(E)
  assert.equal(runtime.modelAnim.on(E, 'walk'), false)
  assert.ok(Math.abs(hips.quaternion.y) < 1e-6, 'stop releases the animation binding')
  runtime.disposeModel(E)
})

test('loop, speed and one-shot completion are independent for each model instance', async () => {
  const first = await entity(), second = await entity()
  runtime.modelAnim.play(first, 'idle', false, 2)
  runtime.modelAnim.play(second, 'walk', true, .5)
  runtime.stepModel(first, .6); runtime.stepModel(second, .6)
  assert.equal(runtime.modelAnim.on(first, 'idle'), false)
  assert.equal(runtime.modelAnim.on(second, 'walk'), true)
  assert.ok(first.gltf.scene.getObjectByName('hips')!.quaternion.y > second.gltf.scene.getObjectByName('hips')!.quaternion.y)
  runtime.modelAnim.stop(second)
  runtime.modelAnim.play(second, 'walk', true, Number.NaN)
  assert.equal(second.modelRequest, null)
  first.dead = true
  assert.equal(runtime.modelAnim.on(first, 'idle'), false)
  runtime.disposeModel(first); runtime.disposeModel(second)
})

test('destroying an animated entity disposes the mixer and geometry', async () => {
  const E = await entity()
  let disposed = false
  E.gltf.scene.traverse(object => {
    if (object instanceof THREE.Mesh) object.geometry.addEventListener('dispose', () => { disposed = true })
  })
  runtime.modelAnim.play(E, 'walk'); runtime.stepModel(E, .2)
  runtime.disposeModel(E)
  assert.equal(disposed, true)
  assert.equal(E.obj.userData.rjDisposed, true)
  assert.equal(E.modelRequest, null)
})
