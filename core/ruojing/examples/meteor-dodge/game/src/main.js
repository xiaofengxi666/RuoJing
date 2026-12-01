import { TRIAL } from './config.js'
import { createAudio } from './audio.js'
import { createScene } from './scene.js'
import {
  activateBoost, continueFlight, firePulse, lockedComet, newFlight, stepFlight, BOOST_COST, ROUTE_SECONDS,
  RELAY_MAX, SECTORS, SHIELD_MAX, SHIP_DEPTH, SHIP_RADIUS, TRACK_WIDTH, TRIAL_SECONDS,
} from './flight.js'

const RECORD_KEY = 'meteor-dodge.best'
const STEP = 1 / 120
const get = id => document.getElementById(id)
const canvas = get('game')
const art = { horizon: get('horizon-art'), rocks: get('rock-art'), ship: get('ship-art'), relay: get('relay-art') }
const coarse = matchMedia('(pointer: coarse)')
const audio = createAudio()
const ui = {
  instruments: get('instruments'), sector: get('sector'), bars: [...get('route-bars').children],
  shield: get('hull'), pips: [...get('hull').children], score: get('score'), clock: get('clock'),
  relay: get('relay'), relayPips: [...get('relay').children], pulse: get('pulse'), pulseState: get('pulse-state'),
  clockLabel: get('clock-label'), controls: get('flight-controls'), tip: get('tip'),
  energy: get('energy'), charge: get('charge'), boost: get('boost'), pause: get('pause'), sound: get('sound'),
  overlay: get('overlay'), title: get('title'), message: get('message'), start: get('start'),
  continue: get('continue'), results: get('results'), resultScore: get('result-score'),
  resultGates: get('result-gates'), resultGrazes: get('result-grazes'), record: get('record'),
  resultIntercepts: get('result-intercepts'), best: get('best'), instructions: get('instructions'),
}
const scene = createScene(canvas, art, matchMedia('(prefers-reduced-motion: reduce)'),
  [ui.instruments, document.querySelector('.actions')])
const directionKeys = new Map([['ArrowLeft', -1], ['KeyA', -1], ['ArrowRight', 1], ['KeyD', 1]])
const keys = new Set()
const input = { direction: 0, target: null, firing: false }
let pointerId = null
let pulsePointer = null
let flight = newFlight()
let phase = 'menu'
let accumulator = 0
let lastFrame = null
let tip = null
const displayed = {}
let best = 0
try {
  const stored = Number(localStorage.getItem(RECORD_KEY))
  if (Number.isFinite(stored) && stored > 0) best = Math.floor(stored)
} catch {
  // Private and embedded previews can run with storage disabled.
}

function setText(element, value) {
  const text = String(value)
  if (element.textContent !== text) element.textContent = text
}

