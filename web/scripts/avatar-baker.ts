/** Offline sampler. Uses the same three-vrm retargeting and correction code as the viewer. */
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils, type VRM } from '@pixiv/three-vrm'
import { motionLoader, resetAvatarPose, retargetMotion } from '../src/avatar-motion'
import { adjustMotion, footContacts, type MotionAdjustment } from '../src/avatar-retarget'

function readGlb(bytes: Uint8Array) {
  const data = Buffer.from(bytes)
  if (data.toString('ascii', 0, 4) !== 'glTF' || data.readUInt32LE(4) !== 2 || data.readUInt32LE(8) !== data.length) throw Error('需要完整的 GLB / VRM 文件')
  let doc: any, binary = Buffer.alloc(0)
  for (let at = 12; at + 8 <= data.length;) {
    const length = data.readUInt32LE(at), kind = data.readUInt32LE(at + 4)
    if (at + 8 + length > data.length) throw Error('模型数据未完整保存')
    const chunk = data.subarray(at + 8, at + 8 + length)
    if (kind === 0x4e4f534a) doc = JSON.parse(chunk.toString('utf8'))
    else if (kind === 0x004e4942) binary = chunk
    at += 8 + length
  }
  if (!doc || doc.buffers?.some((buffer: any) => buffer.uri)) throw Error('动作烘焙需要内嵌数据的独立文件')
  return { doc, binary }
}

function writeGlb(doc: any, binary: Uint8Array) {
  const json = Buffer.from(JSON.stringify(doc)), jsonLength = (json.length + 3) & ~3, binLength = (binary.length + 3) & ~3
  const result = Buffer.alloc(12 + 8 + jsonLength + 8 + binLength)
  result.write('glTF'); result.writeUInt32LE(2, 4); result.writeUInt32LE(result.length, 8)
  result.writeUInt32LE(jsonLength, 12); result.writeUInt32LE(0x4e4f534a, 16)
  result.fill(32, 20, 20 + jsonLength); json.copy(result, 20)
  result.writeUInt32LE(binLength, 20 + jsonLength); result.writeUInt32LE(0x004e4942, 24 + jsonLength)
  Buffer.from(binary).copy(result, 28 + jsonLength)
  return result
}

// Pose calculation needs actual geometry/morphs, but no browser image decoder or renderer.
function withoutImages(doc: any) {
  const model = structuredClone(doc)
  delete model.images; delete model.textures; delete model.animations
  delete model.extensions?.VRMC_vrm?.meta?.thumbnailImage
  function removeTextures(value: any) {
    if (!value || typeof value !== 'object') return
    for (const key of Object.keys(value)) {
      if (/texture/i.test(key)) delete value[key]
      else removeTextures(value[key])
    }
  }
  removeTextures(model.materials)
  removeTextures(model.extensions?.VRMC_vrm?.expressions)
  return model
}

