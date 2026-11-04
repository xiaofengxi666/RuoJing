import * as THREE from 'three'
import type { VRM, VRMHumanBoneName } from '@pixiv/three-vrm'

export type MotionAdjustment = { inPlace: boolean; heading?: number; hipsOffset?: number; plantFeet?: boolean }
type Contact = { side: 'left' | 'right'; start: number; end: number; anchor: THREE.Vector3; hips: THREE.Vector3 }
export type FootPlan = { contacts: Contact[]; duration: number; sampleRate: number }
const plans = new WeakMap<THREE.AnimationClip, WeakMap<VRM, FootPlan>>()
const up = new THREE.Vector3(0, 1, 0)

/** Deterministic contact intervals: seeking and an offline bake use the same anchors. */
export function footContacts(vrm: VRM, clip: THREE.AnimationClip): FootPlan {
  let byAvatar = plans.get(clip)
  if (!byAvatar) { byAvatar = new WeakMap(); plans.set(clip, byAvatar) }
  const cached = byAvatar.get(vrm)
  if (cached) return cached
  const contacts: Contact[] = [], count = Math.max(2, Math.min(1800, Math.ceil(clip.duration * 30)))
  const sampleRate = count / clip.duration
  const plan: FootPlan = { contacts, duration: clip.duration, sampleRate }
  byAvatar.set(vrm, plan)
  const humanoid = vrm.humanoid, pose = humanoid.getNormalizedPose(), rawPose = humanoid.getRawPose()
  const mixer = new THREE.AnimationMixer(vrm.scene)
  humanoid.resetNormalizedPose()
  const action = mixer.clipAction(clip).setLoop(THREE.LoopOnce, 1)
  action.clampWhenFinished = true; action.play()
  const positions: Record<'left' | 'right', { foot: THREE.Vector3; hips: THREE.Vector3 }[]> = { left: [], right: [] }
  try {
    for (let i = 0; i <= count; i++) {
      mixer.setTime(i / sampleRate); vrm.scene.updateMatrixWorld(true)
      const inverse = vrm.scene.matrixWorld.clone().invert()
      const hips = humanoid.getNormalizedBoneNode('hips')!.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse)
      for (const side of ['left', 'right'] as const) {
        const foot = humanoid.getNormalizedBoneNode(`${side}Foot`)
        if (foot) positions[side].push({ foot: foot.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse), hips: hips.clone() })
      }
    }
  } finally {
    mixer.stopAllAction(); mixer.uncacheRoot(vrm.scene)
    humanoid.setNormalizedPose(pose); humanoid.setRawPose(rawPose); vrm.scene.updateMatrixWorld(true)
  }
  const height = Math.max(.2, humanoid.normalizedRestPose.hips?.position?.[1] ?? 1)
  for (const side of ['left', 'right'] as const) {
    const samples = positions[side]
    if (!samples.length) continue
    const ground = Math.min(...samples.map(p => p.foot.y)), tolerance = .035 * height
    let start = -1
    const finish = (end: number) => {
      if (start < 0) return
      if ((end - start) / sampleRate >= .07) {
        const anchor = samples[start].foot.clone(); anchor.y = ground
        contacts.push({ side, start: start / sampleRate, end: end / sampleRate, anchor, hips: samples[start].hips.clone() })
      }
      start = -1
    }
    for (let i = 0; i < samples.length; i++) {
      const previous = samples[Math.max(0, i - 1)].foot, current = samples[i].foot
      const speed = Math.hypot(current.x - previous.x, current.z - previous.z) * sampleRate
      const planted = current.y <= ground + tolerance && speed <= height * .9
      if (planted && start < 0) start = i
      if (!planted) finish(i - 1)
    }
    finish(samples.length - 1)
  }
  return plan
}

function aimBone(bone: THREE.Object3D, child: THREE.Object3D, destination: THREE.Vector3) {
  const origin = bone.getWorldPosition(new THREE.Vector3())
  const from = child.getWorldPosition(new THREE.Vector3()).sub(origin).normalize()
  const to = destination.clone().sub(origin).normalize()
  const delta = new THREE.Quaternion().setFromUnitVectors(from, to)
  const world = bone.getWorldQuaternion(new THREE.Quaternion()).premultiply(delta)
  const parent = bone.parent?.getWorldQuaternion(new THREE.Quaternion()) ?? new THREE.Quaternion()
  bone.quaternion.copy(parent.invert().multiply(world)); bone.updateWorldMatrix(false, true)
}

