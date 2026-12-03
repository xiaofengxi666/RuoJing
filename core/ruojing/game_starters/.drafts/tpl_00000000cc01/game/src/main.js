// 岭上守站：渲染循环、摇杆与键盘输入、界面。玩法全部在 rules.js，固定 30Hz 推进。
import * as THREE from 'three'
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js'
import { TICK, createState, levelNeed, rules, step } from './rules.js'
import { createWorld } from './scene.js'
import { createActors } from './actors.js'
import { createFx } from './fx.js'
import { createAudio } from './audio.js'

const $ = id => document.getElementById(id)
const fmt = v => (Math.round(v * 10) / 10).toString()
// now：当前数值说明，帮助玩家比较三张卡。
const UPGRADES = {
  edge: { name: '磨刃', text: '每刀伤害 ×1.35', icon: '⚔', now: s => `伤害 ${fmt(s.guard.damage)} → ${fmt(s.guard.damage * 1.35)}` },
  haste: { name: '疾斩', text: '出刀频率 ×1.3', icon: '≫', now: s => `每秒 ${fmt(s.guard.rate)} → ${fmt(s.guard.rate * 1.3)} 刀` },
  split: { name: '分剑', text: '每刀多砍 1 个目标', icon: '✣', now: s => `${s.guard.targets} → ${s.guard.targets + 1} 个` },
  reach: { name: '长锋', text: '出刀范围 +1 米', icon: '◎', now: s => `${fmt(s.guard.range)} → ${fmt(s.guard.range + 1)} 米` },
  magnet: { name: '聚灵', text: '灵石吸取范围 +1.6 米', icon: '◆', now: s => `${fmt(s.guard.magnet)} → ${fmt(s.guard.magnet + 1.6)} 米` },
  stride: { name: '轻身', text: '移动速度 ×1.15', icon: '➶', now: s => `${fmt(s.guard.speed)} → ${fmt(s.guard.speed * 1.15)} 米/秒` },
  wall: { name: '加固', text: '站房耐久上限 +40 并修复 40', icon: '⌂', now: s => `上限 ${Math.round(s.station.max)} → ${Math.round(s.station.max + 40)}` },
  vigor: { name: '强身', text: '守站人生命 +30 并回满', icon: '♥', now: s => `${Math.round(s.guard.max)} → ${Math.round(s.guard.max + 30)}` },
}
const seed = Number.isInteger(window.__ruojingSeed) ? window.__ruojingSeed : 1
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches
const RUNNING = ['fight', 'break']
const SLASH = new THREE.Color(2.2, 2.6, 2.4)

let state = createState(seed)
let paused = false
let acc = 0
let shake = 0
let result = null

const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
renderer.shadowMap.enabled = true
renderer.shadowMap.type = THREE.PCFSoftShadowMap
renderer.toneMapping = THREE.ACESFilmicToneMapping
renderer.toneMappingExposure = 1.05
renderer.outputColorSpace = THREE.SRGBColorSpace
$('view').append(renderer.domElement)

const world = createWorld()
const fx = createFx(world.scene)
const actors = createActors(world.scene, fx)
const audio = createAudio()
const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 300)
const composer = new EffectComposer(renderer)
composer.addPass(new RenderPass(world.scene, camera))
const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.5, 0.5, 0.88)
composer.addPass(bloom)
composer.addPass(new OutputPass())

const focus = new THREE.Vector3(0, 0, 1.5)
const tmp = new THREE.Vector3()

function resize() {
  const w = innerWidth, h = innerHeight
  renderer.setSize(w, h, false)
  composer.setSize(w, h)
  bloom.setSize(w, h)
  camera.aspect = w / h
  camera.fov = w < h ? 58 : 46
  camera.updateProjectionMatrix()
}
addEventListener('resize', resize)
resize()

// ---------- 输入 ----------
// 镜头不旋转，屏幕右 = +x，屏幕下 = +z，摇杆方向直接对应地面方向。
const held = new Set()
const KEYMAP = { ArrowLeft: [-1, 0], KeyA: [-1, 0], ArrowRight: [1, 0], KeyD: [1, 0], ArrowUp: [0, -1], KeyW: [0, -1], ArrowDown: [0, 1], KeyS: [0, 1] }
let drag = null
const STICK = 56

