// Real production UI and IndexedDB, isolated storage, no model or payment requests.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { access, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let index = 2; index < process.argv.length; index++) {
  const name = process.argv[index]
  if (!['--output', '--port', '--browser', '--python'].includes(name) || !process.argv[index + 1]) throw Error('Usage: node verify_delivery_drafts.mjs --browser <Chromium executable> [--python <Python>] [--output <directory>] [--port <port>]')
  args.set(name, process.argv[++index])
}
const output = path.resolve(args.get('--output') || path.join(root, '.validation', 'delivery-drafts-' + Date.now()))
await mkdir(output, { recursive: true })
const checks = [], screenshots = []
let browser, server, serverLog = '', launchError, failure
const mark = (name, device) => { checks.push({ name, device, passed: true }); console.log('PASS: ' + device + ': ' + name) }

try {
  const executable = args.get('--browser') || process.env.RUOJING_BROWSER
  assert.ok(executable, 'A real Chromium executable is required: set RUOJING_BROWSER or pass --browser. This check cannot be skipped.')
  await access(executable)
  await access(path.join(root, 'web', 'dist', 'index.html'))
  const port = args.has('--port') ? Number(args.get('--port')) : await new Promise((resolve, reject) => {
    const listener = createServer()
    listener.on('error', reject)
    listener.listen(0, '127.0.0.1', () => { const value = listener.address().port; listener.close(() => resolve(value)) })
  })
  assert.ok(Number.isInteger(port) && port > 0 && port < 65536, 'Invalid local test port')
  const base = `http://127.0.0.1:${port}`
  const token = 'delivery-drafts-isolated-fixture-0123456789abcdef'
  let python = args.get('--python') || process.env.RUOJING_PYTHON
  if (!python) {
    const bundled = path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
    try { await access(bundled); python = bundled } catch { python = 'python' }
  }
  server = spawn(python, ['-B', 'scripts/serve_delivery_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port)], {
    cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost', RUOJING_CREATOR_ORIGINS: base,
      RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  })
  server.on('error', error => { launchError = error })
  server.stdout.on('data', chunk => { serverLog += chunk.toString() })
  server.stderr.on('data', chunk => { serverLog += chunk.toString() })
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { ready = (await fetch(base + '/api/health', { signal: AbortSignal.timeout(1000) })).ok } catch { /* starting */ }
    if (ready) break
    if (launchError) throw launchError
    if (server.exitCode !== null) throw Error('Fixture service exited: ' + serverLog)
    await sleep(150)
  }
  assert.ok(ready, 'Fixture service did not become ready: ' + serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data', 'manifest.json'), 'utf8'))
  assert.ok(manifest.project_id, 'Fixture manifest must identify the playable grid project')
  const api = async endpoint => {
    const response = await fetch(base + endpoint, { headers: { Authorization: 'Bearer ' + token }, signal: AbortSignal.timeout(10000) })
    assert.ok(response.ok, await response.clone().text())
    return response.json()
  }
  const projectPath = '/api/projects/' + encodeURIComponent(manifest.project_id)
  const chat = await api(projectPath + '/conversations')
  const chatKey = JSON.stringify([base, manifest.project_id, 'chat', chat.active_id])
  const composer = '.revise-composer textarea[aria-label="给智能体的需求"], .revise-composer textarea[aria-label="给专家团的需求"]'
  // Read actual structured-cloned records; this helper never seeds or modifies a draft.
  const readDraftExpression = key => `(async()=>{const db=await new Promise((resolve,reject)=>{const request=indexedDB.open('ruojing.drafts.v1',1);request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error)});try{return await new Promise((resolve,reject)=>{const tx=db.transaction('drafts','readonly'),request=tx.objectStore('drafts').get(${JSON.stringify(key)});request.onsuccess=()=>resolve(request.result?.value??null);request.onerror=()=>reject(request.error)})}finally{db.close()}})()`

  for (const device of [{ name: 'desktop', width: 1440, height: 1080, mobile: false }, { name: 'mobile', width: 390, height: 844, mobile: true }]) {
    browser = await openBrowser({ executable, profile: path.join(output, 'browser-' + device.name), width: device.width, height: device.height })
    const { send, evaluate, waitFor } = browser
    await send('Emulation.setDeviceMetricsOverride', { width: device.width, height: device.height, deviceScaleFactor: 1, mobile: device.mobile })
    const click = selector => browser.click(selector, device.mobile)
    const fill = (selector, value) => evaluate(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});if(!el)throw Error('Missing draft input');Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));})()`)
    const screenshot = async name => {
      const filename = `${device.name}-${name}.png`
      await browser.screenshot(path.join(output, filename)); screenshots.push(filename)
    }
    const readyChat = () => waitFor(`!!document.querySelector(${JSON.stringify(composer)}) && !document.querySelector(${JSON.stringify(composer)}).disabled`)
    const readyPlaytest = () => waitFor('!!document.querySelector(".play-frame")?.src && !!document.querySelector(".iteration-panel fieldset") && !document.querySelector(".iteration-panel fieldset").disabled')
    const assertViewport = async () => assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), true, device.name + ' page must fit the viewport')
    const marker = `保留已有规则，核对${device.name}切页后的未发送需求`
    const fileName = `draft-reference-${device.name}.txt`, fileBody = `真实 File 草稿：${device.name}，不上传服务器。`

    await send('Page.navigate', { url: base })
    await waitFor('document.readyState === "complete"')
    await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.lastProject',${JSON.stringify(manifest.project_id)});localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.composerPermission','full')`)
    // Wait for a new document so the outgoing form cannot satisfy the readiness checks.
    await browser.reload(); await readyChat()
    assert.match(await evaluate('document.querySelector(".revise-composer button[title=执行权限]").getAttribute("aria-label")'), /自动审批/)
    await fill(composer, marker)
    await evaluate(`(()=>{const transfer=new DataTransfer();transfer.items.add(new File([${JSON.stringify(fileBody)}],${JSON.stringify(fileName)},{type:'text/plain',lastModified:123456}));const input=document.querySelector('.revise-composer input[type=file]');if(!input)throw Error('Missing file picker');input.files=transfer.files;input.dispatchEvent(new Event('change',{bubbles:true}));})()`)
    await waitFor(`document.querySelector('.composer-attachments')?.textContent.includes(${JSON.stringify(fileName)})`)
    await waitFor(`${readDraftExpression(chatKey)}.then(value=>value?.prompt===${JSON.stringify(marker)} && value.attachments?.length===1 && value.attachments[0].file instanceof File)`, 'chat File draft reached IndexedDB')
    await click('.chat-play'); await readyPlaytest()
    await click('#project-tab-team'); await readyChat()
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(composer)}).value`), marker)
    assert.ok(await evaluate(`document.querySelector('.composer-attachments')?.textContent.includes(${JSON.stringify(fileName)})`))
    mark('chat text and selected File survive switching to play and back', device.name)

    await browser.reload(); await readyChat()
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(composer)}).value`), marker)
    assert.ok(await evaluate(`document.querySelector('.composer-attachments')?.textContent.includes(${JSON.stringify(fileName)})`))
    const restoredFile = await evaluate(`${readDraftExpression(chatKey)}.then(async value=>{const file=value.attachments[0].file;return {isFile:file instanceof File,name:file.name,body:await file.text(),lastModified:file.lastModified}})`)
    assert.deepEqual(restoredFile, { isFile: true, name: fileName, body: fileBody, lastModified: 123456 })
    await evaluate(`document.querySelector(${JSON.stringify(composer)}).scrollIntoView({block:'center'})`)
    await assertViewport(); await screenshot('chat-restored')
    mark('chat refresh restores the original File bytes and keeps full access unconfirmed', device.name)

    await click('.chat-play'); await readyPlaytest()
    const fields = { reviewer: '草稿验收记录员-' + device.name, observations: device.name + '：触屏操作后先记录观察，尚未提交。',
      highlights: '希望保留操作反馈', reason: '需要先核对当前版本', next_change: '验证按钮位置' }
    for (const [name, value] of Object.entries(fields)) await fill(`.iteration-panel [name=${name}]`, value)
    await click('.iteration-panel [name=confirmed]')
    const revision = (await api(projectPath + '/iterations')).current_revision
    const playKey = JSON.stringify([base, manifest.project_id, 'playtest', revision])
    await waitFor(`${readDraftExpression(playKey)}.then(value=>value?.observations===${JSON.stringify(fields.observations)} && !('confirmed' in value))`, 'playtest body persisted without confirmation')
    await click('.iteration-panel > summary')
    await waitFor('!!document.querySelector(".playtest-expand")')
    await click('.playtest-expand'); await readyPlaytest()
    assert.equal(await evaluate('document.querySelector(".iteration-panel [name=observations]").value'), fields.observations)
    assert.equal(await evaluate('document.querySelector(".iteration-panel [name=confirmed]").checked'), false)
    mark('collapsing playtest notes retains the observation and requires confirmation again', device.name)

    await click('.iteration-panel [name=confirmed]')
    await browser.reload(); await readyPlaytest()
    for (const [name, value] of Object.entries(fields)) assert.equal(await evaluate(`document.querySelector('.iteration-panel [name=${name}]').value`), value)
    assert.equal(await evaluate('document.querySelector(".iteration-panel [name=confirmed]").checked'), false)
    assert.equal((await api(projectPath + '/iterations')).items.length, 0, 'Restoring a draft must not submit feedback')
    await evaluate('document.querySelector(".iteration-panel").scrollIntoView({block:"center"})')
    await assertViewport(); await screenshot('playtest-restored')
    mark('playtest refresh restores all note fields without submitting or restoring confirmation', device.name)
    assert.deepEqual(browser.errors, [], device.name + ' runtime exceptions')
    assert.deepEqual(browser.consoleErrors, [], device.name + ' console errors')
    await browser.close(); browser = undefined
  }
  assert.equal((await api(projectPath + '/runs')).length, 0, 'Draft interactions must not start a run')
} catch (error) {
  failure = error instanceof Error ? error.stack || error.message : String(error)
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
} finally {
  if (browser) await browser.close().catch(() => {})
  if (server && server.exitCode === null && server.signalCode === null) {
    if (process.platform === 'win32') {
      const killer = spawn('taskkill', ['/PID', String(server.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
      const code = await new Promise((resolve, reject) => { killer.once('error', reject); killer.once('exit', resolve) })
      assert.ok(code === 0 || server.exitCode !== null || server.signalCode !== null, 'Could not stop isolated fixture tree')
    } else server.kill()
  }
  await writeFile(path.join(output, 'server.log'), serverLog)
  await writeFile(path.join(output, 'drafts-report.json'), JSON.stringify({ passed: !failure, checks, screenshots, error: failure ?? null,
    scope: 'Production UI, real IndexedDB and File persistence at desktop and 390px; isolated grid fixture, no model execution, no feedback submission or fun-quality claim.' }, null, 2))
  console.log('OUTPUT: ' + output)
  if (failure) { console.error(failure); process.exitCode = 1 }
}
