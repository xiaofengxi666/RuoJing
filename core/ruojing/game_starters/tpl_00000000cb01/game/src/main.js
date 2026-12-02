// 渲染和输入使用同一份 30 Hz 规则。用屏幕状态决定谁接收操作。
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
import { TRIAL } from './config.js'
import { $, renderPicks, renderResult, runRecord, setupRoute, updateHud, updatePickTimer, upgradeName } from './ui.js'

const seed = Number.isInteger(window.__ruojingSeed) ? window.__ruojingSeed : 1
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches
const screens = ['title', 'guide', 'picks', 'pause-menu', 'result']
const firstFocus = { title: 'start', guide: 'guide-back', play: 'pad', picks: 'pick-0', 'pause-menu': 'again', result: 'restart' }
let state = createState(seed)
let screen = 'title'
let acc = 0, shake = 0, time = 0
let result = null, drag = null, noticeTime = 0
let lastHudState = null
const floats = []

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
const camPos = new THREE.Vector3()
const camLook = new THREE.Vector3()
const tmp = new THREE.Vector3()
const record = runRecord(TRIAL)

function resize() {
  renderer.setSize(innerWidth, innerHeight, false)
  composer.setSize(innerWidth, innerHeight)
  camera.aspect = innerWidth / innerHeight
  camera.fov = innerWidth < innerHeight ? 64 : 52
  camera.updateProjectionMatrix()
}
addEventListener('resize', resize)
resize()
setupRoute(TRIAL)

function showScreen(next, focus = firstFocus[next]) {
  screen = next
  drag = null
  for (const id of screens) $(id).hidden = id !== next
  $('hud').hidden = next !== 'play'
  $('pad').inert = next !== 'play'
  $('toggles').hidden = !['title', 'pause-menu'].includes(next)
  document.body.classList.toggle('titled', next === 'title' || next === 'guide')
  $(focus)?.focus({ preventScroll: true })
}

function notify(message, seconds = 2) {
  $('notice').textContent = message
  $('notice').classList.add('on')
  noticeTime = seconds
}

function begin() {
  audio.unlock()
  state = state.phase === 'title' ? step(state, { type: 'start' }) : step(state, 'restart')
  acc = shake = time = 0
  result = null
  for (const f of floats) f.el.remove()
  floats.length = 0
  actors.reset()
  fx.reset()
  camPos.set(0, innerWidth < innerHeight ? 11 : 9, innerWidth < innerHeight ? 13 : 11)
  camLook.set(0, 0, -15)
  updateHud(state, TRIAL)
  showScreen('play')
  audio.setIntensity(1)
  notify('瞄准加码门，持续射击能打高门上的数字。', 2.6)
}

function title() {
  state = createState(seed)
  result = null
  audio.setIntensity(0)
  showScreen('title')
}

function pause() {
  if (screen === 'pause-menu') {
    showScreen(state.phase === 'pick' ? 'picks' : 'play')
    audio.setIntensity(state.phase === 'boss' ? 2 : 1)
  } else if (screen === 'play' || screen === 'picks') {
    $('pause-distance').textContent = Math.floor(state.z) + ' m'
    showScreen('pause-menu')
    audio.setIntensity(0)
  }
}

function steer(x) {
  if (screen !== 'play' && screen !== 'title') return
  const tx = Math.round(Math.max(-1, Math.min(1, x)) * 100) / 100
  if (tx !== state.tx) state = step(state, { type: 'steer', x: tx })
}

function pulse() {
  if (screen !== 'play') return
  const next = step(state, { type: 'pulse' })
  if (next === state) return
  state = next
  audio.unlock()
  handle(state.events)
  updateHud(state, TRIAL)
}

function choose(index) {
  if (screen !== 'picks') return
  state = step(state, { type: 'pick', index })
  handle(state.events)
}