function applyMove() {
  let x = 0, z = 0
  if (drag) { x = drag.vx; z = drag.vz } else for (const code of held) { x += KEYMAP[code][0]; z += KEYMAP[code][1] }
  if (['won', 'lost'].includes(state.phase) || paused) x = z = 0
  const len = Math.hypot(x, z)
  if (len > 1) { x /= len; z /= len }
  x = Math.round(x * 1000) / 1000; z = Math.round(z * 1000) / 1000
  if (x !== state.guard.mx || z !== state.guard.mz) state = step(state, { type: 'move', x, z })
}

const pad = $('pad'), stick = $('stick'), knob = $('knob')
pad.addEventListener('pointerdown', event => {
  audio.unlock()
  if (drag) return
  drag = { id: event.pointerId, x: event.clientX, y: event.clientY, vx: 0, vz: 0 }
  try { pad.setPointerCapture(event.pointerId) } catch { /* 部分浏览器的模拟触摸不支持捕获 */ }
  stick.hidden = false
  stick.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`
  knob.style.transform = ''
})
pad.addEventListener('pointermove', event => {
  if (!drag || event.pointerId !== drag.id) return
  let dx = event.clientX - drag.x, dy = event.clientY - drag.y
  const len = Math.hypot(dx, dy)
  if (len > STICK) { dx *= STICK / len; dy *= STICK / len }
  knob.style.transform = `translate(${dx}px, ${dy}px)`
  // 小于 8 像素视为未推动，避免手指轻微抖动带着人走。
  drag.vx = len < 8 ? 0 : dx / STICK
  drag.vz = len < 8 ? 0 : dy / STICK
  applyMove()
})
const endDrag = event => {
  if (!drag || event.pointerId !== drag.id) return
  drag = null
  stick.hidden = true
  applyMove()
}
pad.addEventListener('pointerup', endDrag)
pad.addEventListener('pointercancel', endDrag)

addEventListener('keydown', event => {
  if (KEYMAP[event.code]) {
    event.preventDefault()
    if (!held.has(event.code)) { held.add(event.code); applyMove() }
    return
  }
  if (event.repeat) return
  if (state.options.length && ['Digit1', 'Digit2', 'Digit3'].includes(event.code)) choose(Number(event.code.slice(5)) - 1)
  if (event.code === 'Escape' && RUNNING.includes(state.phase) && !state.options.length) togglePause()
  if (event.code === 'Enter' && state.phase === 'title') start()
})
addEventListener('keyup', event => { if (held.delete(event.code)) applyMove() })
addEventListener('blur', () => { held.clear(); drag = null; stick.hidden = true; applyMove() })

// ---------- 界面 ----------
function show(id, on) { $(id).hidden = !on }

const floats = []
function floatText(text, kind, x, y, z, life = 1) {
  if (floats.length > 28) { floats[0].el.remove(); floats.shift() }
  const el = document.createElement('span')
  el.className = 'float ' + kind
  el.textContent = text
  $('floats').append(el)
  floats.push({ el, pos: new THREE.Vector3(x, y, z), life, max: life })
}

let bannerTimer = 0
function banner(text, sub = '', boss = false) {
  const el = $('banner')
  el.textContent = text
  if (sub) { const s = document.createElement('small'); s.textContent = sub; el.append(s) }
  el.classList.toggle('boss', boss)
  el.classList.add('on')
  clearTimeout(bannerTimer)
  bannerTimer = setTimeout(() => el.classList.remove('on'), 2200)
}

const arrows = Array.from({ length: 8 }, () => { const i = document.createElement('i'); i.hidden = true; $('arrows').append(i); return i })

function start() {
  audio.unlock()
  state = state.phase === 'title' ? step(state, { type: 'start' }) : step(state, 'restart')
  begin()
  handle(state.events)
  applyMove()
}

function begin() {
  paused = false
  acc = 0
  result = null
  actors.reset()
  portalHeat.fill(0)
  for (const f of floats) f.el.remove()
  floats.length = 0
  show('title', false); show('result', false); show('pause-menu', false); show('picks', false)
  show('hud', true)
  document.body.classList.remove('titled')
  audio.setIntensity(1)
}

function togglePause(force) {
  paused = force ?? !paused
  show('pause-menu', paused)
  $('pause').setAttribute('aria-pressed', String(paused))
  applyMove()
}

function choose(index) {
  if (!state.options.length) return
  state = step(state, { type: 'pick', index })
  handle(state.events)
}

function renderPicks() {
  $('pick-title').textContent = `境界提升 · Lv ${state.level - state.pending + 1}`
  $('pick-cards').replaceChildren(...state.options.map((id, i) => {
    const up = UPGRADES[id]
    const card = document.createElement('button')
    card.type = 'button'
    card.id = 'pick-' + i
    card.className = 'card u-' + id
    card.innerHTML = `<b class="icon">${up.icon}</b><strong>${up.name}</strong><span>${up.text}</span><em>${up.now(state)}</em><kbd>${i + 1}</kbd>`
    card.addEventListener('click', () => choose(i))
    return card
  }))
  show('picks', true)
}

function finish() {
  const won = state.phase === 'won'
  result = state.phase
  audio.setIntensity(0)
  show('picks', false)
  show('result', true)
  $('result').className = 'overlay ' + (won ? 'won' : 'lost')
  $('result-title').textContent = won ? '守住了岭口' : '站房失守'
  $('stars').replaceChildren(...[1, 2, 3].map(k => {
    const star = document.createElement('i')
    star.className = 'star' + (won && state.stars >= k ? ' on' : '')
    star.style.animationDelay = `${0.25 + k * 0.22}s`
    return star
  }))
  $('stars').setAttribute('aria-label', won ? `${state.stars} 星` : '0 星')
  const ratio = Math.round(state.station.hp / state.station.max * 100)
  $('result-lines').innerHTML = won
    ? `<p>站房剩余 <b>${ratio}%</b> · 境界 <b>Lv ${state.level}</b></p><p>击退妖物 <b>${state.kills}</b> · 用时 <b>${Math.round(state.t * TICK)}</b> 秒</p>`
    : `<p>撑到第 <b>${state.wave}</b> 波 · 境界 <b>Lv ${state.level}</b></p><p>击退妖物 <b>${state.kills}</b></p>`
  $('result-tip').textContent = won
    ? (state.stars < 3 ? `站房剩余 ${rules.stars[1] * 100}% 以上得三星。吐雾菇会远程轰站房，看见紫色蘑菇先去砍它。` : '满星守站。')
    : state.wave <= 2 ? '妖物会去啃站房。迎着符阵亮起的方向走过去，靠近就会自动出刀。' : '升级时优先分剑和疾斩，砍得多才守得住后面的大波。'
  won ? audio.won() : audio.lost()
}

// ---------- 事件 ----------
const portalHeat = new Array(rules.portals.length).fill(0)
const portalFlash = new Array(rules.portals.length).fill(0)
let lastStation = state.station.hp
let stationHurt = 0
let lastBoss = state.enemies.find(e => e.type === 'boss')?.hp ?? 0

function handle(events) {
  for (const e of events) {
    actors.event(e)
    if (e.type === 'wave') {
      audio.wave(e.boss)
      audio.setIntensity(e.boss ? 2 : 1)
      if (e.boss) banner('第 8 波 · 首领', '石面山魈会砸地，别贴着它站', true)
      else banner(`第 ${e.wave} 波`, e.wave === 1 ? '迎着亮起的符阵走过去，靠近自动出刀' : e.wave === 4 ? '红金岩獠首领来了' : '')
    }
    if (e.type === 'spawn') {
      const i = rules.portals.findIndex(([x, z]) => Math.abs(x - e.x) < 0.01 && Math.abs(z - e.z) < 0.01)
      if (i >= 0) portalFlash[i] = 0.5
    }
    if (e.type === 'slash') {
      const g = state.guard
      fx.slash(g.x, g.z, g.face, g.range * 0.9, SLASH)
      audio.slash(e.hits.length)
      if (e.hits.length) {
        const dmg = Math.round(g.damage * 10) / 10
        for (const h of e.hits.slice(0, 3)) floatText(String(dmg), 'dmg', h.x, 1.4, h.z, 0.6)
      }
    }
    if (e.type === 'kill') {
      audio.kill(e.kind === 'chief' || e.kind === 'boss')
      if (e.kind === 'chief' || e.kind === 'boss') shake = Math.max(shake, 0.6)
    }
    if (e.type === 'stone') audio.stone()
    if (e.type === 'level') {
      audio.level()
      floatText(`Lv ${e.level}`, 'up', state.guard.x, 2.4, state.guard.z, 1.2)
    }
    if (e.type === 'pickOpen') renderPicks()
    if (e.type === 'pick') {
      audio.pick()
      floatText(UPGRADES[e.id].name, 'up', state.guard.x, 2.6, state.guard.z, 1.2)
      if (!state.options.length) show('picks', false)
    }
    if (e.type === 'down') {
      audio.down()
      banner('守站人倒下', `${rules.guard.revive} 秒后在站房前复苏`)
      shake = Math.max(shake, 0.5)
      if (navigator.vibrate) navigator.vibrate(80)
    }
    if (e.type === 'revive') floatText('复苏', 'good', state.guard.x, 2.2, state.guard.z, 1.2)
    if (e.type === 'slam') {
      audio.slam()
      shake = Math.max(shake, 0.9)
      if (navigator.vibrate) navigator.vibrate(60)
    }
    if (e.type === 'summon') floatText('召唤小妖', 'bad', e.x, 3.4, e.z, 1.2)
    if (e.type === 'boltHit') floatText(`−${e.damage}`, 'bad', 0, 3.2, 0, 0.9)
    if (e.type === 'cleared') {
      audio.cleared()
      banner(`守住第 ${e.wave} 波`, '缆车送来补给')
      if (e.repair) floatText(`修复 +${e.repair}`, 'good', 0, 3.6, 0, 1.6)
      cabinAt = 0
    }
  }
}

// ---------- 每帧 ----------
let last = performance.now()
let time = 0
let cabinAt = -1

function project(x, y, z) {
  tmp.set(x, y, z).project(camera)
  return [(tmp.x * 0.5 + 0.5) * innerWidth, (-tmp.y * 0.5 + 0.5) * innerHeight, tmp.z < 1]
}

function hud(dt) {
  const st = state.station
  $('wave').textContent = `第 ${Math.max(1, state.wave)}/${rules.waves.length} 波`
  $('station-fill').style.width = `${Math.max(0, st.hp / st.max * 100)}%`
  const box = document.querySelector('.station')
  box.classList.toggle('low', st.hp < st.max * 0.35)
  if (st.hp < lastStation - 0.5) {
    if (stationHurt <= 0) { box.classList.remove('hurt'); void box.offsetWidth; box.classList.add('hurt'); audio.station(); stationHurt = 0.6 }
    lastStation = st.hp
  } else if (st.hp > lastStation) lastStation = st.hp
  stationHurt -= dt
  $('kills').textContent = state.kills
  $('level').textContent = `Lv ${state.level}`
  $('xp-fill').style.width = `${Math.min(100, state.xp / levelNeed(state.level) * 100)}%`

  const boss = state.enemies.find(e => e.type === 'boss')
  $('boss-bar').hidden = !boss
  if (boss) {
    $('boss-fill').style.width = `${boss.hp / boss.max * 100}%`
    lastBoss = boss.hp
  }

  const g = state.guard
  const [bx, by] = project(actors.guardPos.x, 2.1, actors.guardPos.z)
  const bar = $('guard-bar')
  bar.style.transform = `translate(${bx - 28}px, ${by}px)`
  bar.classList.toggle('down', g.down > 0)
  $('guard-fill').style.width = `${g.down ? (1 - g.down / (rules.guard.revive / TICK)) * 100 : g.hp / g.max * 100}%`

  // 缆车补给期：显示下一波倒计时。
  const brk = $('break')
  brk.hidden = state.phase !== 'break'
  if (state.phase === 'break') brk.textContent = `下一波 ${Math.ceil(state.breakT * TICK)} 秒 · 去捡灵石`

  // 屏外的预警符阵、首领和正在啃站房的妖物，在屏幕边缘画箭头。
  const threats = []
  rules.portals.forEach(([x, z], i) => { if (portalHeat[i] > 0) threats.push([x, z, 'portal']) })
  if (boss) threats.push([boss.x, boss.z, ''])
  for (const e of state.enemies) if (e.mode === 'bite' || e.mode === 'spit') { threats.push([e.x, e.z, '']); if (threats.length >= arrows.length) break }
  let used = 0
  const m = 28
  for (const [x, z, kind] of threats) {
    if (used >= arrows.length) break
    const [sx, sy, front] = project(x, 0.5, z)
    if (front && sx > m && sx < innerWidth - m && sy > m + 70 && sy < innerHeight - m - 40) continue
    const cx = innerWidth / 2, cy = innerHeight / 2
    let dx = sx - cx, dy = sy - cy
    if (!front) { dx = -dx; dy = -dy }
    const k = Math.min((innerWidth / 2 - m) / Math.abs(dx || 1e-6), (innerHeight / 2 - m - 50) / Math.abs(dy || 1e-6))
    const a = arrows[used++]
    a.hidden = false
    a.className = kind
    a.style.transform = `translate(${cx + dx * k - 10}px, ${cy + dy * k - 12}px) rotate(${Math.atan2(dy, dx)}rad)`
  }
  for (let i = used; i < arrows.length; i++) arrows[i].hidden = true

  for (let i = floats.length - 1; i >= 0; i--) {
    const f = floats[i]
    f.life -= dt
    f.pos.y += dt * 1.6
    const [x, y] = project(f.pos.x, f.pos.y, f.pos.z)
    const k = 1 - f.life / f.max
    f.el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%) scale(${k < 0.15 ? 0.6 + k / 0.15 * 0.5 : 1.1 - k * 0.1})`
    f.el.style.opacity = Math.min(1, f.life / f.max * 3)
    if (f.life <= 0) { f.el.remove(); floats.splice(i, 1) }
  }
}

