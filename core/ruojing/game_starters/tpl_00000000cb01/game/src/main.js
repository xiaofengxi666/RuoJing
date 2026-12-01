// 雾潮突围：渲染循环、输入与界面。玩法全部在 rules.js，固定 30Hz 推进。
import * as THREE from 'three'
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js'
import { TICK, createState, gateValue, rules, step } from './rules.js'
import { createWorld } from './scene.js'
import { createActors, laneX } from './actors.js'
import { createFx } from './fx.js'
import { createAudio } from './audio.js'

const $ = id => document.getElementById(id)
const UPGRADES = {
  power: { name: '火力强化', text: '每发伤害 ×1.4', icon: '✦' },
  rate: { name: '速射', text: '射速 ×1.3', icon: '≫' },
  reinforce: { name: '增援', text: '立即 +10 人，再加现有 30%', icon: '+' },
  shield: { name: '防爆盾', text: '接敌和重击损失 −40%', icon: '◈' },
  breach: { name: '破甲弹', text: '对首领伤害 ×1.8', icon: '✚' },
  range: { name: '远射', text: '射程 +10 米', icon: '⟶' },
}
const seed = Number.isInteger(window.__ruojingSeed) ? window.__ruojingSeed : 1
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches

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

const world = createWorld(renderer)
const fx = createFx(world.scene)
const actors = createActors(world.scene, fx)
const audio = createAudio()
const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 400)
const composer = new EffectComposer(renderer)
composer.addPass(new RenderPass(world.scene, camera))
const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.55, 0.5, 0.86)
composer.addPass(bloom)
composer.addPass(new OutputPass())

const camPos = new THREE.Vector3(0, 9, 12)
const camLook = new THREE.Vector3(0, 0, -14)
const tmp = new THREE.Vector3()

function resize() {
  const w = innerWidth, h = innerHeight
  renderer.setSize(w, h, false)
  composer.setSize(w, h)
  bloom.setSize(w, h)
  camera.aspect = w / h
  camera.fov = w < h ? 64 : 52
  camera.updateProjectionMatrix()
}
addEventListener('resize', resize)
resize()

// ---------- 输入 ----------
function steer(x) {
  if (!['title', 'run', 'boss', 'pick'].includes(state.phase) || paused) return
  const tx = Math.round(Math.max(-1, Math.min(1, x)) * 100) / 100
  if (tx !== state.tx) state = step(state, { type: 'steer', x: tx })
}

let drag = null
const pad = $('pad')
pad.addEventListener('pointerdown', event => {
  audio.unlock()
  drag = { id: event.pointerId, x: event.clientX, tx: state.tx }
  try { pad.setPointerCapture(event.pointerId) } catch { /* 部分浏览器的模拟触摸不支持捕获 */ }
})
pad.addEventListener('pointermove', event => {
  if (!drag || event.pointerId !== drag.id) return
  steer(drag.tx + (event.clientX - drag.x) / Math.max(160, innerWidth * 0.38) * 2)
})
const endDrag = event => { if (drag && event.pointerId === drag.id) drag = null }
pad.addEventListener('pointerup', endDrag)
pad.addEventListener('pointercancel', endDrag)

addEventListener('keydown', event => {
  if (event.repeat) return
  if (['ArrowLeft', 'KeyA'].includes(event.code)) { steer(-0.6); event.preventDefault() }
  if (['ArrowRight', 'KeyD'].includes(event.code)) { steer(0.6); event.preventDefault() }
  if (state.phase === 'pick' && ['Digit1', 'Digit2', 'Digit3'].includes(event.code)) choose(Number(event.code.slice(5)) - 1)
  if (event.code === 'Escape' && ['run', 'boss'].includes(state.phase)) togglePause()
  if (event.code === 'Enter' && state.phase === 'title') start()
})

// ---------- 界面 ----------
const progressMarks = $('marks')
for (const g of rules.gates) {
  const mark = document.createElement('i')
  mark.className = 'gate-mark'
  mark.style.left = `${g.z / rules.boss.z * 100}%`
  progressMarks.append(mark)
}
for (const z of rules.picks) {
  const mark = document.createElement('i')
  mark.className = 'pick-mark'
  mark.style.left = `${z / rules.boss.z * 100}%`
  progressMarks.append(mark)
}

const floats = []
function floatText(text, kind, worldPos) {
  const el = document.createElement('span')
  el.className = 'float ' + kind
  el.textContent = text
  $('floats').append(el)
  floats.push({ el, pos: worldPos.clone(), life: 1.1 })
}

function show(id, on) { $(id).hidden = !on }

function start() {
  audio.unlock()
  if (state.phase === 'title') state = step(state, { type: 'start' })
  else state = step(state, 'restart')
  begin()
}

function begin() {
  paused = false
  acc = 0
  result = null
  actors.reset()
  show('title', false); show('result', false); show('pause-menu', false); show('picks', false)
  show('hud', true)
  document.body.classList.remove('titled')
  audio.setIntensity(1)
  $('notice').textContent = '左右拖动选门，穿过数值门扩充小队'
  $('notice').classList.add('on')
  setTimeout(() => $('notice').classList.remove('on'), 2600)
}

