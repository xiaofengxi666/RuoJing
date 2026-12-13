import { useEffect, useId, useRef, useState, type RefObject } from 'react'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js'
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js'
import { LineSegments2 } from 'three/examples/jsm/lines/LineSegments2.js'
import { LineSegmentsGeometry } from 'three/examples/jsm/lines/LineSegmentsGeometry.js'
import { VRMLoaderPlugin, VRMUtils, type VRM, type MToonMaterial } from '@pixiv/three-vrm'
import { Pause, Play } from 'lucide-react'
import type { CharacterPart, ModelWorkbenchSettings } from '../../types'
import { ModelViewerSync, playbackTime, readCamera } from '../../model-viewer-state'
import type { PartInspection, Playback, ProportionAdjustment, ReferenceOverlay, Vec3 } from '../../model-viewer-state'
import { applyProportions, glbParts, modelParts, rememberTransforms } from '../../model-transforms'
import { ModelPartInspection } from '../../model-part-inspection'
import { motionReviewer, poseClip, type MotionReviewer } from '../../motion-review'
import { useResourceUrl } from '../shared/Resource'
import './model-inspection.css'
import AvatarControls from './AvatarControls'
import MotionCheck from './MotionCheck'
import type { AvatarInfo, AvatarOptions } from './AvatarControls'
import { AvatarPlayback } from '../../avatar-playback'
import { bindAvatarControls, loadMotion, resetAvatarPose, type AvatarMotion, type MotionClip } from '../../avatar-motion'
import { adjustMotion, footContacts } from '../../avatar-retarget'

export type ModelInfo = { triangles: number; meshes: number; dimensions: string; animations: string[]
  dimensions_m: Vec3; durations: number[]; parts: string[]; partLabels?: Record<string, string>; bones: number; animationLabels?: string[]; sourceAnimations?: string[] }
type Props = { url: string; settings?: ModelWorkbenchSettings; resetView?: number; onInfo?: (info: ModelInfo | null) => void; cameraKey?: string
  interactive?: boolean; sync?: ModelViewerSync; edit?: ProportionAdjustment; portableEdit?: boolean; reference?: ReferenceOverlay; motion?: AvatarMotion; onMotionClip?: (index: number) => void
  parts?: CharacterPart[]; inspection?: PartInspection; preserveOrigin?: boolean; capture?: RefObject<(() => Promise<Blob>) | null> }
const DEFAULTS: ModelWorkbenchSettings = { view: 'perspective', grid: true, wireframe: false, auto_rotate: false, exposure: 1 }
const DIRECTIONS = { perspective: [1, .7, 1.3], front: [0, 0, 1], right: [1, 0, 0], back: [0, 0, -1], top: [0, 1, 0] } as const
const idlePlayback = (): Playback => ({ clip: null, playing: false, speed: 1, time: 0, duration: 0, started: performance.now() })

function disposeObject(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>()
  root.traverse(object => {
    const mesh = object as THREE.Mesh
    if (!mesh.isMesh) return
    geometries.add(mesh.geometry)
    for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
      materials.add(material)
      Object.values(material).forEach(value => { if (value instanceof THREE.Texture) textures.add(value) })
    }
    if ((mesh as THREE.SkinnedMesh).isSkinnedMesh) (mesh as THREE.SkinnedMesh).skeleton?.dispose()
  })
  geometries.forEach(value => value.dispose()); materials.forEach(value => value.dispose()); textures.forEach(value => value.dispose())
}

