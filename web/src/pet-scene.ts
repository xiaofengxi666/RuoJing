import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import type { PetMotion } from './pet-lines'
import { studioLights, studioLooks } from './star-spirit-look'

/**
 * 悬浮星灵的 3D 场景：带骨骼的星灵模型（public/star-spirit-pet.glb，由 web/scripts/star-spirit-rig.py 在 Blender 里生成，
 * 与首页手办同一份网格和贴图，只多了骨骼、权重和动作）。
 * - 待机：Idle 循环（悬浮、呼吸、发梢与飘带轻摆），隔一阵自己吹一次微风。
 * - 歪头、微风、捧球是叠加动作，播放时待机不中断。
 * - 视线：动作算完后再把头朝指针转一点。
 * - 减少动态效果时只画静止姿势，主题变化时重画。
 * - 清晰度：按显示像素的 2 倍渲染再缩小（SUPERSAMPLE）。
 * 灯光与首页手办一致（star-spirit-look.ts）。
 */

export type PetScene = {
  /** 指针相对宠物的方向，x、y ∈ [-1, 1]，右、下为正 */
  look(x: number, y: number): void
  /** 指针离开窗口：头回正 */
  rest(): void
  play(motion: PetMotion): void
  dispose(): void
}

// 正交相机的半高。模型半宽约 .49，其余是悬浮、摆动、歪头的余量；
// 画布比宠物框四周各大一圈（FloatingPet.css 的 --pad），所以模型本身几乎撑满宠物框。
const VIEW = .6
// 模型有 10 万面，发丝在这个尺寸下不到一个像素，只靠多重采样会发糊：按 2 倍分辨率渲染，交给浏览器缩小
const SUPERSAMPLE = 2
const TARGET = new THREE.Vector3(0, -.0125, 0)
const AZIMUTH = THREE.MathUtils.degToRad(4)         // 与首页手办的默认视角一致
const POLAR = Math.atan2(1, .075)
const LOOK_YAW = THREE.MathUtils.degToRad(14)
const LOOK_PITCH = THREE.MathUtils.degToRad(8)
const CLIPS: Record<PetMotion, string> = { tilt: 'Tilt', breeze: 'Breeze', lift: 'Lift' }

const reducedMotion = () => document.documentElement.dataset.reduceMotion === 'true'
  || window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** 创建失败（不支持 WebGL、模型加载失败）时抛错，由调用方退回静态图；运行中丢失上下文走 onLost。 */