// 符阵热度：本波队列里下一只妖物出现前 warnSeconds 秒开始亮，出怪瞬间更亮。
function portals(dt) {
  const warn = rules.warnSeconds / TICK
  const next = new Array(rules.portals.length).fill(Infinity)
  if (state.phase === 'fight') for (const q of state.queue) if (q.t < next[q.portal]) next[q.portal] = q.t
  for (let i = 0; i < portalHeat.length; i++) {
    const until = next[i] - state.waveT
    const before = portalHeat[i]
    portalHeat[i] = until <= warn ? Math.max(0.05, 1 - until / warn) : 0
    if (before === 0 && portalHeat[i] > 0 && until > warn * 0.6) audio.warn()
    portalFlash[i] = Math.max(0, portalFlash[i] - dt)
    world.portal(i, portalFlash[i] > 0 ? 1.4 : portalHeat[i])
  }
}

// 缆车：清场后从山下驶来，停靠，再在下一波开打前离开。
function cabin(dt) {
  if (cabinAt < 0) { world.cabin(0); return }
  cabinAt += dt
  const total = rules.breakSeconds
  const p = cabinAt / total
  const before = (cabinAt - dt) / total
  if (before < 0.4 && p >= 0.4) audio.cabin()
  world.cabin(p < 0.4 ? p / 0.4 : p < 0.85 ? 1 : Math.max(0, (1 - p) / 0.15))
  if (p >= 1) cabinAt = -1
}

