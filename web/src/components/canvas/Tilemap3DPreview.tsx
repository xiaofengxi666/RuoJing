import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { elevationAt, TERRAINS } from '../../canvas-tilemap'
import type { CanvasStampKind, CanvasTerrain, CanvasTilemap } from '../../types'

const PIXELS_PER_WORLD_UNIT = 25.46
const ELEVATION = Math.PI / 6

function tileHeight(map: CanvasTilemap, x: number, y: number) {
  const terrain = map.tiles[y * map.cols + x] as CanvasTerrain
  const base = terrain === 'x' ? 0.98 : terrain === 'd' ? 0.42 : terrain === 'w' ? 0.12 : 0.27
  return base + elevationAt(map, x, y) * 0.42
}

function addStamp(scene: THREE.Object3D, kind: CanvasStampKind, x: number, z: number, ground: number) {
  const group = new THREE.Group()
  const material = (color: string, roughness = 0.8, emissive?: string) => new THREE.MeshStandardMaterial({
    color,
    roughness,
    emissive: emissive ?? '#000000',
    emissiveIntensity: 0.45,
  })
  const addMesh = (geometry: THREE.BufferGeometry, color: string, position: [number, number, number], scale?: [number, number, number], emissive?: string) => {
    const mesh = new THREE.Mesh(geometry, material(color, 0.8, emissive))
    mesh.position.set(...position)
    if (scale) mesh.scale.set(...scale)
    mesh.castShadow = true
    mesh.receiveShadow = true
    group.add(mesh)
    return mesh
  }
  const trunk = '#795438'
  if (kind === 'tree') {
    addMesh(new THREE.CylinderGeometry(0.08, 0.11, 0.42, 7), trunk, [0, ground + 0.2, 0])
    addMesh(new THREE.SphereGeometry(0.34, 10, 8), '#4a9a5e', [0, ground + 0.57, 0])
    addMesh(new THREE.SphereGeometry(0.22, 9, 7), '#68b879', [-0.16, ground + 0.69, 0.1])
  } else if (kind === 'pine') {
    addMesh(new THREE.CylinderGeometry(0.07, 0.1, 0.38, 6), trunk, [0, ground + 0.18, 0])
    addMesh(new THREE.ConeGeometry(0.38, 0.66, 7), '#36774f', [0, ground + 0.48, 0])
    addMesh(new THREE.ConeGeometry(0.28, 0.58, 7), '#4b9665', [0, ground + 0.84, 0])
  } else if (kind === 'flower') {
    addMesh(new THREE.CylinderGeometry(0.025, 0.025, 0.18, 5), '#36774f', [-0.16, ground + 0.09, 0])
    addMesh(new THREE.CylinderGeometry(0.025, 0.025, 0.2, 5), '#36774f', [0.15, ground + 0.1, -0.08])
    addMesh(new THREE.SphereGeometry(0.11, 7, 6), '#ed8ca6', [-0.16, ground + 0.2, 0])
    addMesh(new THREE.SphereGeometry(0.11, 7, 6), '#f1ce4b', [0.15, ground + 0.21, -0.08])
    addMesh(new THREE.SphereGeometry(0.1, 7, 6), '#f4a36d', [0.03, ground + 0.17, 0.17])
  } else if (kind === 'lamp') {
    addMesh(new THREE.CylinderGeometry(0.04, 0.06, 0.72, 6), '#4d5558', [0, ground + 0.36, 0])
    addMesh(new THREE.SphereGeometry(0.12, 8, 6), '#ffe59a', [0, ground + 0.76, 0], undefined, '#dfad48')
  } else if (kind === 'well') {
    addMesh(new THREE.CylinderGeometry(0.3, 0.3, 0.18, 10, 1, true), '#929a94', [0, ground + 0.09, 0])
    addMesh(new THREE.CylinderGeometry(0.23, 0.23, 0.025, 10), '#3988a7', [0, ground + 0.16, 0])
    addMesh(new THREE.BoxGeometry(0.62, 0.07, 0.1), '#936c43', [0, ground + 0.72, -0.24])
    addMesh(new THREE.BoxGeometry(0.62, 0.07, 0.1), '#936c43', [0, ground + 0.72, 0.24])
  } else if (kind === 'boat') {
    addMesh(new THREE.BoxGeometry(0.68, 0.16, 0.32), '#a86435', [0, ground + 0.1, 0])
    addMesh(new THREE.BoxGeometry(0.05, 0.72, 0.05), '#76583c', [0, ground + 0.49, 0])
    const sail = addMesh(new THREE.PlaneGeometry(0.34, 0.47), '#fff3d9', [0.18, ground + 0.49, 0])
    sail.rotation.y = -Math.PI / 2
  } else if (kind === 'crate') {
    addMesh(new THREE.BoxGeometry(0.48, 0.42, 0.48), '#ad7a43', [0, ground + 0.21, 0])
  } else {
    addMesh(new THREE.CylinderGeometry(0.07, 0.1, 0.22, 6), trunk, [0, ground + 0.11, 0])
    addMesh(new THREE.ConeGeometry(0.3, 0.54, 3), '#efc743', [0, ground + 0.43, 0])
  }
  group.position.set(x, 0, z)
  scene.add(group)
}