function togglePause(force) {
  paused = force ?? !paused
  show('pause-menu', paused)
  $('pause').setAttribute('aria-pressed', String(paused))
}

function choose(index) {
  if (state.phase !== 'pick') return
  state = step(state, { type: 'pick', index })
  handle(state.events)
}

function renderPicks() {
  const box = $('pick-cards')
  box.replaceChildren(...state.options.map((id, i) => {
    const up = UPGRADES[id]
    const card = document.createElement('button')
    card.type = 'button'
    card.id = 'pick-' + i
    card.className = 'card u-' + id
    card.innerHTML = `<b class="icon">${up.icon}</b><strong>${up.name}</strong><span>${up.text}</span><kbd>${i + 1}</kbd>`
    card.addEventListener('click', () => choose(i))
    return card
  }))
}

function finish() {
  const won = state.phase === 'won'
  result = state.phase
  audio.setIntensity(0)
  show('picks', false)
  show('result', true)
  $('result').className = 'overlay ' + (won ? 'won' : 'lost')
  $('result-title').textContent = won ? '突围成功' : '小队覆灭'
  $('stars').replaceChildren(...[1, 2, 3].map(k => {
    const star = document.createElement('i')
    star.className = 'star' + (won && state.stars >= k ? ' on' : '')
    star.style.animationDelay = `${0.25 + k * 0.22}s`
    return star
  }))
  $('stars').setAttribute('aria-label', won ? `${state.stars} 星` : '0 星')
  const reach = Math.min(100, Math.round(state.z / (rules.boss.z - rules.bossStop) * 100))
  $('result-lines').innerHTML = won
    ? `<p>幸存 <b>${state.squad}</b> 人 · 峰值 <b>${state.peak}</b> 人</p><p>击倒 <b>${state.kills}</b> · 用时 <b>${Math.round(state.t * TICK)}</b> 秒</p>`
    : `<p>推进 <b>${reach}%</b> · 峰值 <b>${state.peak}</b> 人</p><p>${state.z < 140 ? '负数门会减员，看清门上的数字再选。' : '侧边尸群可以绕开，全宽尸群要靠人数和火力硬冲。'}</p>`
  $('result-tip').textContent = won
    ? (state.stars < 3 ? `剩余 ${rules.stars[1]} 人以上得三星。试试先射击加码门，再进倍率门。` : '满星通关。')
    : '换一条门的组合再试。'
  won ? audio.won() : audio.lost()
}

// ---------- 事件 ----------
function handle(events) {
  for (const e of events) {
    actors.event(e, state)
    if (e.type === 'gate') {
      const diff = e.after - e.before
      const door = state.gates[e.index][e.side]
      const label = door.op === 'mul' ? `×${gateValue(door)}` : diff >= 0 ? `+${diff}` : `${diff}`
      floatText(label, diff >= 0 ? 'good' : 'bad', tmp.set(laneX(state.x), 2.6, -state.z - 1))
      audio.gate(diff >= 0, door.op === 'mul')
      if (diff < 0) shake = Math.max(shake, 0.25)
    }
    if (e.type === 'gate-hit' && fx.rand() < 0.2) audio.gateHit()
    if (e.type === 'kill' && fx.rand() < 0.35) audio.splat(e.count)
    if (e.type === 'contact') {
      floatText(`−${e.loss}`, 'bad', tmp.set(laneX(state.x), 2.4, -state.z - 1))
      audio.contact(e.loss)
      shake = Math.max(shake, 0.6)
      if (navigator.vibrate) navigator.vibrate(40)
    }
    if (e.type === 'slam') {
      if (e.loss) floatText(`−${e.loss}`, 'bad', tmp.set(laneX(state.x), 2.4, -state.z - 1))
      audio.slam(e.enraged)
      shake = Math.max(shake, e.enraged ? 1 : 0.75)
    }
    if (e.type === 'pick-open') { renderPicks(); show('picks', true); audio.open() }
    if (e.type === 'pick') {
      show('picks', false)
      audio.pick()
      floatText(UPGRADES[e.id].name, 'up', tmp.set(laneX(state.x), 2.8, -state.z))
    }
    if (e.type === 'boss-start') {
      audio.setIntensity(2)
      $('notice').textContent = '首领：躲不开重击，靠人数和火力压倒它'
      $('notice').classList.add('on')
      setTimeout(() => $('notice').classList.remove('on'), 2600)
    }
  }
}

// ---------- 每帧 ----------
let last = performance.now()
let time = 0