function finish(trialEnded = false) {
  result = trialEnded ? 'trial' : state.phase
  audio.setIntensity(0)
  renderResult(state, trialEnded)
  record(state)
  showScreen('result')
  if (trialEnded || state.phase === 'won') audio.won()
  else audio.lost()
}

function floatText(label, kind, height) {
  const el = document.createElement('span')
  el.className = 'float ' + kind
  el.textContent = label
  $('floats').append(el)
  floats.push({ el, pos: new THREE.Vector3(laneX(state.x), height, -state.z - 1), life: 1.1 })
}

function handle(events) {
  for (const e of events) {
    actors.event(e, state)
    if (e.type === 'pulse') {
      fx.ring(laneX(state.x), -state.z, 6, '#93ffe0', .65)
      audio.pulse()
      notify('脉冲超载 · 火力翻倍', 1.5)
    }
    if (e.type === 'gate') {
      const diff = e.after - e.before, door = state.gates[e.index][e.side]
      const label = door.op === 'mul' ? '×' + gateValue(door) : (diff >= 0 ? '+' : '−') + Math.abs(diff)
      floatText(label, diff >= 0 ? 'good' : 'bad', 2.6)
      audio.gate(diff >= 0, door.op === 'mul')
      if (diff < 0) shake = Math.max(shake, .25)
    }
    if (e.type === 'gate-hit' && fx.rand() < .2) audio.gateHit()
    if (e.type === 'kill' && fx.rand() < .35) audio.splat(e.count)
    if (e.type === 'contact') {
      floatText('−' + e.loss, 'bad', 2.4)
      audio.contact(e.loss)
      shake = Math.max(shake, .6)
      if (navigator.vibrate && !reducedMotion) navigator.vibrate(40)
    }
    if (e.type === 'slam') {
      if (e.blocked) {
        fx.ring(laneX(state.x), -state.z, 8, '#93ffe0', .6)
        floatText('格挡', 'good', 2.8)
      } else floatText('−' + e.loss, 'bad', 2.4)
      audio.slam(e.enraged)
      shake = Math.max(shake, e.blocked ? .2 : e.enraged ? 1 : .75)
    }
    if (e.type === 'pick-open') {
      if (TRIAL) { finish(true); return }
      renderPicks(state, choose)
      showScreen('picks')
      audio.open()
    }
    if (e.type === 'pick') {
      showScreen('play')
      audio.pick()
      floatText(upgradeName(e.id), 'up', 2.8)
    }
    if (e.type === 'boss-start') {
      audio.setIntensity(2)
      notify('巨像接敌 · 看准重击倒计时，脉冲可以格挡。', 2.6)
    }
  }
}

const pad = $('pad')
pad.addEventListener('pointerdown', event => {
  if (screen !== 'play' || drag) return
  audio.unlock()
  drag = { id: event.pointerId, x: event.clientX, tx: state.tx }
  try { pad.setPointerCapture(event.pointerId) } catch { /* 模拟触摸可能不支持捕获 */ }
})
pad.addEventListener('pointermove', event => {
  if (drag?.id === event.pointerId) steer(drag.tx + (event.clientX - drag.x) / Math.max(160, innerWidth * .38) * 2)
})
const endDrag = event => { if (drag?.id === event.pointerId) drag = null }
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) pad.addEventListener(type, endDrag)

