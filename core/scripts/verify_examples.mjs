// Opt-in browser acceptance for the built-in example games (full and trial builds).
// Usage: node scripts/verify_examples.mjs <browser> [screenshots-directory] [example-ids...]
import { createServer } from 'node:http'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'
import { TRACK_WIDTH } from '../ruojing/examples/meteor-dodge/game/src/flight.js'

const executable = process.argv[2]
if (!executable) throw Error('Usage: node scripts/verify_examples.mjs <browser executable>')
const output = process.argv[3]
const requested = process.argv.slice(4)
const examples = ['meteor-dodge', 'neon-breakout', 'memory-match']
if (requested.some(id => !examples.includes(id))) throw Error('Unknown example: ' + requested.join(', '))
const selected = id => !requested.length || requested.includes(id)
if (output) await mkdir(output, { recursive: true })
const EXAMPLES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../ruojing/examples')
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.webp': 'image/webp' }

// /<id>/full/... serves the game as shipped; /<id>/trial/... applies the same TRIAL flip as remix.
const server = createServer(async (request, response) => {
  const [, id, build, ...rest] = decodeURIComponent(new URL(request.url, 'http://x').pathname).split('/')
  const relative = rest.join('/') || 'index.html'
  try {
    if (!/^[a-z-]+$/.test(id) || !['full', 'trial'].includes(build) || relative.includes('..')) throw Error()
    let data = await readFile(path.join(EXAMPLES, id, 'game', relative))
    if (build === 'trial' && relative === 'src/config.js') data = Buffer.from(String(data).replace('TRIAL = false', 'TRIAL = true'))
    response.writeHead(200, { 'Content-Type': TYPES[path.extname(relative)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
    response.end(data)
  } catch {
    response.writeHead(404).end()
  }
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
const base = `http://127.0.0.1:${server.address().port}`

const KEYS = { ArrowLeft: ['ArrowLeft', 37], ArrowRight: ['ArrowRight', 39], Space: [' ', 32], Enter: ['Enter', 13], KeyP: ['p', 80], KeyR: ['r', 82], KeyX: ['x', 88] }
function controls(page) {
  const state = () => page.evaluate('window.__ruojingInspect?.()')
  const key = async (code, type) => {
    const [key, windowsVirtualKeyCode] = KEYS[code]
    await page.send('Input.dispatchKeyEvent', { type, code, key, windowsVirtualKeyCode })
  }
  const press = async (code, hold = 60) => { await key(code, 'keyDown'); await sleep(hold); await key(code, 'keyUp') }
  const until = async (predicate, label, timeout = 60000) => {
    const deadline = Date.now() + timeout
    while (Date.now() < deadline) {
      const current = await state()
      if (current && predicate(current)) return current
      await sleep(80)
    }
    throw Error(`Timed out: ${label}\n${JSON.stringify(await state())}`)
  }
  return { state, key, press, until }
}

function check(condition, message, details) {
  if (!condition) throw Error(`${message}\n${JSON.stringify(details)}`)
  console.log('  ✓ ' + message)
}

async function withPage(url, size, run, seed) {
  const profile = await mkdtemp(path.join(tmpdir(), 'ruojing-examples-'))
  const page = await openBrowser({ executable, profile, ...size })
  try {
    if (size.mobile) {
      const { width, height } = size
      await page.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: true })
      await page.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 })
    }
    if (seed !== undefined) {
      await page.send('Page.addScriptToEvaluateOnNewDocument', {
        source: `Object.defineProperty(window, '__ruojingSeed', { value: ${seed} })`,
      })
    }
    await page.send('Page.navigate', { url })
    await page.waitFor("typeof window.__ruojingInspect === 'function'", 'game module loaded')
    await run(page, controls(page))
    check(!page.errors.length && !page.consoleErrors.length, 'no runtime errors', [page.errors, page.consoleErrors])
  } finally {
    await page.close()
    await rm(profile, { recursive: true, force: true }).catch(() => {})
  }
}

const DESKTOP = { width: 1440, height: 900 }
const MOBILE = { width: 390, height: 844 }
const TOUCH = { ...MOBILE, mobile: true }
const EMBEDDED = { width: 760, height: 430 }

async function screenshot(page, label) {
  if (output) await page.screenshot(path.join(output, label + '.png'))
}

async function meteorReady(page) {
  await page.waitFor(`!document.querySelector('#start').disabled &&
    ['#horizon-art', '#rock-art', '#ship-art', '#relay-art'].every(selector => document.querySelector(selector).naturalWidth > 0)`,
    'horizon, rocks, ship and relay decoded before starting')
}

// A real route through three beacons, including a near miss and a boost into a rock.
const FLIGHT_ROUTE = [
  [.15, 420], [3.8, 180], [5.92, 'boost'], [6.55, 463], [9, 360], [13.15, 450],
  [21, 330], [25.25, 508], [30.1, 505], [34, 311], [37.1, 270], [41.6, 359], [46.6, 330],
  [50, 189], [51.7, 332], [55.3, 456], [57.2, 508], [61, 540],
]

async function meteor(build, size) {
  console.log(`meteor-dodge ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/meteor-dodge/${build}/index.html`, size, async (page, game) => {
    const touch = size.mobile
    const device = touch ? 'mobile' : 'desktop'
    const pulsePoint = () => page.evaluate(`(() => {
      const { x, y, width, height } = document.querySelector('#pulse').getBoundingClientRect()
      return { x: x + width / 2, y: y + height / 2, id: 2 }
    })()`)
    const touchPulse = async () => {
      await page.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [await pulsePoint()] })
      await sleep(470)
      await page.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    }
    const steer = async (position, fire = false) => {
      const width = Math.min(size.width * .94, size.height * 1.15, 1040)
      const x = size.width / 2 + (position / TRACK_WIDTH - .5) * width
      const y = size.height * .67
      if (touch) {
        const from = (await game.state()).player.x
        const pulse = fire ? [await pulsePoint()] : []
        await page.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: from, y, id: 1 }, ...pulse] })
        await page.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y, id: 1 }, ...pulse] })
        await sleep(800)
        await page.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
      } else {
        await page.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 })
        await sleep(800)
        await page.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 })
      }
    }
    await meteorReady(page)
    const menu = await game.state()
    check(menu.phase === 'menu' && Math.abs(menu.player.x - size.width / 2) <= 1, 'ship centred on the title screen', menu)
    await screenshot(page, device + '-title')
    await page.click('#sound', touch)
    check(await page.evaluate("document.querySelector('#sound').getAttribute('aria-pressed')") === 'true', 'sound enables after input')
    await page.click('#start', touch)
    const start = await game.until(s => s.phase === 'playing', 'start')
    if (touch) await steer(580)
    else await game.press('ArrowRight', 300)
    const moved = await game.state()
    check(moved.player.x > start.player.x + 40, touch ? 'touch drag moves the ship' : 'arrow key moves the ship', [start.player, moved.player])
    if (touch) await page.click('#pause', true)
    else await game.press('KeyP')
    const paused = await game.until(s => s.phase === 'paused', 'pause')
    await sleep(500)
    check((await game.state()).time === paused.time, 'pause freezes the clock', paused)
    await page.click('#start', touch)
    await game.until(s => s.phase === 'playing', 'resume')

    await game.press('KeyR')
    const route = FLIGHT_ROUTE.filter(([time]) => build === 'full' || time < 30)
    route.push([8.65, 'lock'])
    if (touch) route.push([22.9, 'pulse'], [26.45, 'armored'])
    else route.push([39.95, 'repair'])
    route.sort(([left], [right]) => left - right)
    for (const [time, action] of route) {
      const current = await game.until(s => s.time >= time || s.phase === 'lost', `reach flight time ${time}`, 16000)
      if (current.phase !== 'playing') throw Error('Route ended early: ' + JSON.stringify(current))
      if (action === 'boost') {
        check(current.grazes === 1 && current.charge === 73 && current.shield === 3, 'near miss charges boost without damage', current)
        if (touch) await page.click('#boost', true)
        else await game.press('Space')
        const boosted = await game.until(s => s.boost && s.charge === 28, 'boost activated', 1400)
        const broken = await game.until(s => s.score >= Math.floor(s.time * 12) + 183, 'boost breaks the rock', 1400)
        check(broken.shield === boosted.shield && broken.meteors < current.meteors, 'boost clears the collision without shield damage', broken)
      } else if (action === 'lock') {
        await game.until(s => s.locked && s.threats.length === 1, 'first red comet enters the lock range', 1000)
        await screenshot(page, device + '-lock')
        if (touch) await touchPulse()
        else await game.key('KeyX', 'keyDown')
        const hit = await game.until(s => s.intercepts === 1, 'first intercept')
        check(hit.relayShield === 3 && hit.threats.length === 0 && hit.charge === 40, 'pulse saves the relay and restores energy', hit)
        if (!touch) await screenshot(page, device + '-intercept')
      } else if (action === 'pulse') {
        await game.until(s => s.locked, 'second comet lock', 900)
        await touchPulse()
      } else if (action === 'armored') {
        check(current.locked && current.threats[0]?.armor === 2, 'armored comet requires two hits', current)
        await screenshot(page, device + '-armored')
        await steer(490, true)
        const intercept = await game.state()
        check(intercept.intercepts === 3 && intercept.relayShield === 3 && intercept.player.x < current.player.x - 5,
          'holding pulse while dragging fires twice and steers on a touch viewport', intercept)
      } else if (action === 'repair') {
        const repaired = await game.until(s => s.beacons === 2, 'second beacon repair', 2000)
        check(repaired.relayShield === 3, 'second beacon leaves the relay shields full', repaired)
      } else {
        await steer(action)
      }
    }

    const ended = await game.until(s => s.phase === 'won', 'route completed', 14000)
    const title = await page.evaluate("document.getElementById('title').textContent")
    const trial = build === 'trial'
    check(ended.time === (trial ? 30 : 66) && title === (trial ? '试玩结束' : '护航完成'),
      trial ? 'trial stops at 30 seconds' : 'full route reaches the ending at 66 seconds', ended)
    check(ended.beacons === (trial ? 1 : 3) && ended.shield === 3 && ended.relayShield === 3,
      'all available beacons cleared, shields restored', ended)
    check(ended.intercepts >= (trial ? 3 : 7) && Number(await page.evaluate("document.querySelector('#result-intercepts').textContent")) === ended.intercepts,
      'ending reports intercepted comets', ended)
    await screenshot(page, device + '-result')
    check(await page.evaluate("document.querySelector('#continue').hidden") === trial, 'endless mode unlocks only on full completion')
    if (!trial) {
      await page.click('#continue')
      await game.until(s => s.phase === 'playing' && s.endless && s.time > 66 && s.meteors > 0, 'continue into endless waves')
      await game.press('KeyR')
      const lost = await game.until(s => s.phase === 'lost', 'three hits empty the shield', 24000)
      check(lost.shield === 0 && lost.relayShield > 0 && lost.loss === 'ship' &&
        await page.evaluate("document.querySelector('#title').textContent") === '飞船护盾耗尽', 'ship depletion has its own ending', lost)
    }
    await page.click('#start', touch)
    const again = await game.until(s => s.phase === 'playing' && s.time < .6, 'restart')
    check(again.meteors === 0 && again.shield === 3 && again.relayShield === 3 && again.intercepts === 0 &&
      again.charge === 50 && again.beacons === 0 && again.best >= ended.score,
      'restart resets the route and retains the high score', again)
    if (!trial) {
      const evasiveRoute = FLIGHT_ROUTE.filter(([time]) => time < 36.7)
      evasiveRoute.push([12, 'damage'], [18.15, 'repair'])
      evasiveRoute.sort(([left], [right]) => left - right)
      for (const [time, action] of evasiveRoute) {
        const state = await game.until(s => s.time >= time || s.phase === 'lost', `reach no-fire test time ${time}`, 16000)
        if (action === 'boost') await game.press('Space')
        else if (action === 'damage') check(state.relayShield === 2, 'an unblocked comet damages the relay', state)
        else if (action === 'repair') check(state.beacons === 1 && state.relayShield === 3, 'beacon restores the damaged relay', state)
        else await steer(action)
      }
      const lost = await game.until(s => s.phase === 'lost', 'relay shield depleted', 6500)
      check(lost.shield > 0 && lost.relayShield === 0 && lost.loss === 'relay' && lost.intercepts === 0 &&
        await page.evaluate("document.querySelector('#title').textContent") === '中继站失守', 'relay depletion has its own ending', lost)
    }
  })
}