function hud(dt) {
  $('squad-count').textContent = state.squad
  $('progress-fill').style.width = `${Math.min(100, state.z / (rules.boss.z - rules.bossStop) * 100)}%`
  $('kills').textContent = state.kills
  const bossOn = state.phase === 'boss' || (state.phase === 'won' && state.z > 500)
  $('boss-bar').hidden = !bossOn
  if (bossOn) {
    $('boss-fill').style.width = `${state.boss.hp / state.boss.max * 100}%`
    $('boss-bar').classList.toggle('enraged', state.boss.hp < state.boss.max * rules.boss.enrage)
  }
  if (state.phase === 'pick') $('pick-timer').style.width = `${state.pickTimer * TICK / rules.pickSeconds * 100}%`

  // 人数气泡跟随小队
  tmp.copy(actors.squadCenter).setY(2.1).project(camera)
  const badge = $('squad-badge')
  badge.style.transform = `translate(${(tmp.x * 0.5 + 0.5) * innerWidth}px, ${(-tmp.y * 0.5 + 0.5) * innerHeight}px) translate(-50%, -100%)`
  badge.classList.toggle('low', state.squad < 15)

  for (let i = floats.length - 1; i >= 0; i--) {
    const f = floats[i]
    f.life -= dt
    f.pos.y += dt * 1.8
    tmp.copy(f.pos).project(camera)
    f.el.style.transform = `translate(${(tmp.x * 0.5 + 0.5) * innerWidth}px, ${(-tmp.y * 0.5 + 0.5) * innerHeight}px) translate(-50%, -50%) scale(${1 + (1 - f.life) * 0.25})`
    f.el.style.opacity = Math.min(1, f.life * 2.5)
    if (f.life <= 0) { f.el.remove(); floats.splice(i, 1) }
  }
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
  if (!paused && ['run', 'boss', 'pick'].includes(state.phase)) {
    acc += dt
    let n = 0
    while (acc >= TICK && n++ < 20) {
      state = step(state, 'tick')
      handle(state.events)
      acc -= TICK
      if (!['run', 'boss', 'pick'].includes(state.phase)) break
    }
    if (['won', 'lost'].includes(state.phase) && !result) finish()
  }

  const x = laneX(state.x), z = -state.z
  const bossView = state.phase === 'boss' || state.phase === 'won' && state.z > 500
  const portrait = innerWidth < innerHeight
  const height = bossView ? 13 : portrait ? 11 : 9
  const back = bossView ? 15 : portrait ? 13 : 11
  camPos.lerp(tmp.set(x * 0.45, height, z + back), Math.min(1, dt * 4))
  camera.position.copy(camPos)
  if (shake > 0 && !reducedMotion) {
    camera.position.x += (fx.rand() - 0.5) * shake * 0.7
    camera.position.y += (fx.rand() - 0.5) * shake * 0.5
  }
  shake = Math.max(0, shake - dt * 2.2)
  camLook.lerp(tmp.set(x * 0.3, bossView ? 3 : 0, z - (bossView ? 18 : 15)), Math.min(1, dt * 5))
  camera.lookAt(camLook)
  world.follow(state.z)

  if (['run', 'boss'].includes(state.phase) && !paused) audio.shots(Math.min(state.squad, 400) * state.rate)
  audio.update()
  actors.update(state, paused ? 0 : dt, time)
  fx.update(paused ? 0 : dt)
  hud(dt)
  if (quality === 0) composer.render()
  else renderer.render(world.scene, camera)
}

// ---------- 按钮 ----------
$('start').addEventListener('click', start)
$('restart').addEventListener('click', start)
$('again').addEventListener('click', () => togglePause(false))
$('pause').addEventListener('click', () => { if (['run', 'boss'].includes(state.phase)) togglePause() })
$('quit').addEventListener('click', () => {
  state = createState(seed)
  paused = false; result = null
  actors.reset()
  show('pause-menu', false); show('hud', false); show('result', false); show('picks', false); show('title', true)
  document.body.classList.add('titled')
  audio.setIntensity(0)
})
$('restart-run').addEventListener('click', () => { togglePause(false); state = step(state, 'restart'); begin() })
for (const [id, key] of [['sound', 'sound'], ['music', 'music']]) {
  const button = $(id)
  button.addEventListener('click', () => {
    audio.unlock()
    audio[key] = !audio[key]
    button.setAttribute('aria-pressed', String(audio[key]))
  })
}

renderer.setAnimationLoop(frame)
window.__ruojingReady = true
window.__ruojingRules = { createState, step }

window.__ruojingInspect = () => ({
  phase: state.phase, paused, squad: state.squad, peak: state.peak, kills: state.kills,
  z: Math.round(state.z * 10) / 10, x: Math.round(state.x * 100) / 100, tx: state.tx,
  picks: state.taken.length, taken: [...state.taken], options: [...state.options],
  stars: state.stars, boss: Math.ceil(state.boss.hp), gatesPassed: state.gates.filter(g => g.passed).map(g => g.passed),
  sound: audio.sound, music: audio.music, particles: fx.count, quality,
})
window.__ruojingSelfTests = () => [
  { name: '兵力在 0 到上限之间', passed: state.squad >= 0 && state.squad <= rules.maxSquad },
  { name: '首领血量不为负', passed: state.boss.hp >= 0 },
  { name: '已过的门按顺序', passed: state.gates.every((g, i) => !g.passed || state.gates.slice(0, i).every(p => p.passed)) },
  { name: '结算后状态不再推进', passed: !['won', 'lost'].includes(state.phase) || Boolean(result) },
]
