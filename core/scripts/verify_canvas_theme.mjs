// Verify the shared canvas theme in a real browser using the built UI and isolated storage.
// Run after `npm --prefix web run build`: node core/scripts/verify_canvas_theme.mjs [Chromium path]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-theme-' + Date.now())
await mkdir(output, { recursive: true })
// Keep lazy-loaded chunks stable even if another workspace task rebuilds web/dist.
const webDist = path.join(output, 'web')
await cp(path.join(root, 'web/dist'), webDist, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) }) })
const base = `http://127.0.0.1:${port}`
const token = 'canvas-creation-fixture-credential-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() }); child.stderr.on('data', chunk => { log += chunk.toString() })
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${endpoint}: ${await response.clone().text()}`)
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { evaluate, waitFor, send, screenshot, click } = browser
  const systemTheme = value => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value }] })
  const checkPalette = async (theme, selectors) => {
    await waitFor(`document.documentElement.dataset.theme === ${JSON.stringify(theme)}`, theme + ' theme applied')
    const samples = await evaluate(`(() => {
      const probe = document.body.appendChild(document.createElement('span'))
      try {
        return Object.entries(${JSON.stringify(selectors)}).map(([selector, token]) => {
          const style = getComputedStyle(document.querySelector(selector))
          probe.style.backgroundColor = 'var(' + token + ')'
          return [selector, style.colorScheme, style.backgroundColor, getComputedStyle(probe).backgroundColor]
        })
      } finally { probe.remove() }
    })()`)
    for (const [selector, scheme, actual, expected] of samples) {
      assert.equal(scheme, theme, selector + ' color scheme')
      assert.equal(actual, expected, selector + ' uses the application palette')
    }
    return samples[0][2]
  }
  const chooseTheme = async (label, value) => {
    await evaluate(`document.querySelector('.rail [aria-label="设置"]').click()`)
    await waitFor("!!document.querySelector('.preferences-nav [data-settings-tab]')")
    await evaluate("[...document.querySelectorAll('[data-settings-tab]')].find(button => button.textContent === '外观').click()")
    await waitFor("!!document.querySelector('.theme-options [role=radio]')")
    await evaluate(`[...document.querySelectorAll('.theme-options [role=radio]')].find(button => button.textContent === ${JSON.stringify(label)}).click()`)
    await click('.preferences-save .primary')
    await waitFor("document.querySelector('.preferences-save [role=status]')?.textContent.includes('设置已保存')")
    assert.equal((await call('GET', '/api/settings')).appearance.theme, value)
    await evaluate(`document.querySelector('.rail [aria-label="创作画布"]').click()`)
    await waitFor("!!document.querySelector('.cv-creation-empty')")
  }
  await systemTheme('dark')
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-page-empty')`, 'canvas without projects')
  await checkPalette('light', { '.cv-page-empty': '--surface', '.cv-project-welcome': '--bg-panel' })
  const project = await call('POST', '/api/projects', { name: '画布主题验收', engine: 'web', dimension: '2d' })
  await send('Page.reload')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(project.id)} && !!document.querySelector('.cv-creation-empty')`)
  const editor = { '.cv-stage': '--surface', '.cv-top': '--bg-panel', '.cv-side': '--bg-panel', '.cv-toolbar': '--bg-panel' }
  const lightStage = await checkPalette('light', editor)
  await systemTheme('light')
  await chooseTheme('深色', 'dark')
  assert.notEqual(await checkPalette('dark', editor), lightStage)
  await chooseTheme('跟随系统', 'system')
  assert.equal(await checkPalette('light', editor), lightStage)
  assert.equal(await evaluate(`document.querySelector('.cv-panel-toggle').ariaExpanded`), 'false')
  await evaluate(`document.querySelector('.cv-start-actions button').click()`)
  await waitFor("document.querySelectorAll('.cv-generation-node').length === 4 && document.querySelector('.cv-save')?.textContent === '已保存'")
  await evaluate(`document.querySelector('button[aria-label="小地图"][aria-pressed="true"]')?.click()`)
  await waitFor(`document.querySelector('.cv-panel-toggle').ariaExpanded === 'true' && !!document.querySelector('.cv-overview-nodes button')`, 'workflow overview')
  await click('.cv-overview-nodes button')
  await waitFor(`!!document.querySelector('.cv-text.selected .cv-generation-prompt textarea')`, 'locate the full text node from the overview')
  const nodes = { ...editor, '.cv-creation-dock': '--bg-panel', '.cv-text .cv-node-head': '--surface', '.cv-text .cv-generation-prompt textarea': '--bg-input' }
  await checkPalette('light', nodes)
  await screenshot(path.join(output, 'canvas-light.png'))
  await evaluate("document.querySelector('.cv-play-action').click()")
  await waitFor("!!document.querySelector('.cv-full .st-back')")
  const preview = { '.cv-full': '--bg', '.st-head': '--bg-panel' }
  await checkPalette('light', preview)
  await systemTheme('dark')
  await checkPalette('dark', preview)
  await evaluate("document.querySelector('.st-back').click()")
  await checkPalette('dark', nodes)
  await screenshot(path.join(output, 'canvas-dark.png'))
  await systemTheme('light')
  await checkPalette('light', nodes)
  assert.deepEqual(browser.errors, [])
  console.log('PASS: light, dark and live system themes in the canvas, node editor and full-screen preview')
  console.log(output)
} finally { await browser?.close(); child.kill() }
