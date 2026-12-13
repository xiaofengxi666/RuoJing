import * as THREE from 'three'
import { clone } from 'three/examples/jsm/utils/SkeletonUtils.js'
import { createMotionProbe, type MotionReport } from '../../core/ruojing/modeling/vendor/motion-metrics.mjs'

export type { MotionPeak, MotionReport } from '../../core/ruojing/modeling/vendor/motion-metrics.mjs'
export type MotionReviewer = (index: number, signal: AbortSignal, progress: (percent: number) => void) => Promise<MotionReport>

export function poseClip(mixer: THREE.AnimationMixer, clip: THREE.AnimationClip, seconds: number) {
  mixer.clipAction(clip).time = seconds
  mixer.update(0)
}

export function motionReviewer(root: THREE.Object3D, baseline: Map<THREE.Object3D, THREE.Matrix4>, clips: THREE.AnimationClip[]): MotionReviewer {
  const rest = Array.from(baseline, ([node, matrix]) => ({
    uuid: node.uuid, matrix, morph: (node as THREE.Mesh).morphTargetInfluences?.slice(),
  }))
  return async (index, signal, progress) => {
    const clip = clips[index]
    if (!clip?.tracks.length || !Number.isFinite(clip.duration) || clip.duration <= 0) return { available: false, reason: '动作没有有效时长或轨道' }
    const intervals = Math.min(90, Math.max(1, Math.ceil(clip.duration * 30 - 1e-5)))
    const step = Math.max(1 / 30, clip.duration / intervals)
    await new Promise(resolve => setTimeout(resolve, 0))
    signal.throwIfAborted()
    const copy = clone(root), meshes: THREE.SkinnedMesh[] = []
    let cursor = 0
    copy.traverse(node => {
      const original = rest[cursor++]
      node.uuid = original.uuid
      original.matrix.decompose(node.position, node.quaternion, node.scale)
      node.updateMatrix()
      if (original.morph) (node as THREE.Mesh).morphTargetInfluences = original.morph.slice()
      if ((node as THREE.SkinnedMesh).isSkinnedMesh) meshes.push(node as THREE.SkinnedMesh)
    })
    copy.updateMatrixWorld(true)
    const probe = createMotionProbe(meshes, intervals + 1)
    if (!probe.available) return probe.finishClip()
    const mixer = new THREE.AnimationMixer(copy)
    mixer.clipAction(clip).play()
    let lastYield = performance.now()
    for (let column = 0; column <= intervals; column++) {
      if (column === 0 || performance.now() - lastYield >= 12) {
        progress(Math.round(100 * column / (intervals + 1)))
        await new Promise(resolve => setTimeout(resolve, 0))
        signal.throwIfAborted()
        lastYield = performance.now()
      }
      const seconds = column === intervals ? clip.duration : column * step
      poseClip(mixer, clip, seconds)
      copy.updateMatrixWorld(true)
      probe.sample(column, seconds)
    }
    return probe.finishClip()
  }
}
