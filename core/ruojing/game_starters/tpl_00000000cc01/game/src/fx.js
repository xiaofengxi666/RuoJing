// 局内特效：刀光、碎块、火花、冲击环、飞向守站人的灵石。全部用对象池，帧内不分配对象。
import * as THREE from 'three'

const dummy = new THREE.Object3D()
const tint = new THREE.Color()

export function createFx(scene) {
  // 刀光：扇形薄片，挥出后迅速变淡。
  const arcGeo = new THREE.RingGeometry(0.5, 1, 28, 1, -0.95, 1.9)
  arcGeo.rotateX(-Math.PI / 2)
  const slashes = Array.from({ length: 10 }, () => {
    const mesh = new THREE.Mesh(arcGeo, new THREE.MeshBasicMaterial({
      color: new THREE.Color(2.2, 2.6, 2.4), transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false, toneMapped: false,
    }))
    mesh.visible = false
    scene.add(mesh)
    return { mesh, life: 0, size: 1 }
  })
  let slashCursor = 0

  // 碎块：妖物倒下、首领重击时迸出。
  const DEBRIS = 900
  const debrisMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.16, 0.16, 0.16),
    new THREE.MeshStandardMaterial({ roughness: 0.8 }), DEBRIS)
  debrisMesh.frustumCulled = false
  debrisMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const debris = Array.from({ length: DEBRIS }, () => ({ life: 0, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, r: 0, vr: 0, s: 1 }))
  for (let i = 0; i < DEBRIS; i++) debrisMesh.setColorAt(i, tint.set('#888'))
  let debrisCursor = 0

  // 火花：命中点的短促亮光。
  const SPARKS = 300
  const sparkMesh = new THREE.InstancedMesh(new THREE.OctahedronGeometry(0.09),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(4, 3.4, 1.6), toneMapped: false }), SPARKS)
  sparkMesh.frustumCulled = false
  sparkMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const sparks = Array.from({ length: SPARKS }, () => ({ life: 0, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0 }))
  let sparkCursor = 0

  // 灵石拾取：从落点飞向守站人。
  const FLY = 160
  const flyMesh = new THREE.InstancedMesh(new THREE.OctahedronGeometry(0.15),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(1.2, 3.6, 4), toneMapped: false }), FLY)
  flyMesh.frustumCulled = false
  flyMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const flies = Array.from({ length: FLY }, () => ({ life: 0, x: 0, z: 0, delay: 0 }))
  let flyCursor = 0

  // 冲击环
  const rings = Array.from({ length: 10 }, () => {
    const mesh = new THREE.Mesh(new THREE.RingGeometry(0.8, 1, 48),
      new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false, toneMapped: false }))
    mesh.rotation.x = -Math.PI / 2
    mesh.visible = false
    scene.add(mesh)
    return { mesh, life: 0, max: 1, size: 1 }
  })
  let ringCursor = 0

  scene.add(debrisMesh, sparkMesh, flyMesh)

  let seed = 2024
  const rand = () => ((seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) / 4294967296)

  return {
    rand,
    slash(x, z, angle, size, color) {
      const s = slashes[slashCursor]
      slashCursor = (slashCursor + 1) % slashes.length
      s.mesh.position.set(x, 0.55, z)
      s.mesh.rotation.y = angle - Math.PI / 2
      s.mesh.material.color.copy(color)
      Object.assign(s, { life: 0.18, size })
      s.mesh.visible = true
    },
    burst(x, y, z, count, colors, power = 1) {
      for (let i = 0; i < count; i++) {
        const d = debris[debrisCursor]
        debrisMesh.setColorAt(debrisCursor, tint.set(colors[i % colors.length]).multiplyScalar(0.8 + rand() * 0.4))
        debrisCursor = (debrisCursor + 1) % DEBRIS
        const a = rand() * Math.PI * 2, s = (1.5 + rand() * 3) * power
        Object.assign(d, {
          life: 0.9 + rand() * 0.7, x, y: y + rand() * 0.3, z,
          vx: Math.cos(a) * s, vy: 3 + rand() * 4 * power, vz: Math.sin(a) * s,
          r: rand() * 6, vr: (rand() - 0.5) * 14, s: 0.6 + rand() * 0.9,
        })
      }
      debrisMesh.instanceColor.needsUpdate = true
    },
    sparks(x, y, z, count) {
      for (let i = 0; i < count; i++) {
        const p = sparks[sparkCursor]
        sparkCursor = (sparkCursor + 1) % SPARKS
        Object.assign(p, { life: 0.18 + rand() * 0.16, x, y, z, vx: (rand() - 0.5) * 6, vy: 1 + rand() * 4, vz: (rand() - 0.5) * 6 })
      }
    },
    fly(x, z, delay = 0) {
      const f = flies[flyCursor]
      flyCursor = (flyCursor + 1) % FLY
      Object.assign(f, { life: 1, x, z, delay })
    },
    ring(x, z, size, color, duration = 0.6) {
      const r = rings[ringCursor]
      ringCursor = (ringCursor + 1) % rings.length
      r.mesh.material.color.set(color)
      r.mesh.position.set(x, 0.09, z)
      Object.assign(r, { life: duration, max: duration, size })
      r.mesh.visible = true
    },
    // target：守站人当前位置，灵石朝它飞。
    update(dt, target) {
      for (const s of slashes) {
        if (s.life <= 0) continue
        s.life -= dt
        const k = 1 - Math.max(0, s.life) / 0.18
        s.mesh.scale.setScalar(s.size * (0.75 + k * 0.35))
        s.mesh.material.opacity = (1 - k) * 0.9
        if (s.life <= 0) s.mesh.visible = false
      }

      let n = 0
      for (let i = 0; i < DEBRIS; i++) {
        const d = debris[i]
        if (d.life <= 0) continue
        d.life -= dt
        d.vy -= 20 * dt
        d.x += d.vx * dt; d.y += d.vy * dt; d.z += d.vz * dt
        d.r += d.vr * dt
        if (d.y < 0.08 * d.s) { d.y = 0.08 * d.s; d.vy *= -0.3; d.vx *= 0.5; d.vz *= 0.5; d.vr *= 0.5 }
        dummy.position.set(d.x, d.y, d.z)
        dummy.rotation.set(d.r, d.r * 0.7, 0)
        dummy.scale.setScalar(d.s * Math.min(1, d.life / 0.4))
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
        p.vy -= 12 * dt
        p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt
        dummy.position.set(p.x, p.y, p.z)
        dummy.rotation.set(p.life * 9, p.life * 7, 0)
        dummy.scale.setScalar(Math.max(0, p.life * 5))
        dummy.updateMatrix()
        sparkMesh.setMatrixAt(n++, dummy.matrix)
      }
      sparkMesh.count = n
      sparkMesh.instanceMatrix.needsUpdate = true

      n = 0
      for (const f of flies) {
        if (f.life <= 0) continue
        if (f.delay > 0) { f.delay -= dt; continue }
        f.life -= dt * 2.6
        const k = 1 - Math.max(0, f.life)
        const e = k * k
        const x = f.x + (target.x - f.x) * e, z = f.z + (target.z - f.z) * e
        dummy.position.set(x, 0.4 + Math.sin(k * Math.PI) * 1.4 + e * 0.6, z)
        dummy.rotation.set(0, k * 8, 0)
        dummy.scale.setScalar(1 - e * 0.5)
        dummy.updateMatrix()
        flyMesh.setMatrixAt(n++, dummy.matrix)
      }
      flyMesh.count = n
      flyMesh.instanceMatrix.needsUpdate = true

      for (const r of rings) {
        if (r.life <= 0) continue
        r.life -= dt
        const k = 1 - Math.max(0, r.life) / r.max
        r.mesh.scale.setScalar(0.4 + k * r.size)
        r.mesh.material.opacity = (1 - k) * 0.85
        if (r.life <= 0) r.mesh.visible = false
      }
    },
    get count() { return debrisMesh.count + sparkMesh.count + flyMesh.count },
  }
}