function updateHud(target) {
  const remaining = (TRIAL ? TRIAL_SECONDS : ROUTE_SECONDS) - flight.time
  const seconds = flight.endless ? Math.floor(flight.time - ROUTE_SECONDS) : Math.max(0, Math.ceil(remaining))
  const clock = Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
  setText(ui.clock, clock)
  setText(ui.clockLabel, flight.endless ? '延长' : '剩余')
  setText(ui.score, flight.score)
  if (displayed.sector !== flight.sector || displayed.endless !== flight.endless) {
    setText(ui.sector, flight.endless ? '深空航行' : SECTORS[flight.sector].name)
    ui.bars.forEach((bar, index) => {
      bar.classList.toggle('done', flight.endless || index < flight.sector)
      bar.classList.toggle('current', !flight.endless && index === flight.sector)
    })
    displayed.sector = flight.sector
    displayed.endless = flight.endless
  }
  if (displayed.shield !== flight.shield) {
    ui.shield.setAttribute('aria-label', `${flight.shield} / ${SHIELD_MAX}`)
    ui.pips.forEach((pip, index) => pip.classList.toggle('current', index < flight.shield))
    displayed.shield = flight.shield
  }
  if (displayed.relayShield !== flight.relayShield) {
    ui.relay.setAttribute('aria-label', `${flight.relayShield} / ${RELAY_MAX}`)
    ui.relayPips.forEach((pip, index) => pip.classList.toggle('current', index < flight.relayShield))
    displayed.relayShield = flight.relayShield
  }
  const warning = flight.threats.length > 0
  if (displayed.warning !== warning) {
    ui.relay.parentElement.dataset.warning = String(warning)
    displayed.warning = warning
  }
  const pulseState = flight.cooldown > 0 ? '冷却中' : target ? '已锁定' : '待锁定'
  if (displayed.pulseState !== pulseState) {
    setText(ui.pulseState, pulseState)
    ui.pulse.dataset.ready = String(pulseState === '已锁定')
    displayed.pulseState = pulseState
  }
  const boosting = flight.boost > 0
  if (displayed.charge !== flight.charge || displayed.boosting !== boosting) {
    ui.boost.setAttribute('aria-disabled', String(boosting || flight.charge < BOOST_COST))
    setText(ui.charge, flight.charge + '%')
    ui.energy.style.transform = `scaleX(${flight.charge / 100})`
    audio.flight(phase === 'playing', boosting)
    displayed.charge = flight.charge
    displayed.boosting = boosting
  }
  let hint = ''
  if (tip && tip.until > flight.time) {
    hint = tip.text
  } else if (warning) {
    hint = target
      ? (coarse.matches ? '已锁定 · 按住脉冲拦截' : '已锁定 · 按住 X 发射脉冲')
      : '赤色彗星接近 · 向它转向以锁定'
  } else if (flight.beacon && flight.beacon.depth < SHIP_DEPTH) {
    hint = '穿过信标光环，补充护盾与能量'
  } else if (flight.time < 4.7) {
    hint = coarse.matches ? '拖动飞船，避开前方陨石' : '按 ← → 或拖动，避开前方陨石'
  } else if (flight.time < 7.8) {
    hint = '擦身而过可以补充冲刺能量'
  }
  setText(ui.tip, hint)
  const tone = (hint && tip?.text === hint ? tip.danger : warning) ? 'danger' : 'normal'
  if (ui.tip.dataset.tone !== tone) ui.tip.dataset.tone = tone
}

function clearInput() {
  keys.clear()
  input.direction = 0
  input.target = null
  input.firing = false
  const activePointer = pointerId
  pointerId = null
  if (activePointer !== null && canvas.hasPointerCapture(activePointer)) canvas.releasePointerCapture(activePointer)
  const activePulse = pulsePointer
  pulsePointer = null
  if (activePulse !== null && ui.pulse.hasPointerCapture(activePulse)) ui.pulse.releasePointerCapture(activePulse)
}

function show(next) {
  phase = next
  document.body.dataset.phase = phase
  clearInput()
  accumulator = 0
  lastFrame = null
  const live = phase === 'playing'
  const paused = phase === 'paused'
  const ended = phase === 'won' || phase === 'lost'
  ui.instruments.hidden = !live && !paused
  ui.controls.hidden = !live
  ui.overlay.hidden = live
  ui.pause.hidden = !live && !paused
  setText(ui.pause, paused ? '继续' : '暂停')
  ui.continue.hidden = phase !== 'won' || TRIAL
  ui.results.hidden = !ended
  ui.instructions.hidden = ended
  ui.record.hidden = live || best === 0
  scene.resize()
  setText(ui.best, best)
  if (live) {
    canvas.focus({ preventScroll: true })
  } else if (phase !== 'menu') {
    const failure = flight.loss === 'relay' ? '中继站失守' : '飞船护盾耗尽'
    setText(ui.title, paused ? '航行暂停' : phase === 'lost' ? failure : TRIAL ? '试玩结束' : '护航完成')
    let message = '继续航行，从暂停位置接着走。'
    if (phase === 'lost') message = flight.loss === 'relay'
      ? '赤色彗星能摧毁中继站。移入锁定范围并持续发射脉冲。'
      : '利用擦身积攒能量，穿过信标修复护盾。'
    if (phase === 'won') message = TRIAL ? '你已完成 30 秒的护航试飞。' : '中继站已穿越三段航线。可以再飞一次，或留在深空挑战纪录。'
    setText(ui.message, message)
    ui.start.firstChild.textContent = paused ? '继续航行 ' : '再飞一次 '
    setText(ui.resultScore, flight.score)
    const beaconsOnRoute = TRIAL ? SECTORS.filter(sector => sector.beacon.time <= TRIAL_SECONDS).length : SECTORS.length
    setText(ui.resultGates, `${flight.beacons} / ${beaconsOnRoute}`)
    setText(ui.resultGrazes, flight.grazes)
    setText(ui.resultIntercepts, flight.intercepts)
    ui.start.focus({ preventScroll: true })
  }
  updateHud(lockedComet(flight))
  audio.flight(live, flight.boost > 0)
}

