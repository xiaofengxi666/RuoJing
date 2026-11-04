import * as THREE from 'three'
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { type VRM, VRMUtils } from '@pixiv/three-vrm'
import { VRMAnimationLoaderPlugin, createVRMAnimationClip, VRMLookAtQuaternionProxy, type VRMAnimation } from '@pixiv/three-vrm-animation'
import type { MotionAdjustment } from './avatar-retarget'

export type AvatarMotion = { id: string; url: string; name: string; clipIndex?: number } & MotionAdjustment
export type MotionClip = { id: string; label: string; clip: THREE.AnimationClip; missing: string[] }

export function motionLoader() { return new GLTFLoader().register(parser => new VRMAnimationLoaderPlugin(parser)) }

/** Baked GLB control objects retain logical VRM expressions and gaze across Blender.
 * Bind them before creating an AnimationMixer: VRMExpressionManager owns final morphs.
 */
export function bindAvatarControls(gltf: GLTF, vrm: VRM) {
  const controls: THREE.Object3D[] = []
  vrm.scene.traverse(node => {
    if (node.userData.ruojing_vrma_expression || node.userData.ruojing_vrma_look_at) controls.push(node)
  })
  if (vrm.lookAt && controls.some(node => node.userData.ruojing_vrma_look_at) && !vrm.scene.children.some(node => node instanceof VRMLookAtQuaternionProxy)) {
    const proxy = new VRMLookAtQuaternionProxy(vrm.lookAt); proxy.name = 'VRMLookAtQuaternionProxy'; vrm.scene.add(proxy)
  }
  const proxy = vrm.scene.children.find(node => node instanceof VRMLookAtQuaternionProxy)
  gltf.animations = gltf.animations.map(clip => {
    const result = clip.clone()
    result.tracks = clip.tracks.map(track => {
      const node = controls.find(node => track.name === node.name+'.position' || track.name === node.uuid+'.position' ||
        track.name === node.name+'.quaternion' || track.name === node.uuid+'.quaternion')
      if (!node) return track.clone()
      const name = node.userData.ruojing_vrma_expression as string | undefined
      const binding = name && vrm.expressionManager?.getExpressionTrackName(name)
      if (binding && track.name.endsWith('.position')) {
        return new THREE.NumberKeyframeTrack(binding, track.times, Array.from(track.values).filter((_, i) => i % 3 === 0), track.getInterpolation())
      }
      if (proxy && node.userData.ruojing_vrma_look_at && track.name.endsWith('.quaternion')) {
        const bound = track.clone(); bound.name = proxy.name+'.quaternion'; return bound
      }
      return track.clone()
    })
    return result
  })
}

/** Bind standard human-bone motion to THIS avatar's normalized rig, never raw bone names. */
export function retargetMotion(gltf: GLTF, vrm: VRM, motion: Pick<AvatarMotion, 'id' | 'name'>): MotionClip[] {
  const animations = gltf.userData.vrmAnimations as VRMAnimation[] | undefined
  if (!animations?.length) throw Error('文件没有可用的 VRM Animation 1.0 动作')
  if (vrm.lookAt && !vrm.scene.children.some(child => child instanceof VRMLookAtQuaternionProxy)) {
    const proxy = new VRMLookAtQuaternionProxy(vrm.lookAt); proxy.name = 'VRMLookAtQuaternionProxy'; vrm.scene.add(proxy)
  }
  return animations.map((animation, index) => {
    const clip = createVRMAnimationClip(animation, vrm)
    // three-vrm-animation recreates rotation tracks with LINEAR interpolation by default.
    for (const [bone, original] of animation.humanoidTracks.rotation) {
      const name = vrm.humanoid.getNormalizedBoneNode(bone)?.name
      clip.tracks.find(track => track.name === name+'.quaternion')?.setInterpolation(original.getInterpolation())
    }
    // Expression tracks also need to retain STEP interpolation from the source glTF sampler.
    const schema = gltf.parser.json, extension = schema.extensions.VRMC_vrm_animation
    for (const channel of schema.animations[index].channels) {
      for (const group of ['preset', 'custom']) {
        const expressions = extension.expressions?.[group] ?? {}
        const name = Object.keys(expressions).find(name => expressions[name].node === channel.target.node)
        if (name) {
          const binding = vrm.expressionManager?.getExpressionTrackName(name)
          const interpolation = schema.animations[index].samplers[channel.sampler].interpolation
          clip.tracks.find(track => track.name === binding)?.setInterpolation(interpolation === 'STEP' ? THREE.InterpolateDiscrete : THREE.InterpolateLinear)
        }
      }
    }
    const missing: string[] = [...animation.humanoidTracks.rotation.keys()].filter(bone => !vrm.humanoid.getNormalizedBoneNode(bone))
    for (const name of [...animation.expressionTracks.preset.keys(), ...animation.expressionTracks.custom.keys()]) {
      if (!vrm.expressionManager?.getExpression(name)) missing.push('表情 '+name)
    }
    if (animation.lookAtTrack && !vrm.lookAt) missing.push('视线')
    if (!clip.tracks.length) throw Error('动作与此角色没有可匹配的人形骨骼或表情')
    return { id: `vrma:${motion.id}:${index}`, label: `VRMA · ${gltf.animations[index]?.name || motion.name}`, clip, missing }
  })
}

export async function loadMotion(url: string, vrm: VRM, motion: Pick<AvatarMotion, 'id' | 'name'>, current = () => true) {
  const gltf = await motionLoader().loadAsync(url)
  try { return current() ? retargetMotion(gltf, vrm, motion) : [] }
  finally { VRMUtils.deepDispose(gltf.scene) }
}

export function resetAvatarPose(vrm: VRM, normalized: boolean) {
  vrm.humanoid.autoUpdateHumanBones = normalized
  vrm.humanoid.resetNormalizedPose(); vrm.humanoid.resetRawPose()
  vrm.expressionManager?.resetValues()
  const proxy = vrm.scene.children.find(child => child instanceof VRMLookAtQuaternionProxy)
  proxy?.quaternion.identity()
  vrm.scene.updateMatrixWorld(true); vrm.springBoneManager?.reset()
}

export function keepMotionInPlace(vrm: VRM) {
  const hips = vrm.humanoid.getNormalizedBoneNode('hips'), rest = vrm.humanoid.normalizedRestPose.hips?.position
  if (!hips || !rest) return () => {}
  const original = hips.position.clone()
  hips.position.x = rest[0]; hips.position.z = rest[2]
  // Restore after humanoid.update has copied the preview pose to the raw rig. The mixer
  // caches constant samples, so leaving its target modified would lose paused root motion.
  return () => hips.position.copy(original)
}
