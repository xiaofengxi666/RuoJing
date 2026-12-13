// Run against an isolated Core and the production UI. The fixture holds AI tasks for inspection.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const out = path.join(root, '.validation', 'play-annotation-' + Date.now())
await mkdir(out, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const port = socket.address().port
    socket.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomUUID()
const python = process.env.RUOJING_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const server = spawn(python, ['-B', 'scripts/serve_iteration_acceptance.py', '--output', path.join(out, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: path.join(out, 'data'),
    RUOJING_WEB_DIST: path.join(root, 'web', 'dist'), PYTHONIOENCODING: 'utf-8' },
})
const headers = { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }
const request = (url, method = 'GET', body) => fetch(base + url, { method, headers, body: JSON.stringify(body) })
async function api(...args) {
  const response = await request(...args)
  assert.ok(response.ok, args[0] + ' ' + await response.clone().text())
  return response.json()
}
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
try {
  for (let i = 0; i < 120; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* waiting for Core */ }
    if (server.exitCode !== null || i === 119) throw Error(log || 'Core failed to start')
    await sleep(150)
  }
  const { project_id: pid } = JSON.parse(await readFile(path.join(out, 'data/manifest.json'), 'utf8'))
  const endpoint = '/api/projects/' + pid
  // A DOM scene, a live WebGL canvas, and a player action with a visible result.
  const file = await api(endpoint + '/file?path=index.html')
  const entry = file.content.replace('</body>', '<canvas id="gl-test" width="48" height="48" style="position:fixed;left:2px;top:2px;width:48px;height:48px"></canvas>' +
    '<script>const gl=document.querySelector("#gl-test").getContext("webgl");gl.clearColor(0,1,0,1);gl.clear(gl.COLOR_BUFFER_BIT);' +
    'document.querySelector("[data-action=start]").addEventListener("click",()=>{gl.clearColor(1,0,0,1);gl.clear(gl.COLOR_BUFFER_BIT)});</script></body>')
  await api(endpoint + '/file?path=index.html', 'PUT', { expected_revision: file.revision, content: entry })
  const revision = (await api(endpoint + '/iterations')).current_revision
  const chat = await api(endpoint + '/conversations', 'POST', {})
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(out, 'edge'), height: 920 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  async function navigate(view, projectId) {
    const route = view === 'project' ? '#/projects/' + projectId + '/play' : '#/canvas/' + projectId
    await evaluate('sessionStorage.setItem(' + JSON.stringify('ruojing.session:' + base) + ',' + JSON.stringify(token) + ');' +
      'history.replaceState(null,"",' + JSON.stringify(route) + ')')
    await browser.reload()
    if (view !== 'project') {
      await waitFor('!!document.querySelector(".cv-side-tabs [role=tab]")')
      await evaluate('[...document.querySelectorAll(".cv-side-tabs [role=tab]")].find(b=>b.textContent.includes("预览台")).click()')
      await waitFor('!!document.querySelector(".cv-stage-entry")')
      if (view === 'stage') {
        await click('.cv-stage-entry')
        await waitFor('!!document.querySelector(".st-frame")')
      } else {
        await waitFor('!!document.querySelector(".cv-preview-frame")')
      }
    } else {
      await waitFor('!!document.querySelector(".project-page .play-frame")')
    }
    await waitFor('!!document.querySelector("button[aria-label=标注修改]:enabled")')
  }
  async function capture() {
    await click('button[aria-label="标注修改"]')
    await waitFor('document.querySelector(".annotation-image img")?.naturalWidth > 0 || !!document.querySelector(".annotation-error")')
    assert.equal(await evaluate('document.querySelector(".annotation-error")?.textContent ?? ""'), '')
    await settleEditor()
  }
  async function settleEditor() {
    await evaluate(`Promise.allSettled(document.querySelector('.play-annotation').parentElement.getAnimations({subtree:true})
      .filter(animation => animation.effect.getTiming().iterations !== Infinity).map(animation => animation.finished)).then(() => true)`)
  }
  async function screenshot(name) {
    await settleEditor()
    await browser.screenshot(path.join(out, name))
  }
  async function historyShortcut(redo) {
    const key = { key: redo ? 'Z' : 'z', code: 'KeyZ', modifiers: redo ? 10 : 2 }
    await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
  }
  async function stroke(x1, y1, x2 = x1, y2 = y1) {
    const rect = await evaluate('document.querySelector(".annotation-image canvas").getBoundingClientRect().toJSON()')
    const point = (x, y) => ({ x: rect.x + rect.width * x, y: rect.y + rect.height * y, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', buttons: 1, ...point(x1, y1) })
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', buttons: 1, ...point(x2, y2) })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point(x2, y2) })
  }
  async function checkLayout() {
    const layout = await evaluate(`(() => {
      const editor = document.querySelector('.play-annotation')
      const viewport = editor.getBoundingClientRect()
      const controls = [...editor.querySelectorAll('.annotation-tools button, .modal-footer button, .annotation-comment, .annotation-note, .annotation-image')]
      const clipped = controls.filter(el => {
        const rect = el.getBoundingClientRect()
        return rect.width && (rect.left < -1 || rect.right > innerWidth + 1 || rect.top < -1 || rect.bottom > innerHeight + 1)
      }).map(el => el.getAttribute('aria-label') || el.className)
      const image = editor.querySelector('.annotation-image img')
      const canvas = editor.querySelector('.annotation-image canvas').getBoundingClientRect()
      return {clipped, width:canvas.width, height:canvas.height, ratio: image.naturalWidth / image.naturalHeight,
        fullScreen: Math.abs(viewport.width - innerWidth) <= 1 && Math.abs(viewport.height - innerHeight) <= 1}
    })()`)
    assert.deepEqual(layout.clipped, [])
    assert.ok(layout.fullScreen, JSON.stringify(layout))
    assert.ok(Math.abs(layout.width / layout.height - layout.ratio) < .01, JSON.stringify(layout))
    return layout
  }
  async function gameClock() {
    const url = await evaluate('document.querySelector(".st-frame").src')
    const { frameTree } = await send('Page.getFrameTree')
    const child = frameTree.childFrames.find(({ frame }) => frame.url === url)
    assert.ok(child, 'DSL game frame is loaded')
    const world = await send('Page.createIsolatedWorld', { frameId: child.frame.id, worldName: 'annotation-clock-test' })
    const document = (await send('Runtime.evaluate', { contextId: world.executionContextId, expression: 'document' })).result
    const { node } = await send('DOM.describeNode', { objectId: document.objectId })
    const { object } = await send('DOM.resolveNode', { backendNodeId: node.backendNodeId })
    return async () => {
      const result = await send('Runtime.callFunctionOn', { objectId: object.objectId,
        functionDeclaration: 'function(){return this.defaultView.__ruojingInspect().time}', returnByValue: true })
      assert.equal(result.exceptionDetails, undefined)
      return result.result.value
    }
  }
  await navigate('project', pid)
  // Operate inside the actual isolated game rather than opening a second copy.
  const { frameTree } = await send('Page.getFrameTree')
  const game = frameTree.childFrames.find(({ frame }) => frame.url.includes('__ruojing_edit=1')).frame
  const { executionContextId } = await send('Page.createIsolatedWorld', { frameId: game.id, worldName: 'annotation-test' })
  const step = await send('Runtime.evaluate', { contextId: executionContextId, awaitPromise: true, expression: `(async () => {
    if (document.readyState !== 'complete') await new Promise(resolve => window.addEventListener('load', resolve, { once: true }))
    document.querySelector('[data-action=start]').click()
  })()` })
  assert.equal(step.exceptionDetails, undefined)
  await capture()
  const pixel = await evaluate('(() => { const i=document.querySelector(".annotation-image img"), c=document.createElement("canvas");' +
    'c.width=i.naturalWidth;c.height=i.naturalHeight;const ctx=c.getContext("2d");ctx.drawImage(i,0,0);' +
    'return Array.from(ctx.getImageData(8,8,1,1).data); })()')
  assert.deepEqual(pixel, [255, 0, 0, 255], 'current WebGL content after starting the game')
  assert.ok((await checkLayout()).height > 650)
  await screenshot('empty.png')
  await click('.annotation-tools button[aria-label="方框"]')
  await stroke(.22, .28, .41, .47)
  await click('button[aria-label="撤销标注"]')
  await waitFor('document.querySelector("button[aria-label=撤销标注]").disabled')
  await click('button[aria-label="重做标注"]')
  assert.equal(await evaluate('document.querySelector(".play-annotation .modal-footer .primary").disabled'), true)
  await click('.annotation-list button')
  await send('Input.insertText', { text: '给飞船加一条蓝色尾迹。' })
  await click('button[aria-label="完成批注"]')
  assert.equal(await evaluate('document.querySelector(".play-annotation .modal-footer .primary").disabled'), false)
  await click('.annotation-tools button[aria-label="椭圆"]')
  await click('.annotation-palette button[aria-label="琥珀黄"]')
  await stroke(.77, .76, .56, .6)
  await send('Input.insertText', { text: '星星在靠近时闪烁。' })
  await click('.annotation-list button:first-child')
  assert.equal(await evaluate('document.querySelector(".annotation-comment input").value'), '给飞船加一条蓝色尾迹。')
  await click('button[aria-label="删除标记"]')
  assert.equal(await evaluate('document.querySelector(".annotation-meta b").textContent'), '1')
  assert.equal(await evaluate('document.querySelector(".annotation-text").textContent'), '星星在靠近时闪烁。')
  await historyShortcut(false)
  assert.equal(await evaluate('document.querySelectorAll(".annotation-list button").length'), 2)
  await historyShortcut(true)
  assert.equal(await evaluate('document.querySelectorAll(".annotation-list button").length'), 1)
  await click('button[aria-label="撤销标注"]')
  assert.equal(await evaluate('document.querySelectorAll(".annotation-list button").length'), 2)
  await click('.annotation-note textarea')
  await send('Input.insertText', { text: '保留当前关卡布局。' })
  await click('button[aria-label="查看原图"]')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".annotation-image canvas")).opacity'), '0')
  await click('button[aria-label="显示标注"]')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".annotation-image canvas")).opacity'), '1')
  await click('button[aria-label="收起标注列表"]')
  assert.equal(await evaluate('document.querySelector(".annotation-inspector").getClientRects().length'), 0)
  await screenshot('focus.png')
  await click('button[aria-label="展开标注列表"]')
  assert.equal(await evaluate('document.querySelector(".annotation-note textarea").value'), '保留当前关卡布局。')
  await stroke(.54, .58)
  assert.equal(await evaluate('document.querySelector(".annotation-comment input")?.value'), '星星在靠近时闪烁。')
  assert.deepEqual(await evaluate('[...document.querySelectorAll(".annotation-meta b")].map(el => el.style.backgroundColor)'), ['rgb(255, 105, 124)', 'rgb(255, 205, 89)'])
  await checkLayout()
  await screenshot('desktop.png')
  await click('.play-annotation .modal-footer .primary')
  await waitFor('!document.querySelector(".play-annotation") || !!document.querySelector(".annotation-error")')
  assert.equal(await evaluate('document.querySelector(".annotation-error")?.textContent ?? ""'), '')
  const [run] = await api(endpoint + '/runs')
  assert.equal(run.conversation_id, chat.active_id)
  assert.equal(run.attachments.length, 2)
  assert.match(run.prompt, /整体要求：保留当前关卡布局。/)
  assert.match(run.prompt, /标记 1.*22\.\d%，28\.\d%.*41\.\d%，47\.\d%.*批注：给飞船加一条蓝色尾迹。/)
  assert.match(run.prompt, /标记 2.*56\.\d%，60\.\d%.*77\.\d%，76\.\d%.*批注：星星在靠近时闪烁。/)
  assert.doesNotMatch(run.prompt, /标记 3/)
  assert.ok(run.prompt.includes(revision))
  for (const item of run.attachments) {
    const response = await request(item.url)
    assert.ok(response.ok)
    await writeFile(path.join(out, item.name), Buffer.from(await response.arrayBuffer()))
  }
  assert.notEqual(run.attachments[0].ref, run.attachments[1].ref)
  await api('/api/runs/' + run.id + '/cancel', 'POST')
  const old = await api(endpoint + '/file?path=index.html')
  await api(endpoint + '/file?path=index.html', 'PUT', { content: old.content + '\n<!-- revised -->', expected_revision: old.revision })
  assert.equal((await request(endpoint + '/runs', 'POST', { mode: 'expert', role: 'web_engineer', prompt: run.prompt,
    expected_game_revision: revision, attachments: run.attachments.map(({ kind, ref }) => ({ kind, ref })) })).status, 409)
  assert.equal((await api(endpoint + '/runs')).length, 1)
  console.log('WebGL screenshot, individual comments, deletion, undo/redo, attachments, active chat and stale revision passed')

  await navigate('sidebar', pid)
  await evaluate('window.previewBeforeEdit = document.querySelector(".cv-preview-frame"); true')
  await capture()
  assert.match(await evaluate('document.querySelector(".annotation-status").textContent'), /画面已定格/)
  await stroke(.1, .2, .3, .4)
  await send('Input.insertText', { text: '仅作草稿' })
  await click('.play-annotation .modal-footer .secondary')
  assert.equal(await evaluate('window.previewBeforeEdit === document.querySelector(".cv-preview-frame")'), true)
  assert.equal((await api(endpoint + '/runs')).length, 1)
  console.log('Canvas sidebar annotation closes without replacing the game or submitting a draft')

  const example = await api('/api/examples/fog-tide/remix', 'POST')
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 920, deviceScaleFactor: 1, mobile: false })
  await navigate('project', example.id)
  await capture()
  await screenshot('example-empty.png')
  await click('.annotation-note textarea')
  await send('Input.insertText', { text: '保留现有构图和配色，只调整动效与交互提示。' })
  await click('.annotation-tools button[aria-label="方框"]')
  await stroke(.05, .635, .291, .751)
  await send('Input.insertText', { text: '给开始按钮加呼吸动效。' })
  await click('.annotation-palette button[aria-label="湖蓝"]')
  await stroke(.796, .015, .951, .14)
  await send('Input.insertText', { text: '悬停时提示声音开关状态。' })
  await click('.annotation-tools button[aria-label="椭圆"]')
  await click('.annotation-palette button[aria-label="琥珀黄"]')
  await stroke(.635, .19, .748, .32)
  await send('Input.insertText', { text: '让巨像的眼睛缓慢亮起。' })
  assert.equal(await evaluate('document.querySelectorAll(".annotation-thumbnail img").length'), 3)
  await checkLayout()
  await screenshot('example.png')
  await click('.play-annotation .modal-footer .secondary')

  const dsl = await api('/api/projects', 'POST', { name: '实体标注验收', engine: 'dsl', dimension: '2d' })
  const build = await api('/api/projects/' + dsl.id + '/build', 'POST', { action: 'export', target: 'web' })
  assert.ok(build.ok, build.log)
  await navigate('stage', dsl.id)
  await capture()
  assert.match(await evaluate('document.querySelector(".annotation-status").textContent'), /游戏已暂停/)
  const time = await gameClock()
  const frozen = await time()
  assert.equal(typeof frozen, 'number')
  const hasPlayer = await evaluate('(() => { const i=document.querySelector(".annotation-image img"), c=document.createElement("canvas");' +
    'c.width=i.naturalWidth;c.height=i.naturalHeight;const ctx=c.getContext("2d");ctx.drawImage(i,0,0);' +
    'const d=ctx.getImageData(0,0,c.width,c.height).data;for(let j=0;j<d.length;j+=4) if(d[j+2]>170 && d[j]<140 && d[j+1]>70 && d[j+1]<200) return true;return false;})()')
  assert.ok(hasPlayer, 'captured DSL scene includes the blue player')
  await click('.annotation-tools button[aria-label="批注"]')
  await stroke(.5, .5)
  await waitFor('document.querySelector(".annotation-entities")?.textContent.includes("Player")')
  assert.equal(await time(), frozen, 'simulation stays frozen while marking')
  await click('.play-annotation .modal-footer .secondary')
  await waitFor('!document.querySelector(".play-annotation") && !!document.querySelector(".st-frame")')
  await sleep(200)
  assert.ok(await time() > frozen, 'same DSL instance resumes its simulation clock')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await navigate('project', dsl.id)
  await capture()
  assert.match(await evaluate('document.querySelector(".annotation-status").textContent'), /游戏已暂停/)
  await click('.annotation-tools button[aria-label="批注"]')
  const mobileInk = await evaluate('document.querySelector(".annotation-image canvas").getBoundingClientRect().toJSON()')
  await send('Emulation.setTouchEmulationEnabled', { enabled: true })
  await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: mobileInk.x + mobileInk.width / 2, y: mobileInk.y + mobileInk.height / 2 }] })
  await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await waitFor('document.querySelector(".annotation-entities")?.textContent.includes("Player")')
  await click('.annotation-comment input', true)
  await send('Input.insertText', { text: '角色收集星星时亮一下。' })
  assert.equal(await evaluate('document.querySelector(".play-annotation .modal-footer .primary").disabled'), false)
  assert.equal(await evaluate('document.querySelector(".annotation-note textarea").value'), '')
  const bubble = await evaluate('document.querySelector(".annotation-comment").getBoundingClientRect().toJSON()')
  assert.ok(bubble.left >= 0 && bubble.right <= 390 && bubble.top >= await evaluate('document.querySelector(".annotation-image canvas").getBoundingClientRect().bottom'))
  const sizes = await evaluate('({page:document.documentElement.scrollWidth, screen:innerWidth, note:document.querySelector(".annotation-note").getBoundingClientRect().right})')
  assert.ok(sizes.note <= sizes.screen + 1 && sizes.page <= sizes.screen + 1, JSON.stringify(sizes))
  assert.ok((await checkLayout()).height > 420)
  await screenshot('mobile.png')
  for (const [width, height] of [[320, 640], [844, 390], [768, 1024]]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: true })
    await checkLayout()
    await screenshot(`mobile-${width}.png`)
  }
  assert.deepEqual(browser.errors, [])
  assert.doesNotMatch(log, /Exception in ASGI application|UI fixture must never call a model/)
  console.log('DSL stage pause, entity picking, return to play and mobile layout passed')
  console.log(out)
} finally {
  if (browser) await browser.close()
  server.kill()
}
