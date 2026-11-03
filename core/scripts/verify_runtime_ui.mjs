// Real production UI with isolated, clearly labelled synthetic records and no model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'runtime-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'runtime-synthetic-ui-fixture-only-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_runtime_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET') => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { await json('/api/health'); ready = true; break } catch { await sleep(100) }
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  const firstPage = await json('/api/projects/' + manifest.project_id + '/runs/page')
  assert.equal(firstPage.items.length, 30)
  assert.ok(!firstPage.items.some(run => run.id === manifest.waiting_id))
  assert.ok((await json('/api/projects/' + manifest.project_id + '/runs/active')).some(run => run.id === manifest.waiting_id))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)}); localStorage.setItem('ruojing.view', 'home')`)
  await send('Page.reload')
  await waitFor('document.querySelector(".task-inbox-trigger")?.getAttribute("aria-label").includes("1 项待处理")')
  assert.equal(await evaluate('document.querySelectorAll(".task-inbox-trigger").length'), 1)
  assert.equal(await evaluate('!!document.querySelector(".task-inbox")'), false)
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox")?.innerText.includes("待回答问题")')
  await waitFor('document.activeElement === document.querySelector(".task-inbox")')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape' })
  await waitFor('!document.querySelector(".task-inbox")')
  assert.ok(await evaluate('document.activeElement === document.querySelector(".task-inbox-trigger")'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowDown' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowDown' })
  await waitFor('!!document.querySelector(".task-inbox")')
  await click('.breadcrumb')
  await waitFor('!document.querySelector(".task-inbox")')
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox")?.innerText.includes("待回答问题")')
  mark('one toolbar inbox opens on click or ArrowDown, closes outside or with Escape and restores focus')
  await waitFor('document.querySelector("#workspace-sidebar .connected") && document.querySelector("#workspace-sidebar").innerText.includes("提交重试")')
  await browser.screenshot(path.join(output, 'inbox-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor('document.querySelector(".task-inbox").getBoundingClientRect().right <= window.innerWidth')
  const inboxBounds = await evaluate('(() => { const r = document.querySelector(".task-inbox").getBoundingClientRect(); return { left:r.left, top:r.top, bottom:r.bottom }; })()')
  assert.ok(inboxBounds.left >= 0 && inboxBounds.top >= 0 && inboxBounds.bottom <= 844)
  assert.ok(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
  await browser.screenshot(path.join(output, 'inbox-mobile.png'))
  await click('.task-inbox-item', true)
  await waitFor('document.querySelector(".project-page")?.innerText.includes("使用方向键还是 WASD")')
  assert.equal(await evaluate('!!document.querySelector(".task-inbox")'), false)
  assert.equal(await evaluate('document.querySelectorAll(".task-inbox-trigger").length'), 1)
  mark('desktop/mobile inbox opens the older actionable run instead of the latest completed run')

  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await waitFor('document.querySelectorAll(".version-item").length === 31')
  await click('.version-list > button.btn')
  await waitFor('document.querySelectorAll(".version-item").length === 61')
  assert.ok(await evaluate('document.querySelector(".current-version")?.innerText.includes("请确认角色移动方式")'))
  await click('.version-list > button.btn')
  await waitFor('document.querySelectorAll(".version-item").length === 67 && !document.querySelector(".version-list > button.btn")')
  assert.equal(await evaluate('new Set([...document.querySelectorAll(".version-prompt")].map(el => el.textContent)).size'), 67)
  await browser.screenshot(path.join(output, 'history-pagination.png'))
  mark('pagination loads 67 unique records and preserves selection of an actionable run beyond page one')
  await evaluate(`localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.tab', 'team'); localStorage.setItem('ruojing.lastProject', ${JSON.stringify(manifest.retry_project)})`)
  await send('Page.reload')
  await waitFor('!!document.querySelector("textarea[aria-label=给专家团的需求]")')
  await evaluate(`(() => {
    const original = window.fetch.bind(window); let drop = true; window.fixtureRequestIds = [];
    window.fetch = async (url, options) => {
      const response = await original(url, options);
      if (options?.method === 'POST' && String(url).endsWith('/runs')) {
        window.fixtureRequestIds.push(JSON.parse(options.body).request_id);
        if (drop) { drop = false; throw new TypeError('模拟：服务端已保存，响应丢失'); }
      }
      return response;
    };
    const field = document.querySelector('textarea[aria-label=给专家团的需求]');
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').set.call(field, '合成验收：为角色添加跳跃动作');
    field.dispatchEvent(new Event('input', { bubbles: true }));
  })()`)
  await click('button[aria-label=发送给专家团]')
  await waitFor('document.body.innerText.includes("响应丢失")')
  await click('button[aria-label=发送给专家团]')
  await waitFor('window.fixtureRequestIds.length === 2 && !document.querySelector("button[aria-label=发送给专家团]")')
  const ids = await evaluate('window.fixtureRequestIds')
  assert.ok(ids[0] && ids[0] === ids[1])
  const created = (await json('/api/projects/' + manifest.retry_project + '/runs')).filter(run => run.prompt.includes('为角色添加跳跃动作'))
  assert.equal(created.length, 1)
  assert.equal(created[0].submission.request_id, ids[0])
  assert.ok(await evaluate('document.querySelector(".project-page").innerText.includes("排队")'))
  mark('lost response retry creates one run, preserves its request ID and displays queued state')

  await json('/api/fixture/overflow/' + created[0].id, 'POST')
  await waitFor('document.querySelector(".project-page")?.innerText.includes("合成记录：同步后的完成状态")')
  await browser.screenshot(path.join(output, 'resynced-run.png'))
  mark('a queue overflow refreshes the current run without a page reload')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors,
    scope: 'isolated synthetic UI records; no live model, payment or real gameplay verdict' }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
