// Production UI + isolated queued runs. Speech uses an explicit browser test double;
// this does not record a microphone, contact a recognition provider, or call a model.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'composer-controls-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => { const port = listener.address().port; listener.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'composer-controls-isolated-test-token-0123456789'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser
server.stdout.on('data', data => { log += data.toString() })
server.stderr.on('data', data => { log += data.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let count = 0; count < 100; count++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER, profile: path.join(output, 'browser'), width: 1440, height: 1050 })
  const { send, evaluate, click, waitFor } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.__speechStarts = 0; window.__speechAborts = 0;
    window.SpeechRecognition = class IsolatedSpeechFixture {
      start() { window.__speech = this; window.__speechStarts++; queueMicrotask(() => this.onstart?.()); }
      stop() { queueMicrotask(() => this.onend?.()); }
      abort() { window.__speechAborts++; }
    };
    window.__speechFixture = window.SpeechRecognition;
  ` })
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)}); localStorage.setItem('ruojing.view', 'home'); localStorage.setItem('ruojing.homeEngine', 'web')`)
  await browser.reload()
  await waitFor('!!document.querySelector("textarea[aria-label=游戏创意]")')
  const mic = '.hero-composer .voice-input-button'
  const permission = '.hero-composer button[aria-label^="执行权限："]'
  const openPermission = async () => {
    await waitFor(`document.querySelector(${JSON.stringify(permission)})?.disabled === false`)
    await evaluate(`document.querySelector(${JSON.stringify(permission)}).click()`)
    await waitFor(`!!document.querySelector('[role=menuitemradio]:first-child')`)
  }
  await waitFor(`document.querySelector(${JSON.stringify(permission)})?.disabled === false`, 'creation composer ready')
  assert.equal(await evaluate('window.__speechStarts'), 0)
  await openPermission()
  assert.equal(await evaluate(`document.querySelector('[role=menuitemradio]:last-child').disabled`), false)
  await click('[role=menuitemradio]:last-child')
  await waitFor('!!document.querySelector(".permission-risk-modal")')
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(permission)})?.getAttribute('aria-label').includes('自动审批')`), true)
  assert.equal(await evaluate('document.querySelector(".permission-risk-modal .modal-footer .primary").disabled'), true)
  await evaluate(`document.querySelector('.permission-risk-ack input').click()`)
  assert.equal(await evaluate('document.querySelector(".permission-risk-modal .modal-footer .primary").disabled'), false)
  await evaluate(`document.querySelector('.permission-risk-modal .modal-footer .primary').click()`)
  await waitFor(`document.querySelector(${JSON.stringify(permission)})?.getAttribute('aria-label').includes('完全访问')`)
  await browser.reload()
  await waitFor(`document.querySelector(${JSON.stringify(permission)})?.getAttribute('aria-label').includes('自动审批')`)
  await openPermission()
  await click('[role=menuitemradio]:first-child')
  await waitFor(`document.querySelector(${JSON.stringify(permission)})?.getAttribute('aria-label').includes('每次询问')`)
  await browser.reload()
  await waitFor(`document.querySelector(${JSON.stringify(permission)})?.getAttribute('aria-label').includes('每次询问')`)
  await openPermission()
  await browser.screenshot(path.join(output, 'permissions-desktop.png'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape' })
  assert.equal(await evaluate(`document.activeElement.getAttribute('aria-label')`), '执行权限：每次询问')
  mark('完全访问须勾选风险确认，权限选择刷新后保留，菜单可键盘关闭')

  const fill = async (selector, value) => evaluate(`(() => {
    const input = document.querySelector(${JSON.stringify(selector)});
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value').set.call(input, ${JSON.stringify(value)});
    input.dispatchEvent(new Event('input', { bubbles: true }));
  })()`)
  const result = async values => evaluate(`window.__speech.onresult?.({ resultIndex: 0, results: ${JSON.stringify(values.map(([transcript, isFinal]) => ({ 0: { transcript }, isFinal })))} })`)
  const input = '#home-idea'
  const key = async key => {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key })
  }
  const connections = []
  for (const description of ['主画板', '备份画板']) {
    connections.push(await json('/api/extensions/mcp', 'POST', { name: '画板', description, enabled: true, url: 'http://127.0.0.1:1/mcp' }))
  }
  await evaluate(`(() => {
    const real = fetch.bind(window);
    window.__connectionTests = 0;
    window.fetch = (input, init) => {
      const url = new URL(input instanceof Request ? input.url : input, location.href);
      if (url.pathname.endsWith('/test') && url.pathname.includes('/extensions/mcp/')) {
        window.__connectionTests++;
        return Promise.resolve(Response.json({ tools: [{ name: 'inspect_layers' }] }));
      }
      return real(input, init);
    };
  })()`)
  await click(input)
  await fill(input, '＠comp')
  await waitFor(`document.querySelectorAll('.computer-options [role=option]').length === 4`)
  await key('ArrowDown')
  await key('Tab')
  await waitFor(`document.querySelector('${input}').value === '@Computer use Blender: '`)
  assert.equal(await evaluate('document.querySelector("button[aria-label=发送应用任务]").disabled'), true)
  await fill(input, '@Computer use [画板] 检查图层')
  await waitFor(`document.querySelector('.computer-feedback')?.textContent.includes('匹配到 2 个')`)
  assert.equal(await evaluate('document.querySelector("button[aria-label=发送应用任务]").disabled'), true)
  await click('.computer-target button:first-child')
  await waitFor(`document.querySelectorAll('.computer-options [role=option]').length === 4`)
  await click('.computer-options [role=option][title*="主画板"]')
  await waitFor(`document.querySelector('${input}').value === '@Computer use [mcp:${connections[0].id}] 检查图层'`)
  await waitFor(`!document.querySelector('button[aria-label=发送应用任务]').disabled`)
  assert.equal(await evaluate('window.__connectionTests'), 0)
  await click('.computer-feedback .text-button')
  await waitFor(`document.querySelector('.computer-check')?.textContent.includes('inspect_layers')`)
  assert.equal(await evaluate('window.__connectionTests'), 1)
  await browser.screenshot(path.join(output, 'computer-use.png'))
  await click('.computer-target button:last-child')
  await waitFor(`document.querySelector('${input}').value === '检查图层' && !document.querySelector('.computer-target')`)
  mark('首页 @ 键盘补全、同名连接消歧、手动检测、退出后保留正文')
  await fill(input, '做一个')
  await click(mic)
  await waitFor('document.querySelector(".hero-composer .voice-input-button").getAttribute("aria-pressed") === "true"')
  assert.equal(await evaluate('document.querySelector("button[aria-label=开始制作]").disabled'), true)
  await result([['猫咪游戏', false]])
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(input)}).value`), '做一个')
  await waitFor('document.querySelector(".voice-input-feedback").textContent.includes("猫咪游戏")')
  await result([['猫咪游戏', true]])
  await result([['猫咪游戏', true]])
  await waitFor(`document.querySelector(${JSON.stringify(input)}).value === '做一个猫咪游戏'`)
  await fill(input, '做一个猫咪游戏，保留手动编辑。')
  await result([['猫咪游戏', true], ['增加三关。', true]])
  await waitFor(`document.querySelector(${JSON.stringify(input)}).value === '做一个猫咪游戏，保留手动编辑。增加三关。'`)
  await browser.screenshot(path.join(output, 'voice-desktop.png'))
  await click(mic)
  await waitFor('document.querySelector(".hero-composer .voice-input-button").getAttribute("aria-pressed") === "false"')
  assert.equal(await evaluate('document.querySelector("button[aria-label=开始制作]").disabled'), false)
  assert.equal((await json('/api/projects')).length, 1)
  mark('语音中间结果不写草稿、最终文字不重复，保留手动编辑，停止后手动发送')

  await click(mic)
  await evaluate(`window.__speech.onerror?.({ error: 'not-allowed' })`)
  await waitFor('document.querySelector(".voice-input-feedback").textContent.includes("麦克风权限")')
  assert.match(await evaluate(`document.querySelector(${JSON.stringify(input)}).value`), /保留手动编辑/)
  await evaluate('window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined')
  await click(mic)
  await waitFor('document.querySelector(".voice-input-feedback").textContent.includes("系统听写")')
  await evaluate('window.SpeechRecognition = window.__speechFixture')
  mark('拒绝麦克风权限与不支持的环境有提示，原草稿保留')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await click(permission)
  const box = await evaluate(`(() => { const r = document.querySelector('[role=menu][aria-label=执行权限]').getBoundingClientRect(); return { left:r.left, right:r.right }; })()`)
  assert.ok(box.left >= 0 && box.right <= 390)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'permissions-mobile.png'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape' })
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1050, deviceScaleFactor: 1, mobile: false })
  mark('窄屏权限菜单不越界，页面没有横向溢出')

  await click('button[aria-label=开始制作]')
  await waitFor('!!document.querySelector(".steering-composer")')
  const project = (await json('/api/projects')).find(item => item.name.includes('猫咪'))
  assert.ok(project)
  const runs = await json(`/api/projects/${project.id}/runs`)
  assert.equal(runs[0].permission_mode, 'ask')
  await click('.steering-composer button[aria-label^="执行权限："]')
  assert.equal(await evaluate(`Array.from(document.querySelectorAll('[role=menuitemradio]')).every(item => item.disabled)`), true)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape' })
  await click('.steering-composer .voice-input-button')
  await result([['配色改为深蓝色。', true]])
  await click('.steering-composer .voice-input-button')
  await waitFor('!document.querySelector("button[aria-label=发送补充要求]").disabled')
  await click('button[aria-label=发送补充要求]')
  await waitFor('document.querySelector(".steering-composer").textContent.includes("补充要求已保存")')
  assert.ok((await json(`/api/runs/${runs[0].id}`)).steering.some(item => item.text === '配色改为深蓝色。'))
  mark('首页权限传入真实运行，运行中权限固定，语音补充可提交')

  await json(`/api/runs/${runs[0].id}/cancel`, 'POST')
  await waitFor('!!document.querySelector("textarea[aria-label=给智能体的需求]")')
  const chat = '.revise-composer textarea[aria-label=给智能体的需求]'
  await click(chat)
  await fill(chat, '保留草稿')
  await waitFor(`document.querySelector('.request-composer .send-button')?.disabled === false`, 'chat ready for editing')
  await click('.request-tools [aria-label=制作设置]')
  await waitFor(`document.querySelector('.request-settings')?.getAnimations().length === 0`)
  await click('.request-settings [title=创作阶段]')
  await click('.creation-select-panel [role=menuitemradio]:first-child')
  await click('.request-settings .modal-footer .primary')
  await click('.request-tools [aria-label=本轮验证卡]')
  await waitFor(`document.querySelector('.request-brief .primary')?.disabled === true`)
  const question = '玩家是否愿意重玩新关卡？'
  await fill('.request-brief [aria-label=本轮要验证的问题]', question)
  await fill('.request-brief [aria-label="必要功能 1"]', '重复挑战')
  await fill('.request-brief [aria-label=支持继续的信号]', '再次开始挑战')
  await fill('.request-brief [aria-label=需要调整的信号]', '中途退出')
  await waitFor(`document.querySelector('.request-brief .primary')?.disabled === false && !document.querySelector('.request-brief').getAnimations().length`)
  await click('.request-brief .primary')
  await waitFor(`!!document.querySelector('.request-brief-chip')`)
  await click('.request-brief-chip')
  await fill('.request-brief [aria-label=本轮要验证的问题]', '未保存修改')
  await key('Escape')
  await waitFor(`!document.querySelector('.request-brief') && !!document.querySelector('${chat}')`)
  assert.equal(await evaluate(`document.querySelector('.request-brief-chip span').textContent`), question)
  assert.equal(await evaluate(`document.querySelector('${chat}').value`), '保留草稿')
  assert.equal((await json(`/api/projects/${project.id}/runs`)).length, runs.length)
  mark('制作设置和验证卡独立编辑，Esc 保留原卡和正文，添加验证卡不自动发送')
  await click(chat)
  await fill(chat, '@Computer use [主画')
  await waitFor(`document.querySelectorAll('.computer-options [role=option]').length === 1`)
  await key('Escape')
  await waitFor(`!!document.querySelector('${chat}') && !document.querySelector('.computer-options')`)
  assert.equal(await evaluate('document.querySelector("button[aria-label=发送给智能体]").disabled'), true)
  await fill(chat, '需求：查看图层')
  await click('.revise-composer .plus-trigger')
  await waitFor(`!!document.querySelector('[data-plus-sub="computer-use"]')`)
  await evaluate(`document.querySelector('[data-plus-sub="computer-use"]').dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))`)
  await waitFor(`!!document.querySelector('.plus-flyout input')`)
  await click('[data-plus-sub="computer-use"]')
  await waitFor(`document.activeElement.matches('.plus-flyout input') && document.querySelectorAll('.plus-flyout [role=menuitemradio]').length === 4`)
  await click('.plus-flyout [role=menuitemradio]')
  await waitFor(`document.querySelector('${chat}').value === '@Computer use -- 需求：查看图层'`)
  await click('.computer-target button:last-child')
  await waitFor(`document.querySelector('${chat}').value === '需求：查看图层'`)
  await fill(chat, '')
  mark('项目对话支持筛选应用、Esc 取消及从加号菜单切换为自动选择')
  await click('.revise-composer button[aria-label^="创作模式："]')
  await click('[role=menuitemradio]')
  await waitFor('!!document.querySelector("textarea[aria-label=给智能体的需求]")')
  await click('.revise-composer button[aria-label^="智能体运行时："]')
  await click('[role=menuitemradio]:nth-child(2)')
  assert.match(await evaluate('document.querySelector(".revise-composer button[aria-label^=智能体运行时]").getAttribute("aria-label")'), /Codex CLI/)
  await click('.revise-composer button[aria-label^="执行权限："]')
  await click('[role=menuitemradio]:nth-child(2)')
  await click('.revise-composer .voice-input-button')
  await result([['增加一个新关卡。', true]])
  await click('.revise-composer .voice-input-button')
  await waitFor('!document.querySelector("button[aria-label=发送给智能体]").disabled')
  await evaluate(`(() => {
    const real = fetch.bind(window);
    window.__requestedRuntime = null;
    window.fetch = async (input, init) => {
      const url = new URL(input instanceof Request ? input.url : input, location.href);
      if (init?.method === 'POST' && url.pathname.endsWith('/runs')) {
        const body = JSON.parse(init.body);
        window.__requestedRuntime = body.runtime;
        body.runtime = 'native';
        return real(input, { ...init, body: JSON.stringify(body) });
      }
      return real(input, init);
    };
  })()`)
  await waitFor('!document.querySelector("button[aria-label=发送给智能体]").disabled')
  await click('button[aria-label=发送给智能体]')
  await waitFor('!!document.querySelector(".steering-composer")')
  assert.equal(await evaluate('window.__requestedRuntime'), 'codex')
  const next = (await json(`/api/projects/${project.id}/runs`)).find(item => item.id !== runs[0].id)
  assert.equal(next.permission_mode, 'auto')
  assert.equal(next.runtime, 'native')
  assert.equal(next.prompt, '增加一个新关卡。')
  assert.equal(next.creation_stage, 'prototype')
  assert.equal(next.validation_brief.question, question)
  await click('.round-input-mode button:last-child')
  await waitFor(`!!document.querySelector('textarea[aria-label=下一轮需求]')`)
  await fill('textarea[aria-label=下一轮需求]', `@Computer use [mcp:${connections[0].id}] 查看当前图层`)
  await waitFor(`document.querySelector('button[aria-label=提交下一轮需求]')?.disabled === false`)
  await click('button[aria-label=提交下一轮需求]')
  await waitFor(`document.querySelector('.queued-followups')?.textContent.includes('查看当前图层')`)
  const queued = (await json(`/api/projects/${project.id}/runs`)).find(item => item.queue_after_run_id === next.id)
  assert.equal(queued.prompt, '查看当前图层')
  assert.equal(queued.computer_use, 'computer')
  assert.equal(queued.computer_use_app, '画板')
  assert.deepEqual(Object.keys(queued.computer_use_scope.mcps), [connections[0].id])
  assert.equal(queued.permission_mode, 'auto')
  mark('排到下一轮保留指定应用、权限和正文，不改变当前运行')
  await waitFor(`document.querySelector('.steering-composer .voice-input-button')?.disabled === false`, 'steering composer ready')
  await click('.steering-composer .voice-input-button')
  await waitFor(`document.querySelector('.steering-composer .voice-input-button')?.getAttribute('aria-pressed') === 'true'`, 'steering speech started')
  const aborted = await evaluate('window.__speechAborts')
  await evaluate(`window.dispatchEvent(new Event('pagehide'))`)
  await waitFor(`window.__speechAborts > ${aborted}`)
  assert.equal(await evaluate('window.__speech.onresult === null'), true)
  mark('项目输入框支持权限与语音；离开页面时释放识别并移除回调')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: true, checks,
    limitation: 'Synthetic speech recognizer and MCP connection test response. Queued runs do not call a model or an external application.' }, null, 2))
  console.log('Evidence: ' + output)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: false, checks, error: String(error) }, null, 2))
  console.error('Evidence: ' + output)
  throw error
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
