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
    const hash = view === 'settings' ? '#/settings/general' : '#/projects'
    await send('Page.navigate', { url: base + '/' + hash })
    await waitFor(`location.hash === ${JSON.stringify(hash)} && !!document.querySelector('.app-shell')`)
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
  await waitFor(`!!document.querySelector('.projects-empty')`)
  assert.ok(await evaluate(`!document.querySelector('.projects-toolbar')`))
  await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false })
  await browser.screenshot(path.join(output, 'projects-empty-desktop.png'))
  await button('从想法开始', '.projects-empty')
  await waitFor(`!!document.querySelector('#home-idea')`)
  await navigate('projects')
  await waitFor(`!!document.querySelector('.projects-empty')`)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.ok(await evaluate(`document.querySelector('.projects-page').scrollWidth <= document.querySelector('.projects-page').clientWidth`))
  await browser.screenshot(path.join(output, 'projects-empty-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })

  const native = await request('POST', '/api/projects', { name: '归档验收', engine: 'godot', dimension: '2d', parent_directory: '' })
  const nativeRoute = '/api/projects/' + native.id
  const archive = await fetch(base + nativeRoute + '/transfer', { headers: { Authorization: 'Bearer ' + token } })
  assert.ok(archive.ok)
  const archivePath = path.join(output, 'native.zip')
  await writeFile(archivePath, new Uint8Array(await archive.arrayBuffer()))
  await request('DELETE', nativeRoute)
  await send('Page.setInterceptFileChooserDialog', { enabled: true })
  await button('从归档恢复', '.projects-header')
  const { root } = await send('DOM.getDocument')
  const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: '.projects-header input[type="file"]' })
  await send('DOM.setFileInputFiles', { nodeId, files: [archivePath] })
  await send('Page.setInterceptFileChooserDialog', { enabled: false })
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === '归档验收'`)
  await navigate('projects')
  await waitFor(`document.querySelector('.project-card h2')?.textContent === '归档验收'`)
  assert.ok(await evaluate(`!!document.querySelector('.projects-search') && !document.querySelector('.projects-toolbar').textContent.includes('导出作品画廊')`))
  mark('the empty library restores a ZIP and a native-only library shows search without gallery export')
  await request('DELETE', nativeRoute)
  const draft = await request('POST', '/api/projects', { name: '待构建的 DSL 项目', engine: 'dsl', dimension: '2d', parent_directory: '' })
  await browser.reload()
  await waitFor(`document.querySelector('.project-card h2')?.textContent === '待构建的 DSL 项目'`)
  assert.ok(await evaluate(`!document.querySelector('.projects-toolbar').textContent.includes('导出作品画廊')`))
  mark('an unbuilt DSL project does not expose gallery export')
  await request('DELETE', '/api/projects/' + draft.id)
  await browser.reload()
  await waitFor(`!!document.querySelector('.projects-empty')`)

  await button('新建空项目', '.projects-empty')
  await waitFor(`!!document.querySelector('.modal .directory-picker input')`)
  mark('empty library offers idea-based and blank creation on desktop and mobile')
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

  await navigate('projects')
  await waitFor(`document.querySelector('.project-card h2')?.textContent === '目录验收'`)
  assert.ok(await evaluate(`document.querySelector('.projects-page').scrollWidth <= document.querySelector('.projects-page').clientWidth`))
  await browser.screenshot(path.join(output, 'projects-list-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Emulation.setTouchEmulationEnabled', { enabled: false })
  await browser.screenshot(path.join(output, 'projects-list-desktop.png'))
  await fill('.projects-search input', '不存在的项目')
  await waitFor(`document.querySelector('.projects-toolbar [role="status"]')?.textContent.startsWith('0 / 1')`)
  await button('清除搜索', '.projects-state')
  await waitFor(`document.querySelector('.project-card h2')?.textContent === '目录验收'`)
  assert.ok(await evaluate(`document.activeElement === document.querySelector('.projects-search input')`))
  await click('.projects-layout [aria-label="列表视图"]')
  await waitFor(`document.querySelector('.projects-grid')?.dataset.layout === 'list'`)
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.project-card-footer a')].map(link => link.hash)`), [`#/canvas/${project.id}`, `#/projects/${project.id}/play`])
  await click('.project-card-footer [aria-label^="打开画布"]')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(project.id)}`, 'project canvas shortcut')
  await navigate('projects')
  await waitFor(`document.querySelector('.projects-grid')?.dataset.layout === 'list'`, 'remember list layout')
  await click('.projects-layout [aria-label="卡片视图"]')
  await waitFor(`document.querySelector('.projects-grid')?.dataset.layout === 'grid'`)
  mark('project view switch persists across a round trip to the matching canvas')
  await button('导出作品画廊', '.projects-toolbar')
  await waitFor(`!!document.querySelector('.gallery-picker')`)
  await click('.modal-header button[aria-label="关闭弹窗"]')
  mark('populated library fits mobile and supports filtering, clearing and opening the gallery')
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
  await button('打开项目文件夹', '.projects-header')
  await waitFor(`document.querySelector('.modal-title')?.textContent === '打开已有项目'`)
  await fill('.modal .directory-picker input', existing)
  await fill('.modal input[maxlength="80"]', '接入已有工程')
  await waitFor(`!document.querySelector('.modal-footer .primary').disabled`, 'open ready')
  await click('.modal-footer .primary')
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === '接入已有工程'`)
  assert.equal(await readFile(path.join(existing, 'index.html'), 'utf8'), '<h1>Existing game unchanged</h1>')
  project = (await request('GET', '/api/projects')).find(p => p.name === '接入已有工程')
  await browser.screenshot(path.join(output, 'existing-desktop.png'))
  await click('[aria-label="移除项目"]')
  await browser.confirm()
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
