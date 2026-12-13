import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = await mkdtemp(path.join(tmpdir(), 'rj-player-ui-'))
const port = await new Promise(resolve => {
  const socket = createServer()
  socket.listen(0, '127.0.0.1', () => { const port = socket.address().port; socket.close(() => resolve(port)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'fixture-plugin-player-ui-token-0123456789'
const executable = process.argv[2] || process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py', '--port', String(port), '--output', path.join(output, 'data')],
  { cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONUTF8: '1' } })
let log = ''
server.stdout.on('data', chunk => { log += chunk })
server.stderr.on('data', chunk => { log += chunk })
const browsers = []
async function browser(profile) {
  const page = await openBrowser({ executable, profile: path.join(output, profile) })
  browsers.push(page)
  return page
}
async function api(url, method = 'GET', body) {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}

// The game runs these calls in its actual opaque frame. It can report results but cannot read creator credentials.
const game = `<!doctype html><meta charset="utf-8"><title>双人计分</title><h1>双人计分</h1>
<script src="./player.js"></script><script>
addEventListener('message', async event => {
  if (event.source !== parent || event.data?.type !== 'fixture.turn') return;
  const { method, args } = event.data;
  try {
    const game = window.RuoJingPlayer;
    const operations = { me: game.me, save: game.saves.put, load: game.saves.get, score: game.scores.submit,
      board: game.scores.list, room: game.rooms.current, update: game.rooms.update };
    const result = await operations[method](...args);
    parent.postMessage({type:'fixture.result',result}, '*');
  } catch (error) { parent.postMessage({type:'fixture.result',error:error.message}, '*'); }
});
</script>`
const manifest = { name: '双人计分插件', description: '扩展验收', version: '1',
  panels: [{ key: 'score', name: '计分面板', html: '<h1>计分面板</h1><script>parent.postMessage({jsonrpc:"2.0",method:"fixture.panel",origin:self.origin},"*")</script>' }],
  project_types: [{ key: 'duo', name: '双人计分', engine: 'web', dimension: '2d',
    files: { 'index.html': game, 'player.js': await readFile(path.join(root, 'core/ruojing/player_web/player.js'), 'utf8') } }],
  mcp_servers: [{ name: '计分工具', description: '本次验收用连接', transport: 'http', url: 'http://localhost:1/mcp' }],
}
async function turn(page, method, ...args) {
  const reply = await page.evaluate(`new Promise((resolve,reject)=>{
    const frame = document.querySelector('.game iframe').contentWindow;
    function receive(event) {
      if(event.source!==frame || event.origin!=='null' || event.data?.type!=='fixture.result')return;
      clearTimeout(timer); removeEventListener('message',receive); resolve(event.data);
    }
    const timer=setTimeout(()=>{removeEventListener('message',receive);reject(Error('No game response'))},8000);
    addEventListener('message',receive); frame.postMessage(${JSON.stringify({ type: 'fixture.turn', method, args })},'*');
  })`)
  assert.equal(reply.error, undefined)
  return reply.result
}
async function register(page, name, url) {
  if (url) await page.send('Page.navigate', { url })
  await page.waitFor("!!document.querySelector('.player-center summary') && document.readyState==='complete'")
  await page.click('.player-center summary')
  await page.evaluate(`document.querySelector('[data-ui="login"] [name="name"]').value=${JSON.stringify(name)};
    document.querySelector('[name="password"]').value='acceptance-password';`)
  await page.click('[value="register"]')
  await page.waitFor(`document.querySelector('[data-ui="summary"]').textContent.includes(${JSON.stringify(name)})`)
  assert.equal((await turn(page, 'me')).name, name)
}
try {
  for (let i = 0; i < 120; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const studio = await browser('studio')
  await studio.send('Page.addScriptToEvaluateOnNewDocument', { source:
    `if(window===top && location.pathname==='/' && location.origin===${JSON.stringify(base)}){
      sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
      if(!localStorage.getItem('ruojing.view'))localStorage.setItem('ruojing.view','extensions');
    }` })
  await studio.send('Page.navigate', { url: base })
  await studio.waitFor("!!document.querySelector('.ecosystem-nav [aria-current]')")
  await studio.evaluate("[...document.querySelectorAll('.ecosystem-nav button')].find(button => button.textContent === '我的扩展').click()")
  await studio.waitFor("!!document.querySelector('.store-heading input[type=file]')")
  await studio.evaluate(`(() => {const input=document.querySelector('.store-heading input[type=file]');const data=new DataTransfer();
    data.items.add(new File([${JSON.stringify(JSON.stringify(manifest))}],'plugin.json',{type:'application/json'}));
    input.files=data.files;input.dispatchEvent(new Event('change',{bubbles:true}));})()`)
  await studio.waitFor("document.querySelector('.modal-body')?.innerText.includes('计分工具')")
  await studio.evaluate("Promise.all(document.querySelector('.modal').getAnimations().map(animation => animation.finished))")
  await studio.click('.modal-footer .primary')
  await studio.waitFor("!!document.querySelector('.plugin-panels button')")
  await studio.evaluate("window.addEventListener('message', e=>{if(e.source===document.querySelector('.plugin-panel-frame')?.contentWindow && e.origin==='null' && e.data?.method==='fixture.panel')window.panelOrigin=e.data.origin})")
  await studio.click('.plugin-panels button')
  await studio.waitFor("window.panelOrigin==='null'", 'sandboxed plugin panel')
  await studio.click('.modal-header button[aria-label="关闭弹窗"]')
  await studio.send('Page.navigate', { url: base + '/#/projects' })
  await studio.waitFor("!!document.querySelector('.projects-header')")
  await studio.evaluate("[...document.querySelectorAll('.projects-header button')].find(b=>b.textContent.trim()==='新建项目').click()")
  await studio.waitFor("!![...document.querySelectorAll('.modal select option')].find(o=>o.textContent.includes('双人计分'))")
  await studio.evaluate("Promise.all(document.querySelector('.modal').getAnimations().map(animation => animation.finished))")
  await studio.evaluate(`(() => {
    const option=[...document.querySelectorAll('.modal select option')].find(o=>o.textContent.includes('双人计分'));
    option.parentElement.value=option.value;option.parentElement.dispatchEvent(new Event('change',{bubbles:true}));
    const name=document.querySelector('.modal input[maxlength="80"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(name,'双人计分验收');
    name.dispatchEvent(new Event('input',{bubbles:true}));
  })()`)
  await studio.click('.modal-footer .primary')
  await studio.waitFor("document.querySelector('.project-heading h1')?.textContent==='双人计分验收'")
  const project = (await api('/api/projects')).find(p => p.name === '双人计分验收')
  assert.equal(project.plugin_type.name, '双人计分')
  console.log('PASS 插件导入预览、隔离面板和按类型创建游戏')
  const revision = (await api('/api/projects/' + project.id + '/publication')).current_revision
  const post = await api('/api/community/posts', 'POST', { title: '双人计分', description: '验收', project_id: project.id })
  const release = await api('/api/community/posts/' + post.id + '/releases', 'POST', { expected_revision: revision, scope: 'full', public_content_confirmed: true })

  await studio.send('Page.navigate', { url: base + '/#/community' })
  await studio.waitFor("document.querySelector('.page-head a[href]')?.textContent.includes('浏览公开作品')")
  const directory = await studio.evaluate("document.querySelector('.page-head a').href")
  assert.equal(new URL(directory).pathname, '/community/play')
  const alice = await browser('alice'), bob = await browser('bob')
  await alice.send('Page.navigate', { url: directory })
  await alice.waitFor("document.querySelector('.card h2')?.textContent === '双人计分'")
  await alice.evaluate("(() => {const field = document.querySelector('#search'); field.value = '没有这个作品'; field.dispatchEvent(new Event('input'))})()")
  await alice.waitFor("!document.querySelector('#empty').hidden && document.querySelector('.card').hidden")
  await alice.click('#reset')
  await alice.click('.card')
  await alice.waitFor("!!document.querySelector('.player-center') && !!document.querySelector('a[href=\"/community/play/\"]')")
  console.log('PASS 匿名访客从公开目录筛选并打开已发布游戏')
  await register(alice, '玩家甲')
  await register(bob, '玩家乙', release.share_url)
  assert.equal((await turn(alice, 'save', 'main', { level: 3 }, 0)).revision, 1)
  assert.deepEqual(await turn(bob, 'load', 'main'), { revision: 0, data: null })
  await turn(alice, 'score', 20)
  await turn(bob, 'score', 30)
  assert.deepEqual(await turn(alice, 'board'), [{ name: '玩家乙', score: 30 }, { name: '玩家甲', score: 20 }])
  await alice.click('[value="create"]')
  await alice.waitFor("document.querySelector('[data-ui=room]').textContent.includes('1/4')")
  const first = await turn(alice, 'room')
  await bob.evaluate("document.querySelector('[name=code]').value=" + JSON.stringify(first.code))
  await bob.click('[value="join"]')
  await bob.waitFor("document.querySelector('[data-ui=room]').textContent.includes('2/4')")
  const joined = await turn(alice, 'room')
  await turn(bob, 'update', joined.code, { turn: 2 }, joined.revision)
  assert.deepEqual((await turn(alice, 'room')).data, { turn: 2 })
  await alice.send('Page.reload')
  await alice.waitFor("document.querySelector('[data-ui=summary]')?.textContent.includes('玩家甲') && document.readyState==='complete'")
  assert.deepEqual((await turn(alice, 'load', 'main')).data, { level: 3 })
  for (const page of browsers) assert.deepEqual(page.errors, [])
  console.log('PASS 两个独立 Edge 玩家会话从发布游戏读写存档、分数与房间状态，刷新后恢复登录和进度')
} finally {
  await Promise.allSettled(browsers.map(b => b.close()))
  server.kill()
}