export default function Tilemap3DPreview({ map, turn, grid }: { map: CanvasTilemap; turn: number; grid: boolean }) {
  const host = useRef<HTMLDivElement>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    const element = host.current
    if (!element) return
    setError(false)
    element.removeAttribute('data-ready')

    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' })
    } catch {
      setError(true)
      return
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.PCFSoftShadowMap
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.05
    element.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    const mapGroup = new THREE.Group()
    mapGroup.rotation.y = -turn * Math.PI / 2
    scene.add(mapGroup)
    scene.add(new THREE.HemisphereLight(0xf5fff2, 0x65765b, 1.7))
    const sun = new THREE.DirectionalLight(0xfff3d6, 2.1)
    sun.position.set(map.cols * 0.6, 24, map.rows * 0.75)
    sun.castShadow = true
    sun.shadow.mapSize.set(1024, 1024)
    sun.shadow.camera.left = -map.cols
    sun.shadow.camera.right = map.cols
    sun.shadow.camera.top = map.rows
    sun.shadow.camera.bottom = -map.rows
    sun.shadow.camera.near = 1
    sun.shadow.camera.far = 80
    sun.shadow.normalBias = 0.035
    scene.add(sun)

    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(map.cols + 2, map.rows + 2),
      new THREE.MeshStandardMaterial({ color: '#698266', roughness: 1 })
    )
    ground.rotation.x = -Math.PI / 2
    ground.position.y = -0.08
    ground.receiveShadow = true
    mapGroup.add(ground)

    const geometry = new THREE.BoxGeometry(1, 1, 1)
    const terrainKinds = Object.keys(TERRAINS) as CanvasTerrain[]
    const indicesByTerrain = new Map(terrainKinds.map(kind => [kind, [] as number[]]))
    for (let index = 0; index < map.tiles.length; index++) {
      const terrain = map.tiles[index] as CanvasTerrain
      indicesByTerrain.get(terrain)?.push(index)
    }
    const heightByIndex = new Float32Array(map.tiles.length)
    for (let index = 0; index < map.tiles.length; index++) {
      heightByIndex[index] = tileHeight(map, index % map.cols, Math.floor(index / map.cols))
    }
    for (const kind of terrainKinds) {
      const indices = indicesByTerrain.get(kind)!
      if (!indices.length) continue
      const mat = new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: kind === 'w' ? 0.42 : 0.9, metalness: kind === 'w' ? 0.03 : 0 })
      const tiles = new THREE.InstancedMesh(geometry, mat, indices.length)
      tiles.castShadow = true
      tiles.receiveShadow = true
      const position = new THREE.Object3D()
      indices.forEach((index, instance) => {
        const x = index % map.cols
        const y = Math.floor(index / map.cols)
        const height = heightByIndex[index]
        position.position.set(x - (map.cols - 1) / 2, height / 2, y - (map.rows - 1) / 2)
        position.scale.set(1, height, 1)
        position.updateMatrix()
        tiles.setMatrixAt(instance, position.matrix)
        const variation = (x * 17 + y * 23) % 7 < 2 ? 1.055 : 0.96
        tiles.setColorAt(instance, new THREE.Color(TERRAINS[kind].color).multiplyScalar(variation))
      })
      tiles.instanceMatrix.needsUpdate = true
      if (tiles.instanceColor) tiles.instanceColor.needsUpdate = true
      mapGroup.add(tiles)
    }

    if (grid) {
      const linePositions: number[] = []
      for (let y = 0; y < map.rows; y++) for (let x = 0; x < map.cols; x++) {
        const height = heightByIndex[y * map.cols + x] + 0.006
        const left = x - map.cols / 2, right = left + 1
        const back = y - map.rows / 2, front = back + 1
        linePositions.push(left, height, back, right, height, back, right, height, back, right, height, front,
          right, height, front, left, height, front, left, height, front, left, height, back)
      }
      const lines = new THREE.BufferGeometry()
      lines.setAttribute('position', new THREE.Float32BufferAttribute(linePositions, 3))
      mapGroup.add(new THREE.LineSegments(lines, new THREE.LineBasicMaterial({ color: '#314c39', transparent: true, opacity: 0.34 })))
    }

    for (const stamp of map.stamps) {
      const x = stamp.x - (map.cols - 1) / 2
      const z = stamp.y - (map.rows - 1) / 2
      addStamp(mapGroup, stamp.kind, x, z, heightByIndex[stamp.y * map.cols + stamp.x])
    }

    const direction = new THREE.Vector3(Math.cos(ELEVATION) / Math.SQRT2, Math.sin(ELEVATION), Math.cos(ELEVATION) / Math.SQRT2)
    const screenUp = new THREE.Vector3(-Math.sin(ELEVATION) / Math.SQRT2, Math.cos(ELEVATION), -Math.sin(ELEVATION) / Math.SQRT2)
    const target = screenUp.clone().multiplyScalar(36 / PIXELS_PER_WORLD_UNIT)
    const distance = Math.max(map.cols, map.rows) * 2.2 + 20
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 250)
    camera.position.copy(target).addScaledVector(direction, distance)
    camera.lookAt(target)

    const resize = () => {
      const width = element.clientWidth
      const height = element.clientHeight
      if (!width || !height) return
      const aspect = width / height
      const frustumHeight = height / PIXELS_PER_WORLD_UNIT
      camera.left = -frustumHeight * aspect / 2
      camera.right = frustumHeight * aspect / 2
      camera.top = frustumHeight / 2
      camera.bottom = -frustumHeight / 2
      camera.updateProjectionMatrix()
      renderer.setSize(width, height, false)
      renderer.render(scene, camera)
      element.dataset.ready = 'true'
    }
    const observer = new ResizeObserver(resize)
    observer.observe(element)
    resize()

    return () => {
      observer.disconnect()
      renderer.dispose()
      renderer.domElement.remove()
    const geometries = new Set<THREE.BufferGeometry>()
    const materials = new Set<THREE.Material>()
    scene.traverse(object => {
        if (object instanceof THREE.Mesh || object instanceof THREE.LineSegments) {
        geometries.add(object.geometry)
        const attached = Array.isArray(object.material) ? object.material : [object.material]
        attached.forEach(material => materials.add(material))
      }
    })
    geometries.forEach(item => item.dispose())
    materials.forEach(item => item.dispose())
    }
  }, [grid, map, turn])

  return <>
    <div ref={host} className="cv-map-three-host" aria-hidden="true" />
    {error && <span className="cv-map-three-error" role="status">3D 预览不可用，已切换为等距预览</span>}
  </>
}
