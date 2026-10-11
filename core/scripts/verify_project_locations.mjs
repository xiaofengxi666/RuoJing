// Opt-in acceptance against the production UI and an isolated local backend. No model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((all, value, i, values) => {
  if (value.startsWith('--')) all.push([value.slice(2), values[i + 1]])
  return all
}, []))
if (!args.browser || !args.output) throw Error('--browser and a new --output directory are required')
const output = path.resolve(args.output)
await mkdir(output, { recursive: false })
const core = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const token = randomBytes(32).toString('hex')
const port = await new Promise((resolve, reject) => {
  const server = net.createServer(); server.on('error', reject)
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const child = spawn(process.env.PYTHON ?? 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: core, windowsHide: true, stdio: 'ignore',
  env: { ...process.env, PYTHONUTF8: '1', RUOJING_HOME: path.join(output, 'app-data'),
    RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: path.join(core, '../web/dist') },
})
const checks = []
let browser
const request = async (method, route, body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${route}: ${response.status}`)
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error('Backend failed to start')
    await sleep(100)
  }
  browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome') })
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)}) {
    sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)});
  }` })
  const { evaluate, send, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.app-shell')`)
  const navigate = async view => {
    await evaluate(`localStorage.setItem('ruojing.view', ${JSON.stringify(view)}); localStorage.setItem('ruojing.settingsTab','general'); document.documentElement.dataset.locationTestOld='yes'`)
    await send('Page.reload')
    await waitFor(`!document.documentElement.dataset.locationTestOld && !!document.querySelector('.app-shell')`)
  }
  const fill = async (selector, text) => {
    await waitFor(`!!document.querySelector(${JSON.stringify(selector)}) && !document.querySelector(${JSON.stringify(selector)}).disabled`, 'input ready')
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text })
  }
  const button = async (text, scope = 'body') => {
    await evaluate(`(() => { document.querySelector('[data-location-click]')?.removeAttribute('data-location-click');
      const button=[...document.querySelectorAll(${JSON.stringify(scope + ' button')})].find(el=>el.textContent.trim()===${JSON.stringify(text)});
      if(!button) throw Error('Missing button: '+${JSON.stringify(text)}); button.dataset.locationClick='yes'; })()`)
    await click('[data-location-click]')
  }
  const mark = message => { checks.push(message); console.log('PASS: ' + message) }

  await navigate('settings')
  await waitFor(`!!document.querySelector('.directory-picker input')`)
  const parent = path.join(output, '游戏工程')
  await fill('.directory-picker input', parent)
  await click('.preferences-save button.primary')
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  assert.equal((await request('GET', '/api/settings')).creation.project_directory, parent)
  mark('default directory saves through the settings UI')

  await navigate('projects')
  await waitFor(`!!document.querySelector('.projects-header')`)
  await button('新建项目', '.projects-header')
  await waitFor(`!!document.querySelector('.modal .directory-picker input')`)
  await waitFor(`document.querySelector('.modal .directory-picker input')?.value === ${JSON.stringify(parent)}`, 'default folder loaded')
  await fill('.modal input[maxlength="80"]', '目录验收')
  await browser.screenshot(path.join(output, 'create-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  await browser.screenshot(path.join(output, 'create-mobile.png'))
  await click('.modal-footer .primary', true)
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === '目录验收'`)
  let project = (await request('GET', '/api/projects'))[0]
  assert.equal(project.directory, path.join(parent, '目录验收'))
  assert.ok((await readFile(path.join(project.directory, 'index.html'), 'utf8')).includes('<html'))
  assert.ok(await evaluate(`document.querySelector('.project-directory')?.textContent.includes('目录验收')`))
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  assert.ok(await evaluate(`document.querySelector('.project-page').scrollWidth <= document.querySelector('.project-page').clientWidth + 1`))
  assert.ok(await evaluate(`document.querySelector('.project-heading').getBoundingClientRect().height < 300`))
  await browser.screenshot(path.join(output, 'project-mobile.png'))
  mark('mobile creation uses the default folder and shows the actual source path')

  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Emulation.setTouchEmulationEnabled', { enabled: false })
  await navigate('projects')
  await waitFor(`!!document.querySelector('.projects-header')`)
  await button('新建项目', '.projects-header')
  await waitFor(`!!document.querySelector('.modal .directory-picker input')`)
  await fill('.modal input[maxlength="80"]', '单独位置')
  const override = path.join(output, 'override')
  await fill('.modal .directory-picker input', override)
  await waitFor(`!document.querySelector('.modal-footer .primary').disabled`, 'create ready')
  await click('.modal-footer .primary')
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === '单独位置'`)
  assert.equal((await request('GET', '/api/projects')).find(p => p.name === '单独位置').directory, path.join(override, '单独位置'))
  mark('a project can override the default without changing global settings')

  const existing = path.join(output, 'existing')
  await mkdir(existing)
  await writeFile(path.join(existing, 'index.html'), '<h1>Existing game unchanged</h1>')
  await navigate('projects')
  await waitFor(`!!document.querySelector('.projects-header')`)
  await button('打开已有项目', '.projects-header')
  await waitFor(`document.querySelector('.modal-title')?.textContent === '打开已有项目'`)
  await fill('.modal .directory-picker input', existing)
  await fill('.modal input[maxlength="80"]', '接入已有工程')
  await waitFor(`!document.querySelector('.modal-footer .primary').disabled`, 'open ready')
  await click('.modal-footer .primary')
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === '接入已有工程'`)
  assert.equal(await readFile(path.join(existing, 'index.html'), 'utf8'), '<h1>Existing game unchanged</h1>')
  project = (await request('GET', '/api/projects')).find(p => p.name === '接入已有工程')
  await browser.screenshot(path.join(output, 'existing-desktop.png'))
  const dialog = new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('Missing removal confirmation')), 10000)
    // The helper owns CDP events; a normal browser confirm can be accepted with this command after it opens.
    setTimeout(() => send('Page.handleJavaScriptDialog', { accept: true }).then(() => { clearTimeout(timer); resolve() }, reject), 400)
  })
  await click('[aria-label="移除项目"]')
  await dialog
  await waitFor(`!!document.querySelector('.projects-header')`)
  assert.ok(!(await request('GET', '/api/projects')).some(p => p.id === project.id))
  assert.equal(await readFile(path.join(existing, 'index.html'), 'utf8'), '<h1>Existing game unchanged</h1>')
  mark('opening and removing an existing project leaves its source intact')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ checks, passed: true }, null, 2))
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    await writeFile(path.join(output, 'failure.json'), JSON.stringify({ error: String(error),
      fields: await browser.evaluate(`[...document.querySelectorAll('.modal input')].map(el=>({value:el.value,disabled:el.disabled}))`).catch(() => []) }, null, 2))
  }
  throw error
} finally {
  await browser?.close()
  child.kill()
}
