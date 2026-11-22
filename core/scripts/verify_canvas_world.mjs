// Browser acceptance for Office import and world design, using an isolated project.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'
import { createNode, emptyDoc } from '../../web/src/canvas.ts'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-world-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise((resolve) => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const port = server.address().port
    server.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port,
  token = randomUUID()
const env = {
  ...process.env,
  RUOJING_HOME: path.join(output, 'data'),
  RUOJING_AUTH_TOKEN: token,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'),
  RUOJING_CREATOR_ORIGINS: base,
  PYTHONIOENCODING: 'utf-8'
}
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(
  process.env.RUOJING_PYTHON || 'python',
  ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: 'ignore' }
)
const checks = []
let browser
async function call(method, route, body) {
  const r = await fetch(base + route, {
    method,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body)
  })
  assert.ok(r.ok, route + ' ' + r.status)
  return r.json()
}
try {
  for (let i = 0; i < 100; i++) {
    if (
      await fetch(base + '/api/health').then(
        (r) => r.ok,
        () => false
      )
    )
      break
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '港口设计验收', engine: 'web', dimension: '2d' })
  const endpoint = '/api/projects/' + project.id
  const portrait = await call('POST', endpoint + '/uploads', {
    name: '港口气氛参考.webp',
    data: (await readFile(path.join(root, 'web/public/star-spirit-night.webp'))).toString('base64')
  })
  const game = createNode('game', 0, 0, '港口调查', { summary: '探索港口并制作工具', goal: '修复灯塔' })
  const level = createNode('level', 350, 0, '港口')
  await call('PUT', endpoint + '/canvas', { doc: { ...emptyDoc(), nodes: [game, level] } })
  browser = await openBrowser({
    executable: process.env.CHROMIUM_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'),
    width: 1440,
    height: 960
  })
  const { evaluate, waitFor, send } = browser
  async function screenshot(file) {
    await evaluate(
      "Promise.all(document.querySelector('.cv-design-dialog').closest('.modal-backdrop').getAnimations({subtree:true}).filter(a=>Number.isFinite(a.effect.getComputedTiming().endTime)).map(a=>a.finished.catch(()=>{})))"
    )
    await browser.screenshot(file)
  }
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `if(location.origin===${JSON.stringify(base)}){sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)})}`
  })
  await send('Page.navigate', { url: base })
  const saved = async () => (await call('GET', endpoint + '/canvas')).doc
  const until = async (predicate) => {
    for (let i = 0; i < 120; i++) {
      const d = await saved()
      if (predicate(d)) return d
      await sleep(100)
    }
    throw Error('Expected canvas not saved: ' + (await evaluate('document.body.innerText.slice(-1800)')))
  }
  async function button(label, parent = 'document') {
    const find = `[...${parent}.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(label)} || b.getAttribute('aria-label')===${JSON.stringify(label)})`
    await waitFor(`!!(${find}) && !(${find}).disabled`, label)
    await evaluate(`(${find}).click()`)
  }
  const modal = "document.querySelector('.cv-design-dialog')"
  async function upload(file, rows) {
    await button('导入设计文档')
    const { root: dom } = await send('DOM.getDocument')
    const { nodeId } = await send('DOM.querySelector', {
      nodeId: dom.nodeId,
      selector: '.cv-design-dialog input[type=file]'
    })
    await send('DOM.setFileInputFiles', { nodeId, files: [path.join(root, 'core/scripts/fixtures', file)] })
    await waitFor(`document.querySelectorAll('.cv-import-row').length===${rows}`, file)
  }
  async function field(label, value, scope = modal) {
    const find = `[...${scope}.querySelectorAll('input,select,textarea')].find(e=>e.getAttribute('aria-label')===${JSON.stringify(label)} || e.labels?.[0]?.firstChild.textContent===${JSON.stringify(label)})`
    const tag = await evaluate(
      `(()=>{const e=(${find}); e.focus();if(e.tagName!=='SELECT')e.select();return e.tagName})()`
    )
    if (tag === 'SELECT')
      await evaluate(
        `(()=>{const e=(${find});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}))})()`
      )
    else {
      await send('Input.insertText', { text: value })
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', windowsVirtualKeyCode: 9 })
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', windowsVirtualKeyCode: 9 })
    }
  }
  const row = (i) => `document.querySelectorAll('.cv-import-row')[${i}]`
  async function reload() {
    const before = await evaluate('performance.timeOrigin')
    await send('Page.reload')
    await waitFor(`performance.timeOrigin!==${before} && !!document.querySelector('.cv-node')`)
  }
  await waitFor("!!document.querySelector('.cv-node')")
  await upload('harbor-design.docx', 3)
  assert.ok((await evaluate(`${row(0)}.textContent`)).includes('寻找航线'))
  await button('取消', modal)
  assert.equal((await saved()).nodes.length, 2)
  await upload('harbor-design.docx', 3)
  await field('身份', '领航员', row(0))
  await evaluate(`${row(2)}.querySelector('[type=checkbox]').click()`)
  await button('导入所选条目（2）', modal)
  await until((d) => d.nodes.some((n) => n.data.character?.identity === '领航员'))
  await upload('harbor-items.xlsx', 4)
  assert.ok((await evaluate(`${row(0)}.textContent`)).includes('道具表 · 第 2 行'))
  await field('售价', '9', row(0))
  await evaluate(`${row(2)}.querySelector('[type=checkbox]').click()`)
  await screenshot(path.join(output, 'office-preview.png'))
  await button('导入所选条目（3）', modal)
  let doc = await until((d) => d.nodes.length === 7)
  await reload()
  assert.equal(doc.nodes.find((n) => n.name === '石块').data.items.find((i) => i.label === '售价').value, 9)
  assert.ok(doc.nodes.some((n) => n.name === '工具耐久' && n.type === 'params' && n.data.items[0].value === 100))
  assert.ok(
    doc.nodes.some((n) => n.name === '重启灯塔' && n.data.quest.lane === 'side' && n.data.then === '点亮灯塔')
  )
  assert.ok(!doc.nodes.some((n) => n.name.startsWith('旧')))
  checks.push('Word/Excel previews, source locations, edit, skip, cancel, selective save and reload')
  const quest = doc.nodes.find((n) => n.name === '重启灯塔')
  await button('世界设计')
  await button('在地图上标注', modal)
  await field('关联任务', quest.id)
  await evaluate(
    "(()=>{const m=document.querySelector('.cv-world-map'),r=m.getBoundingClientRect();m.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:r.left+r.width*.7,clientY:r.top+r.height*.3}))})()"
  )
  await until((d) => {
    const p = d.nodes.find((n) => n.id === level.id).data.location
    return p?.quest_id === quest.id && Math.abs(p.x - 70) <= 1
  })
  await reload()
  await button('世界设计')
  await screenshot(path.join(output, 'location-map.png'))
  await button('地图标记：港口', modal)
  await waitFor(
    "document.querySelector('.modal-title')?.textContent==='剧情任务线' && document.querySelector('.cv-design-fields input')?.value==='重启灯塔'"
  )
  await button('关闭弹窗', modal)
  checks.push('saved map coordinates and opened the linked quest from its pin after reload')
  await button('世界设计')
  await button('合成配方', modal)
  await field('材料 1', '石块')
  await field('材料 1数量', '3')
  await button('添加材料', modal)
  await field('材料 2', '木材')
  await field('材料 2数量', '2')
  await field('产物名称', '工具')
  await field('产物名称数量', '1')
  await button('保存配方', modal)
  await waitFor("!!document.querySelector('.cv-design-dialog .cv-quest-game input')")
  await evaluate("document.querySelector('.cv-design-dialog .cv-quest-game input').click()")
  doc = await until((d) =>
    d.nodes.some((n) => n.data.recipe && d.edges.some((e) => e.from === n.id && e.to === game.id))
  )
  await reload()
  await button('世界设计')
  await button('合成配方', modal)
  assert.equal(await evaluate('document.querySelector(\'input[aria-label="材料 2数量"]\').value'), '2')
  await screenshot(path.join(output, 'recipe.png'))
  await button('关闭弹窗', modal)
  async function submitGame() {
    await evaluate("document.querySelector('button[aria-label=适配视图]').click()")
    await waitFor("!!document.querySelector('.cv-game')")
    if (!(await evaluate("!!document.querySelector('.cv-game-start')"))) {
      await browser.click('.cv-game .cv-node-head')
      await button('适配视图')
    }
    await waitFor("!!document.querySelector('.cv-game-start')")
    await evaluate(
      "if(!window.testFetch){window.testFetch=window.fetch;window.fetch=async(...args)=>{const r=await window.testFetch(...args);if(String(args[0]).endsWith('/runs') && args[1]?.method==='POST') window.testRun={body:JSON.parse(args[1].body),ok:r.ok};return r}};window.testRun=null;document.querySelector('.cv-game-start').click()"
    )
    await waitFor('!!window.testRun', 'game submitted')
    const r = await evaluate('window.testRun')
    assert.ok(r.ok)
    return r.body
  }
  await button('世界设计')
  await evaluate("document.querySelector('.cv-design-dialog .cv-quest-game input').click()")
  await until((d) => d.edges.some((e) => e.from === level.id && e.to === game.id))
  await button('概念图板', modal)
  await waitFor("document.querySelector('.cv-concept-preview')?.naturalWidth > 0")
  const checkTarget = async (text) =>
    evaluate(
      `[...document.querySelectorAll('.cv-design-dialog label')].find(l=>l.textContent.trim()===${JSON.stringify(text)}).querySelector('input').click()`
    )
  await checkTarget('角色 · 港口信使')
  await checkTarget('场景 · 港口')
  const hero = doc.nodes.find((n) => n.name === '港口信使')
  const linked = (d) => {
    const refs = d.nodes.filter((n) => n.type === 'image' && n.data.asset_id === portrait.id)
    return (
      refs.length === 1 &&
      [level.id, hero.id].every((id) => d.edges.some((e) => e.from === refs[0].id && e.to === id))
    )
  }
  await until(linked)
  await checkTarget('角色 · 港口信使')
  await until((d) => {
    const img = d.nodes.find((n) => n.data.asset_id === portrait.id)
    return (
      !d.edges.some((e) => e.from === img.id && e.to === hero.id) &&
      d.edges.some((e) => e.from === img.id && e.to === level.id)
    )
  })
  await checkTarget('角色 · 港口信使')
  await until(linked)
  await reload()
  await button('世界设计')
  await button('概念图板', modal)
  await waitFor(
    "document.querySelectorAll('.cv-concept-layout input:checked').length===2 && document.querySelector('.cv-concept-preview').naturalWidth>0"
  )
  await screenshot(path.join(output, 'concept-board.png'))
  await button('关闭弹窗', modal)
  await send('Emulation.setDeviceMetricsOverride', {
    width: 390,
    height: 844,
    deviceScaleFactor: 1,
    mobile: false
  })
  await button('更多')
  await button('世界设计')
  await button('概念图板', modal)
  await waitFor("document.querySelector('.cv-concept-preview')?.naturalWidth>0")
  assert.ok(
    await evaluate(
      "document.querySelector('.cv-design-dialog .modal-body').scrollWidth <= document.querySelector('.cv-design-dialog .modal-body').clientWidth + 1"
    )
  )
  await screenshot(path.join(output, 'concept-mobile.png'))
  await button('关闭弹窗', modal)
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1440,
    height: 960,
    deviceScaleFactor: 1,
    mobile: false
  })
  const boardRun = await submitGame()
  assert.ok(boardRun.prompt.includes('合成配方：3 × 石块 + 2 × 木材 → 1 × 工具'))
  checks.push('saved a 3 stone + 2 wood recipe and verified 1 tool in the actual production request')
  assert.deepEqual(
    boardRun.attachments.map((a) => a.ref),
    [portrait.id]
  )
  assert.ok(boardRun.prompt.includes('关联任务：重启灯塔') && boardRun.prompt.includes('港口气氛参考.webp → 港口'))
  checks.push(
    'one project image reused by a character and a location; independent unlink, reload and production attachment passed'
  )
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ checks, errors: browser.errors }, null, 2))
  console.log('PASS:', checks.join(' | '))
  console.log(output)
} finally {
  await browser?.close()
  child.kill()
}
