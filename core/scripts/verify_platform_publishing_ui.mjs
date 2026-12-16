import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'platform-publishing-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const availablePort = listener.address().port
    listener.close(() => resolve(availablePort))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'platform-publishing-isolated-ui-fixture-0123456789'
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
let browser
server.stdout.on('data', data => { log += data.toString() })
server.stderr.on('data', data => { log += data.toString() })

const request = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  assert.ok(response.ok, await response.clone().text())
  return response
}

try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try {
      if ((await fetch(base + '/api/health')).ok) {
        ready = true
        break
      }
    } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  assert.ok(ready, `Acceptance server did not start\n${log}`)

  browser = await openBrowser({
    executable: process.argv[2] || process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'),
    width: 1440,
    height: 1000,
  })
  const { send, evaluate, waitFor, click } = browser
  const project = await (await request('/api/projects', 'POST', {
    name: '平台发布验收', engine: 'android', dimension: '2d',
  })).json()
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify(`ruojing.session:${base}`)},${JSON.stringify(token)})`)
  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)})`)
  await send('Page.reload')
  await waitFor('document.querySelector(".project-header h1")?.textContent.includes("平台发布验收")')

  const clickText = async text => {
    await click('.conversation-bar .project-more')
    await waitFor('!!document.querySelector(".chat-project-menu:popover-open")')
    await evaluate(`(() => { const button=[...document.querySelectorAll('button')].find(el=>el.textContent.trim()===${JSON.stringify(text)}&&el.getClientRects().length); if(!button)throw Error('Missing button'); button.setAttribute('data-verify-click','true') })()`)
    await click('[data-verify-click="true"]')
  }

  await clickText('发布到平台')
  assert.equal(await evaluate('document.querySelectorAll("[data-publish-platform]").length'), 5)
  await sleep(350)
  await browser.screenshot(path.join(output, 'platform-choices-desktop.png'))

  const platforms = [
    ['steam', 'Steam 发布 Skill', 'BuildID 不代表构建已上线'],
    ['taptap', 'TapTap 发布 Skill', 'taptap-cli'],
    ['wechat-mini-game', '微信小游戏', '不要调用上传或发布 CLI 命令'],
    ['douyin-mini-game', '抖音小游戏', '官方抖音小游戏导出目标'],
    ['kuaishou-mini-game', '快手小游戏', '官方快手小游戏导出目标'],
  ]
  for (const [index, [id, expected, detail]] of platforms.entries()) {
    if (index > 0) await clickText('发布到平台')
    await click(`[data-publish-platform="${id}"]`)
    await waitFor(`document.querySelector("textarea[aria-label=给专家团的需求]")?.value.includes(${JSON.stringify(expected)})`)
    assert.equal(await evaluate(`document.querySelector("textarea[aria-label=给专家团的需求]")?.value.includes(${JSON.stringify(detail)})`), true)
    assert.equal(await evaluate('document.querySelector(".publish-platform-options")'), null)
    assert.equal(await evaluate('!!document.querySelector(".run-card")'), false)
    if (id === 'steam') {
      await sleep(350)
      await browser.screenshot(path.join(output, 'steam-release-request-in-composer.png'))
    }
  }
  await browser.screenshot(path.join(output, 'release-request-in-composer.png'))
  console.log('PASS: five platform choices populate their release request without submitting it')
  console.log(`Evidence: ${output}`)
} finally {
  await browser?.close().catch(() => {})
  server.kill()
}