async function meteorEmbedded() {
  await withPage(`${base}/meteor-dodge/full/index.html`, EMBEDDED, async (page, game) => {
    await meteorReady(page)
    await screenshot(page, 'embedded-title')
    await page.click('#start')
    const arrival = await game.until(s => s.threats.length === 1, 'incoming threat visible')
    check(await page.evaluate(`['#instruments', '.actions', '#pulse', '#boost'].every(selector => {
      const { left, right, top, bottom, width, height } = document.querySelector(selector).getBoundingClientRect()
      return width > 0 && height > 0 && left >= 0 && top >= 0 && right <= innerWidth && bottom <= innerHeight
    })`), 'HUD and controls fit the embedded viewport')
    const hudBottom = await page.evaluate("document.querySelector('#instruments').getBoundingClientRect().bottom")
    check(arrival.threats[0].y - 24 >= hudBottom, 'incoming threat and lock marker stay below the embedded HUD', arrival)
    await game.until(s => s.time >= 7.7, 'incoming threat and wake')
    await screenshot(page, 'embedded-flight')
  })
}

function steeringPoint({ arena, paddle, ball, targets }) {
  const left = arena.left + ball.radius
  const width = arena.right - ball.radius - left
  const unfolded = ball.x + ball.vx * Math.max(0, paddle.y - ball.radius - ball.y) / ball.vy
  const travel = ((unfolded - left) % (2 * width) + 2 * width) % (2 * width)
  const landing = left + Math.min(travel, 2 * width - travel)
  const min = arena.left + paddle.width / 2
  const max = arena.right - paddle.width / 2
  let aim = Math.max(min, Math.min(max, landing))
  let smallestAngle = Infinity
  // Work in reflected coordinates to include shots off either side wall.
  for (const target of targets) {
    const center = target.x + target.w / 2
    const rise = paddle.y - 2 * ball.radius - target.y - target.h
    for (const image of [2 * left - center, center, 2 * (left + width) - center]) {
      const angle = Math.atan2(image - landing, rise)
      if (Math.abs(angle) >= Math.min(1.02, smallestAngle)) continue
      const x = landing - angle / 1.05 * paddle.width / 2
      if (x >= min && x <= max) {
        aim = x
        smallestAngle = Math.abs(angle)
      }
    }
  }
  return aim
}

