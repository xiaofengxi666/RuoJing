import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import { useResourceUrl } from './Resource'

type Props = { url: string }

/** Minimal glTF/GLB viewer: orbit controls, studio lighting, auto-framing and a ground grid. */
export default function ModelViewer({ url: path }: Props) {
  const { url, error: resourceError } = useResourceUrl(path)
  const hostRef = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [stats, setStats] = useState('')

  useEffect(() => {
    const host = hostRef.current
    if (!host || !url) return
    setStatus('loading')

    const renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.outputColorSpace = THREE.SRGBColorSpace
    host.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    scene.background = new THREE.Color(0x1b1e24)
    const pmrem = new THREE.PMREMGenerator(renderer)
    const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
    scene.environment = envTex

    const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 1000)
    camera.position.set(2, 1.5, 3)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = true

    let grid: THREE.GridHelper | null = new THREE.GridHelper(10, 20, 0x3a4150, 0x2a2f3a)
    scene.add(grid)

    const resize = () => {
      const w = host.clientWidth || 1
      const h = host.clientHeight || 1
      renderer.setSize(w, h, false)
      camera.aspect = w / h
      camera.updateProjectionMatrix()
    }
    resize()
    const ro = new ResizeObserver(resize)
    ro.observe(host)

    let disposed = false
    let root: THREE.Object3D | null = null
    new GLTFLoader().load(
      url,
      (gltf) => {
        if (disposed) return
        root = gltf.scene
        scene.add(root)

        // Frame the bounding box.
        const box = new THREE.Box3().setFromObject(root)
        if (box.isEmpty()) box.set(new THREE.Vector3(-0.5, -0.5, -0.5), new THREE.Vector3(0.5, 0.5, 0.5))
        const size = box.getSize(new THREE.Vector3())
        const center = box.getCenter(new THREE.Vector3())
        const radius = Math.max(size.length() / 2, 1e-3)
        const dist = radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2))
        const dir = new THREE.Vector3(1, 0.7, 1.3).normalize()
        camera.position.copy(center).addScaledVector(dir, dist * 1.05)
        camera.near = dist / 100
        camera.far = dist * 100
        camera.updateProjectionMatrix()
        controls.target.copy(center)
        controls.update()

        // Ground grid sized to the model, sitting at its base.
        if (grid) {
          scene.remove(grid)
          grid.dispose()
        }
        const span = Math.max(size.x, size.z, 1e-3) * 3
        grid = new THREE.GridHelper(span, 20, 0x3a4150, 0x2a2f3a)
        grid.position.set(center.x, box.min.y, center.z)
        scene.add(grid)

        let tris = 0
        root.traverse((o) => {
          const m = o as THREE.Mesh
          if (m.isMesh && m.geometry) {
            const g = m.geometry
            tris += (g.index ? g.index.count : g.attributes.position?.count ?? 0) / 3
          }
        })
        setStats(`${size.x.toFixed(2)} × ${size.y.toFixed(2)} × ${size.z.toFixed(2)} · ${Math.round(tris).toLocaleString()} 三角面`)
        setStatus('ready')
      },
      undefined,
      (err) => {
        if (disposed) return
        setError(err instanceof Error ? err.message : String(err))
        setStatus('error')
      },
    )

    renderer.setAnimationLoop(() => {
      controls.update()
      renderer.render(scene, camera)
    })

    return () => {
      disposed = true
      ro.disconnect()
      renderer.setAnimationLoop(null)
      controls.dispose()
      root?.traverse((o) => {
        const m = o as THREE.Mesh
        if (!m.isMesh) return
        m.geometry?.dispose()
        const mats = Array.isArray(m.material) ? m.material : [m.material]
        mats.forEach((mat) => {
          if (!mat) return
          Object.values(mat).forEach((v) => v instanceof THREE.Texture && v.dispose())
          mat.dispose()
        })
      })
      grid?.dispose()
      envTex.dispose()
      pmrem.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    }
  }, [url])

  return (
    <div className="model-viewer">
      <div className="model-viewer-canvas" ref={hostRef} />
      {status === 'loading' && !resourceError && <div className="model-viewer-overlay">模型加载中…</div>}
      {(status === 'error' || resourceError) && <div className="model-viewer-overlay error">加载失败：{resourceError || error}</div>}
      {status === 'ready' && <div className="model-viewer-stats">{stats} · 左键旋转 / 右键平移 / 滚轮缩放</div>}
    </div>
  )
}
