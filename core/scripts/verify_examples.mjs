// Opt-in browser smoke check for the built-in example games (full and trial builds).
// Full play routes live in each example's playtests/*.json and run through `python -m ruojing.playtest_cli`.
// Usage: node scripts/verify_examples.mjs <browser> [screenshots-directory] [example-ids...]
import { createServer } from 'node:http'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const executable = process.argv[2]
if (!executable) throw Error('Usage: node scripts/verify_examples.mjs <browser executable>')
const output = process.argv[3]
const requested = process.argv.slice(4)
const examples = ['tile-stack', 'fog-tide', 'merge-drop']
if (requested.some(id => !examples.includes(id))) throw Error('Unknown example: ' + requested.join(', '))
if (output) await mkdir(output, { recursive: true })
const EXAMPLES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../ruojing/examples')
const VENDOR = path.resolve(EXAMPLES, '../engines/vendor')
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.webp': 'image/webp', '.json': 'application/json' }

// /<id>/full/... serves the game as shipped; /<id>/trial/... applies the same TRIAL flip as remix.
const server = createServer(async (request, response) => {
  const [, id, build, ...rest] = decodeURIComponent(new URL(request.url, 'http://x').pathname).split('/')
  const relative = rest.join('/') || 'index.html'
  try {
    if (!examples.includes(id) || !['full', 'trial'].includes(build) || relative.includes('..')) throw Error()
    let data = await readFile(path.join(EXAMPLES, id, 'game', relative)).catch(error =>
      rest[0] === 'vendor' ? readFile(path.join(VENDOR, ...rest.slice(1))) : Promise.reject(error))
    if (build === 'trial' && relative === 'src/config.js') data = Buffer.from(String(data).replace('TRIAL = false', 'TRIAL = true'))
    response.writeHead(200, { 'Content-Type': TYPES[path.extname(relative)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
    response.end(data)
  } catch {
    response.writeHead(404).end()
  }
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
const base = `http://127.0.0.1:${server.address().port}`

function check(condition, message, details) {
  if (!condition) throw Error(`${message}\n${JSON.stringify(details)}`)
  console.log('  ✓ ' + message)
}

const DESKTOP = { width: 1440, height: 900 }
const TOUCH = { width: 390, height: 844, mobile: true }

async function smoke(id, build, size) {
  console.log(`${id} ${build} ${size.width}×${size.height}`)
  const profile = await mkdtemp(path.join(tmpdir(), 'ruojing-examples-'))
  const page = await openBrowser({ executable, profile, ...size })
  try {
    if (size.mobile) {
      await page.send('Emulation.setDeviceMetricsOverride', { width: size.width, height: size.height, deviceScaleFactor: 1, mobile: true })
      await page.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 })
    }
    await page.send('Page.addScriptToEvaluateOnNewDocument', { source: "Object.defineProperty(window, '__ruojingSeed', { value: 783 })" })
    await page.send('Page.navigate', { url: `${base}/${id}/${build}/index.html` })
    await page.waitFor("typeof window.__ruojingInspect === 'function'", 'game module loaded')
    const menu = await page.evaluate('window.__ruojingInspect()')
    check(['menu', 'title'].includes(menu.phase) && menu.trial === (build === 'trial'), `opens on the menu with TRIAL = ${build === 'trial'}`, menu)
    await page.click('#start', size.mobile)
    await page.waitFor("['playing', 'run'].includes(window.__ruojingInspect().phase)", 'start button begins a run')
    await sleep(1200)
    const tests = await page.evaluate('window.__ruojingSelfTests()')
    check(tests.length && tests.every(test => test.passed), 'self-tests pass after a second of play', tests)
    if (output) await page.screenshot(path.join(output, `${id}-${build}.png`))
    check(!page.errors.length && !page.consoleErrors.length, 'no runtime errors', [page.errors, page.consoleErrors])
  } finally {
    await page.close()
    await rm(profile, { recursive: true, force: true }).catch(() => {})
  }
}

try {
  for (const id of examples.filter(id => !requested.length || requested.includes(id))) {
    await smoke(id, 'full', DESKTOP)
    await smoke(id, 'trial', TOUCH)
  }
  console.log('All example game checks passed.')
} finally {
  server.close()
}