export async function createPetScene(host: HTMLElement, onLost: () => void): Promise<PetScene> {
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true })
  renderer.outputColorSpace = THREE.SRGBColorSpace
  renderer.toneMapping = THREE.ACESFilmicToneMapping

  const scene = new THREE.Scene()
  const camera = new THREE.OrthographicCamera(-VIEW, VIEW, VIEW, -VIEW, .01, 15)
  camera.position.setFromSphericalCoords(3, POLAR, AZIMUTH).add(TARGET)
  camera.lookAt(TARGET)

  const pmrem = new THREE.PMREMGenerator(renderer)
  const room = new RoomEnvironment()
  const environment = pmrem.fromScene(room, .04)
  room.dispose()
  pmrem.dispose()
  scene.environment = environment.texture
  const sky = new THREE.HemisphereLight()
  const key = new THREE.DirectionalLight()
  key.position.set(...studioLights.key)
  const fill = new THREE.DirectionalLight()
  fill.position.set(...studioLights.fill)
  const rim = new THREE.DirectionalLight()
  rim.position.set(...studioLights.rim)
  scene.add(sky, key, fill, rim)

  let disposed = false
  let model: THREE.Object3D | undefined
  const release = () => {
    disposed = true
    renderer.setAnimationLoop(null)
    model?.traverse(object => {
      if (!(object instanceof THREE.Mesh)) return
      object.geometry.dispose()
      for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
        if (material instanceof THREE.MeshStandardMaterial) material.map?.dispose()
        material.dispose()
      }
    })
    environment.dispose()
    renderer.dispose()
    renderer.forceContextLoss()
    renderer.domElement.remove()
  }

  let gltf
  try {
    gltf = await new GLTFLoader().loadAsync('/star-spirit-pet.glb')
  } catch (error) {
    release()
    throw error
  }
  model = gltf.scene
  // 骨骼动作会把网格带出静止时的包围球，不做视锥裁剪
  model.traverse(object => { if (object instanceof THREE.SkinnedMesh) object.frustumCulled = false })
  scene.add(model)
  const head = model.getObjectByName('Head')
  const clip = (name: string) => gltf.animations.find(animation => animation.name === name)
  const idleClip = clip('Idle')
  if (!head?.parent || !idleClip) {
    release()
    throw new Error('星灵模型缺少骨骼或待机动作')
  }
  const neck = head.parent

  const mixer = new THREE.AnimationMixer(model)
  mixer.clipAction(idleClip).play()
  const actions = {} as Record<PetMotion, THREE.AnimationAction | undefined>
  for (const motion of Object.keys(CLIPS) as PetMotion[]) {
    const source = clip(CLIPS[motion])
    if (!source) continue
    // makeClipAdditive 会原地改写关键帧，而 glb 里几段动作共用同一份恒定轨道数据（如缩放），
    // 不先 clone 的话待机动作的缩放会被改成 0，整个模型消失。
    const action = mixer.clipAction(THREE.AnimationUtils.makeClipAdditive(source.clone()))
    action.blendMode = THREE.AdditiveAnimationBlendMode
    action.setLoop(THREE.LoopOnce, 1)
    actions[motion] = action
  }

  const pointer = { x: 0, y: 0 }
  const look = { yaw: 0, pitch: 0 }
  const animated = new THREE.Quaternion()
  const neckWorld = new THREE.Quaternion(), turn = new THREE.Quaternion(), local = new THREE.Quaternion()
  const euler = new THREE.Euler()
  let turned = false
  /** 动作数值没变的帧 mixer 不会重写骨骼，更新前先撤掉上一帧叠上去的转头，避免越转越多 */
  const unturnHead = () => {
    if (turned) head.quaternion.copy(animated)
    turned = false
  }
  /** 把头骨骼从动作给出的姿势再朝指针转一点：按世界轴转动，换算到头骨骼的父坐标系 */
  const turnHead = () => {
    animated.copy(head.quaternion)
    turned = true
    neck.getWorldQuaternion(neckWorld)
    turn.setFromEuler(euler.set(look.pitch, look.yaw, 0, 'YXZ'))
    head.quaternion.premultiply(local.copy(neckWorld).invert().multiply(turn).multiply(neckWorld))
  }

  const clock = new THREE.Clock()
  let gust = 14 + Math.random() * 16   // 距下一次自发微风的秒数
  const frame = () => {
    const dt = Math.min(clock.getDelta(), .1)
    unturnHead()
    mixer.update(dt)
    const ease = 1 - Math.exp(-dt * 6)
    look.yaw += (pointer.x * LOOK_YAW - look.yaw) * ease
    look.pitch += (pointer.y * LOOK_PITCH - look.pitch) * ease
    turnHead()
    gust -= dt
    if (gust <= 0) {
      gust = 18 + Math.random() * 22
      if (!actions.tilt?.isRunning() && !actions.lift?.isRunning()) actions.breeze?.reset().play()
    }
    renderer.render(scene, camera)
  }
  const still = () => {
    renderer.setAnimationLoop(null)
    unturnHead()
    mixer.stopAllAction()
    mixer.clipAction(idleClip).play()
    mixer.setTime(0)
    look.yaw = look.pitch = 0
    renderer.render(scene, camera)
  }

  let reduced = reducedMotion()
  const apply = () => {
    const tone = document.documentElement.dataset.theme === 'dark' ? studioLooks.dark : studioLooks.light
    renderer.toneMappingExposure = tone.exposure
    scene.environmentIntensity = tone.environment
    sky.color.set(tone.sky)
    sky.groundColor.set(tone.ground)
    sky.intensity = tone.ambient
    key.color.set(tone.key)
    key.intensity = tone.keyPower
    fill.color.set(tone.fill)
    fill.intensity = tone.fillPower
    rim.color.set(tone.rim)
    rim.intensity = tone.rimPower
    reduced = reducedMotion()
    if (reduced) still()
    else { clock.getDelta(); renderer.setAnimationLoop(frame) }
  }
  const resize = () => {
    const size = host.clientWidth
    if (!size) return
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2) * SUPERSAMPLE)
    renderer.setSize(size, size, false)
    if (reduced) renderer.render(scene, camera)
  }

  host.appendChild(renderer.domElement)
  renderer.domElement.addEventListener('webglcontextlost', () => { if (!disposed) onLost() })
  const sizeObserver = new ResizeObserver(resize)
  // 按设备像素观察：窗口挪到缩放比例不同的屏幕上也会触发；浏览器不支持时退回普通观察
  try { sizeObserver.observe(host, { box: 'device-pixel-content-box' }) } catch { sizeObserver.observe(host) }
  const themeObserver = new MutationObserver(apply)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-reduce-motion'] })
  resize()
  apply()

  return {
    look(x, y) { pointer.x = x; pointer.y = y },
    rest() { pointer.x = pointer.y = 0 },
    play(motion) { if (!reduced) actions[motion]?.reset().play() },
    dispose() {
      if (disposed) return
      sizeObserver.disconnect()
      themeObserver.disconnect()
      mixer.stopAllAction()
      release()
    },
  }
}