// 帧耗时持续偏高时逐级降画质：先关泛光并降分辨率，再关阴影。
let quality = 0
let slowFrames = 0
let sampled = 0
function adapt(ms) {
  if (quality >= 2) return
  sampled++
  if (ms > 34) slowFrames++
  if (sampled < 90) return
  if (slowFrames > 60) {
    quality++
    if (quality === 1) { renderer.setPixelRatio(1); resize() }
    if (quality === 2) { renderer.shadowMap.enabled = false; world.sun.castShadow = false }
  }
  sampled = slowFrames = 0
}

function frame(now) {
  const raw = (now - last) / 1000
  const dt = Math.min(0.5, raw)
  last = now
  time += dt
  adapt(raw * 1000)
  if (!paused && RUNNING.includes(state.phase) && !state.options.length) {
    acc += dt
    let n = 0
    while (acc >= TICK && n++ < 20) {
      state = step(state, 'tick')
      handle(state.events)
      acc -= TICK
      if (!RUNNING.includes(state.phase) || state.options.length) { acc = 0; break }
    }
    if (['won', 'lost'].includes(state.phase) && !result) finish()
  }
  const live = !paused && !state.options.length && RUNNING.includes(state.phase)

  // 镜头：俯视斜角，主要跟随守站人，同时把站房留在画面里。
  const portrait = innerWidth < innerHeight
  const follow = portrait ? 0.78 : 0.55
  const boss = actors.bossVisible
  tmp.set(actors.guardPos.x * follow, 0, actors.guardPos.z * follow + (portrait ? 1 : 1.5))
  if (state.phase === 'title') tmp.set(Math.sin(time * 0.15) * 2, 0, 1.5)
  focus.lerp(tmp, Math.min(1, dt * 3))
  const height = (portrait ? 24 : 17) + (boss ? 3 : 0)
  const back = (portrait ? 13 : 12) + (boss ? 2 : 0)
  camera.position.set(focus.x, height, focus.z + back)
  if (shake > 0 && !reducedMotion) {
    camera.position.x += (fx.rand() - 0.5) * shake * 0.8
    camera.position.z += (fx.rand() - 0.5) * shake * 0.6
  }
  shake = Math.max(0, shake - dt * 2.4)
  camera.lookAt(focus.x, 0, focus.z - 1)

  portals(live ? dt : 0)
  cabin(live || state.phase === 'break' ? dt : 0)
  audio.update()
  world.update(time)
  actors.update(state, live ? dt : 0, time, camera)
  fx.update(live ? dt : 0, actors.guardPos)
  hud(live ? dt : 0)
  if (quality === 0) composer.render()
  else renderer.render(world.scene, camera)
}

