// 场景：山顶草台、绕台小溪、石径、松林、五座传送阵，以及从山下拉上来的缆绳。
import * as THREE from 'three'
import { rules } from './rules.js'
import { cabinGeometry, pineGeometry, rockGeometry, stationGeometry } from './models.js'

function canvasTexture(w, h, draw, repeat) {
  const canvas = document.createElement('canvas')
  canvas.width = w; canvas.height = h
  draw(canvas.getContext('2d'), w, h)
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.anisotropy = 8
  if (repeat) { texture.wrapS = texture.wrapT = THREE.RepeatWrapping; texture.repeat.set(repeat, repeat) }
  return texture
}

let seed = 77
const rnd = () => ((seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) / 4294967296)

export function createWorld() {
  const scene = new THREE.Scene()
  scene.background = new THREE.Color('#2f4f58')
  scene.fog = new THREE.Fog('#3a5c63', 26, 62)

  scene.add(new THREE.HemisphereLight('#cfe9ff', '#3c5a3a', 1.25))
  const sun = new THREE.DirectionalLight('#fff1d6', 2.3)
  sun.position.set(-10, 22, 12)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow.camera, { left: -20, right: 20, top: 20, bottom: -20, near: 1, far: 60 })
  sun.shadow.bias = -0.0006
  scene.add(sun, sun.target)

  // 草地：斑驳的色块和小花。
  const grass = canvasTexture(512, 512, (c, w, h) => {
    c.fillStyle = '#4f8a4c'; c.fillRect(0, 0, w, h)
    for (let i = 0; i < 260; i++) {
      c.fillStyle = ['#5a9654', '#467f45', '#62a05b', '#3f7440'][i % 4]
      c.globalAlpha = 0.35
      c.beginPath(); c.ellipse(rnd() * w, rnd() * h, 10 + rnd() * 40, 6 + rnd() * 24, rnd() * 3, 0, Math.PI * 2); c.fill()
    }
    c.globalAlpha = 0.9
    for (let i = 0; i < 90; i++) {
      c.fillStyle = ['#f6e27a', '#ffffff', '#f3a6c8'][i % 3]
      c.beginPath(); c.arc(rnd() * w, rnd() * h, 1.6 + rnd() * 1.6, 0, Math.PI * 2); c.fill()
    }
  }, 6)
  const ground = new THREE.Mesh(new THREE.CircleGeometry(60, 64), new THREE.MeshStandardMaterial({ map: grass, roughness: 0.95 }))
  ground.rotation.x = -Math.PI / 2
  ground.receiveShadow = true
  scene.add(ground)

  // 山台边缘：一圈浅色石沿，外面是深色的崖下草坡。
  const rim = new THREE.Mesh(new THREE.RingGeometry(rules.arena + 0.3, rules.arena + 1.1, 72),
    new THREE.MeshStandardMaterial({ color: '#8fa39a', roughness: 0.9 }))
  rim.rotation.x = -Math.PI / 2; rim.position.y = 0.02; rim.receiveShadow = true
  const dusk = new THREE.Mesh(new THREE.RingGeometry(rules.arena + 1.1, 60, 72),
    new THREE.MeshStandardMaterial({ color: '#2c5a3f', roughness: 1 }))
  dusk.rotation.x = -Math.PI / 2; dusk.position.y = 0.015
  scene.add(rim, dusk)

  // 小溪：从左上斜穿到右侧，绕过山台北缘。
  const river = new THREE.Mesh(new THREE.TorusGeometry(22, 2.2, 3, 64, Math.PI * 0.9),
    new THREE.MeshStandardMaterial({ color: '#4fa6d8', roughness: 0.25, metalness: 0.1, emissive: '#123a55' }))
  river.rotation.x = -Math.PI / 2; river.rotation.z = Math.PI * 0.05
  river.scale.set(1, 1, 0.02); river.position.y = 0.03
  scene.add(river)

  // 石径：从站房通往每座传送阵。
  const pathMat = new THREE.MeshStandardMaterial({ color: '#8b8aa0', roughness: 0.95 })
  const flagstone = new THREE.CylinderGeometry(0.42, 0.46, 0.08, 7)
  const stones = new THREE.InstancedMesh(flagstone, pathMat, rules.portals.length * 14)
  const m = new THREE.Matrix4()
  let k = 0
  for (const [px, pz] of rules.portals) {
    const len = Math.hypot(px, pz)
    for (let i = 0; i < 14; i++) {
      const t = 0.22 + i / 14 * 0.7
      const j = (rnd() - 0.5) * 0.5
      m.compose(new THREE.Vector3(px * t - pz / len * j, 0.04, pz * t + px / len * j),
        new THREE.Quaternion().setFromEuler(new THREE.Euler(0, rnd() * 3, 0)), new THREE.Vector3(0.8 + rnd() * 0.5, 1, 0.8 + rnd() * 0.5))
      stones.setMatrixAt(k++, m)
    }
  }
  stones.receiveShadow = true
  scene.add(stones)

  // 松树和石头：围在山台外圈，台内留出空地。
  const pines = new THREE.InstancedMesh(pineGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, flatShading: true }), 90)
  for (let i = 0; i < 90; i++) {
    const a = rnd() * Math.PI * 2, r = rules.arena + 1.8 + rnd() * 16
    const s = 0.8 + rnd() * 0.9
    m.compose(new THREE.Vector3(Math.cos(a) * r, 0, Math.sin(a) * r), new THREE.Quaternion().setFromEuler(new THREE.Euler(0, rnd() * 6, 0)), new THREE.Vector3(s, s * (0.9 + rnd() * 0.4), s))
    pines.setMatrixAt(i, m)
  }
  pines.castShadow = true
  const rocks = new THREE.InstancedMesh(rockGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9, flatShading: true }), 26)
  for (let i = 0; i < 26; i++) {
    const inside = i < 8
    const a = rnd() * Math.PI * 2, r = inside ? 6 + rnd() * 8 : rules.arena + 1 + rnd() * 10
    const s = inside ? 0.5 + rnd() * 0.4 : 0.8 + rnd() * 1.2
    m.compose(new THREE.Vector3(Math.cos(a) * r, 0, Math.sin(a) * r), new THREE.Quaternion().setFromEuler(new THREE.Euler(0, rnd() * 6, 0)), new THREE.Vector3(s, s, s))
    rocks.setMatrixAt(i, m)
  }
  rocks.castShadow = rocks.receiveShadow = true
  scene.add(pines, rocks)

  // 站房
  const station = new THREE.Mesh(stationGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.75, flatShading: true }))
  station.castShadow = station.receiveShadow = true
  scene.add(station)
  const lamp = new THREE.PointLight('#ffcf7a', 6, 9, 1.6)
  lamp.position.set(0, 1.6, 2.2)
  scene.add(lamp)

  // 缆绳：从站房顶的绳轮向右下方延伸出画面；缆车在两波之间沿绳进站。
  const cableFrom = new THREE.Vector3(1.45, 2.4, -0.4)
  const cableTo = new THREE.Vector3(34, 12, 22)
  const cable = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, cableFrom.distanceTo(cableTo), 5),
    new THREE.MeshBasicMaterial({ color: '#222831' }))
  cable.position.copy(cableFrom).lerp(cableTo, 0.5)
  cable.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), cableTo.clone().sub(cableFrom).normalize())
  scene.add(cable)
  const cabin = new THREE.Mesh(cabinGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.6, flatShading: true }))
  cabin.castShadow = true
  cabin.visible = false
  scene.add(cabin)

  // 传送阵：地面红色符环，刷怪前亮起。
  const runeTex = canvasTexture(256, 256, (c, w, h) => {
    c.translate(w / 2, h / 2)
    c.strokeStyle = '#ffffff'
    c.lineWidth = 10; c.beginPath(); c.arc(0, 0, 110, 0, Math.PI * 2); c.stroke()
    c.lineWidth = 5; c.beginPath(); c.arc(0, 0, 84, 0, Math.PI * 2); c.stroke()
    for (let i = 0; i < 12; i++) {
      c.rotate(Math.PI / 6)
      c.fillStyle = '#ffffff'
      c.fillRect(-4, -104, 8, 18)
    }
    c.lineWidth = 4
    c.beginPath()
    for (let i = 0; i <= 3; i++) { const a = i / 3 * Math.PI * 2 - Math.PI / 2; c.lineTo(Math.cos(a) * 70, Math.sin(a) * 70) }
    c.stroke()
  })
  const portals = rules.portals.map(([x, z]) => {
    const mat = new THREE.MeshBasicMaterial({ map: runeTex, color: new THREE.Color(2.4, 0.5, 0.35), transparent: true, opacity: 0.25, depthWrite: false, toneMapped: false })
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 3.2), mat)
    mesh.rotation.x = -Math.PI / 2
    mesh.position.set(x, 0.06, z)
    const glow = new THREE.PointLight('#ff4a2e', 0, 7, 1.8)
    glow.position.set(x, 1, z)
    scene.add(mesh, glow)
    return { mesh, glow, heat: 0 }
  })

  return {
    scene, sun,
    station,
    // 0..1 的缆车进度：0 在画外，1 停在站房绳轮下。
    cabin(progress) {
      cabin.visible = progress > 0.001
      if (!cabin.visible) return
      const p = cableTo.clone().lerp(cableFrom, Math.min(1, progress) * 0.94)
      cabin.position.set(p.x, p.y - 0.6, p.z)
      cabin.rotation.y = -0.6
    },
    // heat：0 熄灭，0..1 预警，>1 正在刷怪。
    portal(index, heat) { portals[index].heat = heat },
    update(time) {
      for (const p of portals) {
        const h = Math.min(1.4, p.heat)
        p.mesh.material.opacity = 0.18 + h * 0.6 + (h > 0 ? Math.sin(time * 10) * 0.08 * h : 0)
        p.mesh.rotation.z = time * (0.4 + h)
        p.mesh.scale.setScalar(1 + h * 0.15)
        p.glow.intensity = h * 9
      }
    },
  }
}
