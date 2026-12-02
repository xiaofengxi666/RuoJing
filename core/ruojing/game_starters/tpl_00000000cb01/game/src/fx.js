// 局内特效：曳光弹、碎块、冲击波和火花。全部用对象池加 InstancedMesh，不在帧内分配对象。
import * as THREE from 'three'

const dummy = new THREE.Object3D()
const tint = new THREE.Color()

export function createFx(scene) {
  // 曳光弹
  const TRACERS = 700
  const tracerMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.06, 0.06, 1.3),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(4, 2.6, 1.1), toneMapped: false }), TRACERS)
  tracerMesh.frustumCulled = false
  tracerMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const tracers = Array.from({ length: TRACERS }, () => ({ life: 0, x: 0, y: 0, z: 0, end: 0 }))
  let tracerCursor = 0

  // 碎块：尸群被击倒、首领重击和接敌时迸出。
  const DEBRIS = 1800
  const debrisMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.2, 0.2, 0.2),
    new THREE.MeshStandardMaterial({ roughness: 0.85 }), DEBRIS)
  debrisMesh.frustumCulled = false
  debrisMesh.castShadow = true
  debrisMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const debris = Array.from({ length: DEBRIS }, () => ({ life: 0, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, r: 0, vr: 0, s: 1 }))
  for (let i = 0; i < DEBRIS; i++) debrisMesh.setColorAt(i, tint.set('#888'))
  let debrisCursor = 0

  // 火花：命中点的短促亮光。
  const SPARKS = 400
  const sparkMesh = new THREE.InstancedMesh(new THREE.OctahedronGeometry(0.12),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(5, 3.2, 1.4), toneMapped: false }), SPARKS)
  sparkMesh.frustumCulled = false
  sparkMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const sparks = Array.from({ length: SPARKS }, () => ({ life: 0, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0 }))
  let sparkCursor = 0

  // 冲击波环
  const rings = []
  for (let i = 0; i < 8; i++) {
    const mesh = new THREE.Mesh(new THREE.RingGeometry(0.8, 1, 48),
      new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false, toneMapped: false }))
    mesh.rotation.x = -Math.PI / 2
    mesh.visible = false
    scene.add(mesh)
    rings.push({ mesh, life: 0, max: 1, size: 1 })
  }
  let ringCursor = 0

  scene.add(tracerMesh, debrisMesh, sparkMesh)

  let seed = 12345
  const rand = () => ((seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) / 4294967296)

  return {
    rand,
    reset() {
      for (const pool of [tracers, debris, sparks]) for (const item of pool) item.life = 0
      for (const ring of rings) { ring.life = 0; ring.mesh.visible = false }
      tracerMesh.count = debrisMesh.count = sparkMesh.count = 0
    },
    tracer(x, y, z, endZ) {
      const t = tracers[tracerCursor]
      tracerCursor = (tracerCursor + 1) % TRACERS
      Object.assign(t, { life: 1, x, y, z, end: endZ })
    },
    burst(x, y, z, count, colors, power = 1, spread = 1.2) {
      for (let i = 0; i < count; i++) {
        const d = debris[debrisCursor]
        debrisMesh.setColorAt(debrisCursor, tint.set(colors[i % colors.length]).multiplyScalar(0.75 + rand() * 0.5))
        debrisCursor = (debrisCursor + 1) % DEBRIS
        const a = rand() * Math.PI * 2, s = (2 + rand() * 5) * power
        Object.assign(d, {
          life: 2.6 + rand() * 1.4, x: x + (rand() - 0.5) * spread, y: y + rand() * 0.6, z: z + (rand() - 0.5) * spread,
          vx: Math.cos(a) * s * 0.6, vy: 3 + rand() * 6 * power, vz: Math.sin(a) * s * 0.6 + 1.5 * power,
          r: rand() * 6, vr: (rand() - 0.5) * 14, s: 0.6 + rand() * 0.9,
        })
      }
      debrisMesh.instanceColor.needsUpdate = true
    },
    sparks(x, y, z, count) {
      for (let i = 0; i < count; i++) {
        const p = sparks[sparkCursor]
        sparkCursor = (sparkCursor + 1) % SPARKS
        Object.assign(p, { life: 0.22 + rand() * 0.18, x, y, z, vx: (rand() - 0.5) * 7, vy: rand() * 6, vz: (rand() - 0.2) * 6 })
      }
    },
    ring(x, z, size, color, duration = 0.6) {
      const r = rings[ringCursor]
      ringCursor = (ringCursor + 1) % rings.length
      r.mesh.material.color.set(color)
      r.mesh.position.set(x, 0.08, z)
      Object.assign(r, { life: duration, max: duration, size })
      r.mesh.visible = true
    },
    update(dt) {
      let n = 0
      for (const t of tracers) {
        if (t.life <= 0) continue
        t.z -= 75 * dt
        if (t.z <= t.end) { t.life = 0; continue }
        dummy.position.set(t.x, t.y, t.z)
        dummy.rotation.set(0, 0, 0)
        dummy.scale.set(1, 1, 1)
        dummy.updateMatrix()
        tracerMesh.setMatrixAt(n++, dummy.matrix)
      }
      tracerMesh.count = n
      tracerMesh.instanceMatrix.needsUpdate = true

      n = 0
      for (let i = 0; i < DEBRIS; i++) {
        const d = debris[i]
        if (d.life <= 0) continue
        d.life -= dt
        d.vy -= 22 * dt
        d.x += d.vx * dt; d.y += d.vy * dt; d.z += d.vz * dt
        d.r += d.vr * dt
        if (d.y < 0.1 * d.s) {
          d.y = 0.1 * d.s
          d.vy *= -0.32; d.vx *= 0.55; d.vz *= 0.55; d.vr *= 0.5
        }
        d.x = Math.max(-4.8, Math.min(4.8, d.x))
        const fade = Math.min(1, d.life / 0.6)
        dummy.position.set(d.x, d.y, d.z)
        dummy.rotation.set(d.r, d.r * 0.7, 0)
        dummy.scale.setScalar(d.s * fade)
        dummy.updateMatrix()
        debrisMesh.setMatrixAt(i, dummy.matrix)
        n = i + 1
      }
      for (let i = 0; i < n; i++) if (debris[i].life <= 0) {
        dummy.scale.setScalar(0); dummy.updateMatrix(); debrisMesh.setMatrixAt(i, dummy.matrix)
      }
      debrisMesh.count = n
      debrisMesh.instanceMatrix.needsUpdate = true

      n = 0
      for (const p of sparks) {
        if (p.life <= 0) continue
        p.life -= dt
        p.vy -= 14 * dt
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt
        dummy.position.set(p.x, p.y, p.z)
        dummy.rotation.set(p.life * 9, p.life * 7, 0)
        dummy.scale.setScalar(Math.max(0, p.life * 4))
        dummy.updateMatrix()
        sparkMesh.setMatrixAt(n++, dummy.matrix)
      }
      sparkMesh.count = n
      sparkMesh.instanceMatrix.needsUpdate = true

      for (const r of rings) {
        if (r.life <= 0) continue
        r.life -= dt
        const k = 1 - Math.max(0, r.life) / r.max
        r.mesh.scale.setScalar(0.5 + k * r.size)
        r.mesh.material.opacity = (1 - k) * 0.85
        if (r.life <= 0) r.mesh.visible = false
      }
    },
    get count() { return tracerMesh.count + debrisMesh.count + sparkMesh.count },
  }
}
