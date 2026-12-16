// Exercise both entry points against an isolated real Web project with model calls disabled.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'world-source-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const number = socket.address().port
    socket.close(() => resolve(number))
  })
})
const base = `http://127.0.0.1:${port}`
const token = randomUUID()
const home = path.join(output, 'data')
const executable = process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', home, '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'),
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8' },
})
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
console.log('OUTPUT:', output)
try {
  for (let attempt = 0; attempt < 150; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null || attempt === 149) throw Error(log || 'Core failed to start')
    await sleep(200)
  }
  const { project_id: pid } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const api = async (route, body) => {
    const response = await fetch(`${base}/api/projects/${pid}/${route}`, {
      method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    })
    if (!response.ok) throw Error(await response.text())
    return response.json()
  }
  const { revision } = await api('world-model')
  const { item } = await api('playtest-baselines/record', {
    name: '向右移动一格', expected_revision: revision, seed: 0,
    events: [{ kind: 'click', selector: '[data-action="start"]' }, { kind: 'key', code: 'ArrowRight' }],
    expect: { area: 'progress', path: 'moves', value: 1 },
  })
  const original = await api('world-model')
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '#/projects/${pid}/gamemind')`)
  await browser.reload()
  async function inspect(selector) {
    await waitFor(`!!document.querySelector('${selector}:enabled')`, 'world control', 30000)
    await click(selector)
    await waitFor('!!document.querySelector(".world-list button")')
    await evaluate(`[...document.querySelectorAll('.world-list button')].find(b => b.querySelector('span').textContent === 'moves').click()`)
    await waitFor('document.querySelector(".world-focus strong span")?.textContent === "moves"')
    await click('.world-source-open')
    await waitFor('!!document.querySelector(".world-source .source-candidates, .world-source [role=alert]")', 'action and idle', 120000)
    const text = await evaluate('document.querySelector(".world-source").innerText')
    assert.match(text, /move\b/)
    assert.match(text, /src\/main.js:16:10/)
    assert.match(text, /src\/main.js:20:/)
    assert.match(text, /输入线索 · keydown/)
    assert.deepEqual(await evaluate(`[...document.querySelectorAll('.source-outcome dd')].map(node => node.textContent)`), ['0', '1', '0'])
    await waitFor(`document.querySelectorAll('.source-frames img').length > 0 && [...document.querySelectorAll('.source-frames img')].every(img => img.naturalWidth > 0)`)
  }
  await inspect('.mind-tools [data-tool=world]')
  await browser.screenshot(path.join(output, 'desktop.png'))
  await click('.source-candidates details summary')
  await waitFor('!!document.querySelector(".source-candidates details[open] button")')
  for (const width of [390, 320]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
    const overflow = await evaluate(`[...document.querySelectorAll('.world-source, .world-source .modal-body, .world-source .modal-footer, .source-candidates article')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className)`)
    assert.deepEqual(overflow, [])
    await browser.screenshot(path.join(output, 'narrow-' + width + '.png'))
  }
  await send('Emulation.clearDeviceMetricsOverride')
  await click('.source-candidates article:first-of-type header button')
  await waitFor(`location.hash.includes('/workspace') && document.querySelector('textarea.file-editor-input')?.value.includes('function move')`)
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return el.value.slice(el.selectionStart).startsWith('move(dx, dy)') })()`, 'editor cursor')
  await evaluate(`location.hash = '#/projects/${pid}/play'`)
  await inspect('.play-preview-column .panel-toolbar button:has(.lucide-orbit)')
  await click('.world-source .modal-footer .primary')
  await waitFor(`[...document.querySelectorAll('textarea')].some(el => el.value.includes('${item.evidence_id}') && el.value.includes('goto_references'))`,
    'editable analysis draft')
  assert.deepEqual(await api('world-model'), original)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: two entry points, real action/control replays, frames, positions, mobile layouts, editor and draft')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (log) console.error(log.slice(-2000))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
