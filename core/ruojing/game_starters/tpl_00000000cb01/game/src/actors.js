// 把规则状态画成画面：小队阵形、尸群、数值门和首领。画面只读状态，不改变规则。
import * as THREE from 'three'
import { ROAD } from './scene.js'
import { bossParts, soldierGeometry, zombieGeometry } from './models.js'
import { gateValue, rules } from './rules.js'

const dummy = new THREE.Object3D()
const SQUAD_MAX = 420
const ZOMBIE_MAX = 1600
const HORDE_CAP = 420
const ROW = 0.5
export const laneX = x => x * ROAD.lane

function hash(i) {
  const s = Math.sin(i * 127.1 + 311.7) * 43758.5453
  return s - Math.floor(s)
}

function doorStyle(door) {
  const v = gateValue(door)
  if (door.op === 'mul') return v >= 3 ? ['#f6c13a', '#b77a0c'] : ['#3aa4f6', '#1560b5']
  return v >= 0 ? ['#46b6ff', '#1b62c9'] : ['#ff5a4c', '#a4201a']
}

function drawDoor(canvas, door) {
  const g = canvas.getContext('2d')
  const { width: w, height: h } = canvas
  const [top, bottom] = doorStyle(door)
  g.clearRect(0, 0, w, h)
  const grad = g.createLinearGradient(0, 0, 0, h)
  grad.addColorStop(0, top); grad.addColorStop(1, bottom)
  g.globalAlpha = 0.86
  g.fillStyle = grad
  g.beginPath(); g.roundRect(6, 6, w - 12, h - 12, 18); g.fill()
  g.globalAlpha = 1
  g.lineWidth = 6; g.strokeStyle = 'rgba(255,255,255,.9)'; g.stroke()
  const v = gateValue(door)
  const label = door.op === 'mul' ? `×${v}` : v >= 0 ? `+${v}` : `−${-v}`
  g.font = `900 ${label.length > 3 ? 92 : 112}px "Arial Black", "Microsoft YaHei", sans-serif`
  g.textAlign = 'center'; g.textBaseline = 'middle'
  g.lineWidth = 14; g.strokeStyle = 'rgba(10,20,40,.55)'; g.strokeText(label, w / 2, h / 2 - 6)
  g.fillStyle = '#ffffff'; g.fillText(label, w / 2, h / 2 - 6)
  if (door.op === 'add' && door.value < door.cap) {
    g.font = '700 26px "Microsoft YaHei", sans-serif'
    g.fillStyle = 'rgba(255,255,255,.92)'
    g.fillText('▲ 射击加码', w / 2, h - 30)
  }
}

