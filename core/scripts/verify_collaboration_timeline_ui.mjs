// Production CollaborationTimeline UI verification with isolated fixture storage; zero live model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'collab-timeline-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const value = listener.address().port
    listener.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'collab-timeline-isolated-fixture-0123456789'
const env = {
  ...process.env,
  RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'),
  PYTHONIOENCODING: 'utf-8',
  PYTHONDONTWRITEBYTECODE: '1',
}
delete env.RUOJING_CREATOR_HOSTS

const dataRoot = path.join(output, 'data')
const server = spawn(process.env.RUOJING_PYTHON || 'python', [
  '-B', 'scripts/serve_runtime_acceptance.py', '--output', dataRoot, '--port', String(port), '--collab-timeline',
], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })

let serverLog = '', browser
server.on('error', error => { serverLog += error.message })
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })

const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }

try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try {
      const response = await fetch(base + '/api/health', { headers: { Authorization: 'Bearer ' + token } })
      if (response.ok) { ready = true; break }
    } catch { /* server startup */ }
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(100)
  }
  assert.ok(ready, serverLog)

  const { project_id: pid } = JSON.parse(await readFile(path.join(dataRoot, 'manifest.json'), 'utf8'))

  browser = await openBrowser({
    executable: process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'),
    width: 1440,
    height: 1000,
  })
  const { send, evaluate, waitFor, click } = browser

  await send('Page.navigate', { url: base })
  await waitFor(`document.readyState === 'complete'`)
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view', 'project');
    localStorage.setItem('ruojing.lastProject', ${JSON.stringify(pid)});
    localStorage.setItem('ruojing.tab', 'team')`)
  await send('Page.reload')
  await waitFor(`!!document.querySelector('.collab-panel')`)
  if (await evaluate(`!!document.querySelector('[aria-label="收起星灵"]')`)) await click('[aria-label="收起星灵"]')

  await waitFor(`(() => {
    const imgs = [...document.querySelectorAll('.collab-shot-thumb img')];
    return imgs.length === 2 && imgs.every(img => img.complete && img.naturalWidth > 0);
  })()`, 15000)

  const panelText = await evaluate(`document.querySelector('.collab-panel').innerText`)
  assert.ok(panelText.includes('协作看板与画面演进'), panelText)
  assert.ok(panelText.includes('暂存原子发布 · 2 个文件'), panelText)
  assert.ok(panelText.includes('fast-exec') && panelText.includes('lead-pro'), panelText)
  assert.ok(panelText.includes('@build') && panelText.includes('已送达 1 处'), panelText)
  assert.ok(panelText.includes('制作人交接复核'), panelText)
  assert.ok(panelText.includes('版本 #1') && panelText.includes('版本 #2'), panelText)
  assert.ok(panelText.includes('修复前首屏') && panelText.includes('修复后首屏'), panelText)
  mark('CollaborationTimeline renders members, directed notes with receipts, model switch, handoff review, staging badge, and 2 screenshot milestones with loaded thumbnails')

  await click('.collab-member')
  await waitFor(`document.querySelector('.collab-member.selected') !== null`)
  await click('.collab-member.selected')
  await waitFor(`document.querySelector('.collab-member.selected') === null`)
  mark('member card toggles task activity filter cleanly')

  const snapshot = async (name, width, height, dark = false) => {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 })
    await evaluate(`document.documentElement.dataset.theme = ${JSON.stringify(dark ? 'dark' : 'light')};
      document.querySelector('.collab-panel').scrollIntoView({ block: 'start' })`)
    await sleep(150)
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true, `horizontal overflow on ${name}`)
    const bounds = await evaluate(`document.querySelector('.collab-panel').getBoundingClientRect().toJSON()`)
    assert.ok(bounds.left >= 0 && bounds.right <= width + 1, `${name}: ${JSON.stringify(bounds)}`)
    await browser.screenshot(path.join(output, name + '.png'))
  }

  await snapshot('collab-desktop-light', 1440, 1000, false)
  await snapshot('collab-desktop-dark', 1440, 1000, true)
  await snapshot('collab-mobile-light', 390, 844, false)
  await snapshot('collab-mobile-dark', 390, 844, true)
  mark('zero horizontal overflow across 1440px desktop and 390px mobile in both light and dark themes')

  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({
    checks,
    errors: browser.errors,
    consoleErrors: browser.consoleErrors,
    scope: 'production UI with isolated fixture storage; zero live model calls',
  }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
