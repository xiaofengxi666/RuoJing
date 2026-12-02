// 把规则状态画成角色：守站人、三种妖物（实例化绘制）、首领、灵石、雾弹、射程圈。
// 规则每秒推进 30 步，画面按编号平滑跟随，避免低帧率时角色跳动。
import * as THREE from 'three'
import { rules } from './rules.js'
import { bossParts, bruteGeometry, guardParts, impGeometry, spitterGeometry, stoneGeometry } from './models.js'

const dummy = new THREE.Object3D()
const tint = new THREE.Color()
const HURT = new THREE.Color(3, 3, 3)
const KINDS = ['imp', 'brute', 'spitter', 'chief']
const CAP = { imp: 160, brute: 40, spitter: 40, chief: 4 }
const COLORS = {
  imp: ['#e0503f', '#f7a08a', '#8f2a22'],
  brute: ['#8a7563', '#5f8a4a', '#4a4038'],
  spitter: ['#8f4fd0', '#efe2f2', '#e9c8ff'],
  chief: ['#c8402e', '#ffcf3a', '#4a4038'],
  boss: ['#4b5b6b', '#e8dcc0', '#6c9a4f'],
}

export function createActors(scene, fx) {
  const lit = { vertexColors: true, roughness: 0.7, flatShading: true }

  // 妖物：每种一组实例；首领级岩獠放大并染成红金色。
  const meshes = {}
  const geos = { imp: impGeometry(), brute: bruteGeometry(), spitter: spitterGeometry(), chief: bruteGeometry() }
  for (const kind of KINDS) {
    const mesh = new THREE.InstancedMesh(geos[kind], new THREE.MeshStandardMaterial(lit), CAP[kind])
    mesh.castShadow = true
    mesh.frustumCulled = false
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    for (let i = 0; i < CAP[kind]; i++) mesh.setColorAt(i, tint.set('#ffffff'))
    mesh.count = 0
    meshes[kind] = mesh
    scene.add(mesh)
  }

  // 敌人血条：两层实例化薄片，只给受过伤的妖物显示。
  const barGeo = new THREE.PlaneGeometry(1, 0.11)
  const barBack = new THREE.InstancedMesh(barGeo, new THREE.MeshBasicMaterial({ color: '#2a1b1b', depthTest: false, transparent: true, opacity: 0.85 }), 260)
  const barFill = new THREE.InstancedMesh(barGeo, new THREE.MeshBasicMaterial({ color: '#ff6a3d', depthTest: false, toneMapped: false }), 260)
  for (const m of [barBack, barFill]) { m.frustumCulled = false; m.renderOrder = 5; m.instanceMatrix.setUsage(THREE.DynamicDrawUsage); scene.add(m) }

  // 首领
  const { body: bossBody, arm: bossArm } = bossParts()
  const boss = new THREE.Group()
  const bossMat = new THREE.MeshStandardMaterial({ ...lit, emissive: '#000000' })
  const bossTorso = new THREE.Mesh(bossBody, bossMat)
  const armL = new THREE.Mesh(bossArm, bossMat), armR = new THREE.Mesh(bossArm, bossMat)
  armL.position.set(-1.25, 2.3, 0.1); armR.position.set(1.25, 2.3, 0.1)
  for (const m of [bossTorso, armL, armR]) m.castShadow = true
  boss.add(bossTorso, armL, armR)
  boss.visible = false
  scene.add(boss)

  // 守站人
  const { body: guardBody, blade: bladeGeo } = guardParts()
  const guardMat = new THREE.MeshStandardMaterial({ ...lit, transparent: true })
  const guard = new THREE.Group()
  const guardMesh = new THREE.Mesh(guardBody, guardMat)
  guardMesh.castShadow = true
  const bladePivot = new THREE.Group()
  bladePivot.position.set(0.3, 0.6, 0)
  const blade = new THREE.Mesh(bladeGeo, new THREE.MeshStandardMaterial({ ...lit, emissive: '#3a6a7a', emissiveIntensity: 0.4 }))
  blade.castShadow = true
  bladePivot.add(blade)
  guard.add(guardMesh, bladePivot)
  const halo = new THREE.Mesh(new THREE.RingGeometry(0.42, 0.55, 32), new THREE.MeshBasicMaterial({ color: new THREE.Color(2.4, 2, 0.6), transparent: true, opacity: 0.9, toneMapped: false, depthWrite: false }))
  halo.rotation.x = -Math.PI / 2
  halo.position.y = 0.04
  guard.add(halo)
  scene.add(guard)

  // 射程圈：虚线环，跟随守站人；拾取圈更淡。
  const dash = document.createElement('canvas')
  dash.width = 512; dash.height = 512
  const dc = dash.getContext('2d')
  dc.strokeStyle = '#ffffff'; dc.lineWidth = 7; dc.setLineDash([20, 18])
  dc.beginPath(); dc.arc(256, 256, 248, 0, Math.PI * 2); dc.stroke()
  const dashTex = new THREE.CanvasTexture(dash)
  const rangeRing = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ map: dashTex, transparent: true, opacity: 0.55, depthWrite: false }))
  rangeRing.rotation.x = -Math.PI / 2
  rangeRing.position.y = 0.05
  scene.add(rangeRing)
  const glow = new THREE.Mesh(new THREE.CircleGeometry(1, 40), new THREE.MeshBasicMaterial({ color: '#c8ff9a', transparent: true, opacity: 0.12, depthWrite: false }))
  glow.rotation.x = -Math.PI / 2
  glow.position.y = 0.045
  scene.add(glow)

  // 灵石与雾弹
  const stones = new THREE.InstancedMesh(stoneGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, emissive: '#2bc7d8', emissiveIntensity: 1.2, roughness: 0.3 }), 300)
  stones.frustumCulled = false
  stones.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const bolts = new THREE.InstancedMesh(new THREE.SphereGeometry(0.22, 10, 8), new THREE.MeshBasicMaterial({ color: new THREE.Color(2.2, 0.9, 3.2), toneMapped: false }), 60)
  bolts.frustumCulled = false
  bolts.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  scene.add(stones, bolts)

  const smooth = new Map()   // id -> {x, z, face, hurt, spawn}
  let swing = 0, slamAnim = 0, bossHurt = 0, guardHurt = 0
  const guardPos = new THREE.Vector3(0, 0, 3)
  const bossPos = new THREE.Vector3()
  const cameraQuat = new THREE.Quaternion()

  function reset() {
    smooth.clear()
    swing = slamAnim = bossHurt = guardHurt = 0
    boss.visible = false
    boss.rotation.set(0, 0, 0)
  }

  function event(e) {
    if (e.type === 'slash') {
      swing = 1
      for (const h of e.hits) {
        const s = smooth.get(h.id)
        if (s) s.hurt = 1
        if (h.kind === 'boss') bossHurt = 1
        fx.sparks(h.x, 0.6, h.z, 3)
      }
    }
    if (e.type === 'kill') {
      const big = e.kind === 'chief' || e.kind === 'boss'
      fx.burst(e.x, 0.4, e.z, big ? 60 : e.kind === 'brute' ? 22 : 12, COLORS[e.kind], big ? 1.6 : 1)
      if (big) fx.ring(e.x, e.z, 5, '#ffcf3a', 0.8)
      smooth.delete(e.id)
    }
    if (e.type === 'spawn') {
      smooth.set(e.id, { x: e.x, z: e.z, face: 0, hurt: 0, spawn: 1 })
      fx.ring(e.x, e.z, 1.6, '#ff5a3a', 0.4)
    }
    if (e.type === 'slam') { slamAnim = 1; fx.ring(e.x, e.z, rules.enemies.boss.slamRange * 2, '#ff9a3a', 0.6); fx.burst(e.x, 0.2, e.z, 30, ['#6c6f73', '#8e959c', '#4b5b6b'], 1.3) }
    if (e.type === 'summon') fx.ring(e.x, e.z, 4, '#c070ff', 0.7)
    if (e.type === 'down') { fx.burst(e.x, 0.6, e.z, 24, ['#e8733a', '#2fb59c', '#d9b56a'], 1.2); guardHurt = 1 }
    if (e.type === 'stone') fx.fly(e.x, e.z)
    if (e.type === 'boltHit') fx.ring(0, 0, 3, '#b45cff', 0.4)
  }

  function update(s, dt, time, camera) {
    const g = s.guard
    // 守站人
    const follow = 1 - Math.exp(-dt * 18)
    guardPos.x += (g.x - guardPos.x) * follow
    guardPos.z += (g.z - guardPos.z) * follow
    guard.position.copy(guardPos)
    const moving = Math.hypot(g.mx, g.mz) > 0.05 && !g.down
    const turn = Math.atan2(Math.sin(g.face - guard.rotation.y), Math.cos(g.face - guard.rotation.y))
    guard.rotation.y += turn * Math.min(1, dt * 16)
    guardMesh.position.y = moving ? Math.abs(Math.sin(time * 14)) * 0.12 : 0
    guardMesh.rotation.z = moving ? Math.sin(time * 14) * 0.08 : 0
    swing = Math.max(0, swing - dt * 5)
    // 平时刀尖斜指前方；挥砍时从右后方横扫到前方。
    bladePivot.rotation.y = -0.4 + swing * swing * 2
    bladePivot.rotation.x = -0.3
    guardHurt = Math.max(0, guardHurt - dt * 3)
    guard.visible = true
    guardMat.opacity = g.down ? 0.35 + Math.sin(time * 10) * 0.15 : 1
    guard.rotation.x = g.down ? -1.3 : 0
    halo.material.opacity = g.down ? 0 : 0.6 + Math.sin(time * 4) * 0.2
    rangeRing.visible = glow.visible = !g.down && ['fight', 'break'].includes(s.phase)
    rangeRing.position.set(guardPos.x, 0.05, guardPos.z)
    rangeRing.scale.setScalar(g.range)
    rangeRing.rotation.z = time * 0.3
    glow.position.set(guardPos.x, 0.045, guardPos.z)
    glow.scale.setScalar(g.range)

    // 妖物
    const counts = { imp: 0, brute: 0, spitter: 0, chief: 0 }
    let bars = 0
    const k = 1 - Math.exp(-dt * 14)
    let bossState = null
    camera.getWorldQuaternion(cameraQuat)
    for (const e of s.enemies) {
      if (e.type === 'boss') { bossState = e; continue }
      let sm = smooth.get(e.id)
      if (!sm) { sm = { x: e.x, z: e.z, face: 0, hurt: 0, spawn: 1 }; smooth.set(e.id, sm) }
      const dx = e.x - sm.x, dz = e.z - sm.z
      sm.x += dx * k; sm.z += dz * k
      const target = e.mode === 'hit' ? Math.atan2(g.x - e.x, g.z - e.z) : Math.atan2(-e.x, -e.z)
      sm.face += Math.atan2(Math.sin(target - sm.face), Math.cos(target - sm.face)) * Math.min(1, dt * 10)
      sm.hurt = Math.max(0, sm.hurt - dt * 6)
      sm.spawn = Math.max(0, sm.spawn - dt * 3)
      const def = rules.enemies[e.type]
      const scale = (e.type === 'chief' ? 1.9 : 1) * (1 - sm.spawn * 0.7)
      const bite = e.mode === 'bite' || e.mode === 'hit' ? Math.abs(Math.sin(time * 9 + e.id)) : 0
      const hop = e.mode === 'walk' ? Math.abs(Math.sin(time * (e.type === 'imp' ? 13 : 8) + e.id)) * 0.18 : 0
      dummy.position.set(sm.x, hop, sm.z)
      dummy.rotation.set(bite * 0.3, sm.face, e.type === 'spitter' && e.mode === 'spit' ? Math.sin(time * 6 + e.id) * 0.15 : 0)
      dummy.scale.set(scale, scale * (1 - bite * 0.12), scale)
      dummy.updateMatrix()
      const mesh = meshes[e.type]
      const i = counts[e.type]++
      if (i < CAP[e.type]) {
        mesh.setMatrixAt(i, dummy.matrix)
        if (sm.hurt > 0) mesh.setColorAt(i, tint.setRGB(1, 1, 1).lerp(HURT, sm.hurt))
        else mesh.setColorAt(i, e.type === 'chief' ? tint.set('#ff9a7a') : tint.set('#ffffff'))
      }
      if (e.hp < e.max && bars < 260) {
        const w = def.size * 1.2 * (e.type === 'chief' ? 1.6 : 1)
        const y = (e.type === 'chief' ? 2.3 : e.type === 'brute' ? 1.45 : 1.05)
        dummy.position.set(sm.x, y, sm.z)
        dummy.quaternion.copy(cameraQuat)
        dummy.scale.set(w, 1, 1)
        dummy.updateMatrix()
        barBack.setMatrixAt(bars, dummy.matrix)
        const f = Math.max(0, e.hp / e.max)
        dummy.position.set(sm.x - (1 - f) * w / 2, y, sm.z)
        dummy.scale.set(w * f, 1, 1)
        dummy.updateMatrix()
        barFill.setMatrixAt(bars, dummy.matrix)
        bars++
      }
    }
    for (const kind of KINDS) {
      meshes[kind].count = Math.min(CAP[kind], counts[kind])
      meshes[kind].instanceMatrix.needsUpdate = true
      if (meshes[kind].instanceColor) meshes[kind].instanceColor.needsUpdate = true
    }
    barBack.count = barFill.count = bars
    barBack.instanceMatrix.needsUpdate = barFill.instanceMatrix.needsUpdate = true

    // 首领
    boss.visible = !!bossState
    if (bossState) {
      let sm = smooth.get(bossState.id)
      if (!sm) { sm = { x: bossState.x, z: bossState.z, face: 0, hurt: 0, spawn: 1 }; smooth.set(bossState.id, sm) }
      sm.x += (bossState.x - sm.x) * k; sm.z += (bossState.z - sm.z) * k
      sm.spawn = Math.max(0, sm.spawn - dt * 1.5)
      bossPos.set(sm.x, 0, sm.z)
      boss.position.copy(bossPos)
      boss.position.y = sm.spawn * -3
      boss.rotation.y = Math.atan2(-sm.x, -sm.z)
      slamAnim = Math.max(0, slamAnim - dt * 2.2)
      const lift = slamAnim > 0.6 ? (1 - slamAnim) / 0.4 : slamAnim / 0.6
      const walk = bossState.mode === 'walk' ? Math.sin(time * 4) * 0.35 : 0
      armL.rotation.x = -lift * 2.6 + walk
      armR.rotation.x = -lift * 2.6 - walk
      bossTorso.position.y = bossState.mode === 'walk' ? Math.abs(Math.sin(time * 4)) * 0.12 : 0
      bossHurt = Math.max(0, bossHurt - dt * 6)
      bossMat.emissive.setRGB(bossHurt * 0.8, bossHurt * 0.8, bossHurt * 0.8)
      boss.scale.setScalar(1.05)
    }

    // 灵石
    let n = 0
    for (const st of s.stones) {
      if (n >= 300) break
      dummy.position.set(st.x, 0.35 + Math.sin(time * 4 + st.id) * 0.1, st.z)
      dummy.rotation.set(0, time * 2 + st.id, 0)
      dummy.scale.setScalar(st.v > 1 ? 1.6 : 1)
      dummy.updateMatrix()
      stones.setMatrixAt(n++, dummy.matrix)
    }
    stones.count = n
    stones.instanceMatrix.needsUpdate = true

    // 雾弹：从吐雾菇飞向站房，抛物线。
    n = 0
    for (const b of s.bolts) {
      if (n >= 60) break
      const t = 1 - b.left / b.total
      dummy.position.set(b.x * (1 - t), 1 + Math.sin(t * Math.PI) * 2.4, b.z * (1 - t))
      dummy.rotation.set(0, 0, 0)
      dummy.scale.setScalar(0.8 + Math.sin(time * 20) * 0.15)
      dummy.updateMatrix()
      bolts.setMatrixAt(n++, dummy.matrix)
    }
    bolts.count = n
    bolts.instanceMatrix.needsUpdate = true
  }

  return { reset, event, update, guardPos, bossPos, get bossVisible() { return boss.visible } }
}
