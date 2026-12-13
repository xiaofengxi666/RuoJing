import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import type { BlockoutScene, BlockoutSlot, CatalogAsset, Vec3 } from '../../canvas-blockout-scene'
import { slotSize, slotCenter, fitTransform, roleColors } from '../../canvas-blockout-scene'

type Props = {
  scene: BlockoutScene
  catalog: CatalogAsset[]
  /** Base URL of the built-in library, e.g. "/asset-library/". */
  libraryBase: string
  /** slotId → loadable URL of the Blender-fitted GLB (already placed in world space). */
  fittedUrls: Record<string, string>
  selected?: string | null
  onSelect?: (slotId: string | null) => void
}

const PICKED = 0xffd27a

function disposeObject(root: THREE.Object3D) {
  root.traverse(object => {
    const mesh = object as THREE.Mesh
    if (!mesh.geometry) return
    mesh.geometry.dispose()
    for (const m of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) m?.dispose()
  })
}

function boxEdges(lo: THREE.Vector3, hi: THREE.Vector3, color: number, opacity: number) {
  const size = hi.clone().sub(lo), centre = lo.clone().add(hi).multiplyScalar(0.5)
  const shape = new THREE.BoxGeometry(Math.max(size.x, 0.02), Math.max(size.y, 0.02), Math.max(size.z, 0.02))
  const lines = new THREE.LineSegments(new THREE.EdgesGeometry(shape), new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false }))
  shape.dispose(); lines.position.copy(centre); lines.renderOrder = 4
  return lines
}

function greyBox(slot: BlockoutSlot) {
  const size = slotSize(slot)
  const color = roleColors[slot.role ?? 'scenery']
  const box = new THREE.Mesh(new THREE.BoxGeometry(Math.max(size[0], 0.02), Math.max(size[1], 0.02), Math.max(size[2], 0.02)),
    new THREE.MeshStandardMaterial({ color, roughness: 0.9, transparent: true, opacity: 0.45, depthWrite: false }))
  box.position.set(...slotCenter(slot))
  box.userData.baseColor = color
  const [lo, hi] = slot.bbox
  const edges = boxEdges(new THREE.Vector3(...lo), new THREE.Vector3(...hi), color, 0.9)
  edges.position.set(0, 0, 0); edges.userData.baseColor = color
  box.add(edges)
  return box
}