export function createActors(scene, fx) {
  const soldierMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62, metalness: 0.05 })
  const squad = new THREE.InstancedMesh(soldierGeometry(), soldierMat, SQUAD_MAX)
  squad.castShadow = true
  squad.frustumCulled = false
  squad.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const offsets = Array.from({ length: SQUAD_MAX }, (_, i) => {
    const r = 0.21 * Math.sqrt(i + 0.4), a = i * 2.39996
    return [Math.cos(a) * r * 0.85, Math.sin(a) * r * 1.25, hash(i) * 6.28]
  })

  const zombieMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85 })
  const horde = new THREE.InstancedMesh(zombieGeometry(), zombieMat, ZOMBIE_MAX)
  horde.castShadow = true
  horde.frustumCulled = false
  horde.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  scene.add(squad, horde)

  // 数值门：两扇门板加门柱，门板文字画在画布贴图上。
  const postGeo = new THREE.BoxGeometry(0.28, 3.2, 0.28)
  const postMat = new THREE.MeshStandardMaterial({ color: '#d9dee6', roughness: 0.4, metalness: 0.4 })
  const gates = rules.gates.map(g => {
    const group = new THREE.Group()
    group.position.z = -g.z
    const doors = {}
    for (const side of ['left', 'right']) {
      const canvas = document.createElement('canvas')
      canvas.width = 320; canvas.height = 170
      const texture = new THREE.CanvasTexture(canvas)
      texture.colorSpace = THREE.SRGBColorSpace
      const panel = new THREE.Mesh(new THREE.PlaneGeometry(4.5, 2.4),
        new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false, side: THREE.DoubleSide }))
      const sx = side === 'left' ? -2.5 : 2.5
      panel.position.set(sx, 1.75, 0)
      group.add(panel)
      doors[side] = { canvas, texture, panel, shown: null }
    }
    for (const px of [-4.85, 0, 4.85]) {
      const post = new THREE.Mesh(postGeo, postMat)
      post.position.set(px, 1.6, 0)
      post.castShadow = true
      group.add(post)
    }
    scene.add(group)
    return { group, doors, fade: 1 }
  })

  // 首领
  const { body, arm } = bossParts()
  const bossMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, metalness: 0.15, emissive: '#000000' })
  const boss = new THREE.Group()
  const bossBody = new THREE.Mesh(body, bossMat)
  const arms = [-1, 1].map(side => {
    const pivot = new THREE.Group()
    pivot.position.set(side * 1.25, 3.0, 0.1)
    const mesh = new THREE.Mesh(arm, bossMat)
    mesh.castShadow = true
    pivot.add(mesh)
    boss.add(pivot)
    return pivot
  })
  bossBody.castShadow = true
  boss.add(bossBody)
  boss.scale.setScalar(2.3)
  boss.position.set(0, 0, -rules.boss.z)
  scene.add(boss)
  const bossAnim = { raise: 0, fall: 0, hurt: 0 }

  let shownSquad = rules.startSquad
  let fireCarry = 0
  const squadCenter = new THREE.Vector3()

  function targetZ(s) {
    const near = s.hordes.filter(h => !h.gone && h.count > 0 && h.z >= s.z && h.z - s.z <= s.range
      && (h.side === 'all' || h.side === (s.x < 0 ? 'left' : 'right')))
    if (near.length) return Math.min(...near.map(h => h.z))
    if (s.phase === 'boss') return rules.boss.z - 1.5
    const gate = s.gates.find(g => !g.passed && g.z >= s.z && g.z - s.z <= s.range)
    return gate ? gate.z : s.z + s.range
  }

  return {
    squadCenter,
    reset() {
      shownSquad = rules.startSquad
      bossAnim.raise = bossAnim.fall = bossAnim.hurt = 0
      boss.rotation.set(0, 0, 0)
      boss.position.y = 0
      for (const gate of gates) { gate.fade = 1; gate.group.visible = true; for (const d of Object.values(gate.doors)) { d.shown = null; d.panel.visible = true } }
    },
    event(e, s) {
      if (e.type === 'gate') {
        const gate = gates[e.index]
        const door = gate.doors[e.side]
        door.panel.visible = false
        const good = e.after >= e.before
        fx.burst(door.panel.position.x, 1.7, -s.gates[e.index].z, 28, good ? ['#46b6ff', '#ffffff', '#1b62c9'] : ['#ff5a4c', '#ffffff'], 0.8, 3)
        fx.ring(laneX(s.x), -s.z, 6, good ? '#7cd0ff' : '#ff6a5a', 0.5)
      }
      if (e.type === 'kill') {
        const h = s.hordes[e.index]
        const n = Math.min(14, 3 + e.count * 2)
        const half = h.side === 'all' ? 0 : h.side === 'left' ? -2.4 : 2.4
        fx.burst(half + (fx.rand() - 0.5) * (h.side === 'all' ? 8 : 4), 0.6, -h.z, n, ['#62735f', '#a3b58c', '#3a3d42', '#7d2a22'], 0.7)
      }
      if (e.type === 'contact') {
        fx.burst(laneX(s.x), 0.8, -s.z - 1, Math.min(160, 20 + e.loss * 2), ['#2f6fe0', '#62735f', '#f1c49c', '#a3b58c'], 1.4, 2.4)
        fx.ring(laneX(s.x), -s.z, 7, '#ff4a3a', 0.6)
      }
      if (e.type === 'slam') {
        bossAnim.fall = 1
        fx.ring(laneX(s.x), -s.z, 9, e.enraged ? '#ff3020' : '#ffb03a', 0.7)
        fx.burst(laneX(s.x), 0.4, -s.z, 40 + Math.min(80, e.loss * 2), ['#9a948a', '#2f6fe0', '#6d6a64'], 1.5, 3.5)
      }
      if (e.type === 'won') fx.burst(0, 4, -rules.boss.z, 260, ['#8f2c24', '#7c8a72', '#5d626b', '#ffcf5a'], 2.2, 4)
    },
    update(s, dt, time) {
      // 阵形
      shownSquad += (Math.min(s.squad, SQUAD_MAX) - shownSquad) * Math.min(1, dt * 7)
      const cx = laneX(s.x), cz = -s.z
      squadCenter.set(cx, 0, cz)
      const running = s.phase === 'run'
      const count = Math.min(SQUAD_MAX, Math.ceil(shownSquad))
      for (let i = 0; i < count; i++) {
        const [ox, oz, ph] = offsets[i]
        const grow = Math.min(1, Math.max(0, shownSquad - i))
        const bob = running ? Math.abs(Math.sin(time * 11 + ph)) * 0.09 : Math.sin(time * 3 + ph) * 0.015
        dummy.position.set(Math.max(-4.6, Math.min(4.6, cx + ox)), bob, cz + oz)
        dummy.rotation.set(running ? -0.12 : 0, Math.sin(ph) * 0.08, running ? Math.sin(time * 11 + ph) * 0.05 : 0)
        dummy.scale.setScalar(grow)
        dummy.updateMatrix()
        squad.setMatrixAt(i, dummy.matrix)
      }
      squad.count = count
      squad.instanceMatrix.needsUpdate = true

      // 尸群
      let n = 0
      s.hordes.forEach((h, index) => {
        const full = h.side === 'all'
        const cols = full ? 16 : 8
        const total = Math.min(HORDE_CAP, rules.hordes[index].count)
        const depth = Math.ceil(total / cols) * ROW
        if (h.count <= 0 || h.z - s.z > 140 || h.z + depth < s.z - 9) return
        const width = full ? 9.0 : 4.3
        const x0 = full ? -4.5 : h.side === 'left' ? -4.6 : 0.3
        const sp = width / (cols - 1)
        const shown = Math.min(HORDE_CAP, h.count)
        const skip = total - shown
        const charging = h.z - s.z < rules.aggro
        for (let j = skip; j < total && n < ZOMBIE_MAX; j++) {
          const col = j % cols, row = Math.floor(j / cols)
          const k = index * 1000 + j
          const jx = (hash(k) - 0.5) * sp * 0.7, jz = (hash(k + 0.5) - 0.5) * 0.35
          const gait = time * (charging ? 9 : 4) + hash(k) * 6.3
          dummy.position.set(x0 + col * sp + jx, Math.abs(Math.sin(gait)) * 0.08, -(h.z + row * ROW + jz))
          dummy.rotation.set(0.1, (hash(k + 0.2) - 0.5) * 0.6, Math.sin(gait) * 0.12)
          const scale = 0.95 + hash(k + 0.7) * 0.25
          dummy.scale.set(scale, scale * (0.9 + hash(k + 0.9) * 0.2), scale)
          dummy.updateMatrix()
          horde.setMatrixAt(n++, dummy.matrix)
        }
      })
      horde.count = n
      horde.instanceMatrix.needsUpdate = true

      // 数值门
      s.gates.forEach((g, i) => {
        const view = gates[i]
        if (g.passed) {
          view.fade = Math.max(0, view.fade - dt * 2.2)
          const other = view.doors[g.passed === 'left' ? 'right' : 'left']
          other.panel.material.opacity = view.fade
          view.group.visible = view.fade > 0 || g.z > s.z - 4
          return
        }
        view.group.visible = g.z - s.z < 150
        for (const side of ['left', 'right']) {
          const door = view.doors[side]
          const key = `${g[side].op}${gateValue(g[side])}${g[side].value >= (g[side].cap ?? Infinity)}`
          if (door.shown !== key) { drawDoor(door.canvas, g[side]); door.texture.needsUpdate = true; door.shown = key }
          door.panel.material.opacity = 1
        }
      })

      // 曳光弹
      if (s.phase === 'run' || s.phase === 'boss') {
        fireCarry += Math.min(s.squad, 260) * s.rate * dt * 0.55
        const end = -targetZ(s)
        while (fireCarry >= 1) {
          fireCarry -= 1
          const i = Math.floor(fx.rand() * Math.max(1, count))
          const [ox, oz] = offsets[i] ?? [0, 0]
          fx.tracer(Math.max(-4.6, Math.min(4.6, cx + ox)) + 0.13, 0.62, cz + oz - 0.5, end)
        }
        if (s.phase === 'boss' && s.boss.hp > 0 && fx.rand() < 0.5) {
          fx.sparks((fx.rand() - 0.5) * 3, 3 + fx.rand() * 4, -rules.boss.z + 2.6, 2)
          bossAnim.hurt = 1
        }
      } else fireCarry = 0

      // 首领动作
      boss.visible = s.z > rules.boss.z - 170
      if (s.phase === 'won') {
        boss.rotation.x = Math.max(-1.45, boss.rotation.x - dt * 1.3)
        boss.position.y = Math.max(-2, boss.position.y - dt * 0.8)
      } else if (boss.visible) {
        const windup = s.phase === 'boss' ? Math.max(0, 1 - s.boss.slam / 0.75) : 0
        bossAnim.fall = Math.max(0, bossAnim.fall - dt * 3)
        const target = bossAnim.fall > 0 ? 0.45 : -2.5 * windup
        bossAnim.raise += (target - bossAnim.raise) * Math.min(1, dt * (bossAnim.fall > 0 ? 22 : 7))
        for (const a of arms) a.rotation.x = bossAnim.raise + Math.sin(time * 2) * 0.05
        boss.rotation.z = Math.sin(time * 1.3) * 0.03
        const enraged = s.boss.hp < s.boss.max * rules.boss.enrage
        bossAnim.hurt = Math.max(0, bossAnim.hurt - dt * 6)
        bossMat.emissive.setRGB(enraged ? 0.35 + Math.sin(time * 9) * 0.15 : bossAnim.hurt * 0.25, enraged ? 0.02 : bossAnim.hurt * 0.12, 0)
      }
    },
  }
}
