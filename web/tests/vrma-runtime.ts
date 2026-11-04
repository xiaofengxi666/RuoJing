/** Real browser semantics on synthetic, real Blender-exported models of two heights. */
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils, type VRM } from '@pixiv/three-vrm'
import { keepMotionInPlace, motionLoader, resetAvatarPose, retargetMotion } from '../src/avatar-motion'
import { AvatarPlayback } from '../src/avatar-playback'

function check(value: unknown, message: string): asserts value { if (!value) throw Error(message) }

export async function verifyVrma(urls: { source: string; tall: string; motion: string; expressions: string }, token: string) {
  const warnings: string[] = [], warn = console.warn
  console.warn = (...values: unknown[]) => { warnings.push(values.map(String).join(' ')); warn(...values) }
  const avatars: VRM[] = []
  const download = async (url: string) => {
    const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
    check(response.ok, 'Fixture fetch failed'); return response.arrayBuffer()
  }
  try {
    const motion = await motionLoader().parseAsync(await download(urls.motion), '/')
    const facial = await motionLoader().parseAsync(await download(urls.expressions), '/')
    const measurements = []
    for (const url of [urls.source, urls.tall]) {
      const gltf = await new GLTFLoader().register(parser => new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false })).parseAsync(await download(url), '/')
      const vrm = gltf.userData.vrm as VRM; avatars.push(vrm)
      const runtime = new AvatarPlayback(vrm); runtime.setPhysics(false)
      const converted = retargetMotion(motion, vrm, { id: 'test-motion', name: 'walk.vrma' })[0]
      check(converted.missing.length === 0, 'Both fixture rigs must bind all human bones')
      const mixer = new THREE.AnimationMixer(vrm.scene), leg = vrm.humanoid.getRawBoneNode('leftUpperLeg')!
      resetAvatarPose(vrm, true)
      const rest = leg.quaternion.clone()
      mixer.clipAction(converted.clip).play(); mixer.setTime(.25); runtime.update(0)
      const moved = leg.quaternion.clone()
      check(moved.angleTo(rest) > .05, 'VRMA must move the actual raw leg through the normalized rig')
      const hips = vrm.humanoid.getNormalizedBoneNode('hips')!, height = vrm.humanoid.normalizedRestPose.hips.position![1]
      const position = hips.position.toArray()
      check(Math.abs(position[0]) > .05, 'Root motion must be present')
      check(position[1] > height+.02, 'Vertical root movement must be present')
      const restoreMotion = keepMotionInPlace(vrm); runtime.update(0)
      check(Math.abs(hips.position.x) < 1e-6 && Math.abs(hips.position.y-position[1]) < 1e-6, 'In-place preview must retain vertical movement')
      restoreMotion(); mixer.setTime(.25); runtime.update(0)
      check(Math.abs(hips.position.x-position[0]) < 1e-6, 'Removing in-place preview while paused must restore the sampled root motion')
      mixer.stopAllAction(); resetAvatarPose(vrm, false)
      const embedded = gltf.animations.find(clip => clip.name === 'walk')!
      mixer.clipAction(embedded).play(); mixer.setTime(.25); runtime.update(0)
      check(leg.quaternion.angleTo(moved) < .0005, 'Retargeted and original action must agree on this rig; raw playback must recover')
      mixer.stopAllAction(); resetAvatarPose(vrm, true)
      const expressionClip = retargetMotion(facial, vrm, { id: 'expression-test', name: 'expression-step.vrma' })[0].clip
      mixer.clipAction(expressionClip).play()
      const sample = (time: number) => { mixer.setTime(time); runtime.update(0) }
      sample(5.5/24)
      check(vrm.expressionManager!.getValue('blink') === 0, 'STEP expression must not interpolate before its key')
      sample(6/24); const stepPose = leg.quaternion.clone()
      sample(6.5/24)
      check(Math.abs(vrm.expressionManager!.getValue('blink')!-.8) < 1e-5, 'VRMA expression must reach its actual key value')
      check(leg.quaternion.angleTo(stepPose) < 1e-6, 'STEP rotations must retain discrete interpolation')
      const influences: number[] = []
      vrm.scene.traverse(object => { const mesh = object as THREE.Mesh; if (mesh.morphTargetInfluences) influences.push(...mesh.morphTargetInfluences) })
      check(influences.some(value => value > .7), 'VRMA expression must reach real mesh morph weights')
      runtime.update(0, 'blink', .2)
      check(Math.abs(vrm.expressionManager!.getValue('blink')!-.8) < 1e-5, 'Manual preview must preserve the underlying animated expression')
      sample(6.5/24)
      const restored: number[] = []
      vrm.scene.traverse(object => { const mesh = object as THREE.Mesh; if (mesh.morphTargetInfluences) restored.push(...mesh.morphTargetInfluences) })
      check(restored.some(value => value > .7), 'Clearing manual expression preview while paused must restore the animated mesh expression')
      runtime.setPhysics(true); runtime.reset()
      const joint = [...vrm.springBoneManager!.joints][0], springRest = joint.bone.quaternion.clone()
      runtime.nudge(.15)
      let springMovement = 0
      for (let i=0; i<12; i++) { mixer.setTime(.25+i/60); runtime.update(1/60); springMovement = Math.max(springMovement,joint.bone.quaternion.angleTo(springRest)) }
      check(springMovement > .001, 'Spring physics must continue after VRMA pose update')
      mixer.stopAllAction(); resetAvatarPose(vrm, false); mixer.uncacheRoot(vrm.scene)
      check(leg.quaternion.angleTo(rest) < 1e-6, 'Clearing motion must restore the actual rest pose')
      measurements.push({ hipsHeight: height, rootAtQuarter: position, legAngle: moved.angleTo(rest), expression: .8, springMovement })
    }
    const ratio = measurements[1].hipsHeight/measurements[0].hipsHeight
    check(Math.abs(ratio-1.35) < .001, 'Test avatars must actually have different heights')
    check(Math.abs(measurements[1].rootAtQuarter[0]/measurements[0].rootAtQuarter[0]-ratio) < .001, 'Root motion must scale with the target avatar')
    check(!warnings.some(value => /VRM|Animation|PropertyBinding/i.test(value)), warnings.join('; '))
    VRMUtils.deepDispose(motion.scene); VRMUtils.deepDispose(facial.scene)
    return { measurements, heightRatio: ratio, inPlacePreservesVertical: true, stepInterpolation: true,
      realExpressions: true, embeddedPlaybackRestored: true, springsWithVrma: true, warnings }
  } finally { console.warn = warn; avatars.forEach(vrm => VRMUtils.deepDispose(vrm.scene)) }
}
