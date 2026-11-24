// Edge acceptance for community metadata, immutable release publishing, and public play links.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'community-release-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const value = listener.address().port
    listener.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'community-release-isolated-ui-fixture-0123456789'
const server = spawn(process.env.RUOJING_PYTHON || 'python', [
  '-B', 'scripts/serve_iteration_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port),
], {
  cwd: path.join(root, 'core'),
  windowsHide: true,
  stdio: ['ignore', 'pipe', 'pipe'],
  env: {
    ...process.env,
    RUOJING_AUTH_TOKEN: token,
    RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_CREATOR_ORIGINS: base,
    RUOJING_WEB_DIST: path.join(root, 'web/dist'),
    PYTHONIOENCODING: 'utf-8',
    PYTHONDONTWRITEBYTECODE: '1',
  },
})
let log = ''
server.stdout.on('data', data => { log += data.toString() })
server.stderr.on('data', data => { log += data.toString() })
let browser

const call = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, {
    method,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  assert.ok(response.ok, `${method} ${url}: ${await response.clone().text()}`)
  return response
}
const json = async (...args) => (await call(...args)).json()
const clickText = async (text, selector = 'button') => {
  await browser.evaluate(`(() => {
    const button=[...document.querySelectorAll(${JSON.stringify(selector)})].find(item=>item.textContent.trim()===${JSON.stringify(text)}&&item.getClientRects().length);
    if(!button)throw Error('Missing button: '+${JSON.stringify(text)});
    document.querySelector('[data-verify-click]')?.removeAttribute('data-verify-click');
    button.setAttribute('data-verify-click','true');
  })()`)
  await browser.click('[data-verify-click]')
}

try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try {
      ready = (await fetch(base + '/api/health')).ok
      if (ready) break
    } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  assert.ok(ready, log || 'Isolated service did not start')

  const project = await json('/api/examples/neon-breakout/remix', 'POST')
  const publication = await json(`/api/projects/${project.id}/publication`)
  assert.equal(publication.trial, true)

  browser = await openBrowser({
    executable: process.argv[2] || process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'),
    width: 1440,
    height: 1000,
  })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.view','community')`,
  })
  await send('Page.navigate', { url: base })
  await waitFor("document.querySelector('.page-head h1')?.textContent==='社区'")
  await waitFor("!!document.querySelector('.page-head button.primary:not(:disabled)')")

  await click('.page-head button.primary')
  await waitFor("!!document.querySelector('.community-publish-form')")
  await waitFor(`[...document.querySelector('.community-publish-form select').options].some(option=>option.value===${JSON.stringify(project.id)})`)
  await evaluate(`(() => { const select=document.querySelector('.community-publish-form select'); const setter=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set; setter.call(select,${JSON.stringify(project.id)}); select.dispatchEvent(new Event('change',{bubbles:true})); })()`)
  await waitFor("!!document.querySelector('.community-release-settings .cover-none input')")
  await evaluate(`(() => {
    const fields=document.querySelectorAll('.community-publish-form input[type=text],.community-publish-form textarea');
    const set=(element,value,prototype)=>{Object.getOwnPropertyDescriptor(prototype,'value').set.call(element,value);element.dispatchEvent(new Event('input',{bubbles:true}))};
    set(fields[0],'社区浏览器验收',HTMLInputElement.prototype);
    set(fields[1],'用于验证实际分享入口的试玩版本',HTMLTextAreaElement.prototype);
    set(fields[2],'街机,验收',HTMLInputElement.prototype);
    const checkbox=document.querySelector('.publish-confirm input'); checkbox.click();
  })()`)
  assert.equal(await evaluate("document.querySelector('.community-release-settings select')?.value"), 'trial')
  assert.equal(await evaluate("document.querySelector('.publish-confirm input').checked"), true)
  await click('.modal-actions button.primary')
  await waitFor("!![...document.querySelectorAll('.post-title')].find(button=>button.textContent.includes('社区浏览器验收'))")
  console.log('PASS: 发布弹窗创建作品并发布试玩版本')

  await click('.post-title')
  await waitFor("!!document.querySelector('.community-share-link')")
  assert.match(await evaluate("document.querySelector('.community-release-history summary').textContent"), /1/)
  const shareUrl = await evaluate("document.querySelector('.community-share-link').getAttribute('href')")
  assert.ok(shareUrl.startsWith(base + '/community/play/'))

  const sourcePath = `/api/projects/${project.id}/file?path=trial%2Fsrc%2Fconfig.js`
  const source = await json(sourcePath)
  await json(sourcePath, 'PUT', {
    content: source.content + '\n// browser acceptance second version\n',
    expected_revision: source.revision,
  })
  await clickText('发布新版本', '.detail-manage-actions button')
  await waitFor("!!document.querySelector('.community-publish-form')")
  await waitFor("!!document.querySelector('.community-release-settings .cover-none input')")
  await evaluate("document.querySelector('.publish-confirm input').click()")
  await waitFor("document.querySelector('.publish-confirm input').checked")
  const releaseButton = await evaluate(`(() => {
    const button=document.querySelector('.modal-actions button.primary');
    return { disabled: button.disabled, text: button.textContent.trim() };
  })()`)
  assert.equal(releaseButton.disabled, false, JSON.stringify(releaseButton))
  await evaluate("document.querySelector('.modal-actions button.primary').click()")
  await waitFor("!document.querySelector('.community-publish-form')", 'release submission response', 15000)
  await click('.post-title')
  await waitFor("!!document.querySelector('.community-release-history summary')")
  await waitFor("document.querySelector('.community-release-history summary')?.textContent.includes('2')",
    'second release saved', 15000)
  console.log('PASS: 第二版发布后作品详情显示两个不可变版本')

  const publicPage = await fetch(shareUrl)
  assert.equal(publicPage.status, 200)
  assert.ok(publicPage.url.endsWith('/index.html'))
  assert.match(await publicPage.text(), /社区浏览器验收/)
  const publicGame = await fetch(new URL('./play/index.html', publicPage.url))
  assert.equal(publicGame.status, 200)
  assert.match(await publicGame.text(), /打砖块|砖块|neon/i)
  const publicGameCsp = publicGame.headers.get('content-security-policy')
  assert.match(publicGameCsp, /^sandbox allow-scripts allow-pointer-lock;/)
  console.log('PASS: 无授权请求打开分享页和完整试玩资源')

  await send('Page.navigate', { url: shareUrl })
  await waitFor("document.querySelector('.game iframe')?.src.includes('/community/play/') && document.querySelector('.game iframe')?.src.endsWith('/play/index.html')",
    'public game iframe URL')
  await waitFor("document.readyState==='complete'", 'public release page loaded')
  await sleep(1000)
  const resources = await evaluate("performance.getEntriesByType('resource').map(item=>item.name)")
  const iframeSrc = await evaluate("document.querySelector('.game iframe')?.src")
  const frameBox = await evaluate(`(() => {
    const frame=document.querySelector('.game iframe');
    const rect=frame.getBoundingClientRect();
    return { width: rect.width, height: rect.height };
  })()`)
  await browser.screenshot(path.join(output, 'community-release-public.png'))
  assert.ok(resources.includes(iframeSrc), 'Edge did not request the game iframe URL')
  assert.ok(frameBox.width > 0 && frameBox.height > 0, 'game iframe must be visible')
  assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors))
  console.log('PASS: Edge headless loaded the public game iframe with no page errors')
} catch (error) {
  console.error(log)
  throw error
} finally {
  await browser?.close()
  server.kill()
  await new Promise(resolve => {
    if (server.exitCode !== null) resolve()
    else server.once('exit', resolve)
  })
}
