import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', `acceptance-rules-${Date.now()}`)
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const value = listener.address().port
    listener.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = randomBytes(32).toString('hex')
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONUTF8: '1' },
})
let log = '', browser
server.stdout.on('data', data => { log += data })
server.stderr.on('data', data => { log += data })
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  const { project_id: pid } = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)})
    sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)})` })
  await send('Page.navigate', { url: `${base}/#/projects/${pid}/play` })
  await waitFor(`document.querySelector('.verification-panel .secondary:enabled')?.innerText.includes('验证当前版本')`)
  await click('.verification-panel .secondary')
  await waitFor(`document.querySelectorAll('.verification-criterion').length === 2`)
  const edit = async (index, label, value) => evaluate(`(() => {
    const row = document.querySelectorAll('.verification-criterion')[${index}]
    const control = Array.from(row.querySelectorAll('label')).find(item => item.textContent.startsWith(${JSON.stringify(label)}))?.querySelector('input, textarea, select')
    if (!control) throw Error('Missing field: ' + ${JSON.stringify(label)})
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(control), 'value').set.call(control, ${JSON.stringify(value)})
    control.dispatchEvent(new Event(control.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })()`)
  const enabled = `document.querySelector('.modal-footer .primary')?.disabled === false`
  await edit(0, '验证方法', 'json_keys')
  await edit(0, '检查项', '关卡配置包含版本和关卡列表')
  await edit(0, '操作步骤', '核对配置表的必需键。')
  await waitFor(`!(${enabled})`)
  await edit(0, 'JSON 文件路径', 'data/levels.json')
  await edit(0, '必需的顶层键', 'levels\nversion')
  await waitFor(enabled)
  await edit(1, '验证方法', 'asset_refs_valid')
  await edit(1, '检查项', '所有关卡素材均可找到')
  await edit(1, '操作步骤', '检查清单引用的本地文件。')
  await edit(1, 'JSON 文件路径', 'data/levels.json')
  await waitFor(`!(${enabled})`)
  await edit(1, '资源字段', 'slots.*.path')
  await waitFor(enabled)
  await evaluate(`document.querySelector('.verification-criterion').scrollIntoView({block: 'start'})`)
  await sleep(300)
  await browser.screenshot(path.join(output, 'files-desktop.png'))
  console.log('PASS: JSON keys and nonempty resource selector are required')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await click('.verification-form fieldset > button', true)
  await waitFor(`document.querySelectorAll('.verification-criterion').length === 3`)
  await edit(2, '检查项', '分数增加')
  await edit(2, '操作步骤', '收集道具，分数变为一。')
  await click('.verification-criterion:last-of-type input[type=checkbox]', true)
  await waitFor(`!!document.querySelector('input[placeholder="player.score"]')`)
  await edit(2, '流程', 'progress')
  await edit(2, '状态字段', 'score')
  await edit(2, '值类型', 'number')
  await waitFor(`!(${enabled})`)
  await edit(2, '预期值', '1')
  await waitFor(enabled)
  await evaluate(`document.querySelector('.verification-assertion').scrollIntoView({block: 'center'})`)
  assert.ok(await evaluate(`Array.from(document.querySelectorAll('.verification-form, .verification-criterion')).every(item => item.scrollWidth <= item.clientWidth + 1)`))
  await browser.screenshot(path.join(output, 'predicate-mobile.png'))
  await click('.modal-footer .primary', true)
  await waitFor(`!document.querySelector('.verification-form')`)
  const response = await fetch(`${base}/api/projects/${pid}/runs`, { headers: { Authorization: 'Bearer ' + token } })
  assert.ok(response.ok)
  const [run] = await response.json()
  const [keys, refs, play] = run.acceptance.criteria
  assert.deepEqual(keys.keys, ['levels', 'version'])
  assert.equal(refs.field, 'slots.*.path')
  assert.deepEqual(play.expect, { area: 'progress', source: 'state', path: 'score', operator: 'equals', value: 1 })
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: 390px editor submitted three frozen rules, preserving numeric type; execution held offline')
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
  console.log('Evidence: ' + output)
}
