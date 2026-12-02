// 场景：雾中高架、两侧护栏、远处城区与首领擂台。游戏里的距离 z 对应世界坐标 -z。
import * as THREE from 'three'

export const ROAD = { half: 5, length: 700, lane: 3.4 }

function canvasTexture(w, h, draw, repeat) {
  const canvas = document.createElement('canvas')
  canvas.width = w; canvas.height = h
  draw(canvas.getContext('2d'), w, h)
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.anisotropy = 8
  if (repeat) { texture.wrapS = texture.wrapT = THREE.RepeatWrapping; texture.repeat.set(...repeat) }
  return texture
}

function seeded(seed) {
  let a = seed >>> 0
  return () => ((a = (Math.imul(a, 1664525) + 1013904223) >>> 0) / 4294967296)
}

function concrete(g, w, h) {
  const rnd = seeded(7)
  g.fillStyle = '#788780'; g.fillRect(0, 0, w, h)
  for (let i = 0; i < 900; i++) {
    const v = 150 + rnd() * 60
    g.fillStyle = `rgba(${v},${v - 4},${v - 10},${0.08 + rnd() * 0.12})`
    g.fillRect(rnd() * w, rnd() * h, 2 + rnd() * 10, 2 + rnd() * 10)
  }
  for (let i = 0; i < 14; i++) {
    g.fillStyle = `rgba(70,66,60,${0.05 + rnd() * 0.08})`
    g.beginPath(); g.ellipse(rnd() * w, rnd() * h, 10 + rnd() * 40, 6 + rnd() * 24, rnd() * 3, 0, 7); g.fill()
  }
  g.fillStyle = 'rgba(80,76,70,.55)'; g.fillRect(0, h - 3, w, 3)
  g.fillStyle = 'rgba(253,216,145,.9)'
  for (let y = 0; y < h; y += 64) g.fillRect(w / 2 - 3, y, 6, 34)
}

function hazard(g, w, h) {
  g.fillStyle = '#1c1c1f'; g.fillRect(0, 0, w, h)
  g.fillStyle = '#f2b928'
  for (let x = -h; x < w + h; x += 40) { g.beginPath(); g.moveTo(x, h); g.lineTo(x + 20, h); g.lineTo(x + 20 + h, 0); g.lineTo(x + h, 0); g.fill() }
}

function windows(g, w, h) {
  const rnd = seeded(19)
  g.fillStyle = '#29454b'; g.fillRect(0, 0, w, h)
  for (let y = 6; y < h; y += 14) for (let x = 5; x < w; x += 11) {
    const lit = rnd()
    g.fillStyle = lit > 0.82 ? '#dec392' : lit > 0.7 ? '#83a69a' : '#223d43'
    g.fillRect(x, y, 6, 8)
  }
}

