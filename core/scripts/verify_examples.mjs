// Opt-in browser acceptance for the built-in example games (full and trial builds).
// Usage: node scripts/verify_examples.mjs <chromium-or-edge-executable>
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const executable = process.argv[2]
if (!executable) throw Error('Usage: node scripts/verify_examples.mjs <browser executable>')
const EXAMPLES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../ruojing/examples')
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }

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

const KEYS = { ArrowLeft: ['ArrowLeft', 37], ArrowRight: ['ArrowRight', 39], Space: [' ', 32], KeyP: ['p', 80] }
function controls(page) {
  const state = () => page.evaluate('window.__ruojingInspect()')
  const key = async (code, type) => {
    const [key, windowsVirtualKeyCode] = KEYS[code]
    await page.send('Input.dispatchKeyEvent', { type, code, key, windowsVirtualKeyCode })
  }
  const press = async (code, hold = 60) => { await key(code, 'keyDown'); await sleep(hold); await key(code, 'keyUp') }
  const until = async (predicate, label, timeout = 60000) => {
    const deadline = Date.now() + timeout
    while (Date.now() < deadline) {
      const current = await state()
      if (predicate(current)) return current
      await sleep(200)
    }
    throw Error(`Timed out: ${label}\n${JSON.stringify(await state())}`)
  }
  return { state, key, press, until }
}

function check(condition, message, details) {
  if (!condition) throw Error(`${message}\n${JSON.stringify(details)}`)
  console.log('  ✓ ' + message)
}

