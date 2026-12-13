import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', `workspace-navigation-${Date.now()}`)
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const { port } = server.address()
    server.close(() => resolve(port))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'fixture-workspace-navigation-only-0123456789abcdef'
const backend = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
    RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1', RUOJING_CORE_URL: base,
    RUOJING_WEB_DIST: path.join(root, 'web', 'dist'), PYTHONIOENCODING: 'utf-8' },
})
let log = '', browser
backend.stdout.on('data', chunk => { log += chunk })
backend.stderr.on('data', chunk => { log += chunk })
async function call(method, route, body) {
  const response = await fetch(base + route, { method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}

try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* startup */ }
    if (backend.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  assert.ok(ready, log)
  const first = await call('POST', '/api/projects', { name: '导航测试甲', engine: 'web', dimension: '2d' })
  const second = await call('POST', '/api/projects', { name: '导航测试乙', engine: 'web', dimension: '2d' })
  await call('PUT', `/api/projects/${first.id}/canvas`, { expected_revision: null, doc: { version: 1, nodes: [
    { id: 'one', type: 'rule', name: '开始剧情', x: 70, y: 80, data: { quest: { next: ['two'] } } },
    { id: 'two', type: 'rule', name: '完成剧情', x: 360, y: 100, data: { quest: { next: [] } } },
  ], edges: [{ id: 'dependency', from: 'one', to: 'two', kind: 'dependency' }] } })

  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge') })
  const { evaluate, send, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    window.confirm = () => { throw Error('unexpected native confirm') };` })
  const navigate = hash => send('Page.navigate', { url: base + '/' + hash })
  const hasRoute = hash => waitFor(`location.hash === ${JSON.stringify(hash)}`)
  const firstAssets = `#/projects/${first.id}/assets`
  const secondTeam = `#/projects/${second.id}/team`

  await navigate(firstAssets)
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === ${JSON.stringify(first.name)}`)
  await browser.reload()
  await waitFor(`document.querySelector('.project-heading h1')?.textContent === ${JSON.stringify(first.name)}`)
  await hasRoute(firstAssets)
  const menuLabels = await evaluate(`Array.from(document.querySelectorAll('.rail .rail-item'), button => button.getAttribute('aria-label'))`)
  assert.equal(menuLabels.length, 8)
  assert.equal(menuLabels[2], '创作画布')

  await click('.rail [aria-label="我的项目"]')
  await waitFor(`!!document.querySelector('a[href="${secondTeam}"]')`, 'project list offers real links')
  await evaluate(`void (window.secondProject = window.open(document.querySelector('a[href="${secondTeam}"]').href, '_blank'))`)
  await waitFor(`window.secondProject?.document.querySelector('.project-heading h1')?.textContent === ${JSON.stringify(second.name)}`, 'second project tab')
  await evaluate(`window.secondProject.close(); history.back()`)
  await hasRoute(firstAssets)
  await evaluate('history.forward()')
  await hasRoute('#/projects')

  await click('.rail [aria-label="设置"]')
  const general = `[...document.querySelectorAll('[data-settings-tab]')].find(button => button.textContent.trim() === '创作偏好')`
  await waitFor(`!!(${general})`, 'creation preferences')
  await evaluate(`(${general}).click()`)
  await hasRoute('#/settings/general')
  await waitFor(`!!document.querySelector('.directory-picker input')`)
  const originalDirectory = await evaluate(`document.querySelector('.directory-picker input').value`)
  await evaluate(`(() => { const input = document.querySelector('.directory-picker input');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, input.value + ' draft');
    input.dispatchEvent(new Event('input', { bubbles: true })); })()`)
  await evaluate('history.go(-2)')
  assert.match(await browser.confirm(false), /未保存/)
  await hasRoute('#/settings/general')
  assert.equal(await evaluate(`document.querySelector('.directory-picker input').value`), originalDirectory + ' draft')
  await evaluate('history.go(-2)')
  await browser.confirm()
  await hasRoute('#/projects')

  await navigate('#/settings/agent')
  await waitFor(`!!document.querySelector('.settings-advanced:not([open])')`, 'advanced section starts collapsed')
  assert.equal(await evaluate(`document.querySelectorAll('.settings-advanced [role="switch"]').length`), 8)
  await click('.settings-advanced summary')
  assert.equal(await evaluate(`document.querySelector('.settings-advanced').open`), true)

  await navigate(`#/canvas/${first.id}/one`)
  await waitFor(`!!document.querySelector('.cv-editor:not(.cv-focus) [role="tab"][aria-selected="true"]')`)
  assert.equal(await evaluate(`document.querySelector('.cv-side [aria-selected="true"]').textContent`), '节点')
  const relationship = 'select[aria-label="关系视图"]'
  await evaluate(`(() => { const select = document.querySelector(${JSON.stringify(relationship)});
    select.value = 'story'; select.dispatchEvent(new Event('change', { bubbles: true })); })()`)
  await waitFor(`!!document.querySelector('[data-story-edge]') && !document.querySelector('[data-edge="dependency"]')`, 'story mode shows only quest order')
  await send('Emulation.setDeviceMetricsOverride', { width: 420, height: 840, deviceScaleFactor: 1, mobile: false })
  await waitFor(`!!document.querySelector('.cv-edge-mode details summary')`, 'relationship controls fold on a narrow viewport')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= document.documentElement.clientWidth`))
  await click('.cv-edge-mode details summary')
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(relationship)}).value`), 'story')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  const openRecipes = async () => {
    const workbench = "[...document.querySelectorAll('.cv-project-tools button')].find(button => button.textContent.trim() === '设计工作台')"
    await waitFor('!!(' + workbench + ')', 'design workbench')
    await evaluate('(' + workbench + ').click()')
    const picker = "document.querySelector('select[aria-label=\"设计分区\"]')"
    await waitFor('!!' + picker, 'design sections')
    await evaluate('(() => { const select = ' + picker + "; select.value = 'recipes'; select.dispatchEvent(new Event('change', { bubbles: true })); })()")
    await waitFor("!!document.querySelector('.cv-design-workspace fieldset:not(:disabled) input[list=cv-recipe-items]')", 'recipe draft ready')
  }
  await openRecipes()
  const names = "document.querySelectorAll('.cv-design-workspace input[list=cv-recipe-items]')"
  await evaluate(names + '[0].focus()')
  await send('Input.insertText', { text: '铜矿' })
  await evaluate(names + '[1].focus()')
  await send('Input.insertText', { text: '铜钥匙' })
  await waitFor("document.querySelector('.cv-design-workspace p[role=status]')?.textContent.startsWith('本机草稿会保留')", 'recipe saved to browser storage')
  const canvasPath = '/api/projects/' + first.id + '/canvas'
  assert.ok(!(await call('GET', canvasPath)).doc.nodes.some(node => node.data.recipe), 'draft remains local until applied to canvas')
  await waitFor("!!document.querySelector('.cv-design-workspace .cv-save-saved')", 'canvas saved before refreshing')
  await browser.reload()
  await openRecipes()
  assert.deepEqual(await evaluate('[...' + names + '].map(input => input.value)'), ['铜矿', '铜钥匙'])
  const saveRecipe = "[...document.querySelectorAll('.cv-design-workspace button')].find(button => button.textContent.trim() === '保存配方')"
  assert.equal(await evaluate('(' + saveRecipe + ').disabled'), false)
  await evaluate('(' + saveRecipe + ').click()')
  let savedRecipe
  for (let attempt = 0; attempt < 40 && !savedRecipe; attempt++) {
    savedRecipe = (await call('GET', canvasPath)).doc.nodes.find(node => node.data.recipe)?.data.recipe
    if (!savedRecipe) await sleep(100)
  }
  assert.ok(savedRecipe, await evaluate("document.body.innerText.split('\\n').slice(-65).join('\\n')"))
  assert.deepEqual(savedRecipe, { ingredients: [{ name: '铜矿', quantity: 1 }], product: { name: '铜钥匙', quantity: 1 } })

  await evaluate(`localStorage.setItem('ruojing.view', 'canvas');
    localStorage.setItem('ruojing.canvasProject', ${JSON.stringify(second.id)});
    history.replaceState(null, '', location.pathname);`)
  await browser.reload()
  await hasRoute(`#/canvas/${second.id}`)
  await waitFor(`!!document.querySelector('.cv-editor')`, 'legacy canvas project opens')
  assert.deepEqual(browser.errors, [])
  console.log('PASS: deep links, independent project tabs, history, dirty navigation, advanced settings, narrow canvas, recipe draft recovery and legacy canvas routes')
} finally {
  await browser?.close()
  backend.kill()
}