async function rally(page, game, size, observe = async () => {}) {
  const touch = size.mobile
  const down = x => touch
    ? page.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y: size.height * .8, id: 1 }] })
    : page.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y: size.height * .8, button: 'left', buttons: 1, clickCount: 1 })
  const move = x => touch
    ? page.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y: size.height * .8, id: 1 }] })
    : page.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y: size.height * .8, button: 'left', buttons: 1 })
  const up = x => touch
    ? page.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    : page.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y: size.height * .8, button: 'left', clickCount: 1 })
  const deadline = Date.now() + 120000
  let current = await game.state()
  let x = current.paddle.x
  const approaches = []
  await down(x)
  current = await game.state()
  try {
    while (current.phase === 'playing' && Date.now() < deadline) {
      if (current.ball.stuck) {
        // The first observation can predate pointerdown.
        current = await game.state()
        if (current.ball.stuck && current.phase === 'playing') {
          await up(x)
          x = size.width / 2
          await down(x)
        }
      } else if (current.ball.vy > 0) {
        const next = steeringPoint(current)
        if (current.ball.y >= current.paddle.y - 40 && current.ball.y <= current.paddle.y) {
          approaches.push({ y: current.ball.y, ball: current.ball.x, paddle: current.paddle.x, target: next })
          if (approaches.length > 12) approaches.shift()
        }
        if (Math.abs(x - next) >= 1) {
          await move(next)
          x = next
        } else if (Math.abs(current.paddle.x - next) >= 8) {
          await up(x)
          await down(next)
        }
      }
      await observe(current)
      await sleep(25)
      current = await game.state()
    }
    if (current.phase === 'lost' || current.phase === 'playing') {
      throw Error(`Rally ended early: ${JSON.stringify({ current, approaches })}`)
    }
    return current
  } finally {
    await up(x)
  }
}