// ---------- 按钮 ----------
$('start').addEventListener('click', start)
$('restart').addEventListener('click', start)
$('again').addEventListener('click', () => togglePause(false))
$('pause').addEventListener('click', () => { if (RUNNING.includes(state.phase) && !state.options.length) togglePause() })
$('quit').addEventListener('click', () => {
  state = createState(seed)
  paused = false; result = null
  actors.reset()
  portalHeat.fill(0)
  cabinAt = -1
  show('pause-menu', false); show('hud', false); show('result', false); show('picks', false); show('title', true)
  document.body.classList.add('titled')
  audio.setIntensity(0)
  applyMove()
})
$('restart-run').addEventListener('click', () => { togglePause(false); state = step(state, 'restart'); begin(); handle(state.events); applyMove() })
for (const id of ['sound', 'music']) {
  const button = $(id)
  button.addEventListener('click', () => {
    audio.unlock()
    audio[id] = !audio[id]
    button.setAttribute('aria-pressed', String(audio[id]))
  })
}

renderer.setAnimationLoop(frame)
window.__ruojingReady = true
window.__ruojingRules = { createState, step }

const r1 = v => Math.round(v * 10) / 10
window.__ruojingInspect = () => {
  const boss = state.enemies.find(e => e.type === 'boss')
  const g = state.guard
  // threat：离站房最近的妖物；stone：离守站人最近的灵石。供体验官判断该往哪走。
  const near = (list, x, z) => list.reduce((b, e) => (!b || Math.hypot(e.x - x, e.z - z) < Math.hypot(b.x - x, b.z - z) ? e : b), null)
  const pos = p => p ? { x: r1(p.x), z: r1(p.z) } : null
  return {
    threat: pos(near(state.enemies, 0, 0)), stone: pos(near(state.stones, g.x, g.z)),
    phase: state.phase, paused, wave: state.wave, kills: state.kills, stars: state.stars,
    station: Math.ceil(state.station.hp), stationMax: state.station.max,
    guardX: r1(state.guard.x), guardZ: r1(state.guard.z), guardHp: Math.ceil(state.guard.hp), down: state.guard.down > 0,
    moving: state.guard.mx !== 0 || state.guard.mz !== 0,
    level: state.level, xp: state.xp, picking: state.options.length > 0, options: [...state.options],
    picks: state.taken.length, taken: [...state.taken], enemies: state.enemies.length, stones: state.stones.length,
    boss: boss ? Math.ceil(boss.hp) : 0, sound: audio.sound, music: audio.music, quality, particles: fx.count,
  }
}
window.__ruojingSelfTests = () => [
  { name: '站房耐久在 0 到上限之间', passed: state.station.hp >= 0 && state.station.hp <= state.station.max + 1e-9 },
  { name: '守站人在山台内', passed: Math.hypot(state.guard.x, state.guard.z) <= rules.arena + 1e-6 },
  { name: '守站人生命不为负', passed: state.guard.hp >= 0 && state.guard.hp <= state.guard.max + 1e-9 },
  { name: '三选一只在战斗中出现', passed: !state.options.length || RUNNING.includes(state.phase) },
  { name: '结算后状态不再推进', passed: !['won', 'lost'].includes(state.phase) || Boolean(result) },
]
