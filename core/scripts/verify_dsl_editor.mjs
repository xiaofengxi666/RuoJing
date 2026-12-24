// DSL 编辑器浏览器验收：真实 Edge + CDP + 隔离数据目录。
// 覆盖：Monaco 懒加载、实时诊断 marker（带 RJD 码）、格式化按钮、Ctrl+S 保存到磁盘、
// 脏编辑器草稿可在刷新后恢复，重新加载文件时可取消或确认丢弃。
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', `dsl-editor-${Date.now()}`)
const data = path.join(output, 'data')
await mkdir(data, { recursive: true })
await writeFile(path.join(data, 'settings.json'), JSON.stringify({ llm: { base_url: 'http://127.0.0.1:1/v1', api_key: 'isolated-synthetic-key', model: 'isolated-acceptance-model' } }))
const port = await new Promise(resolve => {
  const server = createServer(); server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'isolated-dsl-editor-token-0123456789'
const env = { ...process.env, RUOJING_HOME: data, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), RUOJING_DEVELOPMENT_FIXTURE: 'isolated-synthetic', PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_development_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
let passed = false
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const api = async (route, method = 'GET', body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* startup */ }
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  assert.ok(ready, '验收服务未启动: ' + log)

  const created = await api('/api/projects', 'POST', { name: 'DSL 编辑器验收', engine: 'dsl', dimension: '2d' })
  const pid = created.id
  await writeFile(path.join(data, 'projects', pid, 'game', 'types.rj.ts'), 'export const coins: number = 7\n', { flag: 'wx' })
  mark('创建 DSL 工程')

  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge'), width: 1440, height: 1100 })
  const { evaluate, waitFor, click, send } = browser
  const press = async text => {
    const expression = "[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===" + JSON.stringify(text) + "&&!b.disabled)"
    await waitFor('!!(' + expression + ')', text)
    await evaluate("document.querySelector('[data-click-target]')?.removeAttribute('data-click-target');(" + expression + ").dataset.clickTarget='1'")
    await click('[data-click-target]')
  }
  const confirmPress = async (text, accept) => {
    await press(text)
    await browser.confirm(accept)
  }
  const insertText = async text => { await send('Input.insertText', { text }) }
  const toEnd = async () => {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'End', code: 'End', modifiers: 2, windowsVirtualKeyCode: 35 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'End', code: 'End', modifiers: 0, windowsVirtualKeyCode: 35 })
  }
  const editorText = () => evaluate("document.body.innerText")

  await send('Page.addScriptToEvaluateOnNewDocument', { source: "sessionStorage.setItem('ruojing.session:'+location.origin," + JSON.stringify(token) + ");localStorage.setItem('ruojing.lastProject'," + JSON.stringify(pid) + ");localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','workspace')" })
  await send('Page.navigate', { url: base })
  // 打开 main.rj：文件树行 title 为 "main.rj <size>"
  await waitFor("[...document.querySelectorAll('.tree-row')].some(r=>r.title.startsWith('main.rj'))", 'file tree')
  const editorResources = () => evaluate(`performance.getEntriesByType('resource')
    .map(entry => new URL(entry.name).pathname)
    .filter(path => ['/assets/monaco-', '/assets/editor.api-', '/assets/editor.worker-'].some(prefix => path.startsWith(prefix)))`)
  assert.deepEqual(await editorResources(), [], 'Monaco should not load with the file tree')
  await evaluate("document.querySelector('[data-tree-click]')?.removeAttribute('data-tree-click');[...document.querySelectorAll('.tree-row')].find(r=>r.title.startsWith('main.rj')).dataset.treeClick='1'")
  await click('[data-tree-click]')
  await waitFor("!!document.querySelector('.monaco-editor')", 'monaco mounted')
  const loaded = await editorResources()
  for (const prefix of ['monaco-model-', 'monaco-platform-', 'editor.api-']) {
    assert(loaded.some(path => path.startsWith('/assets/' + prefix) && path.endsWith('.js')), 'Missing ' + prefix)
  }
  mark('Monaco 为 .rj 懒加载挂载')

  // 格式化：插入乱排版的合法声明，点「格式化」后规范化
  await click('.monaco-editor .view-lines')
  await toEnd()
  await insertText('\nstate   extra:int=0')
  await sleep(200)
  await press('格式化')
  const formatted = "/state\\s+extra:\\s+int\\s+=\\s+0/.test(document.body.innerText)"
  await waitFor(formatted, 'formatted')
  mark('格式化按钮规范化 DSL 源')

  // 格式化后键盘焦点回到编辑器，可直接用 Ctrl+Z 恢复原文。
  await waitFor(`!!document.activeElement?.closest('.monaco-editor')`, 'editor focus after formatting')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'z', code: 'KeyZ', modifiers: 2, windowsVirtualKeyCode: 90 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'z', code: 'KeyZ', modifiers: 0, windowsVirtualKeyCode: 90 })
  await waitFor("/extra:int=0/.test(document.body.innerText)", 'undo restores pre-format text')
  mark('Ctrl+Z 撤销格式化恢复原文')
  await press('格式化')
  await waitFor(formatted, 're-formatted')

  // 实时诊断：写错语句后出现带 RJD 码的 marker
  await waitFor("!!document.activeElement?.closest('.monaco-editor')", 'editor ready for typing')
  await toEnd()
  await insertText('\nentity {')
  await waitFor("document.querySelectorAll('.squiggly-error').length>0", 'error marker', 8000)
  await waitFor("Array.isArray(window.__rjMarkers) && window.__rjMarkers.some(m=>String(m.message).includes('RJD'))", 'RJD marker message', 8000)
  mark('错误输入产生带 RJD 码的诊断 marker')
  // Ctrl+S 保存：Monaco 内命令直接写盘
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 's', code: 'KeyS', modifiers: 2, windowsVirtualKeyCode: 83 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 's', code: 'KeyS', modifiers: 0, windowsVirtualKeyCode: 83 })
  await waitFor("document.querySelector('.file-editor-head small')?.textContent === '已保存'", 'file saved')
  const saved = await api('/api/projects/' + pid + '/file?path=main.rj')
  assert.ok(saved.content.includes('state extra: int = 0'), '磁盘内容应包含格式化后的声明')
  assert.ok(saved.content.includes('entity {'), '磁盘内容应包含未保存校验的错误行')
  mark('Ctrl+S 保存到磁盘')

  // 脏编辑器拒绝丢弃时保留草稿，刷新页面后仍可继续编辑。
  await evaluate("document.querySelector('.monaco-editor [role=textbox]').focus()")
  await toEnd()
  await insertText('x')
  await waitFor(`document.querySelector('.file-editor-head')?.innerText.includes('未保存到工程')`)
  await waitFor("/entity\\s+\\{x/.test(document.body.innerText)", 'edited draft text before refresh')
  await confirmPress('重新加载', false)
  await waitFor("document.body.innerText.includes('本机保留草稿，保存后写入工程。')", 'draft persisted to browser storage')
  await browser.reload()
  await waitFor("[...document.querySelectorAll('.tree-row')].some(r=>r.title.startsWith('main.rj'))", 'file tree after refresh')
  await evaluate("[...document.querySelectorAll('.tree-row')].find(r=>r.title.startsWith('main.rj')).click()")
  await waitFor(`document.querySelector('.file-editor-head')?.innerText.includes('未保存到工程')`, 'draft restored after refresh')
  await waitFor("!!document.querySelector('.monaco-editor [role=textbox]')", 'editor ready after refresh')
  await evaluate("document.querySelector('.monaco-editor [role=textbox]').focus()")
  await toEnd()
  await waitFor("/entity\\s+\\{x/.test(document.body.innerText)", 'restored draft text')
  mark('刷新后恢复未提交的 DSL 草稿')

  await confirmPress('重新加载', true)
  await waitFor("!!document.querySelector('.monaco-editor') && !document.querySelector('.file-editor-head').innerText.includes('未保存')", 'reloaded')
  mark('重新加载经应用内确认后回退到磁盘内容')

  await browser.screenshot(path.join(output, 'dsl-editor.png'))
  mark('截图 dsl-editor.png')
  const hasTypeScript = "performance.getEntriesByType('resource').some(e => new URL(e.name).pathname.startsWith('/assets/typescript-'))"
  assert.equal(await evaluate(hasTypeScript), false, 'TypeScript should not load for a plain .rj file')
  await evaluate("[...document.querySelectorAll('.tree-row')].find(r=>r.title.startsWith('types.rj.ts')).click()")
  await waitFor(hasTypeScript, 'TypeScript tokenizer loaded for .rj.ts')
  await waitFor(`(() => {
    const row = [...document.querySelectorAll('.monaco-editor .view-line')].find(el => el.textContent.includes('coins'))
    const tokens = row?.querySelectorAll('span[class*="mtk"]') ?? []
    return new Set([...tokens].map(s => getComputedStyle(s).color)).size > 1
  })()`, 'TypeScript syntax highlighting')
  mark('.rj.ts 按需加载 TypeScript 并显示语法高亮')
  passed = true
} finally {
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: passed, checks, log: log.slice(-2000) }, null, 2))
  console.log('report: ' + path.join(output, 'report.json'))
  try { await browser?.close() } catch { /* closed */ }
  child.kill()
}
