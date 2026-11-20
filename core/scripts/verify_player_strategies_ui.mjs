import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const output = path.resolve(process.argv[2] || path.join(root, '.validation', `player-strategies-ui-${Date.now()}`))
const executable = process.env.RUOJING_BROWSER
if (!executable) throw Error('Set RUOJING_BROWSER to a local Edge or Chrome executable')
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const value = server.address().port
    server.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'player-strategy-ui-fixture-token-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'),
  PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_player_strategies_acceptance.py',
  '--output', output, '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = ''
let browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const json = async url => {
  const response = await fetch(base + url, { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}

try {
  let ready = false
  for (let attempt = 0; attempt < 300; attempt++) {
    try { ready = (await fetch(`${base}/api/health`)).ok } catch {}
    if (ready) break
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(150)
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'manifest.json'), 'utf8'))
  browser = await openBrowser({ executable, profile: path.join(output, 'browser') })
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor('document.readyState === "complete"')
  await browser.evaluate(`sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.tab', 'history');
    localStorage.setItem('ruojing.lastProject', ${JSON.stringify(manifest.project_id)})`)
  await browser.send('Page.reload')
  await browser.waitFor('!!document.querySelector(".version-card")')
  await browser.click('.version-card')
  await browser.waitFor('document.querySelectorAll(".version-detail .visual-pair").length === 2')
  await browser.evaluate(`document.querySelectorAll('.version-detail .visual-pair details').forEach(item => { item.open = true });
    document.querySelector('.version-detail .visual-pair').scrollIntoView();`)
  const panels = await browser.evaluate(`Array.from(document.querySelectorAll('.version-detail .visual-pair'), element => element.innerText)`)
  for (const panel of panels) {
    assert.match(panel, /第 1 步后未到目标/)
    assert.match(panel, /第 1 步到达目标/)
    assert.match(panel, /"aboard"/)
  }
  const images = '.version-detail .visual-pair img'
  await browser.waitFor(`document.querySelectorAll('${images}').length === 8`)
  await browser.evaluate(`document.querySelectorAll('${images}').forEach(image => { image.loading = 'eager' })`)
  await browser.waitFor(`Array.from(document.querySelectorAll('${images}')).every(image => image.complete && image.naturalWidth > 0)`)
  const reports = await browser.evaluate(`Promise.all(Array.from(document.querySelectorAll('.visual-pair a')).filter(link => link.textContent === '完整操作记录')
    .map(async link => { const response = await fetch(link.href); const raw = await response.json(); return [raw.policy, raw.input_actions, raw.revision] }))`)
  assert.deepEqual(reports, manifest.pairs.flatMap(pair => pair.routes.map(route => [route.policy,
    [pair.device === 'desktop' ? 'key' : 'touch'], pair.revision])))
  await browser.screenshot(path.join(output, 'history-routes.png'))
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await browser.evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  assert.equal(browser.errors.length, 0)
  assert.equal(browser.consoleErrors.length, 0, browser.consoleErrors.join('\n'))
  assert.doesNotMatch(serverLog, /ERROR:|Traceback/)
  console.log('PASS: two route pairs, eight screenshots, four version-bound reports and mobile layout')
} finally {
  try {
    if (browser) await browser.close()
  } finally {
    server.kill()
    await new Promise(resolve => {
      if (server.exitCode !== null) return resolve()
      server.once('exit', resolve)
      setTimeout(resolve, 5000).unref()
    })
    await writeFile(path.join(output, 'server.log'), serverLog.replaceAll(token, '[redacted]'), 'utf8')
  }
}