async function breakout(build, size) {
  console.log(`neon-breakout ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/neon-breakout/${build}/index.html`, size, async (page, game) => {
    const touch = size.mobile
    const device = touch ? 'mobile' : 'desktop'
    check((await game.state()).levels === (build === 'trial' ? 1 : 3), 'level count matches the build', await game.state())
    await page.click('#start', touch)
    const start = await game.until(s => s.phase === 'playing' && s.ball.stuck, 'serve')
    if (!touch) {
      await game.press('ArrowLeft', 200)
      const moved = await game.state()
      check(moved.paddle.x < start.paddle.x - 40 && moved.ball.stuck, 'arrow keys move the loaded paddle', moved)
      await game.press('Space')
      await game.until(s => !s.ball.stuck, 'serve with Space')
    }
    await screenshot(page, 'breakout-' + device + '-wave')
    const first = await rally(page, game, size)
    check(first.phase === 'upgrade' && first.wave === 1 && first.bricks === 0, 'first wave cleared via paddle input', first)
    check(await page.evaluate("document.querySelectorAll('#upgradeChoices .upgrade-option').length === 3"),
      'three upgrade choices appear')
    await screenshot(page, 'breakout-' + device + '-upgrade')
    await page.click('[data-upgrade="power"]', touch)
    const upgraded = await game.until(s => s.wave === 2 && s.phase === 'playing', 'armored wave after upgrade')
    check(upgraded.upgrades.power === 1 && upgraded.ball.stuck, 'power upgrade applies before the second serve', upgraded)
    const second = await rally(page, game, size)
    check(second.phase === 'upgrade' && second.wave === 2, 'armored wave cleared via paddle input', second)
    await page.click('[data-upgrade="wide"]', touch)
    const core = await game.until(s => s.wave === 3 && s.phase === 'playing', 'Boss after a second upgrade')
    await page.waitFor("!document.querySelector('#bossHud').hidden", 'Boss health rendered')
    check(core.boss?.hp === core.boss?.maxHp && core.paddle.width > start.paddle.width &&
      await page.evaluate(`(() => {
        const hud = document.querySelector('.hud').getBoundingClientRect()
        const bar = document.querySelector('#bossHud').getBoundingClientRect()
        const canvas = document.querySelector('#game')
        const target = window.__ruojingInspect().targets.at(-1)
        const pixel = canvas.getContext('2d').getImageData(
          (target.x + 8) * canvas.width / innerWidth, (target.y + 4) * canvas.height / innerHeight, 1, 1).data
        return bar.width > 0 && bar.top >= hud.bottom && bar.bottom <= target.y && pixel[0] > 130 && pixel[3] === 255
      })()`), 'Boss and health bar render below the HUD and the paddle is wider', core)
    await screenshot(page, 'breakout-' + device + '-boss')
    let overclocked = false
    const over = await rally(page, game, size, async current => {
      if (!overclocked && current.boss?.hp <= core.boss.maxHp / 2) {
        overclocked = true
        await page.waitFor("document.querySelector('#bossHud').classList.contains('overclocked')", 'overclock style')
        await screenshot(page, 'breakout-' + device + '-overclock')
      }
    })
    check(overclocked && over.phase === 'won' && over.boss === null && over.bricks === 0, 'Boss enters overclock and is defeated', over)
    check(await page.evaluate("document.querySelector('#title').textContent") === (build === 'trial' ? '试玩结束' : '第 1 关完成'),
      'ending respects the build boundary')
    await screenshot(page, 'breakout-' + device + '-result')
    await page.click('#start', touch)
    if (build === 'full') {
      const next = await game.until(s => s.level === 2 && s.phase === 'playing', 'next stage')
      check(next.wave === 1 && next.upgrades.wide === 1 && next.score === over.score, 'stage two preserves the build', next)
      await page.click('#restart', touch)
    }
    const again = await game.until(s => s.phase === 'playing', 'restart')
    check(again.lives === 3 && again.score === 0 && again.level === 1 && again.paddle.width === start.paddle.width &&
      Object.values(again.upgrades).every(rank => rank === 0), 'restart resets lives, score and upgrades', again)
  }, 123)
}

