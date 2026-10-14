// Production UI + authenticated API, scripted model: knowledge scope fields, retrieval preview and on-demand reads.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'knowledge-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => {
  const value = server.address().port; server.close(() => resolve(value))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'knowledge-local-ui-fixture-only-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_knowledge_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
const text = selector => `(document.querySelector(${JSON.stringify(selector)})?.innerText ?? '')`
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { ready = (await fetch(base + '/api/health')).ok } catch {}
    if (ready) break
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(150)
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'chrome'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  // React 受控输入需要原生 setter 加事件，直接赋值不会触发 onChange。
  const setValue = (selector, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)});
    const proto = { SELECT: HTMLSelectElement, TEXTAREA: HTMLTextAreaElement }[el.tagName] ?? HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true })) })()`)
  const clickText = (selector, label) => evaluate(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(selector)})]
    .find(item => item.innerText.trim().includes(${JSON.stringify(label)})); if (!el) throw Error('Missing ' + ${JSON.stringify(label)}); el.click() })()`)

  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','knowledge')`)
  await send('Page.reload')
  await waitFor('document.querySelectorAll(".knowledge-card").length === 4')
  const card = title => `[...document.querySelectorAll('.knowledge-card')].find(el => el.innerText.includes(${JSON.stringify(title)}))?.querySelector('.knowledge-meta')?.innerText ?? ''`
  const soundMeta = await evaluate(card('跳跃音效风格'))
  assert.match(soundMeta, /所有引擎/)
  assert.doesNotMatch(soundMeta, /sound_designer|所有专家/)
  assert.match(await evaluate(card('平台跳跃手感规范')), /所有专家 · .*Godot/)
  assert.doesNotMatch(await evaluate(card('项目约定')), /所有专家/)
  await browser.screenshot(path.join(output, 'knowledge-list.png'))
  mark('knowledge cards show role/engine scope with display names; unscoped items stay uncluttered')

  await click('.knowledge-list-caption button')
  await waitFor('!!document.querySelector("#knowledge-retrieval-preview textarea")')
  await setValue('#knowledge-retrieval-preview select', manifest.project_id)
  await setValue('#knowledge-retrieval-preview textarea', '做一个平台跳跃游戏，优化跳跃手感')
  await click('.knowledge-retrieval-actions button')
  await waitFor(`${text('.knowledge-retrieval-results')}.includes('将引用')`)
  const preview = await evaluate(text('.knowledge-retrieval-results'))
  assert.match(preview, /将引用 3 条知识（1 条直接提供，2 条列入目录由专家按需查阅）/)
  assert.match(preview, /项目约定\s*v1 · 直接提供/)
  assert.match(preview, /平台跳跃手感规范\s*v1 · 列入目录 · 按需查阅/)
  assert.doesNotMatch(preview, /Godot 跳跃节点/)
  await evaluate(`document.querySelector('.knowledge-retrieval-results details:nth-of-type(2)').open = true`)
  await sleep(200)
  assert.match(await evaluate(text('.knowledge-retrieval-results details:nth-of-type(2)')), /所有专家 · .*· 来源：策划案 v3/)
  await evaluate(`document.querySelector('#knowledge-retrieval-preview').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'knowledge-preview.png'))
  mark('retrieval preview separates pinned project knowledge from the on-demand catalog and hides other engines')

  await click('button[aria-label="编辑 平台跳跃手感规范"]')
  await waitFor(`${text('.modal')}.includes('适用专家（不选表示全部）')`)
  const checked = await evaluate(`[...document.querySelectorAll('.modal .pref-checks label')].filter(el => el.querySelector('input').checked).map(el => el.innerText.trim())`)
  assert.equal(checked.length, 2)
  assert.ok(checked.some(name => /Godot/.test(name)), checked.join(','))
  await evaluate(`document.querySelector('.modal .pref-checks label input').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'knowledge-editor.png'))
  const firstRole = await evaluate(`document.querySelector('.modal .pref-checks label').innerText.trim()`)
  await clickText('.modal .pref-checks label', firstRole)
  await waitFor(`!document.querySelector('.knowledge-modal-actions .btn.primary').disabled`)
  await click('.knowledge-modal-actions .btn.primary')
  await waitFor(`${text('[role="status"]')}.includes('v2')`)
  const saved = (await json('/api/knowledge')).find(item => item.id === manifest.jump_id)
  assert.equal(saved.version, 2)
  assert.equal(saved.roles.length, 1)
  assert.deepEqual(saved.engines, ['web', 'godot'])
  assert.deepEqual(saved.history[0].roles, [])
  mark('editor shows saved scope and persists a new role selection as a new version')

  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.lastProject',${JSON.stringify(manifest.project_id)})`)
  await send('Page.reload')
  // WebSocket 连上时面板会重新拉取运行详情（connection.restored），先等详情稳定再断言。
  const opened = `(() => { const el = document.querySelector('details.run-context'); if (!el) return ''; el.open = true; return el.innerText })()`
  const stable = async () => {
    for (let attempt = 0; attempt < 50; attempt++) {
      const first = await evaluate(opened)
      await sleep(400)
      if (first.includes('知识目录 · 专家按需查阅') && first === await evaluate(opened)) return first
    }
    throw Error('run context did not settle: ' + await evaluate('document.body.innerText'))
  }
  const body = await stable()
  // 单专家模式只冻结适用于该专家的知识：只给音效师的条目不进目录。
  assert.match(body, /1 条知识 · 按需查阅 1\/1/)
  assert.doesNotMatch(body, /跳跃音效风格/)
  assert.match(body, /平台跳跃手感规范 · v1 · 已查阅（网页小游戏工程师）· \d+ 字/)
  assert.match(body, /引用的知识\s*项目约定 · v1/)
  const run = await json(`/api/runs/${manifest.run_id}`)
  assert.equal(run.knowledge_reads[0].knowledge_id, manifest.jump_id)
  await evaluate(`document.querySelector('details.run-context').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'run-context.png'))
  mark('run details count on-demand reads and show the frozen v1 catalog entry the expert actually read')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('details.run-context').scrollIntoView({block:'start'})`)
  await sleep(300)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'run-context-mobile.png'))
  mark('390px layout has no page overflow with the knowledge catalog open')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, consoleErrors: browser.consoleErrors,
    note: 'scripted model fixture; not live model acceptance' }, null, 2))
  console.log('OUTPUT: ' + output)
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
