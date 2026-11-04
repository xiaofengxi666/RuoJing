/** Actual browser runtime compared with offline samples on explicitly synthetic models. */
import * as THREE from 'three'
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils, type VRM } from '@pixiv/three-vrm'
import { bindAvatarControls, motionLoader, resetAvatarPose, retargetMotion } from '../src/avatar-motion'
import { adjustMotion, footContacts } from '../src/avatar-retarget'
import { AvatarPlayback } from '../src/avatar-playback'

function check(value: unknown, message: string): asserts value { if (!value) throw Error(message) }
type Fixture = { name: string; source: string; motion: string; baked: string; vrma: string; samples: string }

export async function verifyMotionBakes(cases: Fixture[], token: string) {
  const download = async (url: string) => {
    const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
    check(response.ok, 'Could not read synthetic fixture ' + url)
    return response.arrayBuffer()
  }
  const load = async (url: string) => new GLTFLoader().register(parser => new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false })).parseAsync(await download(url), '/')
  const measurements = [], warnings: string[] = [], warn = console.warn
  console.warn = (...values: unknown[]) => { warnings.push(values.map(String).join(' ')); warn(...values) }
  try {
    for (const fixture of cases) {
      const samples = JSON.parse(new TextDecoder().decode(await download(fixture.samples)))
      for (const mode of ['embedded', 'vrma', 'preview'] as const) {
        const gltf = await load(mode === 'embedded' ? fixture.baked : fixture.source), vrm = gltf.userData.vrm as VRM
        const runtime = new AvatarPlayback(vrm); runtime.setPhysics(false)
        let clip: THREE.AnimationClip, motion: GLTF | undefined
        if (mode === 'embedded') {
          bindAvatarControls(gltf, vrm)
          clip = gltf.animations.find(clip => clip.name === samples.action_name)!
          check(clip, 'Saved VRM lost its baked action')
        } else {
          motion = await motionLoader().parseAsync(await download(mode === 'vrma' ? fixture.vrma : fixture.motion), '/')
          const retargeted = retargetMotion(motion, vrm, { id: 'verification', name: fixture.name })[0]
          check(retargeted.missing.length === 0, 'Round-tripped motion lost a required binding')
          clip = retargeted.clip
        }
        resetAvatarPose(vrm, mode !== 'embedded')
        const plan = mode === 'preview' && samples.adjustment.plantFeet ? footContacts(vrm, clip) : undefined
        const mixer = new THREE.AnimationMixer(vrm.scene), action = mixer.clipAction(clip).setLoop(THREE.LoopOnce, 1)
        action.clampWhenFinished = true; action.play()
        let positionError = 0, rotationError = 0, morphError = 0
        const sample = (time: number) => {
          mixer.setTime(time)
          const adjusted = mode === 'preview' ? adjustMotion(vrm, samples.adjustment, time, plan) : undefined
          runtime.update(0); vrm.scene.updateMatrixWorld(true)
          adjusted?.restore()
        }
        for (let index = 0; index < samples.times.length; index++) {
          sample(samples.times[index])
          for (const item of samples.nodes.filter((item: any) => item.human)) {
            const bone = vrm.scene.getObjectByName(item.name)
            check(bone, 'Saved model lost bone ' + item.name)
            const expected = new THREE.Matrix4().fromArray(item.matrices[index])
            positionError = Math.max(positionError, bone.getWorldPosition(new THREE.Vector3()).distanceTo(new THREE.Vector3().setFromMatrixPosition(expected)))
            const position = new THREE.Vector3(), orientation = new THREE.Quaternion(), scale = new THREE.Vector3()
            expected.decompose(position, orientation, scale)
            rotationError = Math.max(rotationError, bone.getWorldQuaternion(new THREE.Quaternion()).angleTo(orientation))
          }
          for (const item of samples.morphs) {
            const node = vrm.scene.getObjectByName(item.name)
            check(node, 'Saved model lost morph node ' + item.name)
            const found: THREE.Mesh[] = []
            node.traverse(object => { const mesh = object as THREE.Mesh; if (mesh.morphTargetInfluences) found.push(mesh) })
            check(found.length, 'Saved model lost morph targets')
            for (let i = 0; i < item.targets.length; i++) {
              morphError = Math.max(morphError, Math.abs(found[0].morphTargetInfluences![i] - item.values[index * item.targets.length + i]))
            }
          }
        }
        check(positionError < .0002, `${fixture.name}/${mode} position drift ${positionError}`)
        check(rotationError < .001, `${fixture.name}/${mode} rotation drift ${rotationError}`)
        check(morphError < .0002, `${fixture.name}/${mode} expression drift ${morphError}`)
        if (fixture.name === 'corrected-tall' && mode === 'preview') {
          check(plan && plan.contacts.length > 0, 'Fixture did not exercise foot-contact correction')
          action.reset().play(); sample(.5)
          const hips = vrm.humanoid.getRawBoneNode('hips')!.getWorldPosition(new THREE.Vector3())
          for (let repeat = 0; repeat < 10; repeat++) sample(.5)
          check(vrm.humanoid.getRawBoneNode('hips')!.getWorldPosition(new THREE.Vector3()).distanceTo(hips) < 1e-6, 'Paused correction accumulated root drift')
        }
        if (fixture.name !== 'corrected-tall') {
          action.reset().play(); sample(.24975)
          check(vrm.expressionManager!.getValue('blink') === 0, 'STEP blink interpolated before the authored key')
          sample(.251)
          check(Math.abs(vrm.expressionManager!.getValue('blink')! - .8) < 1e-5, 'Baked expression did not reach actual morph weight')
          runtime.update(0, 'blink', .2); sample(.251)
          check(Math.abs(vrm.expressionManager!.getValue('blink')! - .8) < 1e-5, 'Temporary manual expression changed the stored animation')
        }
        measurements.push({ name: fixture.name, mode, samples: samples.times.length, positionError, rotationError, morphError, contacts: plan?.contacts.length ?? 0 })
        mixer.stopAllAction(); mixer.uncacheRoot(vrm.scene)
        VRMUtils.deepDispose(vrm.scene); if (motion) VRMUtils.deepDispose(motion.scene)
      }
    }
    check(!warnings.some(value => /VRM|Animation|PropertyBinding/i.test(value)), warnings.join('; '))
    return { measurements, warnings, savedExpressionsAndGaze: true, previewMatchesBake: true, pausedCorrectionStable: true }
  } finally { console.warn = warn }
}