function start() {
  if (ui.start.disabled) return
  flight = newFlight()
  tip = null
  scene.reset()
  show('playing')
  audio.play('launch')
}

function pause() {
  if (phase === 'playing') show('paused')
}

function finish(outcome) {
  if (flight.score > best) {
    best = flight.score
    try { localStorage.setItem(RECORD_KEY, String(best)) } catch { /* Storage is optional. */ }
  }
  audio.play(outcome)
  show(outcome)
}

function notify(name, x, points, detail) {
  scene.event(name, x, points, detail)
  audio.play(name)
  const messages = {
    boost: '冲刺中 · 可撞碎陨石',
    break: `冲刺碎岩 +${points}`,
    graze: `擦身 +${points} · 能量恢复`,
    hit: '飞船护盾受损',
    relayHit: '中继站受损',
    intercept: `彗星拦截 +${points} · 能量恢复`,
    beacon: '信标通过 · 护盾与能量已补充',
    miss: '信标错过 · 继续前进',
    sector: SECTORS[flight.sector].name,
  }
  if (messages[name]) tip = { text: messages[name], danger: name === 'hit' || name === 'relayHit', until: flight.time + 1.7 }
}

function boost() {
  if (phase === 'playing') activateBoost(flight, notify)
}

function frame(now) {
  const dt = lastFrame === null ? 0 : Math.min(.075, (now - lastFrame) / 1000)
  lastFrame = now
  if (phase === 'playing') {
    accumulator += dt
    while (accumulator >= STEP && phase === 'playing') {
      accumulator -= STEP
      stepFlight(flight, input, STEP, TRIAL, notify)
      if (flight.outcome) finish(flight.outcome)
    }
  }
  const target = lockedComet(flight)
  if (phase === 'playing') updateHud(target)
  scene.draw(flight, phase, now / 1000, phase === 'paused' ? 0 : dt, target)
  requestAnimationFrame(frame)
}

function readInput() {
  input.direction = Number(keys.has('ArrowRight') || keys.has('KeyD')) - Number(keys.has('ArrowLeft') || keys.has('KeyA'))
  input.firing = keys.has('KeyX') || pulsePointer !== null
}

window.addEventListener('keydown', event => {
  if (event.altKey || event.ctrlKey || event.metaKey) return
  const { code } = event
  if (code === 'KeyP' || code === 'Escape') {
    if (phase !== 'playing' && phase !== 'paused') return
    event.preventDefault()
    if (!event.repeat) phase === 'paused' ? show('playing') : pause()
  } else if ((directionKeys.has(code) || code === 'KeyX') && phase === 'playing') {
    event.preventDefault()
    keys.add(code)
    readInput()
    if (code === 'KeyX' && !event.repeat) firePulse(flight, notify)
  } else if (code === 'Space' && !event.target.closest?.('button')) {
    event.preventDefault()
    if (!event.repeat) {
      if (phase === 'playing') boost()
      else if (phase === 'paused') show('playing')
      else start()
    }
  } else if (code === 'KeyR' && !event.repeat && phase !== 'menu') {
    event.preventDefault()
    start()
  }
})
window.addEventListener('keyup', event => {
  keys.delete(event.code)
  readInput()
})
function steer(event) {
  input.target = (event.clientX - canvas.getBoundingClientRect().left - scene.view.width / 2) / scene.view.scale + TRACK_WIDTH / 2
}
canvas.addEventListener('pointerdown', event => {
  if (event.button !== 0 || phase !== 'playing' || pointerId !== null) return
  pointerId = event.pointerId
  canvas.setPointerCapture(pointerId)
  steer(event)
})
canvas.addEventListener('pointermove', event => {
  if (event.pointerId === pointerId) steer(event)
})
for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  canvas.addEventListener(name, event => {
    if (event.pointerId !== pointerId) return
    pointerId = null
    input.target = null
  })
}

