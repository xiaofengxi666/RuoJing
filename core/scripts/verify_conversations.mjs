// Production UI acceptance with an isolated, explicitly synthetic model and project.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((all, value, index, values) => {
  if (value.startsWith('--')) all.push([value.slice(2), values[index + 1]])
  return all
}, []))
if (!args.browser || !args.output) throw Error('--browser and a new --output directory are required')
const output = path.resolve(args.output)
await mkdir(output, { recursive: false })
const core = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const token = randomBytes(32).toString('hex')
const port = await new Promise((resolve, reject) => {
  const server = net.createServer()
  server.on('error', reject)
  server.listen(0, '127.0.0.1', () => {
    const selected = server.address().port
    server.close(() => resolve(selected))
  })
})
const base = `http://127.0.0.1:${port}`
const backend = path.join(output, 'synthetic_backend.py')
await writeFile(backend, `import json, os, sys
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(core)})
from ruojing.services import Services
from ruojing.llm import ChatResult
import uvicorn

class SyntheticChatModel:
    async def chat(self, messages, tools=None, **kwargs):
        with Path(${JSON.stringify(path.join(output, 'synthetic-requests.jsonl'))}).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(messages, ensure_ascii=False) + '\\n')
        latest = next((str(item.get('content', '')) for item in reversed(messages) if item.get('role') == 'user'), '')
        if '合成失败场景' in latest:
            raise RuntimeError('合成测试错误：关卡规格尚未给出')
        content = '合成设计答复：**保留青绿色像素主角**，继续二段跳。\\n\\n- 支持手柄操作\\n- 后续关卡尚未制作。'
        if kwargs.get('on_delta'):
            kwargs['on_delta'](content)
        return ChatResult(content=content, tool_calls=[], usage={'prompt_tokens': 10, 'completion_tokens': 10})

service = Services.create(Path(os.environ['RUOJING_HOME']), model=SyntheticChatModel())
Services.create = classmethod(lambda cls: service)
from ruojing.app import app
uvicorn.run(app, host='127.0.0.1', port=${port}, log_level='warning')
`, 'utf8')
const child = spawn(process.env.PYTHON ?? 'python', ['-B', backend], {
  cwd: core, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, PYTHONUTF8: '1', RUOJING_HOME: path.join(output, 'app-data'),
    RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: path.join(core, '../web/dist') },
})
let serverOutput = ''
child.stdout.on('data', data => { serverOutput += data })
child.stderr.on('data', data => { serverOutput += data })
const request = async (method, route, body) => {
  const response = await fetch(base + route, { method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${route}: ${response.status} ${response.ok ? '' : await response.text()}`)
  return response.json()
}
const waitRun = async rid => {
  for (let attempt = 0; attempt < 150; attempt++) {
    const run = await request('GET', `/api/runs/${rid}`)
    if (['completed', 'incomplete', 'failed', 'cancelled'].includes(run.status)) return run
    await sleep(100)
  }
  throw Error(`Synthetic run did not finish: ${rid}`)
}
const checks = []
const mark = message => { checks.push(message); console.log('PASS: ' + message) }
let browser
try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* startup */ }
    if (child.exitCode !== null) throw Error(`Synthetic backend exited: ${serverOutput}`)
    await sleep(100)
  }
  assert.ok(ready, serverOutput)
  const project = await request('POST', '/api/projects', {
    name: '聊天续接验收（合成数据）', engine: 'web', dimension: '2d', description: '像素风平台游戏，支持二段跳和手柄操作。',
  })
  const pid = project.id
  const background = await request('POST', '/api/projects', { name: '后台消息验收', engine: 'web', dimension: '2d' })
  const first = await request('POST', `/api/projects/${pid}/runs`, {
    prompt: '确认青绿色像素主角、二段跳和手柄操作', mode: 'expert', role: 'designer',
  })
  assert.equal((await waitRun(first.id)).status, 'completed')
  const original = first.conversation_id
  const attention = await request('POST', `/api/projects/${pid}/runs`, {
    prompt: '合成失败场景：检查缺少规格时的任务通知', mode: 'expert', role: 'designer',
  })
  assert.ok(['failed', 'incomplete'].includes((await waitRun(attention.id)).status))
  browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'browser') })
  const { evaluate, send, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)}) {
    sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)});
    if (!localStorage.getItem('synthetic.chat.ready')) {
      localStorage.setItem('ruojing.lastProject', ${JSON.stringify(pid)});
      localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.tab', 'team');
      localStorage.setItem('synthetic.chat.ready', '1');
    }
  }` })
  const chatSelect = '.conversation-bar select'
  const composer = 'textarea[aria-label="给专家团的需求"]'
  const fill = async text => {
    await waitFor(`!!document.querySelector(${JSON.stringify(composer)}) && !document.querySelector(${JSON.stringify(composer)}).disabled`)
    await evaluate(`document.querySelector(${JSON.stringify(composer)}).focus(); document.querySelector(${JSON.stringify(composer)}).select()`)
    await send('Input.insertText', { text })
  }
  const selectChat = async cid => {
    await evaluate(`(() => { const select = document.querySelector(${JSON.stringify(chatSelect)});
      select.value = ${JSON.stringify(cid)}; select.dispatchEvent(new Event('change', {bubbles:true})); })()`)
    await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value === ${JSON.stringify(cid)} && !document.querySelector(${JSON.stringify(chatSelect)}).disabled`)
  }
  await send('Page.navigate', { url: base })
  await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value === ${JSON.stringify(original)}`)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(attention.prompt)}`)
  await click('.task-inbox-trigger')
  await waitFor(`!!document.querySelector('.task-inbox-item')`)
  await click('.task-inbox-item')
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(attention.prompt)} && !document.querySelector(${JSON.stringify(chatSelect)})?.disabled`)
  mark('a task notification locates the existing run in its project chat')

  const finishInBackground = async prompt => {
    const run = await request('POST', `/api/projects/${background.id}/runs`, { prompt, mode: 'expert', role: 'designer' })
    assert.equal((await waitRun(run.id)).status, 'completed')
  }
  await finishInBackground('后台项目完成第一轮')
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox-completion:not(.is-read)")?.innerText.includes("后台项目完成第一轮")')
  await click('.task-inbox-section-heading button')
  await waitFor('!document.querySelector(".task-inbox-completion:not(.is-read)")')
  await browser.reload()
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(attention.prompt)}`)
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox-completion.is-read")?.innerText.includes("后台项目完成第一轮")')
  await click('[aria-label="关闭消息"]')
  await finishInBackground('后台项目完成第二轮')
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox-completion:not(.is-read)")?.innerText.includes("后台项目完成第二轮")')
  await click('.task-inbox-completion:not(.is-read)')
  await waitFor('document.querySelector(".run-prompt")?.textContent === "后台项目完成第二轮"')
  await click('.task-inbox-trigger')
  await waitFor('document.querySelector(".task-inbox-completion.is-read")?.innerText.includes("后台项目完成第二轮")')
  await click('.task-inbox-item:not(.task-inbox-completion)')
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(attention.prompt)} && !document.querySelector(${JSON.stringify(chatSelect)}).disabled`)
  mark('cross-project completions open their own chat, retain read receipts after reload, and support mark-all-read')

  await click('.chat-list-actions button')
  await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value !== ${JSON.stringify(original)} && !document.querySelector(${JSON.stringify(chatSelect)})?.disabled`)
  const current = await evaluate(`document.querySelector(${JSON.stringify(chatSelect)}).value`)
  assert.equal((await request('GET', `/api/projects/${pid}/conversations`)).active_id, current)
  await waitFor(`!document.querySelector('.run-card') && document.querySelector('.chat-welcome')?.innerText.includes('交接摘要')`)
  await fill('继续沿用刚才的配色，设计敌人巡逻路线')
  await selectChat(original)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(attention.prompt)}`)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(composer)}).value`), '')
  await fill('旧聊天未发送的草稿')
  await selectChat(current)
  await waitFor(`!document.querySelector('.run-card')`)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(composer)}).value`), '继续沿用刚才的配色，设计敌人巡逻路线')
  mark('new chat inherits a handoff; chat switching preserves separate in-page drafts')

  await click('.revise-composer [aria-label="更多：技能、专家与运行模式"]')
  await waitFor(`!!document.querySelector('[data-plus-sub="experts"]')`)
  await evaluate(`document.querySelector('[data-plus-sub="experts"]').click()`)
  await waitFor(`!!document.querySelector('.plus-flyout [role="menuitemradio"]')`)
  await evaluate(`(() => { const option = [...document.querySelectorAll('.plus-flyout [role="menuitemradio"]')].find(item => item.textContent.includes('游戏策划')); if (!option) throw Error('Designer option missing'); option.click(); })()`)
  await waitFor(`!document.querySelector('[aria-label="发送给专家团"]').disabled`)
  await click('[aria-label="发送给专家团"]')
  await waitFor(`document.querySelector('.run-prompt')?.textContent === '继续沿用刚才的配色，设计敌人巡逻路线'`)
  let page = await request('GET', `/api/projects/${pid}/runs/page?conversation_id=${current}`)
  const second = await waitRun(page.items[0].id)
  assert.equal(second.conversation_id, current)
  assert.equal(second.status, 'completed')
  assert.ok(second.context.conversation.text.includes('青绿色像素主角'))
  await waitFor(`!!document.querySelector(${JSON.stringify(composer)})`)
  await fill('保持二段跳，再补充敌人的追逐规则')
  await waitFor(`!document.querySelector('[aria-label="发送给专家团"]').disabled`)
  await click('[aria-label="发送给专家团"]')
  await waitFor(`document.querySelector('.run-prompt')?.textContent === '保持二段跳，再补充敌人的追逐规则'`)
  page = await request('GET', `/api/projects/${pid}/runs/page?conversation_id=${current}`)
  const third = await waitRun(page.items[0].id)
  assert.equal(third.conversation_sequence, 2)
  assert.ok(third.context.conversation.source_run_ids.includes(second.id))
  assert.ok(third.context.conversation.text.includes(second.prompt))
  await waitFor("document.querySelector('.earlier-prompt')?.textContent.includes('配色') && !!document.querySelector('.run-delivery')")
  await waitFor("document.querySelector('.activity-toggle')?.getAttribute('aria-expanded') === 'false'")
  await click('.activity-toggle')
  await waitFor("document.querySelector('.feed-markdown strong')?.textContent === '保留青绿色像素主角' && document.querySelector('.feed-markdown li')?.textContent === '支持手柄操作'")
  assert.equal(await evaluate("document.querySelector('.feed-markdown')?.innerText.includes('**')"), false)
  mark('execution messages render bold text and lists without raw markdown markers')
  await send('DOM.enable')
  const documentNode = await send('DOM.getDocument', { depth: -1 })
  const fileInput = await send('DOM.querySelector', { nodeId: documentNode.root.nodeId, selector: '.revise-composer input[type="file"]' })
  assert.ok(fileInput.nodeId, 'The chat composer exposes its image input')
  const imageFixture = path.resolve(core, '../docs/screenshots/logo.png')
  await send('DOM.setFileInputFiles', { files: [imageFixture], nodeId: fileInput.nodeId })
  await waitFor("document.querySelector('.composer-attachments')?.textContent.includes('logo.png')")
  assert.equal(await evaluate("document.querySelector('[aria-label=\"发送给专家团\"]').disabled"), false)
  await click('[aria-label="发送给专家团"]')
  await waitFor("document.querySelector('.run-prompt')?.textContent === '请结合我附上的附件继续处理。'")
  page = await request('GET', `/api/projects/${pid}/runs/page?conversation_id=${current}`)
  const imageRun = await waitRun(page.items[0].id)
  assert.equal(imageRun.conversation_sequence, 3)
  assert.equal(imageRun.attachments[0].name, 'logo.png')
  assert.equal(imageRun.attachments[0].asset_kind, 'image')
  await evaluate("document.querySelector('.run-attachments').scrollIntoView({block:'center'})")
  await waitFor("document.querySelector('.run-attachment-image img')?.complete && document.querySelector('.run-attachment-image img').naturalWidth > 0")
  await browser.screenshot(path.join(output, 'conversations-image-desktop.png'))
  mark('image-only follow-ups upload the image and show its preview in the run')
  const modelRequests = await readFile(path.join(output, 'synthetic-requests.jsonl'), 'utf8')
  assert.ok(modelRequests.includes('当前聊天的历史上下文') && modelRequests.includes('交接摘要'))
  assert.ok(modelRequests.includes('请用 view_image 查看') && modelRequests.includes('logo.png'))
  mark('UI follow-ups keep their chat and the scripted model receives image instructions and persisted history')

  assert.equal((await request('GET', `/api/projects/${pid}/conversations`)).active_id, current)
  await click('.conversation-bar .project-more')
  await waitFor('!!document.querySelector(".chat-project-menu:popover-open")')
  assert.ok(await evaluate('(() => { const menu = document.querySelector(".chat-project-menu"); return menu.scrollWidth <= menu.clientWidth + 1 })()'))
  await browser.screenshot(path.join(output, 'project-menu.png'))
  await click('#project-tab-workspace')
  await waitFor(`!document.querySelector('.conversation-bar')`)
  await click('#project-tab-team')
  await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value === ${JSON.stringify(current)}`)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(imageRun.prompt)}`)
  assert.equal((await request('GET', `/api/projects/${pid}/conversations`)).active_id, current)
  await browser.reload()
  await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value === ${JSON.stringify(current)}`)
  await waitFor(`document.querySelector('.run-prompt')?.textContent === ${JSON.stringify(imageRun.prompt)}`)
  assert.equal((await request('GET', `/api/projects/${pid}/runs/page?conversation_id=${current}`)).items.length, 3)
  mark('reload and returning from the workspace restore the selected chat without new model runs')

  await waitFor("document.querySelectorAll('.earlier-turn').length === 2 && !!document.querySelector('.run-delivery')")
  await browser.screenshot(path.join(output, 'project-chat.png'))
  await click('.chat-context')
  await waitFor("document.querySelector('.chat-context-dialog')?.innerText.includes('本轮引用')")
  await click('.chat-context-dialog .modal-header button')
  await click('.activity-toggle')
  await evaluate("document.querySelector('.activity').scrollIntoView({block:'center'})")
  await waitFor("!!document.querySelector('.activity .feed-markdown strong')")
  await browser.screenshot(path.join(output, 'conversations-execution-desktop.png'))
  await evaluate('window.scrollTo(0, 0)')
  await browser.screenshot(path.join(output, 'conversations-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await waitFor('document.documentElement.scrollWidth <= innerWidth + 1')
  await evaluate(`document.querySelector('.conversation-bar').scrollIntoView({block:'start'})`)
  await click('.chat-details-toggle', true)
  await waitFor('!!document.querySelector("#chat-details[role=dialog]:not([hidden])")')
  await click('.chat-details-head button', true)
  await waitFor('!!document.querySelector("#chat-details[hidden]")')
  await click('.sidebar-toggle', true)
  await waitFor('!!document.querySelector(".sidebar-open .chat-list")')
  await click('.chat-list-actions [aria-label="搜索本聊天记录"]', true)
  await waitFor(`(() => {
    const input = document.querySelector('.chat-history-search input')
    const rect = input.getBoundingClientRect()
    return document.activeElement === input && rect.top >= 0 && rect.bottom <= innerHeight &&
      document.elementFromPoint(rect.x + 4, rect.y + 4) === input
  })()`, 'the search field is focused and visible in the mobile drawer')
  await click('.chat-details-head button', true)
  await waitFor('!!document.querySelector("#chat-details[hidden]")')
  assert.ok(await evaluate(`(() => {
    const controls = document.querySelector('.request-tools')
    return controls.scrollWidth <= controls.clientWidth + 1 && controls.offsetHeight < 54
  })()`), 'the mobile toolbar fits on one line')
  await browser.screenshot(path.join(output, 'project-chat-mobile.png'))
  assert.ok(await evaluate(`(() => { const button = document.querySelector('.conversation-new');
    const rect = button.getBoundingClientRect(); const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
    return rect.width >= 30 && rect.height >= 34 && rect.right <= innerWidth && button.contains(hit); })()`))
  await click('.conversation-new', true)
  await waitFor(`document.querySelector(${JSON.stringify(chatSelect)})?.value !== ${JSON.stringify(current)} && !document.querySelector(${JSON.stringify(chatSelect)})?.disabled`)
  await waitFor(`!!document.querySelector('.chat-welcome button:enabled') && !document.querySelector('.run-card')`)
  await evaluate(`document.querySelector('.conversation-bar').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'conversations-mobile.png'))
  await click('.chat-welcome button', true)
  await waitFor(`document.querySelector(${JSON.stringify(composer)})?.value === ${JSON.stringify(project.description)}`)
  const draftChat = await evaluate(`document.querySelector(${JSON.stringify(chatSelect)}).value`)
  assert.equal((await request('GET', `/api/projects/${pid}/runs/page?conversation_id=${draftChat}`)).items.length, 0)
  mark('the project description fills the draft without sending anything')
  mark('desktop layout fits; the mobile new-chat control is unobstructed and works with touch')
  mark('mobile sidebar search focuses a visible input and the details drawer closes by touch')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ synthetic: true, passed: true, checks }, null, 2))
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'failure.json'), JSON.stringify({ error: String(error), serverOutput }, null, 2))
  throw error
} finally {
  await browser?.close()
  child.kill()
}