export function createWorld(renderer) {
  const scene = new THREE.Scene()
  const sky = new THREE.Color('#829b95')
  scene.background = sky
  scene.fog = new THREE.Fog(sky, 55, 175)

  const hemi = new THREE.HemisphereLight('#dfe8ff', '#4a4038', 1.25)
  const sun = new THREE.DirectionalLight('#fff1dc', 2.4)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow.camera, { left: -16, right: 16, top: 30, bottom: -24, near: 1, far: 80 })
  sun.shadow.bias = -0.0006
  sun.shadow.normalBias = 0.03
  scene.add(hemi, sun, sun.target)

  const road = new THREE.Mesh(new THREE.BoxGeometry(ROAD.half * 2, 1.2, ROAD.length),
    new THREE.MeshStandardMaterial({ map: canvasTexture(256, 256, concrete, [1, ROAD.length / 12]), roughness: 0.92 }))
  road.position.set(0, -0.6, -ROAD.length / 2 + 40)
  road.receiveShadow = true
  scene.add(road)

  const railMaterial = new THREE.MeshStandardMaterial({ color: '#7c838d', roughness: 0.6, metalness: 0.35 })
  const stripe = new THREE.MeshStandardMaterial({ map: canvasTexture(256, 32, hazard, [ROAD.length / 6, 1]), roughness: 0.7 })
  for (const side of [-1, 1]) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(0.5, 1.0, ROAD.length), railMaterial)
    rail.position.set(side * (ROAD.half + 0.25), 0.5, road.position.z)
    rail.castShadow = rail.receiveShadow = true
    const band = new THREE.Mesh(new THREE.PlaneGeometry(ROAD.length, 0.34), stripe)
    band.rotation.y = -side * Math.PI / 2
    band.position.set(side * (ROAD.half - 0.005), 0.55, road.position.z)
    scene.add(rail, band)
  }

  // 桥墩与远处城区，全部实例化。
  const rnd = seeded(41)
  const pillarGeo = new THREE.BoxGeometry(3, 60, 3)
  const pillars = new THREE.InstancedMesh(pillarGeo, new THREE.MeshStandardMaterial({ color: '#5d6675', roughness: 0.9 }), 40)
  const m = new THREE.Matrix4()
  for (let i = 0; i < 40; i++) pillars.setMatrixAt(i, m.makeTranslation(0, -31.2, 40 - i * 18))
  const facade = canvasTexture(64, 128, windows)
  const towerMat = new THREE.MeshStandardMaterial({ map: facade, emissive: '#ffffff',
    emissiveMap: facade, emissiveIntensity: 0.35, roughness: 0.85 })
  const roof = new THREE.MeshStandardMaterial({ color: '#48605c', roughness: 0.9 })
  const towers = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), [towerMat, towerMat, roof, roof, towerMat, towerMat], 160)
  for (let i = 0; i < 160; i++) {
    const side = i % 2 ? 1 : -1
    const w = 8 + rnd() * 14, h = 20 + rnd() * 70, d = 8 + rnd() * 14
    m.compose(new THREE.Vector3(side * (30 + rnd() * 70), h / 2 - 40, 60 - rnd() * 760),
      new THREE.Quaternion(), new THREE.Vector3(w, h, d))
    towers.setMatrixAt(i, m)
  }
  scene.add(pillars, towers)
  const harbor = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400),
    new THREE.MeshBasicMaterial({ color: '#668581' }))
  harbor.rotation.x = -Math.PI / 2
  harbor.position.set(0, -39.5, -320)
  scene.add(harbor)

  // 桥边的示宽灯给雾中的车道提供距离参照。
  const lamps = new THREE.InstancedMesh(new THREE.BoxGeometry(0.24, 0.16, 0.8),
    new THREE.MeshBasicMaterial({ color: '#ffe0a0', toneMapped: false }), 100)
  for (let i = 0; i < 50; i++) {
    for (let side = 0; side < 2; side++) {
      lamps.setMatrixAt(i * 2 + side, m.makeTranslation((side ? 1 : -1) * (ROAD.half + 0.25), 1.05, 15 - i * 13))
    }
  }
  scene.add(lamps)

  // 首领擂台：红色地面和发光边线。
  const arena = new THREE.Mesh(new THREE.BoxGeometry(ROAD.half * 2 - 0.1, 0.06, 46),
    new THREE.MeshStandardMaterial({ color: '#8e2a24', roughness: 0.8, emissive: '#3a0805' }))
  arena.position.set(0, 0.03, -600)
  arena.receiveShadow = true
  const edge = new THREE.Mesh(new THREE.BoxGeometry(ROAD.half * 2, 0.08, 0.35),
    new THREE.MeshBasicMaterial({ color: '#ff5a3a' }))
  edge.position.set(0, 0.07, -577)
  scene.add(arena, edge)

  return {
    scene, sun,
    follow(z) {
      sun.position.set(-12, 30, -z + 14)
      sun.target.position.set(0, 0, -z - 8)
    },
  }
}
