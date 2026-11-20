// Production settings UI and isolated storage; the fixture rejects every model call.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'runtime-settings-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const value = listener.address().port
    listener.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'runtime-settings-isolated-fixture-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_runtime_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)],
{ cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.on('error', error => { serverLog += error.message })
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async url => {
  const response = await fetch(base + url, { headers: { Authorization: 'Bearer ' + token } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { await json('/api/health'); ready = true; break } catch { await sleep(100) }
  }
  assert.ok(ready, serverLog)
  const defaults = await json('/api/settings/defaults')
  assert.equal(defaults.agent.auto_direct_web, false)
  assert.equal(defaults.agent.max_session_resumes, 0)
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  const reload = async () => {
    await evaluate(`document.documentElement.dataset.runtimeSettingsReload = 'old'`)
    await send('Page.reload')
    await waitFor(`document.readyState === 'complete' && !document.documentElement.dataset.runtimeSettingsReload && !!document.querySelector('.preferences-save')`)
  }
  const choose = async name => {
    await evaluate(`(() => {
      const item = [...document.querySelectorAll('.preferences-nav button[data-settings-tab]')]
        .find(el => el.textContent.trim() === ${JSON.stringify(name)});
      if (!item) throw Error('Missing settings category');
      item.dataset.runtimeSettingsTab = 'target';
    })()`)
    await click('[data-runtime-settings-tab="target"]')
    await waitFor(`document.querySelector('.preferences-title h2')?.textContent === ${JSON.stringify(name)}`)
    await evaluate(`document.querySelector('[data-runtime-settings-tab="target"]').removeAttribute('data-runtime-settings-tab')`)
  }
  const field = async label => {
    await evaluate(`(() => {
      const item = [...document.querySelectorAll('.pref-field')]
        .find(el => el.querySelector('span')?.textContent === ${JSON.stringify(label)})?.querySelector('input');
      if (!item) throw Error('Missing settings input');
      item.dataset.runtimeSettingsField = ${JSON.stringify(label)};
    })()`)
    return `[data-runtime-settings-field=${JSON.stringify(label)}]`
  }
  const fill = async (label, value) => {
    const selector = await field(label)
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus(); document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text: String(value) })
    await waitFor(`document.querySelector(${JSON.stringify(selector)}).value === ${JSON.stringify(String(value))}`)
  }
  const value = async label => evaluate(`document.querySelector(${JSON.stringify(await field(label))}).value`)
  const toggleSelector = '.preferences-group input[role="switch"]'
  const resumes = '步数用完后原会话续跑次数（0 改为重新规划）'
  const retries = '限流与过载等待重试次数'
  const ceiling = '截断后最大输出 Tokens（0 关闭）'
  const save = async () => {
    await waitFor(`!document.querySelector('.preferences-save button.primary').disabled`)
    await click('.preferences-save button.primary')
    await waitFor(`document.querySelector('.preferences-save [role="status"]')?.textContent.includes('设置已保存并生效')`)
  }
  const snapshot = async (name, width, height, dark = false) => {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 })
    await evaluate(`document.documentElement.dataset.theme = ${JSON.stringify(dark ? 'dark' : 'light')};
      [...document.querySelectorAll('.preferences-group h3')].find(el => el.textContent === '对照实验开关').scrollIntoView({block:'start'})`)
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
    const bounds = await evaluate(`[...document.querySelectorAll('.preferences-group')]
      .find(el => el.querySelector('h3').textContent === '对照实验开关').getBoundingClientRect().toJSON()`)
    assert.ok(bounds.left >= 0 && bounds.right <= width, JSON.stringify(bounds))
    await browser.screenshot(path.join(output, name + '.png'))
  }

  await send('Page.navigate', { url: base })
  await waitFor(`document.readyState === 'complete'`)
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view', 'settings'); localStorage.setItem('ruojing.settingsTab', 'agent')`)
  await reload()
  if (await evaluate(`!!document.querySelector('[aria-label="收起星灵"]')`)) await click('[aria-label="收起星灵"]')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.preferences-content h3')].map(el => el.textContent)`),
    ['执行范围', '对照实验开关', '长任务与恢复', '并发控制', '动态子代理'])
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(toggleSelector)}).checked`), false)
  assert.equal(await value(resumes), '0')
  assert.equal(await value(retries), String(defaults.llm.max_rate_limit_retries))
  await snapshot('settings-desktop', 1440, 1000)
  await snapshot('settings-mobile', 390, 844)
  await snapshot('settings-mobile-dark', 390, 844, true)
  await snapshot('settings-desktop-dark', 1440, 1000, true)
  await evaluate(`document.documentElement.dataset.theme = 'light'`)
  mark('five settings groups, disabled experiment defaults, desktop and 390px light/dark layouts')

  await click(toggleSelector)
  await fill(resumes, 2)
  await fill('整次运行 Token 总预算（0 关闭）', 1500000)
  await fill(retries, 0)
  await choose('大语言模型')
  await fill(ceiling, 65536)
  await save()
  const saved = await json('/api/settings')
  assert.equal(saved.agent.auto_direct_web, true)
  assert.equal(saved.agent.max_session_resumes, 2)
  assert.equal(saved.agent.max_run_tokens, 1500000)
  assert.equal(saved.llm.max_rate_limit_retries, 0)
  assert.equal(saved.llm.truncation_max_tokens, 65536)
  assert.equal(saved.llm.max_tokens, defaults.llm.max_tokens)
  await reload()
  assert.equal(await value(ceiling), '65536')
  await choose('Agent 运行')
  assert.equal(await value(resumes), '2')
  assert.equal(await value(retries), '0')
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(toggleSelector)}).checked`), true)
  mark('cross-category edits persist together and survive reload, including zero rate-limit retries')

  await choose('备份与迁移')
  await evaluate(`(() => {
    const original = URL.createObjectURL.bind(URL);
    URL.createObjectURL = blob => { window.runtimeSettingsBackup = blob.text(); return original(blob); };
  })()`)
  await click('.settings-transfer-row button')
  const backup = JSON.parse(await evaluate('window.runtimeSettingsBackup'))
  await writeFile(path.join(output, 'settings-backup.json'), JSON.stringify(backup, null, 2))
  mark('the production backup export includes the edited settings')

  await choose('Agent 运行')
  await click('.settings-reset')
  await waitFor(`document.querySelector('.preferences-save [role="status"]')?.textContent.includes('有未保存的修改')`)
  assert.equal((await json('/api/settings')).agent.max_session_resumes, 2)
  assert.equal(await value(resumes), '0')
  await save()
  const reset = await json('/api/settings')
  assert.deepEqual(reset.agent, defaults.agent)
  assert.deepEqual(reset.concurrency, defaults.concurrency)
  assert.equal(reset.llm.max_rate_limit_retries, defaults.llm.max_rate_limit_retries)
  assert.equal(reset.llm.truncation_max_tokens, 65536)
  await choose('大语言模型')
  await fill(ceiling, 0)
  await save()
  await reload()
  assert.equal(await value(ceiling), '0')
  await click('.settings-reset')
  await save()
  assert.equal((await json('/api/settings')).llm.truncation_max_tokens, defaults.llm.truncation_max_tokens)
  mark('page defaults require saving, reset the experiment switches, and keep unrelated fields intact; zero output escalation persists')

  await choose('备份与迁移')
  await send('DOM.enable')
  const { root: documentNode } = await send('DOM.getDocument')
  const { nodeId } = await send('DOM.querySelector', { nodeId: documentNode.nodeId, selector: '.settings-import-zone input[type="file"]' })
  await send('DOM.setFileInputFiles', { nodeId, files: [path.join(output, 'settings-backup.json')] })
  await waitFor(`!!document.querySelector('.settings-import-options')`)
  await click('.modal-footer button.primary')
  assert.equal((await json('/api/settings')).agent.max_session_resumes, 0)
  await save()
  const restored = await json('/api/settings')
  assert.equal(restored.agent.auto_direct_web, true)
  assert.equal(restored.agent.max_session_resumes, 2)
  assert.equal(restored.llm.max_rate_limit_retries, 0)
  assert.equal(restored.llm.truncation_max_tokens, 65536)
  mark('backup import previews changes and restores both switches and recovery limits after saving')

  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors,
    consoleErrors: browser.consoleErrors, scope: 'production UI with isolated fixture storage; no live model requests' }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