function focusButtons(direction) {
  const buttons = [...document.querySelectorAll('button')].filter(button => button.getClientRects().length)
  const i = buttons.indexOf(document.activeElement)
  buttons[(i + direction + buttons.length) % buttons.length]?.focus()
}
function back() {
  if (screen === 'guide') showScreen('title', 'guide-open')
  else if (screen === 'result') title()
  else pause()
}
addEventListener('keydown', event => {
  if (event.repeat) return
  const key = event.code
  if (key === 'Escape') { back(); event.preventDefault(); return }
  if (key === 'Tab' && !['play', 'title'].includes(screen)) {
    focusButtons(event.shiftKey ? -1 : 1)
    event.preventDefault()
    return
  }
  if (screen === 'title' || screen === 'play') {
    if (['ArrowLeft', 'KeyA'].includes(key)) { steer(-.6); event.preventDefault() }
    if (['ArrowRight', 'KeyD'].includes(key)) { steer(.6); event.preventDefault() }
    if (key === 'Space' && screen === 'play') { pulse(); event.preventDefault() }
    if (key === 'Enter' && screen === 'title' && !(event.target instanceof HTMLButtonElement)) begin()
  } else if (screen === 'picks' && /^Digit[1-3]$/.test(key)) {
    choose(Number(key.at(-1)) - 1)
  } else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(key)) {
    focusButtons(key === 'ArrowLeft' || key === 'ArrowUp' ? -1 : 1)
    event.preventDefault()
  }
})
document.addEventListener('visibilitychange', () => { if (document.hidden && ['play', 'picks'].includes(screen)) pause() })

// 标准手柄：十字键或左摇杆选道，A 确认 / 脉冲，Start 暂停。
let gamepadIndex = null, held = []
addEventListener('gamepadconnected', e => {
  if (e.gamepad.mapping === 'standard') { gamepadIndex = e.gamepad.index; held = []; $('pad-help').hidden = false }
})
addEventListener('gamepaddisconnected', e => {
  if (e.gamepad.index === gamepadIndex) { gamepadIndex = null; $('pad-help').hidden = true }
})
function gamepadInput() {
  if (gamepadIndex === null) return
  const gp = navigator.getGamepads()[gamepadIndex]
  if (!gp) return
  const down = gp.buttons.map(b => b.pressed)
  down[14] ||= gp.axes[0] < -.55
  down[15] ||= gp.axes[0] > .55
  down[12] ||= gp.axes[1] < -.55
  down[13] ||= gp.axes[1] > .55
  const pressed = i => down[i] && !held[i]
  if (pressed(9)) pause()
  else if (pressed(1)) back()
  else if (screen === 'play') {
    if (pressed(14)) steer(-.6)
    if (pressed(15)) steer(.6)
    if (pressed(0)) pulse()
  } else if (pressed(0)) document.activeElement?.click()
  else if (pressed(12) || pressed(14)) focusButtons(-1)
  else if (pressed(13) || pressed(15)) focusButtons(1)
  held = down
}

function drawLabels(dt) {
  tmp.copy(actors.squadCenter).setY(2.1).project(camera)
  const project = () => 'translate(' + (tmp.x * .5 + .5) * innerWidth + 'px,' + (-tmp.y * .5 + .5) * innerHeight + 'px)'
  $('squad-badge').style.transform = project() + ' translate(-50%, -100%)'
  for (let i = floats.length - 1; i >= 0; i--) {
    const f = floats[i]
    f.life -= dt
    f.pos.y += dt * 1.8
    tmp.copy(f.pos).project(camera)
    f.el.style.transform = project() + ' translate(-50%, -50%)'
    f.el.style.opacity = Math.min(1, f.life * 2.5)
    if (f.life <= 0) { f.el.remove(); floats.splice(i, 1) }
  }
  if (noticeTime > 0) {
    noticeTime -= dt
    if (noticeTime <= 0) $('notice').classList.remove('on')
  }
}

let quality = 0, slowFrames = 0, sampled = 0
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