async function withPage(url, size, run) {
  const profile = await mkdtemp(path.join(tmpdir(), 'ruojing-examples-'))
  const page = await openBrowser({ executable, profile, ...size })
  try {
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

async function meteor(build, size) {
  console.log(`meteor-dodge ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/meteor-dodge/${build}/index.html`, size, async (page, game) => {
    const menu = await game.state()
    check(menu.phase === 'menu' && Math.abs(menu.player.x - size.width / 2) <= 1, 'ship centred on the title screen', menu)
    await page.click('#start')
    const start = await game.until(s => s.phase === 'playing', 'start')
    await game.press('ArrowRight', 400)
    const moved = await game.state()
    check(moved.player.x > start.player.x + 40, 'arrow key moves the ship', [start.player, moved.player])
    await game.press('KeyP')
    const paused = await game.until(s => s.phase === 'paused', 'pause')
    await sleep(500)
    check((await game.state()).time === paused.time, 'pause freezes the clock', paused)
    await page.click('#start')
    await game.until(s => s.phase === 'playing', 'resume')
    if (build === 'trial') {
      // Steer away from the nearest falling meteor so the 30-second cap, not a hit, ends the run.
      // A hit is retried a few times; the run only passes once the cap itself is observed.
      let ended
      for (let attempt = 1; attempt <= 5; attempt++) {
        ended = await game.state()
        while (ended.phase === 'playing') {
          const { x, y, size: ship } = ended.player
          const threat = ended.hazards.find(m => m.y < y + 10 && m.y > y - 320 && Math.abs(m.x - x) < m.r + ship * 1.4)
          if (threat) {
            // Move away from the threat; near a wall, cut back past it instead.
            const goLeft = threat.x > x ? x > ship * 2 : x > size.width - ship * 2
            await game.press(goLeft ? 'ArrowLeft' : 'ArrowRight', 70)
          } else await sleep(40)
          ended = await game.state()
        }
        if (ended.phase === 'won') break
        console.log(`  · attempt ${attempt} hit at ${ended.time}s, retrying`)
        await page.click('#start')
        await game.until(s => s.phase === 'playing' && s.time < 1, 'retry')
      }
      const title = await page.evaluate("document.getElementById('title').textContent")
      check(ended.phase === 'won' && title === '试玩结束' && ended.time >= 30 && ended.time < 31,
        `trial stops at the 30-second cap (${ended.time}s)`, ended)
    } else {
      const lost = await game.until(s => s.phase === 'lost', 'meteor hit', 90000)
      check(lost.score > 0, `round ends on a hit with score ${lost.score}`, lost)
    }
    await page.click('#start')
    const again = await game.until(s => s.phase === 'playing' && s.time < 1, 'restart')
    check(again.meteors <= 2, 'restart clears the field', again)
  })
}

async function breakout(build, size) {
  console.log(`neon-breakout ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/neon-breakout/${build}/index.html`, size, async (page, game) => {
    check((await game.state()).levels === (build === 'trial' ? 1 : 3), 'level count matches the build', await game.state())
    await page.click('#start')
    const start = await game.until(s => s.phase === 'playing' && s.ball.stuck, 'serve')
    await game.press('ArrowLeft', 300)
    const moved = await game.state()
    check(moved.paddle.x < start.paddle.x - 40 && moved.ball.stuck, 'paddle moves and carries the ball', [start, moved])
    await game.press('Space')
    await game.until(s => !s.ball.stuck, 'launch')
    const hit = await game.until(s => s.bricks < start.bricks || s.lives < start.lives, 'ball hits a brick or is lost', 20000)
    check(true, `ball in play: bricks ${start.bricks}→${hit.bricks}, lives ${hit.lives}`)
    // Park the paddle in a corner and keep serving: the ball must eventually be missed three times.
    const deadline = Date.now() + 120000
    let over = await game.state()
    while (over.phase === 'playing' && Date.now() < deadline) {
      await game.press(over.ball.stuck ? 'Space' : 'ArrowLeft', 250)
      over = await game.state()
    }
    check(over.phase === 'lost' ? over.lives === 0 : over.bricks === 0, `round over: ${over.phase}`, over)
    await page.click('#start')
    const again = await game.until(s => s.phase === 'playing', 'restart')
    check(again.lives === 3 && again.score === 0 && again.level === 1, 'restart resets lives, score and level', again)
  })
}

async function memory(build, size) {
  console.log(`memory-match ${build} ${size.width}×${size.height}`)
  await withPage(`${base}/memory-match/${build}/index.html`, size, async (page, game) => {
    const solveLevel = async () => {
      const pets = await page.evaluate("[...document.querySelectorAll('.card .front')].map(f => f.textContent)")
      const first = new Map()
      // One deliberate miss first, so the flip-back path is exercised too.
      const miss = pets.findIndex((pet, i) => i > 0 && pet !== pets[0])
      await page.click('.card[data-index="0"]')
      await page.click(`.card[data-index="${miss}"]`)
      check((await game.state()).open === 2, 'two mismatched cards stay open briefly')
      await game.until(s => s.open === 0, 'mismatch flips back', 3000)
      for (const [i, pet] of pets.entries()) {
        if (!first.has(pet)) { first.set(pet, i); continue }
        await page.click(`.card[data-index="${first.get(pet)}"]`)
        await page.click(`.card[data-index="${i}"]`)
      }
      return game.until(s => s.phase === 'won', 'level cleared', 5000)
    }
    await page.click('#start')
    const level1 = await game.until(s => s.phase === 'playing', 'start')
    check(level1.pairs === 6, 'level 1 deals 6 pairs', level1)
    const cleared = await solveLevel()
    check(cleared.moves === 7 && cleared.matched === 6, 'level 1 solved in 7 moves (6 pairs + 1 miss)', cleared)
    const title = await page.evaluate("document.getElementById('title').textContent")
    if (build === 'trial') {
      check(title === '试玩结束', 'trial stops after level 1', title)
      await page.click('#start')
      check((await game.until(s => s.phase === 'playing', 'restart')).level === 1, 'trial restarts at level 1')
    } else {
      check(title === '第 1 关完成', 'full game offers the next level', title)
      await page.click('#start')
      const level2 = await game.until(s => s.phase === 'playing', 'level 2')
      check(level2.level === 2 && level2.pairs === 8 && level2.moves === 0, 'level 2 deals 8 pairs with a fresh move count', level2)
    }
  })
}

try {
  await meteor('full', DESKTOP)
  await meteor('trial', MOBILE)
  await breakout('full', DESKTOP)
  await breakout('trial', MOBILE)
  await memory('full', MOBILE)
  await memory('trial', DESKTOP)
  console.log('All example game checks passed.')
} finally {
  server.close()
}