async function memory(build, size) {
  console.log(`memory-match ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/memory-match/${build}/index.html`, size, async (page, game) => {
    const touch = size.mobile
    const device = touch ? 'mobile' : 'desktop'
    const click = selector => page.click(selector, touch)
    const playCard = index => click(`.card[data-index="${index}"]`)
    async function deal() {
      const preview = await game.until(s => s.phase === 'preview', 'memory preview')
      const cards = await page.evaluate("[...document.querySelectorAll('.card.is-preview .back')].map(face => face.textContent)")
      check(cards.length === preview.tilesRemaining && preview.slotLimit === 7, 'preview displays the deal and seven slots', preview)
      await game.until(s => s.phase === 'playing', 'preview complete')
      const groups = new Map()
      cards.forEach((face, index) => groups.set(face, [...(groups.get(face) ?? []), index]))
      return [...groups.values()]
    }
    const solveLevel = async () => {
      const groups = await deal()
      for (const indexes of groups) {
        const before = (await game.state()).matched
        for (const index of indexes) await playCard(index)
        await game.until(state => state.matched === before + 1, 'three matching pets are loaded', 3000)
      }
      return game.until(s => s.phase === 'won', 'level cleared', 5000)
    }
    await click('#start')
    if (touch) {
      const groups = await deal()
      check(await page.evaluate(`['.topbar', '.board', '#tray', '.tool-bar'].every(selector => {
        const { left, right, top, bottom } = document.querySelector(selector).getBoundingClientRect()
        return left >= 0 && right <= innerWidth && top >= 0 && bottom <= innerHeight
      })`), 'cards, slots and tools fit the touch viewport')
      for (const index of groups[0]) await playCard(index)
      for (const index of [...groups.slice(1, 4).flatMap(group => group.slice(0, 2)), groups[4][0]]) await playCard(index)
      const lost = await game.until(s => s.phase === 'lost', 'full-tray ending')
      check(lost.tray === 7 && lost.collected === 1, 'full tray ends the round and keeps the first delivery', lost)
      await click('#start')
      const recovered = await game.until(s => s.phase === 'playing', 'recover with undo')
      check(recovered.tray === 6 && recovered.actions.undo === 2, 'undo frees a slot and spends one charge', recovered)
      await click('#pause')
      const paused = await game.until(s => s.phase === 'paused', 'pause')
      await sleep(1150)
      check((await game.state()).timer === paused.timer, 'pause preserves the timer', paused)
      await click('#start')
      await click('#hint')
      check((await game.state()).actions.hint === 2 &&
        await page.evaluate("document.querySelectorAll('#board .card.is-hint').length === 1"), 'hint reveals one remaining card')
      await click('#shuffle')
      const shuffled = await game.until(s => s.phase === 'preview', 'shuffle preview')
      check(shuffled.tray === 6 && shuffled.actions.shuffle === 1, 'shuffle previews the new layout and preserves the tray', shuffled)
      await click('#restart')
    } else {
      await game.until(s => s.phase === 'playing', 'keyboard focus after preview')
      check(await page.evaluate("document.activeElement.matches('.card:not(:disabled)')"), 'a playable card receives focus')
      await game.press('Enter')
      check((await game.state()).tray === 1, 'Enter loads the focused card')
      await click('#restart')
    }
    const cleared = await solveLevel()
    check(cleared.matched === 6 && cleared.tilesRemaining === 0 && cleared.combo === 6 && cleared.collected === 6,
      'level 1 delivers all groups with a six-chain and unlocks their pets', cleared)
    await screenshot(page, 'memory-' + device + '-result')
    const title = await page.evaluate("document.getElementById('title').textContent")
    if (build === 'trial') {
      check(title === '试玩完成', 'trial stops after level 1', title)
      await click('#start')
      check((await game.until(s => s.phase === 'preview', 'restart')).level === 1, 'trial restarts at level 1')
    } else {
      check(title === '第 1 站完成', 'full game offers the next level', title)
      for (const level of [2, 3]) {
        await click('#start')
        const result = await solveLevel()
        check(result.level === level && result.matched === 4 + level * 2 && result.tilesRemaining === 0,
          `all groups delivered at station ${level}`, result)
      }
      check(await page.evaluate("document.querySelector('#title').textContent") === '全线送达！', 'full route ends after station three')
      await click('#openAlbum')
      check(await page.evaluate("document.querySelector('#album').open && document.querySelectorAll('#albumPets .unlocked').length === 10"),
        'album displays all ten collected pets')
      await screenshot(page, 'memory-' + device + '-album')
      await page.send('Page.reload')
      const reloaded = await game.until(s => s.phase === 'menu', 'reload')
      check(reloaded.collected === 10 && reloaded.coins > 0, 'album and coins persist after reload', reloaded)
    }
  }, 783)
}

try {
  if (selected('meteor-dodge')) {
    await meteor('full', DESKTOP)
    await meteor('trial', TOUCH)
    await meteorEmbedded()
  }
  if (selected('neon-breakout')) {
    await breakout('full', DESKTOP)
    await breakout('trial', TOUCH)
  }
  if (selected('memory-match')) {
    await memory('full', TOUCH)
    await memory('trial', DESKTOP)
  }
  console.log('All example game checks passed.')
} finally {
  server.close()
}