export default function ModelViewer({ url: path, settings = DEFAULTS, resetView = 0, onInfo, interactive = false, sync, edit, portableEdit, reference, motion, onMotionClip, cameraKey, parts, inspection, preserveOrigin, capture }: Props) {
  const isAvatar = /\.vrm(?:[?#]|$)/i.test(path)
  const { url, error: resourceError, retry } = useResourceUrl(path)
  const overlayResource = useResourceUrl(reference?.url)
  const motionResource = useResourceUrl(isAvatar ? motion?.url : undefined)
  const motionRef = useRef(motion); motionRef.current = motion
  const motionClipCallback = useRef(onMotionClip); motionClipCallback.current = onMotionClip
  const motionUrl = useRef(motionResource.url); motionUrl.current = motionResource.url
  const [motionStatus, setMotionStatus] = useState(''), [motionError, setMotionError] = useState('')
  const [correctionStatus, setCorrectionStatus] = useState('')
  const identity = useId(), hostRef = useRef<HTMLDivElement>(null)
  const settingsRef = useRef(settings); settingsRef.current = settings
  const infoCallback = useRef(onInfo); infoCallback.current = onInfo
  const editRef = useRef(edit); editRef.current = edit
  const portableRef = useRef(portableEdit); portableRef.current = portableEdit
  const referenceRef = useRef(reference); referenceRef.current = reference
  const overlayUrl = useRef(overlayResource.url); overlayUrl.current = overlayResource.url
  const partsRef = useRef(parts); partsRef.current = parts
  const inspectionRef = useRef(inspection); inspectionRef.current = inspection
  const controlsRef = useRef<{ apply: (frame?: boolean) => void; edit: () => void; overlay: () => void; motion: () => void; inspect: () => void } | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState(''), [info, setInfo] = useState<ModelInfo | null>(null)
  const [playback, setPlayback] = useState(idlePlayback), [time, setTime] = useState(0)
  const playbackRef = useRef(playback); playbackRef.current = playback
  const reviewRef = useRef<MotionReviewer | null>(null)
  const [skeleton, setSkeleton] = useState(false)
  const skeletonRef = useRef(skeleton); skeletonRef.current = skeleton
  const [avatarInfo, setAvatarInfo] = useState<AvatarInfo | null>(null)
  const [avatarOptions, setAvatarOptions] = useState<AvatarOptions>({ physics: true, expression: '', strength: 1 })
  const avatarRef = useRef<AvatarPlayback | null>(null)
  const avatarOptionsRef = useRef(avatarOptions); avatarOptionsRef.current = avatarOptions

  function changePlayback(patch: Partial<Playback>) {
    const now = performance.now(), previous = playbackRef.current
    const next = { ...previous, time: playbackTime(previous, now), ...patch, started: now }
    playbackRef.current = next; setPlayback(next); setTime(next.time)
    sync?.setPlayback(identity, next)
    const prefix = `vrma:${motionRef.current?.id}:`
    if (next.clip?.startsWith(prefix)) motionClipCallback.current?.(Number(next.clip.slice(prefix.length)))
  }

  useEffect(() => {
    const host = hostRef.current
    if (!host || !url) return
    setStatus('loading'); setError(''); setInfo(null); setTime(0); infoCallback.current?.(null)
    setAvatarInfo(null); setAvatarOptions({ physics: true, expression: '', strength: 1 })
    setMotionStatus(''); setMotionError(''); setCorrectionStatus('')
    playbackRef.current = sync?.playback ?? idlePlayback(); setPlayback(playbackRef.current)
    let renderer: THREE.WebGLRenderer
    try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false }) }
    catch { setError('当前环境无法创建 3D 视图，请启用浏览器硬件加速或下载模型查看'); setStatus('error'); return }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.outputColorSpace = THREE.SRGBColorSpace
    host.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    scene.background = new THREE.Color(interactive ? 0x1b1b25 : 0x1b1e24)
    if (isAvatar) {
      scene.add(new THREE.HemisphereLight(0xffffff, 0x77657e, 2))
      const key = new THREE.DirectionalLight(0xfff3e6, 2.5); key.position.set(2, 4, 3); scene.add(key)
    }
    const pmrem = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment()
    const environment = pmrem.fromScene(room, .04); room.dispose(); scene.environment = environment.texture
    const perspective = new THREE.PerspectiveCamera(40, 1, .001, 10000)
    const orthographic = new THREE.OrthographicCamera(-1, 1, 1, -1, .001, 10000)
    let camera: THREE.PerspectiveCamera | THREE.OrthographicCamera = perspective
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = !sync; controls.autoRotateSpeed = .8
    const display = new THREE.Group(); scene.add(display)
    let root: THREE.Object3D | null = null, grid: THREE.GridHelper | null = null, helper: THREE.SkeletonHelper | null = null
    let mixer: THREE.AnimationMixer | null = null, clips: THREE.AnimationClip[] = [], activeClip: THREE.AnimationClip | undefined
    let baseClips: THREE.AnimationClip[] = [], externalClips = new Set<THREE.AnimationClip>(), motionTicket = 0
    let baseline: ReturnType<typeof rememberTransforms> | null = null, loadedInfo: ModelInfo | null = null
    let portableParts: ReturnType<typeof glbParts> | undefined
    let partInspection: ModelPartInspection | undefined, region: LineSegments2 | undefined, framedRegion: PartInspection['focus']
    let namedParts: string[] = [], portableNames: string[] = []
    let modelCenter: Vec3 = [0, .5, 0]
    let size: Vec3 = [1, 1, 1], disposed = false, applyingCamera = false, lastClock = 0
    let overlay: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial> | null = null, loadedOverlay = '', overlayTicket = 0

    const overlayPosition = () => {
      if (!overlay || !referenceRef.current) return
      const value = referenceRef.current, view = settingsRef.current.view
      overlay.visible = ['front', 'right', 'back'].includes(view)
      overlay.material.opacity = value.opacity
      const picture = overlay.material.map?.image as HTMLImageElement | undefined
      overlay.scale.set(value.height_m * ((picture?.width ?? 1) / (picture?.height ?? 1)), value.height_m, 1)
      const y = value.floor + value.height_m / 2
      if (view === 'right') { overlay.position.set(0, y, -value.horizontal); overlay.rotation.set(0, Math.PI / 2, 0) }
      else if (view === 'back') { overlay.position.set(-value.horizontal, y, 0); overlay.rotation.set(0, Math.PI, 0) }
      else { overlay.position.set(value.horizontal, y, 0); overlay.rotation.set(0, 0, 0) }
    }
    const clearOverlay = () => {
      if (!overlay) return
      scene.remove(overlay); overlay.geometry.dispose(); overlay.material.map?.dispose(); overlay.material.dispose(); overlay = null
    }
    const updateOverlay = () => {
      const next = overlayUrl.current
      if (next === loadedOverlay) { overlayPosition(); return }
      loadedOverlay = next; const ticket = ++overlayTicket
      clearOverlay()
      if (!next) return
      new THREE.TextureLoader().load(next, texture => {
        if (disposed || ticket !== overlayTicket) { texture.dispose(); return }
        texture.colorSpace = THREE.SRGBColorSpace
        overlay = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({
          map: texture, transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
        }))
        overlay.renderOrder = 10; scene.add(overlay); overlayPosition()
      })
    }

    const frame = () => {
      if (!root) return
      const options = settingsRef.current, bounds = preserveOrigin ? sync?.worldBounds : undefined
      const dimensions = bounds?.size ?? sync?.size ?? size
      const radius = Math.max(new THREE.Vector3(...dimensions).length() / 2, .001)
      const aspect = Math.max(1, host.clientWidth) / Math.max(1, host.clientHeight)
      camera = options.view === 'perspective' ? perspective : orthographic; controls.object = camera
      const vertical = THREE.MathUtils.degToRad(perspective.fov / 2)
      const distance = radius / Math.sin(Math.min(vertical, Math.atan(Math.tan(vertical) * aspect))) * 1.15
      const center = preserveOrigin ? new THREE.Vector3(...(bounds?.center ?? modelCenter)) : new THREE.Vector3(0, dimensions[1] / 2, 0)
      camera.up.set(0, options.view === 'top' ? 0 : 1, options.view === 'top' ? -1 : 0)
      camera.position.copy(center).addScaledVector(new THREE.Vector3(...DIRECTIONS[options.view]).normalize(), distance)
      camera.near = Math.max(distance / 1000, .00001); camera.far = distance * 100
      perspective.aspect = aspect
      const span = radius * 1.15 / Math.min(1, aspect)
      orthographic.left = -span * aspect; orthographic.right = span * aspect; orthographic.top = span; orthographic.bottom = -span
      camera.zoom = 1; camera.updateProjectionMatrix()
      applyingCamera = true
      controls.target.copy(center); controls.minDistance = radius * .1; controls.maxDistance = distance * 10; controls.update()
      applyingCamera = false; overlayPosition()
    }
    const publishCamera = () => {
      if (applyingCamera || !sync || !root) return
      sync.setCamera(identity, { position: camera.position.toArray() as Vec3, target: controls.target.toArray() as Vec3,
        up: camera.up.toArray() as Vec3, zoom: camera.zoom })
    }
    controls.addEventListener('change', publishCamera)
    const unsubscribe = sync?.subscribe((source, kind) => {
      if (kind === 'bounds') { frame(); framedRegion = undefined; applyInspection(); return }
      if (source === identity) return
      if (kind === 'camera' && sync.camera) {
        applyingCamera = true
        camera.position.fromArray(sync.camera.position); camera.up.fromArray(sync.camera.up)
        camera.zoom = sync.camera.zoom; camera.updateProjectionMatrix(); controls.target.fromArray(sync.camera.target); controls.update()
        applyingCamera = false
      } else if (kind === 'playback' && sync.playback) {
        playbackRef.current = sync.playback; setPlayback(sync.playback)
      } else if (kind === 'skeleton') {
        skeletonRef.current = sync.skeleton; setSkeleton(sync.skeleton)
        if (helper) helper.visible = sync.skeleton
      }
    })
    function clearRegion() {
      if (!region) return
      region.removeFromParent(); region.geometry.dispose(); region.material.dispose(); region = undefined
    }
    function applyInspection() {
      if (!partInspection) return
      const options = inspectionRef.current
      partInspection.apply(options, settingsRef.current.wireframe)
      if (!options?.focus) {
        clearRegion()
        if (framedRegion) { framedRegion = undefined; frame(); publishCamera() }
        return
      }
      if (framedRegion === options.focus) return
      clearRegion()
      const [low, high] = options.focus
      const box = new THREE.Box3(new THREE.Vector3(...low), new THREE.Vector3(...high)).translate(display.position)
      const center = box.getCenter(new THREE.Vector3())
      const dimensions = box.getSize(new THREE.Vector3())
      const diameter = Math.max(dimensions.length(), Math.max(...size) / 12, .001)
      const minimum = diameter * .006
      const shape = new THREE.BoxGeometry(Math.max(dimensions.x, minimum), Math.max(dimensions.y, minimum), Math.max(dimensions.z, minimum))
      const edges = new THREE.EdgesGeometry(shape)
      const outline = new LineSegmentsGeometry().fromEdgesGeometry(edges)
      shape.dispose(); edges.dispose()
      region = new LineSegments2(outline, new LineMaterial({ color: 0xffe5a0, linewidth: 2.5, toneMapped: false, depthTest: false, depthWrite: false }))
      region.position.copy(center); region.renderOrder = 8; scene.add(region)
      framedRegion = options.focus
      if (camera instanceof THREE.OrthographicCamera) {
        camera.position.add(center.clone().sub(controls.target))
        camera.zoom = Math.min(8, (camera.top - camera.bottom) / (diameter * 1.5))
        camera.updateProjectionMatrix()
      } else {
        const direction = camera.position.clone().sub(controls.target).normalize()
        const vertical = THREE.MathUtils.degToRad(camera.fov / 2)
        const angle = Math.min(vertical, Math.atan(Math.tan(vertical) * camera.aspect))
        camera.position.copy(center).addScaledVector(direction, diameter * .75 / Math.sin(angle))
      }
      controls.target.copy(center); controls.update(); publishCamera()
      if (sync) requestAnimationFrame(() => { if (!disposed && framedRegion === options.focus) publishCamera() })
    }
    const apply = (reframe = false) => {
      const options = settingsRef.current
      renderer.toneMappingExposure = options.exposure; controls.autoRotate = options.auto_rotate && !sync
      if (grid) grid.visible = options.grid
      if (helper) helper.visible = skeletonRef.current
      root?.traverse(object => {
        const mesh = object as THREE.Mesh
        if (!mesh.isMesh) return
        for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
          if ('wireframe' in material) (material as THREE.MeshStandardMaterial).wireframe = options.wireframe
        }
      })
      if (reframe) { frame(); framedRegion = undefined }
      applyInspection()
    }
    const applyEdit = () => {
      if (!root || !baseline) return
      display.position.set(0, 0, 0); display.updateMatrixWorld(true)
      // Rigged avatars must return to the pre-rig proportion stage for actual editing.
      const parts = portableRef.current ? portableParts : undefined
      const box = applyProportions(root, baseline, isAvatar || loadedInfo?.bones || (parts && baseClips.length) ? undefined : editRef.current, parts?.ids)
      if (box.isEmpty()) box.set(new THREE.Vector3(-.5, 0, -.5), new THREE.Vector3(.5, 1, .5))
      const dimensions = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
      size = dimensions.toArray() as Vec3
      modelCenter = center.toArray() as Vec3
      if (!preserveOrigin) display.position.set(-center.x, -box.min.y, -center.z)
      display.updateMatrixWorld(true)
      avatarRef.current?.reset()
      if (grid) { scene.remove(grid); grid.dispose() }
      grid = new THREE.GridHelper(Math.max(...size, .001) * 2, 24, 0x414458, 0x252735); scene.add(grid)
      if (loadedInfo) {
        loadedInfo = { ...loadedInfo, parts: parts ? portableNames : namedParts, partLabels: parts?.labels,
          dimensions_m: size, dimensions: size.map(v => v.toFixed(2)).join(' × ') }
        setInfo(loadedInfo); infoCallback.current?.(loadedInfo)
      }
      sync?.setSize(identity, size, preserveOrigin ? modelCenter : undefined); apply(true)
    }
    const updateClipList = (entries: MotionClip[]) => {
      if (!loadedInfo) return
      for (const clip of externalClips) mixer?.uncacheClip(clip)
      externalClips = new Set(entries.map(entry => entry.clip))
      clips = [...baseClips, ...entries.map(entry => entry.clip)]
      const names = baseClips.map((clip, index) => clip.name || '动画 '+(index+1))
      loadedInfo = { ...loadedInfo, sourceAnimations: names, animations: [...names, ...entries.map(entry => entry.id)],
        animationLabels: [...names, ...entries.map(entry => entry.label)], durations: clips.map(clip => clip.duration) }
      setInfo(loadedInfo); infoCallback.current?.(loadedInfo)
    }
    const updateMotion = () => {
      const avatar = avatarRef.current, source = motionRef.current, url = motionUrl.current
      if (!avatar || !loadedInfo) return
      const ticket = ++motionTicket
      mixer?.stopAllAction(); activeClip = undefined; resetAvatarPose(avatar.vrm, false)
      updateClipList([]); setMotionError(''); setMotionStatus('')
      if (playbackRef.current.clip?.startsWith('vrma:')) changePlayback({ clip: null, duration: 0, playing: false, time: 0 })
      if (!source || !url) return
      setMotionStatus('正在加载 VRMA 并匹配角色骨架…')
      void loadMotion(url, avatar.vrm, source, () => !disposed && ticket === motionTicket).then(entries => {
        if (disposed || ticket !== motionTicket) return
        updateClipList(entries)
        const missing = [...new Set(entries.flatMap(entry => entry.missing))]
        setMotionStatus(missing.length ? '此角色缺少以下绑定，已跳过：'+missing.join('、') : `已匹配 ${entries.length} 段 VRMA 动作`)
        const chosen = entries[source.clipIndex ?? 0] ?? entries[0]
        if (chosen) {
          const shared = sync?.playback
          if (shared && shared.clip === chosen.id) { playbackRef.current = shared; setPlayback(shared) }
          else changePlayback({ clip: chosen.id, duration: chosen.clip.duration, time: 0, playing: false })
        }
      }).catch(error => { if (!disposed && ticket === motionTicket) { setMotionStatus(''); setMotionError(error instanceof Error ? error.message : 'VRMA 加载失败') } })
    }
    controlsRef.current = { apply, edit: applyEdit, overlay: updateOverlay, motion: updateMotion, inspect: applyInspection }
    const resize = () => {
      const aspect = Math.max(1, host.clientWidth) / Math.max(1, host.clientHeight)
      renderer.setSize(Math.max(1, host.clientWidth), Math.max(1, host.clientHeight), false)
      perspective.aspect = aspect; perspective.updateProjectionMatrix()
      orthographic.left = -orthographic.top * aspect; orthographic.right = orthographic.top * aspect; orthographic.updateProjectionMatrix()
    }
    resize(); const observer = new ResizeObserver(resize); observer.observe(host)
    const draco = new DRACOLoader().setDecoderPath('/three/draco/')
    const loader = new GLTFLoader().setDRACOLoader(draco).setMeshoptDecoder(MeshoptDecoder)
    if (isAvatar) loader.register(parser => new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false }))
    loader.load(url, gltf => {
      if (disposed) { if (isAvatar) VRMUtils.deepDispose(gltf.scene); else disposeObject(gltf.scene); return }
      if (isAvatar) {
        const vrm = gltf.userData.vrm as VRM | undefined
        if (!vrm) { disposeObject(gltf.scene); setError('此文件没有可用的 VRM 角色数据'); setStatus('error'); return }
        bindAvatarControls(gltf, vrm)
        avatarRef.current = new AvatarPlayback(vrm)
        setAvatarInfo({ expressions: Object.keys(vrm.expressionManager?.expressionMap ?? {}),
          springJoints: vrm.springBoneManager?.joints.size ?? 0,
          materials: vrm.materials?.filter(m => (m as MToonMaterial).isMToonMaterial && !(m as MToonMaterial).isOutline).length ?? 0 })
      }
      root = gltf.scene; display.add(root); baseline = rememberTransforms(root)
      if (partsRef.current?.length) partInspection = new ModelPartInspection(root, partsRef.current, object => gltf.parser.associations.get(object)?.nodes)
      let triangles = 0, meshes = 0, bones = 0, skinned = false
      root.traverse(object => {
        if ((object as THREE.Bone).isBone) bones++
        if ((object as THREE.SkinnedMesh).isSkinnedMesh) skinned = true
        const mesh = object as THREE.Mesh
        if (!mesh.isMesh || !mesh.geometry) return
        meshes++; triangles += (mesh.geometry.index?.count ?? mesh.geometry.attributes.position?.count ?? 0) / 3
      })
      baseClips = gltf.animations; clips = baseClips; mixer = new THREE.AnimationMixer(root)
      if (interactive && !isAvatar && skinned && clips.length) reviewRef.current = motionReviewer(root, baseline, clips)
      helper = new THREE.SkeletonHelper(root); helper.visible = sync?.skeleton ?? skeletonRef.current
      const material = helper.material as THREE.LineBasicMaterial
      material.depthTest = false; material.transparent = true; helper.renderOrder = 5; scene.add(helper)
      namedParts = modelParts(root)
      if (interactive) {
        portableParts = glbParts(root, object => gltf.parser.associations.get(object)?.nodes, gltf.parser.json.nodes ?? [])
        portableNames = Object.keys(portableParts.labels)
      }
      loadedInfo = { triangles: Math.round(triangles), meshes, bones, parts: namedParts, dimensions: '', dimensions_m: size,
        animations: clips.map((clip, index) => clip.name || '动画 ' + (index + 1)), sourceAnimations: clips.map(clip => clip.name), durations: clips.map(clip => clip.duration) }
      if (!sync?.playback) {
        playbackRef.current = { ...idlePlayback(), clip: isAvatar ? null : loadedInfo.animations[0] ?? null, duration: isAvatar ? 0 : clips[0]?.duration ?? 0 }
        setPlayback(playbackRef.current)
      }
      applyEdit(); updateOverlay(); updateMotion()
      const saved = cameraKey ? readCamera(sessionStorage.getItem(cameraKey), settingsRef.current.view) : null
      if (saved) {
        camera.position.fromArray(saved.position); camera.up.fromArray(saved.up); camera.zoom = saved.zoom
        controls.target.fromArray(saved.target); camera.updateProjectionMatrix(); controls.update()
      }
      if (capture) capture.current = () => new Promise((resolve, reject) => {
        renderer.render(scene, camera)
        renderer.domElement.toBlob(blob => blob ? resolve(blob) : reject(new Error('无法保存当前 3D 视图')), 'image/png')
      })
      setStatus('ready')
    }, undefined, failure => {
      if (disposed) return
      setError(failure instanceof Error ? failure.message : '模型内容无法解析'); setStatus('error')
    })
    let previousFrame = performance.now()
    renderer.setAnimationLoop(now => {
      const delta = (now - previousFrame) / 1000; previousFrame = now
      const avatar = avatarRef.current, options = avatarOptionsRef.current
      let restoreMotion: (() => void) | undefined
      let correction = ''
      if (mixer && root && loadedInfo) {
        const playing = playbackRef.current
        const index = playing.clip === null ? -1 : loadedInfo.animations.indexOf(playing.clip)
        const selected = clips[index]
        if (selected !== activeClip) {
          mixer.stopAllAction(); activeClip = selected
          if (avatar) resetAvatarPose(avatar.vrm, !!selected && externalClips.has(selected))
          if (selected) mixer.clipAction(selected).reset().play()
          else root.traverse(object => { if ((object as THREE.SkinnedMesh).isSkinnedMesh) (object as THREE.SkinnedMesh).pose() })
          avatarRef.current?.reset()
        }
        if (selected) {
          const seconds = playbackTime(playing, now, selected.duration)
          if (reviewRef.current) poseClip(mixer, selected, seconds)
          else mixer.setTime(seconds)
        }
        if (avatar && selected && externalClips.has(selected) && motionRef.current) {
          const adjustment = motionRef.current
          const plan = adjustment.plantFeet ? footContacts(avatar.vrm, selected) : undefined
          const applied = adjustMotion(avatar.vrm, adjustment, playbackTime(playing, now, selected.duration), plan)
          restoreMotion = applied.restore
          correction = adjustment.plantFeet && !plan?.contacts.length ? '未识别到足够长的接地区间，当前未锁定脚底。' : applied.clamped ? '脚底目标超出腿部可达范围，请减小高度偏移并检查姿态。' : ''
        }
        if (now - lastClock > 100) { lastClock = now; setTime(playbackTime(playing, now)); setCorrectionStatus(correction) }
      }
      if (avatar) {
        avatar.setPhysics(options.physics)
        try { avatar.update(delta, options.expression, options.strength) } finally { restoreMotion?.() }
      }
      controls.update(); renderer.render(scene, camera)
    })
    return () => {
      if (capture) capture.current = null
      partInspection?.dispose()
      clearRegion()
      if (cameraKey && root) sessionStorage.setItem(cameraKey, JSON.stringify({ view: settingsRef.current.view,
        position: camera.position.toArray(), target: controls.target.toArray(), up: camera.up.toArray(), zoom: camera.zoom }))
      disposed = true; observer.disconnect(); renderer.setAnimationLoop(null); unsubscribe?.(); sync?.remove(identity)
      controlsRef.current = null; reviewRef.current = null; infoCallback.current?.(null); clearOverlay()
      mixer?.stopAllAction(); if (root) { mixer?.uncacheRoot(root); if (isAvatar) VRMUtils.deepDispose(root); else disposeObject(root) }
      avatarRef.current = null
      if (helper) { helper.geometry.dispose(); (helper.material as THREE.Material).dispose() }
      controls.dispose(); grid?.dispose(); draco.dispose(); environment.dispose(); pmrem.dispose(); renderer.dispose(); renderer.domElement.remove()
    }
  }, [url, interactive, sync, identity, isAvatar, cameraKey, preserveOrigin, capture])

  useEffect(() => { controlsRef.current?.apply() }, [settings.grid, settings.wireframe, settings.auto_rotate, settings.exposure, skeleton])
  useEffect(() => { controlsRef.current?.apply(true) }, [settings.view, resetView])
  useEffect(() => { controlsRef.current?.edit() }, [edit, portableEdit])
  useEffect(() => { controlsRef.current?.inspect() }, [inspection])
  useEffect(() => { controlsRef.current?.overlay() }, [overlayResource.url, reference?.opacity, reference?.height_m, reference?.horizontal, reference?.floor])
  useEffect(() => { controlsRef.current?.motion() }, [motionResource.url, motion?.id, motion?.clipIndex])

  const clipIndex = info?.animations.indexOf(playback.clip ?? '') ?? -1
  return <div className={'model-viewer' + (interactive ? ' model-viewer-studio' : '') + (isAvatar ? ' model-viewer-avatar' : '')}>
    <div className="model-viewer-canvas" ref={hostRef} />
    {status === 'loading' && !resourceError && <div className="model-viewer-overlay">模型加载中…</div>}
    {(status === 'error' || resourceError) && <div className="model-viewer-overlay error"><span>加载失败：{resourceError || error}</span>{resourceError && <button onClick={retry}>重新加载</button>}</div>}
    {overlayResource.error && <p className="model-reference-error">参考图加载失败：{overlayResource.error}</p>}
    {interactive && <div className="model-viewer-playback">
      {status === 'ready' && info && info.animations.length > 0 && <div className="model-viewer-animation">
        <button aria-label={playback.playing ? '暂停模型动画' : '播放模型动画'} disabled={clipIndex < 0} onClick={() => changePlayback({ playing: !playback.playing })}>{playback.playing ? <Pause size={15} /> : <Play size={15} />}</button>
        <select aria-label="模型动画" value={clipIndex} onChange={e => { const index = Number(e.target.value); changePlayback({ clip: info.animations[index] ?? null, duration: info.durations[index] ?? 0, time: 0 }) }}>
          <option value={-1}>静止姿势</option>{info.animations.map((name, index) => <option key={index} value={index}>{info.animationLabels?.[index] ?? name}</option>)}
        </select>
        <select aria-label="动画播放速度" value={playback.speed} onChange={e => changePlayback({ speed: Number(e.target.value) })}>{[.25, .5, 1, 2].map(speed => <option key={speed} value={speed}>{speed}×</option>)}</select>
        <input aria-label="动画时间" type="range" min={0} max={playback.duration || 1} step={reviewRef.current ? .001 : .01} disabled={clipIndex < 0} value={Math.min(time, playback.duration)} onChange={e => changePlayback({ time: Number(e.target.value), playing: false })} />
        <span>{time.toFixed(reviewRef.current && !playback.playing ? 3 : 1)} s</span>
        {reviewRef.current && clipIndex >= 0 && <MotionCheck key={`${url}:${clipIndex}`} review={reviewRef.current} index={clipIndex}
          seek={seconds => changePlayback({ time: seconds, duration: info.durations[clipIndex], playing: false })} />}
      </div>}
      {motion && <p className={'model-motion-status'+(motionError || motionResource.error ? ' error' : '')}>
        {!isAvatar ? '此预览为 GLB；VRMA 重定向需要 VRM 角色。' : motionError || motionResource.error || motionStatus}{correctionStatus && ' · ' + correctionStatus}</p>}
    </div>}
    {status === 'ready' && info && <>
      {interactive && <div className="model-inspection-info" data-dimensions-m={info.dimensions_m.join(',')}><span>{info.dimensions} m · {info.triangles.toLocaleString()} 三角面</span>
        {info.bones > 0 && <label><input type="checkbox" aria-label="显示模型骨架" checked={skeleton} onChange={e => {
          setSkeleton(e.target.checked); sync?.setSkeleton(identity, e.target.checked)
        }} />骨架</label>}</div>}
      {!interactive && <div className="model-viewer-stats">{info.dimensions} · {info.triangles.toLocaleString()} 三角面 · 左键旋转 / 右键平移 / 滚轮缩放</div>}
      {interactive && avatarInfo && <AvatarControls info={avatarInfo} value={avatarOptions} change={setAvatarOptions}
        reset={() => avatarRef.current?.reset()} nudge={() => avatarRef.current?.nudge(info.dimensions_m[1] * .08)} />}
    </>}
  </div>
}
