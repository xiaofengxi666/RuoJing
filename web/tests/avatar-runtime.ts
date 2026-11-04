/** Opt-in browser check against a real Blender-exported, explicitly synthetic fixture. */
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils, type VRM, type MToonMaterial } from '@pixiv/three-vrm'
import { AvatarPlayback } from '../src/avatar-playback'

function check(value: unknown, message: string): asserts value { if (!value) throw Error(message) }

export async function verifyAvatar(url: string, token: string) {
  const warnings: string[] = [], warn = console.warn
  console.warn = (...args: unknown[]) => { warnings.push(args.map(String).join(' ')); warn(...args) }
  let vrm: VRM | undefined
  try {
    const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
    check(response.ok, 'Fixture download failed')
    const data = await response.arrayBuffer()
    const loader = new GLTFLoader().register(parser => new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false }))
    const gltf = await loader.parseAsync(data, '/')
    vrm = gltf.userData.vrm as VRM
    check(vrm?.expressionManager && vrm.springBoneManager, 'Actual VRM runtime missing')
    const runtime = new AvatarPlayback(vrm)
    const toons = vrm.materials?.filter(material => (material as MToonMaterial).isMToonMaterial && !(material as MToonMaterial).isOutline) ?? []
    check(toons.length > 0, 'MToon must load as real MToonMaterial')
    check(toons.some(material => (material as THREE.Material & { map?: THREE.Texture }).map?.image), 'Embedded texture must decode')
    const morphs: THREE.Mesh[] = []
    vrm.scene.traverse(object => { if ((object as THREE.Mesh).morphTargetInfluences) morphs.push(object as THREE.Mesh) })
    const weights = () => morphs.flatMap(mesh => [...(mesh.morphTargetInfluences ?? [])])
    runtime.expression('', 0); runtime.update(0)
    const neutral = weights()
    runtime.expression('blink', .8); runtime.update(0)
    check(weights().some((v, i) => v > neutral[i] + .7), 'Blink must change actual mesh morph weights')
    runtime.expression('aa', .6); runtime.update(0)
    check(weights().some((v, i) => v > neutral[i] + .5), 'Mouth expression must change actual morph weights')
    runtime.expression('', 0)
    const joints = [...vrm.springBoneManager.joints]
    check(joints.length > 0, 'Weighted spring joint must load')
    runtime.reset()
    const before = joints.map(joint => joint.bone.quaternion.clone())
    runtime.nudge(.18)
    let onMovement = 0
    for (let frame = 0; frame < 30; frame++) {
      runtime.update(1 / 60)
      onMovement = Math.max(onMovement, ...joints.map((joint, i) => joint.bone.quaternion.angleTo(before[i])))
    }
    check(onMovement > .001, 'Physics ON must move a real spring bone after a nudge')
    runtime.setPhysics(false)
    const off = joints.map(joint => joint.bone.quaternion.clone())
    runtime.nudge(.18)
    for (let frame = 0; frame < 30; frame++) runtime.update(1 / 60)
    const offMovement = Math.max(...joints.map((joint, i) => joint.bone.quaternion.angleTo(off[i])))
    check(offMovement < 1e-6, 'Physics OFF must preserve bone rotations')
    const walk = gltf.animations.find(clip => clip.name === 'walk')
    check(walk && gltf.animations.some(clip => clip.name === 'idle'), 'Idle and walk must survive export')
    const mixer = new THREE.AnimationMixer(vrm.scene)
    const leg = vrm.humanoid.getRawBoneNode('leftUpperLeg')!
    mixer.clipAction(walk).play(); mixer.setTime(0)
    const rest = leg.quaternion.clone()
    mixer.setTime(walk.duration / 4); runtime.update(0)
    check(leg.quaternion.angleTo(rest) > .05, 'Walk animation must deform the actual humanoid skeleton')
    mixer.stopAllAction(); mixer.uncacheRoot(vrm.scene)
    check(!warnings.some(message => /VRM|MToon|GLTFLoader/i.test(message)), 'VRM loader warnings: '+warnings.join('; '))
    return { mtoon: toons.length, textureDecoded: true, expressions: ['blink', 'aa'], springJoints: joints.length,
      physicsOnMovementRadians: onMovement, physicsOffMovementRadians: offMovement, animations: gltf.animations.map(clip => clip.name), warnings }
  } finally { console.warn = warn; if (vrm) VRMUtils.deepDispose(vrm.scene) }
}