async function main() {
  const input = JSON.parse(await readFile(process.argv[2], 'utf8'))
  const { doc, binary } = readGlb(await readFile(input.model))
  const extension = doc.extensions?.VRMC_vrm
  if (extension?.specVersion !== '1.0') throw Error('烘焙需要 VRM 1.0 人形角色')
  const fps = input.fps ?? 30, index = input.clip_index ?? 0, options: MotionAdjustment = input.adjustment
  const bytes = writeGlb(withoutImages(doc), binary)
  const gltf = await new GLTFLoader().register(parser => new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false }))
    .parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '')
  const vrm = gltf.userData.vrm as VRM
  if (!vrm) throw Error('模型没有可用于烘焙的人形骨架')
  const motionBytes = await readFile(input.motion)
  const motion = await motionLoader().parseAsync(motionBytes.buffer.slice(motionBytes.byteOffset, motionBytes.byteOffset + motionBytes.byteLength), '')
  const converted = retargetMotion(motion, vrm, { id: 'offline', name: path.basename(input.motion) })[index]
  if (!converted) throw Error('所选动作不存在')
  const duration = converted.clip.duration
  if (!(duration > 0 && duration <= 120 && fps >= 12 && fps <= 60)) throw Error('当前烘焙支持 12–60 fps、最长 120 秒的动作')
  const nodes: THREE.Object3D[] = await gltf.parser.getDependencies('node')
  const humanNodes = new Set<number>(Object.values(extension.humanoid.humanBones).map((bone: any) => bone.node))
  const springNodes = new Set<number>((doc.extensions?.VRMC_springBone?.springs ?? []).flatMap((spring: any) => spring.joints.map((joint: any) => joint.node)))
  const selectedNodes = [...new Set([...humanNodes, ...(input.bake_physics ? springNodes : [])])]
  const missingNames = selectedNodes.filter(i => !doc.nodes[i].name)
  if (missingNames.length) throw Error('请先为角色骨骼命名，再导出 VRM')
  resetAvatarPose(vrm, true); vrm.scene.updateMatrixWorld(true)
  const original = motion.userData.vrmAnimations[index]
  const records = selectedNodes.map(i => ({ index: i, name: doc.nodes[i].name, human: humanNodes.has(i), spring: springNodes.has(i),
    interpolation: !options.plantFeet && Object.entries(extension.humanoid.humanBones).some(([name, bone]: [string, any]) =>
      bone.node === i && original.humanoidTracks.rotation.get(name)?.getInterpolation() === THREE.InterpolateDiscrete) ? 'STEP' : 'LINEAR',
    rest: nodes[i].matrixWorld.toArray(), matrices: [] as number[][], rotations: [] as number[], translations: [] as number[] }))
  const morphs = doc.nodes.flatMap((node: any, nodeIndex: number) => {
    if (node.mesh == null) return []
    const targets = doc.meshes[node.mesh].extras?.targetNames ?? []
    if (!targets.length) return []
    const meshes: THREE.Mesh[] = []
    nodes[nodeIndex].traverse((object: THREE.Object3D) => { const mesh = object as THREE.Mesh; if (mesh.morphTargetInfluences) meshes.push(mesh) })
    return meshes.length ? [{ node: nodeIndex, name: node.name, mesh_name: doc.meshes[node.mesh].name, targets, meshes, values: [] as number[] }] : []
  })
  const expressionRecords = Object.entries(extension.expressions ?? {}).flatMap(([group, entries]: [string, any]) =>
    Object.keys(entries).map(name => ({ name, group, values: [] as number[],
      interpolation: converted.clip.tracks.find(track => track.name === vrm.expressionManager?.getExpressionTrackName(name))?.getInterpolation() === THREE.InterpolateDiscrete ? 'STEP' : 'LINEAR' })))
  const gaze: number[] = [], plan = options.plantFeet ? footContacts(vrm, converted.clip) : undefined
  resetAvatarPose(vrm, true)
  const mixer = new THREE.AnimationMixer(vrm.scene), action = mixer.clipAction(converted.clip).setLoop(THREE.LoopOnce, 1)
  action.clampWhenFinished = true; action.play()
  // Preserve authored key boundaries as fractional Blender frames as well as the chosen frame grid.
  const authored = [...new Set(converted.clip.tracks.flatMap(track => Array.from(track.times)))]
  // Float32 keys and the frame grid can differ by nanoseconds. Snap the grid to the
  // authored boundary so Blender does not merge two opposite sides of a STEP key.
  const grid = Array.from({ length: Math.ceil(duration * fps) }, (_, i) => authored.find(t => Math.abs(t - i / fps) < 1e-6) ?? i / fps)
  const beforeSteps = converted.clip.tracks.filter(track => track.getInterpolation() === THREE.InterpolateDiscrete)
    .flatMap(track => Array.from(track.times).slice(1).map((t, i) => t - Math.min(.0005, (t - track.times[i]) / 2)))
  const times = [...new Set([0, duration, ...grid, ...authored, ...beforeSteps])].filter(t => t >= 0 && t <= duration).sort((a, b) => a - b)
  if (times.length > 16000) throw Error('动作的独立关键时间超过 16000 个，请先降采样后再保存')
  let previous = 0, clampedSamples = 0, maxIkError = 0
  const landmarks = Object.fromEntries(['leftFoot', 'rightFoot', 'hips'].map(name => [name, [] as number[][]]))
  const proxy = vrm.scene.children.find(object => object.type === 'VRMLookAtQuaternionProxy')
  function sample(time: number, delta: number, record: boolean) {
    mixer.setTime(time)
    const corrected = adjustMotion(vrm, options, time, plan)
    vrm.update(input.bake_physics ? delta : 0); vrm.scene.updateMatrixWorld(true)
    if (record) {
      if (corrected.clamped) clampedSamples++
      maxIkError = Math.max(maxIkError, corrected.error)
      for (const item of records) {
        const node = nodes[item.index]
        item.matrices.push(node.matrixWorld.toArray()); item.rotations.push(...node.quaternion.toArray()); item.translations.push(...node.position.toArray())
      }
      for (const item of morphs) item.values.push(...item.meshes[0].morphTargetInfluences!)
      for (const item of expressionRecords) item.values.push(vrm.expressionManager?.getValue(item.name) ?? 0)
      if (proxy) gaze.push(...proxy.quaternion.toArray())
      for (const name of Object.keys(landmarks)) {
        const node = vrm.humanoid.getRawBoneNode(name as 'hips' | 'leftFoot' | 'rightFoot')
        if (node) landmarks[name].push(node.getWorldPosition(new THREE.Vector3()).toArray())
      }
    }
    corrected.restore()
  }
  for (const time of times) {
    // Fixed substeps keep spring baking independent of the chosen export frame rate.
    while (input.bake_physics && time - previous > 1 / 60 + 1e-8) { previous += 1 / 60; sample(previous, 1 / 60, false) }
    sample(time, time - previous, true); previous = time
  }
  mixer.stopAllAction(); mixer.uncacheRoot(vrm.scene)
  const chunks: Buffer[] = [binary], views = doc.bufferViews ??= [], accessors = doc.accessors ??= []
  let length = binary.length
  function packed(values: number[], size: number, type: string) {
    const padding = Buffer.alloc((-length) & 3); chunks.push(padding); length += padding.length
    const data = Buffer.alloc(values.length * 4); values.forEach((v, i) => data.writeFloatLE(v, i * 4))
    const view = views.length; views.push({ buffer: 0, byteOffset: length, byteLength: data.length }); length += data.length; chunks.push(data)
    const accessor: any = { bufferView: view, componentType: 5126, count: values.length / size, type }
    if (type === 'SCALAR') {
      let minimum = Infinity, maximum = -Infinity
      for (const value of values) { minimum = Math.min(minimum, value); maximum = Math.max(maximum, value) }
      accessor.min = [minimum]; accessor.max = [maximum]
    }
    accessors.push(accessor); return accessors.length - 1
  }
  const timeAccessor = packed(times, 1, 'SCALAR'), samplers: any[] = [], channels: any[] = []
  function track(node: number, target: string, values: number[], size: number, type: string, interpolation = 'LINEAR') {
    samplers.push({ input: timeAccessor, output: packed(values, size, type), interpolation })
    channels.push({ sampler: samplers.length - 1, target: { node, path: target } })
  }
  // VRM keeps live spring physics. Fixed accessory curves are delivered in Blender/GLB/FBX.
  for (const item of records.filter(item => item.human)) {
    track(item.index, 'rotation', item.rotations, 4, 'VEC4', item.interpolation)
    if (item.index === extension.humanoid.humanBones.hips.node) track(item.index, 'translation', item.translations, 3, 'VEC3')
  }
  for (const item of morphs) track(item.node, 'weights', item.values, 1, 'SCALAR')
  const controls: any[] = []
  function control(name: string, extras: any) {
    const existing = doc.nodes.findIndex((node: any) => node.name === name && Object.keys(extras).every(key => node.extras?.[key] === extras[key]))
    if (existing >= 0) return existing
    const node = doc.nodes.length
    doc.nodes.push({ name, extras }); doc.scenes[doc.scene ?? 0].nodes.push(node); return node
  }
  for (const item of expressionRecords) {
    const name = `RJ_Expression_${item.name}`
    const node = control(name, { ruojing_vrma_expression: item.name, ruojing_vrma_expression_group: item.group })
    track(node, 'translation', item.values.flatMap(value => [value, 0, 0]), 3, 'VEC3', item.interpolation)
    controls.push({ name, kind: 'expression', expression: item.name, group: item.group, values: item.values, interpolation: item.interpolation })
  }
  if (gaze.length && motion.userData.vrmAnimations[index].lookAtTrack) {
    const name = 'RJ_LookAt', node = control(name, { ruojing_vrma_look_at: true })
    track(node, 'rotation', gaze, 4, 'VEC4'); controls.push({ name, kind: 'lookAt', values: gaze })
  }
  const name = input.action_name
  if ((doc.animations ?? []).some((clip: any) => clip.name === name)) throw Error('该动作名称已存在，请为新版本填写不同的动作名')
  ;(doc.animations ??= []).push({ name, channels, samplers, extras: { ruojing_motion_bake: { fps, source_clip: index, adjustment: options } } })
  doc.buffers = [{ byteLength: length }]
  const output = input.output
  await mkdir(output, { recursive: true })
  await writeFile(path.join(output, 'preview.vrm'), writeGlb(doc, Buffer.concat(chunks)))
  const report = { schema: 1, action_name: name, fps, duration, times, nodes: records,
    morphs: morphs.map(({ meshes, ...item }: any) => item), controls, humanoid: Object.fromEntries(Object.entries(extension.humanoid.humanBones).map(([key, value]: [string, any]) => [key, doc.nodes[value.node].name])),
    adjustment: options, physics_baked: !!input.bake_physics, landmarks,
    quality: { contact_intervals: plan?.contacts.length ?? 0, clamped_samples: clampedSamples, max_ik_error_m: maxIkError, missing_bindings: converted.missing,
      scope: '真实人形/形态键/视线采样；脚底锁定是两骨 IK 校正，仍需检查穿插与接触。' } }
  await writeFile(path.join(output, 'samples.json'), JSON.stringify(report))
  VRMUtils.deepDispose(vrm.scene); VRMUtils.deepDispose(motion.scene)
  console.log('__RJMOTION__' + JSON.stringify({ action_name: name, duration, frames: times.length, quality: report.quality }))
}
main().catch(error => { console.error(error instanceof Error ? error.message : String(error)); process.exitCode = 1 })