let last = performance.now()
function frame(now) {
  const raw = (now - last) / 1000, dt = Math.min(.5, raw)
  last = now
  gamepadInput()
  if (screen === 'title' || screen === 'guide') {
    audio.update()
    return
  }
  const playing = screen === 'play' || screen === 'picks'
  if (playing) {
    adapt(raw * 1000)
    acc += dt
    while (acc >= TICK) {
      acc -= TICK
      state = step(state, 'tick')
      handle(state.events)
      if (state.phase === 'won' || state.phase === 'lost') finish()
      if (screen === 'result') break
    }
  }
  const moving = screen === 'play'
  const visualDt = moving || screen === 'result' ? dt : 0
  time += visualDt
  const x = laneX(state.x), z = -state.z
  const bossView = state.phase === 'boss' || state.phase === 'won'
  const portrait = innerWidth < innerHeight
  const height = bossView ? 13 : portrait ? 11 : 9
  const back = bossView ? 15 : portrait ? 13 : 11
  camPos.lerp(tmp.set(x * .45, height, z + back), Math.min(1, dt * 4))
  camera.position.copy(camPos)
  if (shake > 0 && !reducedMotion && moving) {
    camera.position.x += (fx.rand() - .5) * shake * .7
    camera.position.y += (fx.rand() - .5) * shake * .5
  }
  shake = Math.max(0, shake - visualDt * 2.2)
  camLook.lerp(tmp.set(x * .3, bossView ? 3 : 0, z - (bossView ? 18 : 15)), Math.min(1, dt * 5))
  camera.lookAt(camLook)
  camera.updateMatrixWorld()
  world.follow(state.z)
  if (moving) audio.shots(Math.min(state.squad, 400) * state.rate * (state.pulseTicks > 0 ? 2 : 1))
  audio.update()
  actors.update(state, visualDt, time)
  fx.update(visualDt)
  if (moving) {
    if (state !== lastHudState) updateHud(state, TRIAL)
    drawLabels(dt)
  } else if (screen === 'picks' && state !== lastHudState) updatePickTimer(state)
  lastHudState = state
  if (quality === 0) composer.render()
  else renderer.render(world.scene, camera)
}

$('start').addEventListener('click', begin)
$('restart').addEventListener('click', begin)
$('restart-run').addEventListener('click', begin)
$('guide-open').addEventListener('click', () => showScreen('guide'))
$('guide-back').addEventListener('click', back)
$('again').addEventListener('click', pause)
$('pause').addEventListener('click', pause)
$('quit').addEventListener('click', title)
$('result-home').addEventListener('click', title)
$('lane-left').addEventListener('click', () => steer(-.6))
$('lane-right').addEventListener('click', () => steer(.6))
$('pulse').addEventListener('click', pulse)
for (const id of ['sound', 'music']) {
  $(id).addEventListener('click', () => {
    audio.unlock()
    audio[id] = !audio[id]
    $(id).setAttribute('aria-pressed', String(audio[id]))
  })
}

$('start-label').textContent = '开始突围'
$('start').disabled = false
showScreen('title')
renderer.setAnimationLoop(frame)
window.__ruojingReady = true
window.__ruojingRules = { createState, step }
window.__ruojingInspect = () => ({
  phase: state.phase, screen, trial: TRIAL, trialEnded: result === 'trial', paused: screen === 'pause-menu',
  squad: state.squad, peak: state.peak, kills: state.kills,
  z: Math.round(state.z * 10) / 10, x: Math.round(state.x * 100) / 100, tx: state.tx,
  picks: state.taken.length, taken: [...state.taken], options: [...state.options],
  stars: state.stars, boss: Math.ceil(state.boss.hp), gatesPassed: state.gates.filter(g => g.passed).map(g => g.passed),
  pulseTicks: state.pulseTicks, cooldownTicks: state.cooldownTicks, pulseGuard: state.pulseGuard,
  sound: audio.sound, music: audio.music, particles: fx.count, quality,
})
window.__ruojingSelfTests = () => [
  { name: '兵力在 0 到上限之间', passed: state.squad >= 0 && state.squad <= rules.maxSquad },
  { name: '首领血量不为负', passed: state.boss.hp >= 0 },
  { name: '已过的门按顺序', passed: state.gates.every((g, i) => !g.passed || state.gates.slice(0, i).every(p => p.passed)) },
  { name: '结算后状态不再推进', passed: !['won', 'lost'].includes(state.phase) || Boolean(result) },
  { name: '超载时长处于冷却周期内', passed: state.pulseTicks >= 0 && state.pulseTicks <= state.cooldownTicks },
]
