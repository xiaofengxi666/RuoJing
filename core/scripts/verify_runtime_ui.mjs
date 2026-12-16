// Real production UI with isolated, clearly labelled synthetic records and no model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'runtime-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'runtime-synthetic-ui-fixture-only-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_runtime_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET') => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { await json('/api/health'); ready = true; break } catch { await sleep(100) }
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  const firstPage = await json('/api/projects/' + manifest.project_id + '/runs/page')
  assert.equal(firstPage.items.length, 30)
  assert.ok(!firstPage.items.some(run => run.id === manifest.waiting_id))
  assert.ok((await json('/api/projects/' + manifest.project_id + '/runs/active')).some(run => run.id === manifest.waiting_id))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  const escape = async () => {
    const key = { key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }
    await send('Input.dispatchKeyEvent', { type: 'keyDown', ...key })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
  }
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)}); localStorage.setItem('ruojing.view', 'home')`)
  await send('Page.reload')
  await waitFor('document.querySelector(".task-inbox-trigger")?.getAttribute("aria-label").includes("1 项待处理")')
  assert.equal(await evaluate('document.querySelectorAll(".task-inbox-trigger").length'), 1)
  assert.equal(await evaluate('!!document.querySelector(".task-inbox")'), false)
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox")?.innerText.includes("待回答问题")')
  await waitFor('document.activeElement === document.querySelector(".task-inbox")')
  await escape()
  await waitFor('!document.querySelector(".task-inbox")')
  assert.ok(await evaluate('document.activeElement === document.querySelector(".task-inbox-trigger")'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowDown' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowDown' })
  await waitFor('!!document.querySelector(".task-inbox")')
  await click('.breadcrumb')
  await waitFor('!document.querySelector(".task-inbox")')
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox")?.innerText.includes("待回答问题")')
  mark('one toolbar inbox opens on click or ArrowDown, closes outside or with Escape and restores focus')
  await waitFor('document.querySelector("#workspace-sidebar .connected") && document.querySelector("#workspace-sidebar").innerText.includes("提交重试")')
  await browser.screenshot(path.join(output, 'inbox-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor('document.querySelector(".task-inbox").getBoundingClientRect().right <= window.innerWidth')
  const inboxBounds = await evaluate('(() => { const r = document.querySelector(".task-inbox").getBoundingClientRect(); return { left:r.left, top:r.top, bottom:r.bottom }; })()')
  assert.ok(inboxBounds.left >= 0 && inboxBounds.top >= 0 && inboxBounds.bottom <= 844)
  assert.ok(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
  await browser.screenshot(path.join(output, 'inbox-mobile.png'))
  await click('.task-inbox-item', true)
  await waitFor('document.querySelector(".project-page")?.innerText.includes("使用方向键还是 WASD")')
  assert.equal(await evaluate('!!document.querySelector(".task-inbox")'), false)
  assert.equal(await evaluate('document.querySelectorAll(".task-inbox-trigger").length'), 1)
  mark('desktop/mobile inbox opens the older actionable run instead of the latest completed run')

  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await waitFor('document.querySelectorAll(".version-item").length === 31')
  await click('.chat-details-toggle')
  await waitFor('!!document.querySelector(".inspector:not([hidden])")')
  await click('.version-list > button.btn')
  await waitFor('document.querySelectorAll(".version-item").length === 61')
  assert.ok(await evaluate('document.querySelector(".current-version")?.innerText.includes("请确认角色移动方式")'))
  await click('.version-list > button.btn')
  await waitFor('document.querySelectorAll(".version-item").length === 67 && !document.querySelector(".version-list > button.btn")')
  assert.equal(await evaluate('new Set([...document.querySelectorAll(".version-prompt")].map(el => el.textContent)).size'), 67)
  await browser.screenshot(path.join(output, 'history-pagination.png'))
  mark('pagination loads 67 unique records and preserves selection of an actionable run beyond page one')
  await click('.chat-details-head button')
  await click('.chat-records > summary')
  const graph = '.run-graph'
  await waitFor('document.querySelector(".run-graph-counts")?.innerText.includes("1 待回答")')
  assert.ok(await evaluate('document.querySelector(".run-graph-counts").innerText.includes("1 运行中") && document.querySelector(".run-graph-counts").innerText.includes("1 等上游")'))
  assert.equal(await evaluate('document.querySelectorAll(".run-graph-layer").length'), 2)
  assert.ok(await evaluate('document.querySelectorAll(".run-graph-layer")[1].innerText.includes("依赖 操作方式")'))
  assert.ok(await evaluate('document.querySelector(".run-graph-budget").innerText.includes((900000).toLocaleString())'))
  assert.ok(await evaluate('document.querySelector(".run-graph-node.status-waiting_for_user").innerText.includes((300000).toLocaleString())'))
  await click(graph + ' .status-waiting_for_user')
  await waitFor('document.querySelector(".task-card.selected .task-title")?.textContent === "操作方式"')
  await browser.screenshot(path.join(output, 'task-question-graph.png'))
  await click('.recovery-options button:last-child')
  await click('.recovery-call > button.primary:enabled')
  await waitFor('document.querySelectorAll(".run-graph-node.status-completed").length === 3')
  await waitFor('document.querySelector(".run-graph header")?.innerText.includes("已完成")')
  const completed = await json('/api/runs/' + manifest.waiting_id)
  assert.equal(completed.status, 'completed')
  assert.ok(completed.tasks[0].result.includes('WASD'))
  assert.deepEqual(completed.pending_calls, [])
  mark('run graph shows live branches, blocked dependency and budgets; answering releases the child during an independent task')

  await send('Emulation.setDeviceMetricsOverride', { width: 1706, height: 996, deviceScaleFactor: 1, mobile: false })
  const composer = 'textarea[aria-label="给专家团的需求"]'
  const focusToggle = '.conversation-focus'
  const chatLayout = () => evaluate(`(() => {
    const header = document.querySelector('.run-card-head').getBoundingClientRect();
    return {
      replyInset: document.querySelector('.run-dialogue-body').getBoundingClientRect().left - header.left,
      bubbleInset: header.right - document.querySelector('.run-user-message').getBoundingClientRect().right,
      sizes: ['.run-user-message .run-markdown', '.activity-conversation .feed-text', '.run-delivery .run-markdown', ${JSON.stringify(composer)}]
        .map(selector => getComputedStyle(document.querySelector(selector)).fontSize),
    };
  })()`)
  const checkChatLayout = async () => {
    const layout = await chatLayout()
    assert.ok(Math.abs(layout.replyInset) < 1 && Math.abs(layout.bubbleInset) < 1, JSON.stringify(layout))
    const expected = await evaluate('innerWidth <= 700 ? "15px" : "16px"')
    assert.deepEqual(layout.sizes, Array(4).fill(expected))
  }
  await waitFor(`!!(document.querySelector('.run-delivery .run-markdown') && document.querySelector(${JSON.stringify(composer + ':enabled')}))`)
  if (await evaluate('!!document.querySelector(".activity-toggle[aria-expanded=false]")')) await click('.activity-toggle')
  await waitFor('!!document.querySelector(".activity-conversation .feed-text")')
  await checkChatLayout()
  await click('#workspace-sidebar [aria-label="收起侧栏"]')
  await waitFor('!!document.querySelector(".app-shell.sidebar-collapsed")')
  await checkChatLayout()
  await evaluate('document.querySelector(".team-stream").scrollTop = 0; document.querySelector(".inspector-inner").scrollTop = 0')
  await browser.screenshot(path.join(output, 'chat-sidebar-collapsed.png'))
  mark('messages align with the card and use consistent body text with the project sidebar open or collapsed')

  const preservedDraft = '切换专注模式时保留输入草稿'
  const selectedChat = await evaluate('document.querySelector(".conversation-bar select").value')
  const selectedRun = await evaluate('document.querySelector(".run-prompt").textContent')
  await evaluate(`document.querySelector(${JSON.stringify(composer)}).focus()`)
  await send('Input.insertText', { text: preservedDraft })
  await click(focusToggle)
  await waitFor('!!document.querySelector(".app-shell.is-chat-focused")')
  assert.ok(await evaluate(`[...document.querySelectorAll('.rail, #workspace-sidebar, .main-top, .project-header, .creation-toolbar, .inspector, .workspace-footer')]
    .every(element => !element.getClientRects().length) && !document.querySelector('.float-pet-body')`))
  await checkChatLayout()
  await browser.screenshot(path.join(output, 'chat-focus-desktop.png'))
  await click('.run-card-head button.secondary')
  await waitFor('!!document.querySelector(".replay-dialog[open]")')
  await escape()
  await waitFor('!document.querySelector(".replay-dialog[open]")')
  assert.ok(await evaluate('!!document.querySelector(".app-shell.is-chat-focused")'))
  await escape()
  await waitFor('!!document.querySelector(".app-shell.sidebar-collapsed:not(.is-chat-focused)")')
  assert.ok(await evaluate(`document.activeElement === document.querySelector('${focusToggle}')`))
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(composer)}).value`), preservedDraft)
  assert.equal(await evaluate('document.querySelector(".conversation-bar select").value'), selectedChat)
  assert.equal(await evaluate('document.querySelector(".run-prompt").textContent'), selectedRun)

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await click(focusToggle, true)
  await waitFor(`(() => {
    const stream = document.querySelector('.is-chat-focused .team-stream');
    const dock = document.querySelector('.composer-dock');
    return stream?.clientHeight > 200 && dock.getBoundingClientRect().bottom <= window.innerHeight
      && document.documentElement.scrollWidth <= window.innerWidth;
  })()`)
  await checkChatLayout()
  await browser.screenshot(path.join(output, 'chat-focus-mobile.png'))

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 500, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector(${JSON.stringify(composer)}).focus()`)
  await send('Input.insertText', { text: '\n短窗口中的多行草稿'.repeat(30) })
  await waitFor('document.querySelector(".project-page").scrollHeight > window.innerHeight')
  assert.ok(await evaluate('document.querySelector(".team-stream").clientHeight >= 128'))
  await evaluate('document.querySelector(".composer-dock").scrollIntoView({block:"end"})')
  assert.ok(await evaluate('document.querySelector(".composer-dock").getBoundingClientRect().bottom <= window.innerHeight + 1'))
  assert.ok(await evaluate('document.querySelector(".conversation-focus").getBoundingClientRect().top >= 0'))
  await click(focusToggle, true)
  await waitFor('!document.querySelector(".app-shell.is-chat-focused")')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await click('.sidebar-toggle[aria-label="展开侧栏"]')
  await waitFor('!!document.querySelector(".app-shell:not(.sidebar-collapsed)")')
  mark('focus mode fits desktop and mobile, keeps messages and a long draft reachable in a short window, and restores the layout by button or Escape')

  const search = 'input[aria-label="搜索本聊天记录"]'
  const fillSearch = async value => {
    await evaluate(`document.querySelector(${JSON.stringify(search)}).focus(); document.querySelector(${JSON.stringify(search)}).select()`)
    await send('Input.insertText', { text: value })
  }
  const results = '[aria-label="聊天搜索结果"]'
  await click('.chat-list-actions [aria-label="搜索本聊天记录"]')
  await waitFor(`document.activeElement === document.querySelector(${JSON.stringify(search)})`)
  await fillSearch('合成分页历史')
  await waitFor(`document.querySelectorAll('${results} .version-item').length === 20`)
  await click(results + ' .btn')
  await waitFor(`document.querySelectorAll('${results} .version-item').length === 40`)
  await fillSearch('合成分页历史：000')
  await waitFor(`document.querySelectorAll('${results} .version-item').length === 1`)
  await click(results + ' .version-item .version-dot')
  await waitFor('document.querySelector(".run-prompt")?.textContent === "合成分页历史：000"')
  if (await evaluate('!!document.querySelector(".activity-toggle[aria-expanded=false]")')) await click('.activity-toggle')
  await waitFor('document.querySelectorAll(".activity-content .log-line").length === 500')
  const anchor = await evaluate(`(() => {
    const pane = document.querySelector('[data-activity-viewport]');
    const feed = pane.querySelector('.activity-content');
    feed.scrollIntoView({block:'start'});
    const row = feed.querySelector('[data-feed-id]');
    const offset = row.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    feed.querySelector('.activity-earlier').click();
    return { id: row.dataset.feedId, offset };
  })()`)
  await waitFor('document.querySelectorAll(".activity-content .log-line").length === 700')
  const after = await evaluate(`document.querySelector('[data-feed-id="${anchor.id}"]').getBoundingClientRect().top
    - document.querySelector('[data-activity-viewport]').getBoundingClientRect().top`)
  assert.ok(Math.abs(after - anchor.offset) < 2, `scroll anchor moved from ${anchor.offset} to ${after}`)
  await evaluate("document.querySelector('.activity-earlier').scrollIntoView({block:'center'})")
  await click('.activity-earlier')
  await waitFor('document.querySelectorAll(".activity-content .log-line").length === 705 && !document.querySelector(".activity-earlier")')
  assert.equal(await evaluate('new Set([...document.querySelectorAll(".activity-content [data-feed-id]")].map(row => row.dataset.feedId)).size'), 705)
  mark('chat search paginates and opens a matching run; prepending two event pages preserves the visible row')
  await click('.chat-details-head button')
  await click('.chat-latest')
  await waitFor('!!document.querySelector(".run-prompt") && !document.querySelector(".chat-latest")')
  await browser.reload()
  await waitFor('document.querySelectorAll(".earlier-turn").length === 4 && document.querySelectorAll(".version-item").length === 30')
  for (const count of [10, 16, 22, 28, 34]) {
    const position = await evaluate(`(() => {
      const view = document.querySelector('.team-stream')
      view.scrollTop = 0
      const row = view.querySelector('.earlier-turn')
      return row.getBoundingClientRect().top
    })()`)
    await click('.earlier-turns > button:enabled')
    await waitFor(`document.querySelectorAll('.earlier-turn').length === ${count}`)
    const current = await evaluate('document.querySelectorAll(".earlier-turn")[6].getBoundingClientRect().top')
    assert.ok(Math.abs(current - position) < 2, `previous turn moved from ${position} to ${current}`)
  }
  assert.equal(await evaluate('new Set([...document.querySelectorAll(".earlier-prompt")].map(el => el.textContent)).size'), 34)
  assert.equal(await evaluate('document.querySelector("#chat-details").hidden'), true)
  mark('the transcript loads turns across the 30-record boundary without opening details or moving the reading position')
  await send('Page.navigate', { url: `${base}/#/projects/${manifest.retry_project}/team` })
  await waitFor('!!document.querySelector("textarea[aria-label=给专家团的需求]:enabled") && document.querySelector(".run-prompt")?.textContent.includes("已完成的起始任务")')
  await evaluate(`(() => {
    const original = window.fetch.bind(window); let drop = true; window.fixtureRequestIds = [];
    window.fetch = async (url, options) => {
      const response = await original(url, options);
      if (options?.method === 'POST' && String(url).endsWith('/runs')) {
        window.fixtureRequestIds.push(JSON.parse(options.body).request_id);
        if (drop) { drop = false; throw new TypeError('模拟：服务端已保存，响应丢失'); }
      }
      return response;
    };
    const field = document.querySelector('textarea[aria-label=给专家团的需求]');
    field.focus();
    field.select();
  })()`)
  await send('Input.insertText', { text: '合成验收：为角色添加跳跃动作' })
  await waitFor('document.querySelector("textarea[aria-label=给专家团的需求]")?.value === "合成验收：为角色添加跳跃动作" && !document.querySelector("button[aria-label=发送给专家团]")?.disabled')
  await click('button[aria-label=发送给专家团]')
  await waitFor('document.body.innerText.includes("响应丢失")')
  await click('button[aria-label=发送给专家团]')
  await waitFor('window.fixtureRequestIds.length === 2 && !document.querySelector("button[aria-label=发送给专家团]")')
  const ids = await evaluate('window.fixtureRequestIds')
  assert.ok(ids[0] && ids[0] === ids[1])
  const created = (await json('/api/projects/' + manifest.retry_project + '/runs')).filter(run => run.prompt.includes('为角色添加跳跃动作'))
  assert.equal(created.length, 1)
  assert.equal(created[0].submission.request_id, ids[0])
  assert.ok(await evaluate('document.querySelector(".project-page").innerText.includes("排队")'))
  mark('lost response retry creates one run, preserves its request ID and displays queued state')

  const chat = '.conversation-bar select'
  const firstChat = await evaluate(`document.querySelector('${chat}').value`)
  await click('.conversation-controls button')
  await waitFor(`document.querySelector('${chat}:enabled') && document.querySelector('${chat}').value !== ${JSON.stringify(firstChat)} && !document.querySelector('.run-card')`)
  const newChat = await evaluate(`document.querySelector('${chat}').value`)
  assert.equal(await evaluate('!!document.querySelector(".float-pet-body")'), false)
  await click('.chat-spirit')
  await waitFor('!!document.querySelector(".float-pet-body")')
  await evaluate(`(() => {
    const original = window.fetch.bind(window);
    window.petPosts = [];
    window.fetch = async (url, options) => {
      const response = await original(url, options);
      const target = String(url).split('/').pop();
      if (options?.method === 'POST' && ['runs', 'steering'].includes(target)) {
        const first = !window.petPosts.some(post => post.target === target);
        window.petPosts.push({ target, ...JSON.parse(options.body) });
        if (first) throw new TypeError('星灵测试：回执丢失');
      }
      return response;
    };
  })()`)
  const sendWithPetRetry = async text => {
    if (!await evaluate('!!document.querySelector(".float-pet-write")')) await click('.float-pet-body')
    await click('.float-pet-write')
    await waitFor('document.activeElement === document.querySelector(".float-pet-dock input")')
    await send('Input.insertText', { text })
    await click('.float-pet-send')
    await waitFor('document.querySelector(".float-pet-bubble")?.textContent.includes("回执丢失") && !!document.querySelector(".float-pet-send:enabled")')
    assert.equal(await evaluate('document.querySelector(".float-pet-dock input").value'), text)
    await click('.float-pet-send')
    await waitFor('!document.querySelector(".float-pet-send")')
  }
  const petPrompt = '新聊天的星灵需求'
  const petFollowup = '给这一轮星灵任务补充移动速度'
  // Another window can change the project's remembered chat while this window still shows newChat.
  const activateFirst = () => json('/api/projects/' + manifest.retry_project + '/conversations/' + firstChat + '/activate', 'POST')
  assert.equal((await activateFirst()).active_id, firstChat)
  await sendWithPetRetry(petPrompt)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(petPrompt)}`)
  assert.equal((await activateFirst()).active_id, firstChat)
  await sendWithPetRetry(petFollowup)
  const petPosts = await evaluate('window.petPosts')
  assert.deepEqual(petPosts.map(post => post.target), ['runs', 'runs', 'steering', 'steering'])
  assert.equal(petPosts[0].request_id, petPosts[1].request_id)
  assert.equal(petPosts[2].request_id, petPosts[3].request_id)
  const turns = (await json('/api/projects/' + manifest.retry_project + '/runs/page?conversation_id=' + newChat)).items
  assert.equal(turns.length, 1)
  const petRun = await json('/api/runs/' + turns[0].id)
  assert.equal(petRun.prompt, petPrompt)
  assert.equal(petRun.conversation_id, newChat)
  assert.deepEqual(petRun.steering.map(item => [item.text, item.id]), [[petFollowup, petPosts[2].request_id]])
  assert.deepEqual((await json('/api/runs/' + created[0].id)).steering ?? [], [])
  mark('pet creates and steers in the visible chat despite another window switching chats; lost receipts create no duplicates')

  await evaluate(`(() => { const select = document.querySelector('${chat}'); select.value = ${JSON.stringify(firstChat)};
    select.dispatchEvent(new Event('change', { bubbles: true })); })()`)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(created[0].prompt)}`)
  await json('/api/fixture/overflow/' + created[0].id, 'POST')
  await waitFor('document.querySelector(".project-page")?.innerText.includes("合成记录：同步后的完成状态")')
  await browser.screenshot(path.join(output, 'resynced-run.png'))
  mark('a queue overflow refreshes the current run without a page reload')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors,
    scope: 'isolated synthetic UI records; no live model, payment or real gameplay verdict' }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