/** Grey translucent boxes for open slots, GLB models for replaced ones; click a slot to select it. */
export default function BlockoutViewer({ scene, catalog, libraryBase, fittedUrls, selected, onSelect }: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState('')
  const latest = useRef({ scene, catalog, libraryBase, fittedUrls, selected }); latest.current = { scene, catalog, libraryBase, fittedUrls, selected }
  const selectCb = useRef(onSelect); selectCb.current = onSelect
  const updateRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    let renderer: THREE.WebGLRenderer
    try { renderer = new THREE.WebGLRenderer({ antialias: true }) }
    catch { setFailed('当前环境无法创建 3D 视图，请启用浏览器硬件加速'); return }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.outputColorSpace = THREE.SRGBColorSpace
    host.appendChild(renderer.domElement)
    const three = new THREE.Scene()
    three.background = new THREE.Color(0x1b1e24)
    const pmrem = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment()
    const env = pmrem.fromScene(room, 0.04); room.dispose(); three.environment = env.texture
    three.add(new THREE.HemisphereLight(0xffffff, 0x4a4660, 1.2))
    const sun = new THREE.DirectionalLight(0xfff3e6, 1.6); sun.position.set(4, 8, 5); three.add(sun)
    const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 5000)
    const controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    const world = new THREE.Group(); three.add(world)
    const loader = new GLTFLoader()
    let grid: THREE.GridHelper | null = null, picked: THREE.LineSegments | null = null
    let disposed = false, framedFor = ''
    // One holder group per slot; its signature says when the slot must be rebuilt.
    const holders = new Map<string, { group: THREE.Group; signature: string }>()

    const frameAll = () => {
      const bounds = new THREE.Box3()
      for (const slot of latest.current.scene.slots) bounds.expandByPoint(new THREE.Vector3(...slot.bbox[0])).expandByPoint(new THREE.Vector3(...slot.bbox[1]))
      if (bounds.isEmpty()) bounds.set(new THREE.Vector3(-1, 0, -1), new THREE.Vector3(1, 1, 1))
      const size = bounds.getSize(new THREE.Vector3()), centre = bounds.getCenter(new THREE.Vector3())
      if (grid) { three.remove(grid); grid.dispose() }
      const span = Math.max(size.x, size.z, 2) * 1.6
      grid = new THREE.GridHelper(span, Math.max(8, Math.round(span)), 0x414458, 0x252735)
      grid.position.set(centre.x, Math.min(bounds.min.y, 0), centre.z); three.add(grid)
      const radius = Math.max(size.length() / 2, 0.6)
      const distance = radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.15
      camera.position.copy(centre).add(new THREE.Vector3(1, 0.85, 1.25).normalize().multiplyScalar(distance))
      camera.near = distance / 1000; camera.far = distance * 100; camera.updateProjectionMatrix()
      controls.target.copy(centre); controls.update()
    }

    const fill = (slot: BlockoutSlot, group: THREE.Group) => {
      const { catalog: assets, libraryBase: base, fittedUrls: fitted } = latest.current
      const asset = slot.replacedWith ? assets.find(a => a.id === slot.replacedWith) : undefined
      const fittedUrl = slot.fittedAssetId ? fitted[slot.id] : undefined
      if (!asset && !fittedUrl) { group.add(greyBox(slot)); return }
      const fallback = () => { if (!disposed && holders.get(slot.id)?.group === group) group.add(greyBox(slot)) }
      if (fittedUrl) {
        // Blender already scaled and placed this GLB inside the slot box.
        loader.load(fittedUrl, gltf => {
          if (disposed || holders.get(slot.id)?.group !== group) { disposeObject(gltf.scene); return }
          group.add(gltf.scene)
        }, undefined, fallback)
        return
      }
      loader.load(base + asset!.model, gltf => {
        if (disposed || holders.get(slot.id)?.group !== group) { disposeObject(gltf.scene); return }
        const model = gltf.scene
        const box = new THREE.Box3().setFromObject(model), size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3())
        const t = fitTransform(slot, size.toArray() as Vec3)
        model.position.sub(new THREE.Vector3(centre.x, box.min.y, centre.z))
        const placed = new THREE.Group(); placed.add(model)
        placed.scale.setScalar(t.scale); placed.rotation.y = t.rotationY
        placed.position.set(t.position[0], t.position[1] - size.y * t.scale / 2, t.position[2])
        group.add(placed)
      }, undefined, fallback)
    }

    const highlight = () => {
      const { scene: current, selected: id } = latest.current
      for (const [slotId, { group }] of holders) group.traverse(o => {
        if (o.userData.baseColor === undefined) return
        const material = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | THREE.LineBasicMaterial
        material.color.setHex(slotId === id ? PICKED : o.userData.baseColor)
      })
      if (picked) { three.remove(picked); disposeObject(picked); picked = null }
      const slot = current.slots.find(s => s.id === id)
      if (slot) { picked = boxEdges(new THREE.Vector3(...slot.bbox[0]), new THREE.Vector3(...slot.bbox[1]), PICKED, 1); three.add(picked) }
    }

    const update = () => {
      const { scene: current, fittedUrls: fitted } = latest.current
      const seen = new Set<string>()
      for (const slot of current.slots) {
        seen.add(slot.id)
        const signature = JSON.stringify([slot.bbox, slot.role, slot.anchor, slot.rotationY, slot.replacedWith ?? '', slot.fittedAssetId ?? '', fitted[slot.id] ? 1 : 0])
        const existing = holders.get(slot.id)
        if (existing?.signature === signature) continue
        if (existing) { world.remove(existing.group); disposeObject(existing.group) }
        const group = new THREE.Group(); group.userData.slotId = slot.id
        holders.set(slot.id, { group, signature }); world.add(group)
        fill(slot, group)
      }
      for (const [slotId, { group }] of holders) if (!seen.has(slotId)) { world.remove(group); disposeObject(group); holders.delete(slotId) }
      // Reframe only when the set of slots changes (a new plan), not on every replacement.
      const layout = current.slots.map(s => s.id + JSON.stringify(s.bbox)).join('|')
      if (layout !== framedFor) { framedFor = layout; frameAll() }
      highlight()
    }
    updateRef.current = update
    update()

    const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2()
    let downAt: [number, number] | null = null
    const onDown = (event: PointerEvent) => { downAt = [event.clientX, event.clientY] }
    const onUp = (event: PointerEvent) => {
      // A drag orbits the camera; only a still click picks.
      if (!downAt || Math.hypot(event.clientX - downAt[0], event.clientY - downAt[1]) > 4) return
      const rect = renderer.domElement.getBoundingClientRect()
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1)
      raycaster.setFromCamera(pointer, camera)
      for (const hit of raycaster.intersectObjects(world.children, true)) {
        if (!(hit.object as THREE.Mesh).isMesh) continue
        let node: THREE.Object3D | null = hit.object
        while (node && !node.userData.slotId) node = node.parent
        if (node) { selectCb.current?.(node.userData.slotId as string); return }
      }
      selectCb.current?.(null)
    }
    renderer.domElement.addEventListener('pointerdown', onDown)
    renderer.domElement.addEventListener('pointerup', onUp)

    const resize = () => {
      const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight)
      renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix()
    }
    resize(); const observer = new ResizeObserver(resize); observer.observe(host)
    renderer.setAnimationLoop(() => { controls.update(); renderer.render(three, camera) })

    return () => {
      disposed = true; updateRef.current = null
      renderer.setAnimationLoop(null); observer.disconnect()
      renderer.domElement.removeEventListener('pointerdown', onDown)
      renderer.domElement.removeEventListener('pointerup', onUp)
      for (const { group } of holders.values()) disposeObject(group)
      if (picked) disposeObject(picked)
      controls.dispose(); grid?.dispose(); env.dispose(); pmrem.dispose(); renderer.dispose(); renderer.domElement.remove()
    }
  }, [])

  useEffect(() => { updateRef.current?.() }, [scene, catalog, libraryBase, fittedUrls, selected])

  return <div className="bw-viewer">
    <div ref={hostRef} className="bw-viewer-canvas" />
    {failed && <div className="model-viewer-overlay error">{failed}</div>}
  </div>
}
