// End-to-end acceptance with a real Creator server, DSL compiler, and Edge input.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', `canvas-experience-${Date.now()}`)
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const { port } = server.address()
    server.close(() => resolve(port))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'fixture-canvas-experience-only-0123456789abcdef'
const env = {
  ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_HOSTS: '127.0.0.1', RUOJING_CREATOR_ORIGINS: base, RUOJING_CORE_URL: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8',
}
const core = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)], {
  cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
})
let log = '', browser
core.stdout.on('data', value => { log += value })
core.stderr.on('data', value => { log += value })
async function call(method, url, body) {
  const response = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}

try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* startup */ }
    if (core.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '体验曲线 · 三枚金币', engine: 'dsl', dimension: '2d' })
  const prefix = `/api/projects/${project.id}`
  const endpoint = prefix + '/canvas/experience'
  const file = prefix + '/file?path=main.rj'
  const initial = await call('GET', file)
  const content = await readFile(path.join(root, 'dsl/test-data/model-drafts/stage1-collect-three.fixed.rj'), 'utf8')
  await call('PUT', file, { content, expected_revision: initial.revision })
  await call('PUT', prefix + '/canvas', { expected_revision: null, doc: { version: 1, nodes: [
    { id: 'coins', type: 'note', name: '三枚金币', x: 80, y: 80, data: { text: '用固定的寻路策略测量首次奖励时间。' } },
  ] } })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge'), width: 1320, height: 960 })
  const { evaluate, waitFor, send } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','canvas');
    localStorage.setItem('ruojing.canvasProject',${JSON.stringify(project.id)});
    localStorage.setItem('ruojing.canvasCompact','off');` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('[data-node=coins]')`, 'canvas ready')

  const clickText = (selector, text) => evaluate(`(() => {
    const control = [...document.querySelectorAll(${JSON.stringify(selector)})].find(node => node.textContent.includes(${JSON.stringify(text)}));
    if (!control || control.disabled) throw Error('Missing or disabled control ' + ${JSON.stringify(text)});
    control.click();
  })()`)
  const field = (selector, value) => evaluate(`(() => {
    const field = document.querySelector(${JSON.stringify(selector)});
    if (!field) throw Error('Missing field ' + ${JSON.stringify(selector)});
    const proto = field.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(field, ${JSON.stringify(String(value))});
    field.dispatchEvent(new Event(field.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
  })()`)
  const openPanel = async () => {
    await clickText('.cv-project-tools button', '体验曲线')
    await waitFor(`!!document.querySelector('.cv-experience input[aria-label="目标 1 时间"]')`, 'experience editor')
  }
  const experienceButton = text => clickText('.cv-experience button', text)
  const strategy = '.cv-experience select:has(option[value="seek"])'
  const point = (n, label, value) => field(`.cv-experience input[aria-label="目标 ${n} ${label}"]`, value)
  await openPanel()
  await field(strategy, 'seek')
  const handle = await evaluate(`(() => {
    const handle = document.querySelector('.cv-experience-handle');
    const rect = handle.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  })()`)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', button: 'left', buttons: 1, clickCount: 1, ...handle })
  const dragged = { x: handle.x, y: handle.y + 10 }
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', button: 'left', buttons: 1, ...dragged })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', button: 'left', clickCount: 1, ...dragged })
  assert.ok(await evaluate(`document.querySelector('input[aria-label="目标 1 奖励下限"]').valueAsNumber < 75`), 'drag edits the target bound')
  await point(1, '时间', 0.5)
  await point(1, '奖励下限', 0)
  await point(1, '奖励上限', 0)
  await point(1, '失败结算上限', 0)
  await experienceButton('时间点')
  await point(2, '时间', 0.7)
  await point(2, '奖励上限', 100)
  await point(2, '奖励下限', 100)
  await experienceButton('时间点')
  await point(3, '时间', 3)
  await waitFor(`document.querySelector('.cv-experience').innerText.includes('本机已保留目标草稿')`, 'goal draft saved locally')
  assert.equal((await call('GET', endpoint)).goal, null)
  await browser.reload()
  await waitFor(`!!document.querySelector('[data-node=coins]')`, 'canvas after reloading a local draft')
  await openPanel()
  await waitFor(`document.querySelector('input[aria-label="目标 3 时间"]')?.valueAsNumber === 3`, 'goal draft restored after reload')
  await experienceButton('保存目标')
  await waitFor(`document.querySelector('.cv-experience').innerText.includes('已保存目标曲线')`)
  const savedGoal = (await call('GET', endpoint)).goal
  assert.equal(savedGoal.strategy, 'seek')
  assert.deepEqual(savedGoal.points.map(p => p.seconds), [0.5, 0.7, 3])
  await browser.reload()
  await waitFor(`!!document.querySelector('[data-node=coins]')`, 'canvas after reload')
  await openPanel()
  assert.equal(await evaluate(`document.querySelector('input[aria-label="目标 2 时间"]').valueAsNumber`), 0.7)

  await browser.click('.cv-experience-search > summary')
  await field('.cv-experience-search select', 'main.rj:Player.speed')
  await field('.cv-experience-triple label:nth-child(1) input', 2)
  await field('.cv-experience-triple label:nth-child(2) input', 4)
  await field('.cv-experience-triple label:nth-child(3) input', 1)
  await experienceButton('搜索并独立复验')
  await waitFor(`document.querySelector('.cv-experience-report')?.innerText.includes('候选体验验收达标')`, 'verified candidate', 30000)
  const { report } = await call('GET', endpoint)
  assert.equal(report.best_value, 2)
  assert.equal(report.baseline.status, 'missed')
  assert.equal(report.holdout.status, 'passed')
  assert.deepEqual(report.baseline.episodes.map(e => e.seed), [1, 2, 3, 4, 5, 6])
  assert.deepEqual(report.holdout.episodes.map(e => e.seed), [7, 8, 9, 10, 11, 12])
  assert.match((await call('GET', file)).content, /prop speed: float = 4/)
  await evaluate(`document.querySelector('.cv-experience').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'curves.png'))

  await send('Emulation.setDeviceMetricsOverride', { width: 860, height: 900, deviceScaleFactor: 1, mobile: false })
  assert.ok(await evaluate(`(() => {
    const panel = document.querySelector('.cv-inspector');
    const plot = document.querySelector('.cv-experience-curve svg').getBoundingClientRect();
    return panel.scrollWidth <= panel.clientWidth + 1 && plot.width > 120 && plot.height > 40;
  })()`), 'the curves and forms fit in the narrow inspector')
  await evaluate(`document.querySelector('.cv-experience-report').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'result.png'))
  await experienceButton('应用 Player.speed = 2')
  await waitFor(`document.querySelector('.cv-experience').innerText.includes('已应用到当前源码')`, 'application finished', 30000)
  const updated = await call('GET', endpoint)
  assert.equal(updated.source_revision, report.candidate_revision)
  assert.match((await call('GET', file)).content, /prop speed: float = 2/)

  const preview = await call('GET', prefix + '/preview')
  await send('Page.navigate', { url: new URL(preview.url, base).href })
  await waitFor(`window.__ruojingReady && window.__rj?.version === 1 && window.__rj.observe().time > 0`, 'built game ready')
  const opening = await evaluate(`(() => {
    const env = window.__rj.observe(), canvas = document.querySelector('#game');
    const pixel = [...canvas.getContext('2d').getImageData(canvas.width/2, canvas.height/2, 1, 1).data];
    return { score: env.score, speed: env.entities.find(e => env.players.includes(e.id)).props.speed, pixel };
  })()`)
  assert.equal(opening.score, 0)
  assert.equal(opening.speed, 2)
  assert.deepEqual(opening.pixel, [79, 140, 255, 255])
  await evaluate(`(() => {
    window.rjKeyboardEvidence = [];
    document.addEventListener('keydown', () => {
      const start = window.__rj.observe().time;
      let score = 0;
      function capture() {
        const frame = window.__rj.observe();
        if (frame.score > score) {
          score = frame.score;
          window.rjKeyboardEvidence.push({ score, seconds: frame.time - start });
        }
        if (frame.phase !== 'over') requestAnimationFrame(capture);
      }
      requestAnimationFrame(capture);
    }, { once: true });
  })()`)
  const right = { key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39, nativeVirtualKeyCode: 39 }
  await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...right })
  try { await waitFor(`window.__rj.observe().result === 'win'`, 'keyboard won the built game', 10000) }
  finally { await send('Input.dispatchKeyEvent', { type: 'keyUp', ...right }) }
  const keyboard = await evaluate('window.rjKeyboardEvidence')
  assert.deepEqual(keyboard.map(e => e.score), [1, 2, 3])
  assert.ok(keyboard[0].seconds >= 0.5 && keyboard[0].seconds <= 0.7, JSON.stringify(keyboard))
  await browser.screenshot(path.join(output, 'win.png'))
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'results.json'), JSON.stringify({ report, keyboard }, null, 2))
  console.log(`PASS: editable curve, saved target, isolated search, independent seeds, revision-pinned application, narrow inspector, native keyboard win\n${output}`)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'core.log'), log)
  console.error(output)
  throw error
} finally {
  await browser?.close()
  core.kill()
}