ui.start.addEventListener('click', () => phase === 'paused' ? show('playing') : start())
ui.continue.addEventListener('click', () => {
  if (phase !== 'won' || TRIAL) return
  continueFlight(flight)
  tip = null
  show('playing')
})
ui.boost.addEventListener('click', () => {
  boost()
  canvas.focus({ preventScroll: true })
})
ui.pulse.addEventListener('pointerdown', event => {
  if (event.button !== 0 || phase !== 'playing' || pulsePointer !== null) return
  event.preventDefault()
  pulsePointer = event.pointerId
  ui.pulse.setPointerCapture(pulsePointer)
  readInput()
  firePulse(flight, notify)
})
for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  ui.pulse.addEventListener(name, event => {
    if (event.pointerId !== pulsePointer) return
    pulsePointer = null
    readInput()
  })
}
ui.pulse.addEventListener('click', event => {
  if (event.detail === 0 && phase === 'playing') firePulse(flight, notify)
})
ui.pause.addEventListener('click', () => phase === 'paused' ? show('playing') : pause())
ui.sound.addEventListener('click', () => {
  ui.sound.setAttribute('aria-pressed', String(audio.toggle()))
  audio.flight(phase === 'playing', flight.boost > 0)
  if (phase === 'playing') canvas.focus({ preventScroll: true })
})
window.addEventListener('blur', pause)
document.addEventListener('visibilitychange', () => { if (document.hidden) pause() })
new ResizeObserver(scene.resize).observe(canvas)
if (TRIAL) setText(ui.message, '护送中继站飞行 30 秒。躲开碎岩，锁定赤色彗星并发射脉冲。')
show('menu')
Promise.allSettled(Object.values(art).map(image => image.decode())).then(() => {
  ui.start.firstChild.textContent = '开始航行 '
  ui.start.disabled = false
})
requestAnimationFrame(frame)

// Read-only state for playtest scenarios. Coordinates match the current viewport.
window.__ruojingInspect = () => {
  const ship = scene.project(flight.player.x, SHIP_DEPTH)
  return {
    phase, trial: TRIAL, score: flight.score, best, level: flight.sector + 1,
    time: Math.round(flight.time * 10) / 10, shield: flight.shield, charge: flight.charge,
    relayShield: flight.relayShield, intercepts: flight.intercepts, locked: !!lockedComet(flight), loss: flight.loss,
    boost: flight.boost > 0, grazes: flight.grazes, beacons: flight.beacons, endless: flight.endless,
    player: { x: Math.round(ship.x), y: Math.round(ship.y), size: SHIP_RADIUS * ship.scale },
    meteors: flight.rocks.length,
    threats: flight.threats.map(comet => {
      const point = scene.project(comet.x, comet.depth)
      return { x: Math.round(point.x), y: Math.round(point.y), armor: comet.armor }
    }),
    hazards: flight.rocks.map(rock => {
      const point = scene.project(rock.x, rock.depth)
      return { x: Math.round(point.x), y: Math.round(point.y), r: Math.round(rock.radius * point.scale) }
    }).sort((a, b) => b.y - a.y).slice(0, 8),
  }
}