/** Two-bone IK preserves authored segment lengths and foot orientation; never stretches a rig. */
function plant(vrm: VRM, side: 'left' | 'right', destination: THREE.Vector3) {
  const upper = vrm.humanoid.getNormalizedBoneNode(`${side}UpperLeg`)!
  const lower = vrm.humanoid.getNormalizedBoneNode(`${side}LowerLeg`)!
  const foot = vrm.humanoid.getNormalizedBoneNode(`${side}Foot`)!
  if (!upper || !lower || !foot) return { clamped: true, error: 0 }
  const hip = upper.getWorldPosition(new THREE.Vector3()), knee = lower.getWorldPosition(new THREE.Vector3()), ankle = foot.getWorldPosition(new THREE.Vector3())
  const orientation = foot.getWorldQuaternion(new THREE.Quaternion())
  const a = hip.distanceTo(knee), b = knee.distanceTo(ankle)
  if (a < 1e-5 || b < 1e-5) return { clamped: true, error: ankle.distanceTo(destination) }
  const direction = destination.clone().sub(hip), wanted = direction.length()
  const distance = THREE.MathUtils.clamp(wanted, Math.abs(a - b) + 1e-5, a + b - 1e-5)
  direction.normalize()
  const along = (a * a - b * b + distance * distance) / (2 * distance)
  const bend = knee.clone().sub(hip).addScaledVector(direction, -knee.clone().sub(hip).dot(direction))
  if (bend.lengthSq() < 1e-8) {
    bend.set(0, 0, 1).transformDirection(vrm.scene.matrixWorld)
    bend.addScaledVector(direction, -bend.dot(direction))
    if (bend.lengthSq() < 1e-8) bend.set(1, 0, 0).addScaledVector(direction, -direction.x)
  }
  const newKnee = hip.clone().addScaledVector(direction, along).addScaledVector(bend.normalize(), Math.sqrt(Math.max(0, a * a - along * along)))
  aimBone(upper, lower, newKnee)
  aimBone(lower, foot, hip.clone().addScaledVector(direction, distance))
  const parent = foot.parent!.getWorldQuaternion(new THREE.Quaternion())
  foot.quaternion.copy(parent.invert().multiply(orientation)); foot.updateWorldMatrix(false, true)
  return { clamped: Math.abs(distance - wanted) > .001, error: foot.getWorldPosition(new THREE.Vector3()).distanceTo(destination) }
}

/** Apply preview overrides temporarily; restore before the mixer's next cached/paused sample. */
export function adjustMotion(vrm: VRM, value: MotionAdjustment, time: number, plan?: FootPlan) {
  const saved = new Map<THREE.Object3D, { position: THREE.Vector3; rotation: THREE.Quaternion }>()
  const remember = (name: VRMHumanBoneName) => {
    const node = vrm.humanoid.getNormalizedBoneNode(name)
    if (node && !saved.has(node)) saved.set(node, { position: node.position.clone(), rotation: node.quaternion.clone() })
    return node
  }
  const hips = remember('hips'), rest = vrm.humanoid.normalizedRestPose.hips?.position ?? [0, 0, 0]
  const heading = new THREE.Quaternion().setFromAxisAngle(up, THREE.MathUtils.degToRad(value.heading ?? 0))
  if (hips) {
    if (value.inPlace) { hips.position.x = rest[0]; hips.position.z = rest[2] }
    const horizontal = new THREE.Vector3(hips.position.x - rest[0], 0, hips.position.z - rest[2]).applyQuaternion(heading)
    hips.position.x = rest[0] + horizontal.x; hips.position.z = rest[2] + horizontal.z
    hips.position.y += value.hipsOffset ?? 0
    hips.quaternion.premultiply(heading)
  }
  vrm.scene.updateMatrixWorld(true)
  let planted = 0, clamped = 0, error = 0
  if (value.plantFeet && plan) for (const contact of plan.contacts) {
    if (time < contact.start || time > contact.end) continue
    for (const part of ['UpperLeg', 'LowerLeg', 'Foot'] as const) remember(`${contact.side}${part}`)
    const foot = vrm.humanoid.getNormalizedBoneNode(`${contact.side}Foot`)
    if (!foot) continue
    const anchor = contact.anchor.clone()
    if (value.inPlace) { anchor.x -= contact.hips.x - rest[0]; anchor.z -= contact.hips.z - rest[2] }
    const horizontal = new THREE.Vector3(anchor.x - rest[0], 0, anchor.z - rest[2]).applyQuaternion(heading)
    anchor.x = rest[0] + horizontal.x; anchor.z = rest[2] + horizontal.z
    anchor.applyMatrix4(vrm.scene.matrixWorld)
    const blend = THREE.MathUtils.clamp(Math.min((time - contact.start) * 15, (contact.end - time) * 15), 0, 1)
    const destination = foot.getWorldPosition(new THREE.Vector3()).lerp(anchor, blend)
    const result = plant(vrm, contact.side, destination)
    planted++; if (result.clamped) clamped++; error = Math.max(error, result.error)
  }
  return { planted, clamped, error, restore() {
    for (const [node, pose] of saved) { node.position.copy(pose.position); node.quaternion.copy(pose.rotation) }
  } }
}
