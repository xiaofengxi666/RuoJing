// Production UI + authenticated API, scripted model: knowledge scope fields, retrieval preview and on-demand reads.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile, unlink } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'knowledge-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => {
  const value = server.address().port; server.close(() => resolve(value))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'knowledge-local-ui-fixture-only-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_knowledge_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
const text = selector => `(document.querySelector(${JSON.stringify(selector)})?.innerText ?? '')`
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { ready = (await fetch(base + '/api/health')).ok } catch {}
    if (ready) break
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(150)
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'chrome'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  // React 受控输入需要原生 setter 加事件，直接赋值不会触发 onChange。
  const setValue = (selector, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)});
    const proto = { SELECT: HTMLSelectElement, TEXTAREA: HTMLTextAreaElement }[el.tagName] ?? HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true })) })()`)
  const clickText = (selector, label) => evaluate(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(selector)})]
    .find(item => item.innerText.trim().includes(${JSON.stringify(label)})); if (!el) throw Error('Missing ' + ${JSON.stringify(label)}); el.click() })()`)

  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});history.replaceState(history.state, '', '#/settings/knowledge')`)
  await send('Page.reload')
  await waitFor('document.querySelectorAll(".knowledge-card").length === 4')
  const card = title => `[...document.querySelectorAll('.knowledge-card')].find(el => el.innerText.includes(${JSON.stringify(title)}))?.querySelector('.knowledge-meta')?.innerText ?? ''`
  await waitFor(`(${card('平台跳跃手感规范')}).includes('Godot')`)
  const soundMeta = await evaluate(card('跳跃音效风格'))
  assert.match(soundMeta, /所有引擎/)
  assert.doesNotMatch(soundMeta, /sound_designer|所有专家/)
  assert.match(await evaluate(card('平台跳跃手感规范')), /所有专家 · .*Godot/)
  assert.doesNotMatch(await evaluate(card('项目约定')), /所有专家/)
  await browser.screenshot(path.join(output, 'knowledge-list.png'))
  mark('knowledge cards show role/engine scope with display names; unscoped items stay uncluttered')

  await click('.knowledge-list-caption button')
  await waitFor('!!document.querySelector("#knowledge-retrieval-preview textarea")')
  await setValue('#knowledge-retrieval-preview select', manifest.project_id)
  await setValue('#knowledge-retrieval-preview textarea', '做一个平台跳跃游戏，优化跳跃手感')
  await click('.knowledge-retrieval-actions button')
  await waitFor(`${text('.knowledge-retrieval-results')}.includes('将引用')`)
  const preview = await evaluate(text('.knowledge-retrieval-results'))
  assert.match(preview, /将引用 3 条知识（1 条直接提供，2 条列入目录由专家按需查阅）/)
  assert.match(preview, /项目约定\s*v1 · 直接提供/)
  assert.match(preview, /平台跳跃手感规范\s*v1 · 列入目录 · 按需查阅/)
  assert.doesNotMatch(preview, /Godot 跳跃节点/)
  await evaluate(`document.querySelector('.knowledge-retrieval-results details:nth-of-type(2)').open = true`)
  await sleep(200)
  assert.match(await evaluate(text('.knowledge-retrieval-results details:nth-of-type(2)')), /所有专家 · .*· 来源：策划案 v3/)
  await evaluate(`document.querySelector('#knowledge-retrieval-preview').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'knowledge-preview.png'))
  mark('retrieval preview separates pinned project knowledge from the on-demand catalog and hides other engines')

  await click('button[aria-label="编辑 平台跳跃手感规范"]')
  await waitFor(`${text('.modal')}.includes('适用专家（不选表示全部）')`)
  const checked = await evaluate(`[...document.querySelectorAll('.modal .pref-checks label')].filter(el => el.querySelector('input').checked).map(el => el.innerText.trim())`)
  assert.equal(checked.length, 2)
  assert.ok(checked.some(name => /Godot/.test(name)), checked.join(','))
  await evaluate(`document.querySelector('.modal .pref-checks label input').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'knowledge-editor.png'))
  const firstRole = await evaluate(`document.querySelector('.modal .pref-checks label').innerText.trim()`)
  await clickText('.modal .pref-checks label', firstRole)
  await waitFor(`!document.querySelector('.knowledge-modal-actions .btn.primary').disabled`)
  await click('.knowledge-modal-actions .btn.primary')
  await waitFor(`${text('[role="status"]')}.includes('v2')`)
  const saved = (await json('/api/knowledge')).find(item => item.id === manifest.jump_id)
  assert.equal(saved.version, 2)
  assert.equal(saved.roles.length, 1)
  assert.deepEqual(saved.engines, ['web', 'godot'])
  assert.deepEqual(saved.history[0].roles, [])
  mark('editor shows saved scope and persists a new role selection as a new version')

  // Exercise local sources against real files in this isolated fixture directory.
  await clickText('.modal-header button', '')
  const inputFolder = path.join(output, 'input')
  const inputFile = path.join(inputFolder, 'style.md')
  await mkdir(inputFolder)
  await writeFile(inputFile, '# 同步美术规范\n主色暖橙', 'utf8')
  await clickText('.knowledge-source-heading button', '添加来源')
  await setValue('.modal input[placeholder="例如：像素游戏制作资料"]', '本地制作资料')
  await setValue('.modal .directory-picker input', inputFolder)
  await clickText('.modal button', '添加来源')
  await waitFor('document.querySelectorAll(".knowledge-source-card").length === 1')
  const sync = async expected => {
    await waitFor(`document.querySelector('.knowledge-source-controls button:enabled')?.textContent.includes('立即同步')`)
    await clickText('.knowledge-source-controls button', '立即同步')
    await waitFor(`!document.querySelector('.knowledge-source-controls button').disabled && ${text('.knowledge-source-card')}.includes(${JSON.stringify(expected)})`)
  }
  await sync('新增 1 篇')
  let imported = (await json('/api/knowledge')).find(item => item.title === '同步美术规范')
  assert.equal(imported.status, 'draft')
  assert.match(imported.source, /style\.md$/)
  await sync('未变化 1 个文件')
  assert.equal((await json('/api/knowledge')).find(item => item.id === imported.id).version, 1)
  const saveImported = async patch => {
    const current = (await json('/api/knowledge')).find(item => item.id === imported.id)
    const fields = Object.fromEntries(['title', 'content', 'source', 'tags', 'roles', 'engines', 'project_id', 'status'].map(key => [key, current[key]]))
    return json(`/api/knowledge/${current.id}`, 'PUT', { ...fields, ...patch, expected_version: current.version })
  }
  imported = await saveImported({ status: 'published' })
  const references = async () => {
    const result = await json('/api/context/preview', 'POST', { prompt: '同步美术规范' })
    return [...result.knowledge, ...result.knowledge_catalog, ...result.knowledge_index].map(item => item.id)
  }
  assert.ok((await references()).includes(imported.id))
  await click('.knowledge-source-controls input')
  await waitFor('!document.querySelector(".knowledge-source-controls button").disabled && !document.querySelector(".knowledge-source-controls input").checked')
  assert.ok(!(await references()).includes(imported.id))
  await writeFile(inputFile, '# 同步美术规范\n主色深蓝', 'utf8')
  await sync('更新 1 篇')
  assert.match((await json('/api/knowledge')).find(item => item.id === imported.id).content, /深蓝/)
  assert.ok(!(await references()).includes(imported.id))
  await click('.knowledge-source-controls input')
  await waitFor('!document.querySelector(".knowledge-source-controls button").disabled && document.querySelector(".knowledge-source-controls input").checked')
  assert.ok((await references()).includes(imported.id))
  mark('folder import defaults to draft, unchanged sync is idempotent, and disabled agent use still permits updates')

  await saveImported({ content: '# 同步美术规范\n人工调整为紫色' })
  await writeFile(inputFile, '# 同步美术规范\n源文件改为绿色', 'utf8')
  await sync('知识已手工修改或删除')
  assert.ok(!(await references()).includes(imported.id))
  await evaluate(`document.querySelector('.knowledge-sources').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'knowledge-sources-conflict.png'))
  const confirmClick = async (selector, label) => {
    await clickText(selector, label)
    await browser.confirm()
  }
  await confirmClick('.knowledge-source-issue button', '采用源文件')
  await waitFor('!document.querySelector(".knowledge-source-controls button").disabled && !document.querySelector(".knowledge-source-issue")')
  const adopted = (await json('/api/knowledge')).find(item => item.id === imported.id)
  assert.match(adopted.content, /绿色/)
  assert.match(adopted.history.at(-1).content, /紫色/)
  await unlink(inputFile)
  await sync('源文件已移除')
  assert.ok(!(await references()).includes(imported.id))
  await confirmClick('.knowledge-source-issue button', '保留知识并停止同步此文件')
  await waitFor(`${text('.knowledge-source-card')}.includes('1 个文件已停止同步')`)
  assert.ok((await references()).includes(imported.id))
  await evaluate(`document.querySelectorAll('.knowledge-source-card details').forEach(el => el.open = true)`)
  await clickText('.knowledge-source-issue button', '重新纳入同步')
  await waitFor(`${text('.knowledge-sources')}.includes('文件已重新纳入同步')`)
  await writeFile(inputFile, '# 同步美术规范\n恢复后的文档', 'utf8')
  await sync('更新 1 篇')
  mark('conflicts require explicit resolution, history survives adoption, missing files pause use, and detached files can resume')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('.knowledge-sources').scrollIntoView({block:'start'})`)
  await sleep(200)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'knowledge-sources-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  await evaluate(`document.querySelector('.knowledge-sources').scrollIntoView({block:'start'})`)
  await sleep(200)
  await browser.screenshot(path.join(output, 'knowledge-sources-desktop.png'))
  await confirmClick('.knowledge-source-card header button', '')
  await waitFor('!document.querySelector(".knowledge-source-card")')
  assert.equal((await json('/api/knowledge')).find(item => item.id === imported.id).status, 'archived')
  assert.match(await readFile(inputFile, 'utf8'), /恢复后的文档/)
  mark('source controls fit mobile; removing a source archives knowledge and leaves original files intact')

  assert.equal(await evaluate("document.querySelector('.knowledge-wiki a').href"), 'https://atomgit.com/xiaofengxi/RuoJing-wiki')
  const localBeforeWiki = await json('/api/knowledge')
  await setValue('.knowledge-wiki select[aria-label="文档版本"]', '4.7')
  await setValue('.knowledge-wiki input', 'CharacterBody2D')
  await clickText('.knowledge-wiki button', '搜索云端 Wiki')
  await waitFor("!!document.querySelector('.knowledge-wiki li a')")
  assert.equal(await evaluate("document.querySelector('.knowledge-wiki li a').href"),
    'https://atomgit.com/xiaofengxi/RuoJing-wiki/blob/' + 'a'.repeat(40) + '/wiki/classes/class_characterbody2d.md')
  await setValue('.knowledge-wiki select', 'unity')
  await setValue('.knowledge-wiki input', 'Rigidbody')
  await clickText('.knowledge-wiki button', '搜索云端 Wiki')
  await waitFor("document.querySelector('.knowledge-wiki li a')?.textContent === 'Rigidbody'")
  assert.equal(await evaluate("document.querySelector('.knowledge-wiki li a').href"),
    'https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Rigidbody.html')
  await setValue('.knowledge-wiki input', 'absentword')
  await clickText('.knowledge-wiki button', '搜索云端 Wiki')
  await waitFor("document.querySelector('.knowledge-wiki [role=status]')?.textContent.includes('没有找到')")
  assert.deepEqual(await json('/api/knowledge'), localBeforeWiki)
  assert.deepEqual(await json('/api/knowledge-sources'), [])
  mark('cloud Wiki search returns a revision-pinned link without importing local knowledge or creating a source')

  // All three external providers use the actual adapter pipeline with deterministic HTTP fixtures.
  for (const [provider, label] of [['github', 'GitHub 资料'], ['juejin', '掘金制作经验'], ['atomgit', 'AtomGit 资料']]) {
    await clickText('.knowledge-source-heading button', '添加来源')
    await setValue('.modal input[placeholder="例如：像素游戏制作资料"]', label)
    await setValue('.modal select', provider)
    if (provider === 'juejin') {
      await setValue('.modal textarea', 'https://juejin.cn/post/6844904116339261447')
    } else {
      await setValue(`.modal input[placeholder="https://${provider === 'github' ? 'github.com' : 'atomgit.com'}/owner/repo"]`, `https://${provider === 'github' ? 'github.com' : 'atomgit.com'}/fixture/docs`)
      if (provider === 'atomgit') {
        await setValue('.modal input[placeholder="main / master"]', 'main')
        await setValue('.modal input[type="password"]', 'fixture-read-only-token')
      }
    }
    await clickText('.modal button', '添加来源')
    await waitFor(`!document.querySelector('.modal') && ${text('.knowledge-sources')}.includes(${JSON.stringify(label)})`)
    await evaluate(`(() => { const card = [...document.querySelectorAll('.knowledge-source-card')].find(el => el.querySelector('strong').textContent === ${JSON.stringify(label)}); [...card.querySelectorAll('button')].find(el => el.textContent.includes('立即同步')).click() })()`)
    await waitFor(`[...document.querySelectorAll('.knowledge-source-card')].find(el => el.querySelector('strong').textContent === ${JSON.stringify(label)}).innerText.includes('新增 1 篇')`)
  }
  let remotes = await json('/api/knowledge-sources')
  assert.deepEqual(remotes.map(source => source.provider), ['github', 'juejin', 'atomgit'])
  assert.equal(remotes[2].has_token, true)
  assert.ok(!JSON.stringify(remotes).includes('fixture-read-only-token'))
  await setValue('select[aria-label="GitHub 资料 自动同步"]', '900')
  await waitFor(`${text('.knowledge-sources')}.includes('下次同步')`)
  await json('/api/fixture/knowledge/advance', 'POST')
  await waitFor(`${text('.knowledge-sources')}.includes('未变化 1 个文件')`)
  remotes = await json('/api/knowledge-sources')
  assert.equal(remotes[0].last_result.trigger, 'scheduled')
  assert.equal(remotes[0].last_result.unchanged, 1)
  await evaluate(`document.querySelector('.knowledge-sources').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'knowledge-remote-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await sleep(200)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'knowledge-remote-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  mark('GitHub, Juejin and AtomGit forms import through adapters; scheduled sync is visible and credentials stay masked')

  // Recent author articles and Feishu wiki/docx share the production source manager.
  const field = async (label, value) => {
    const selector = await evaluate(`(() => { const el = [...document.querySelectorAll('.modal .pref-field')].find(el => el.textContent.includes(${JSON.stringify(label)}))?.querySelector('input,select,textarea'); if (!el) throw Error('Missing field: ' + ${JSON.stringify(label)}); el.setAttribute('data-probe','field'); return '[data-probe="field"]' })()`)
    await setValue(selector, value)
    await evaluate(`document.querySelector('[data-probe="field"]').removeAttribute('data-probe')`)
  }
  for (const [provider, label] of [['juejin', '掘金作者经验'], ['feishu', '飞书团队规范']]) {
    await clickText('.knowledge-source-heading button', '添加来源')
    await setValue('.modal input[placeholder="例如：像素游戏制作资料"]', label)
    await setValue('.modal select', provider)
    if (provider === 'juejin') {
      await field('掘金采集范围', 'author')
      await field('掘金作者主页', 'https://juejin.cn/user/413072099914717/posts')
      await field('每轮最近文章数量', '2')
    } else {
      await setValue('.modal textarea', 'https://team.feishu.cn/wiki/WikiToken')
      await field('飞书 App ID', 'cli_fixture')
      await field('飞书 App Secret', 'fixture-secret')
      await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
      await sleep(100)
      assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
      await browser.screenshot(path.join(output, 'knowledge-feishu-mobile.png'))
      await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
    }
    await clickText('.modal button', '添加来源')
    await waitFor(`!document.querySelector('.modal') && ${text('.knowledge-sources')}.includes(${JSON.stringify(label)})`)
    await evaluate(`(() => { const card = [...document.querySelectorAll('.knowledge-source-card')].find(el => el.querySelector('strong').textContent === ${JSON.stringify(label)}); [...card.querySelectorAll('button')].find(el => el.textContent.includes('立即同步')).click() })()`)
    await waitFor(`[...document.querySelectorAll('.knowledge-source-card')].find(el => el.querySelector('strong').textContent === ${JSON.stringify(label)}).innerText.includes('新增 1 篇')`)
  }
  remotes = await json('/api/knowledge-sources')
  assert.equal(remotes.at(-1).has_app_secret, true)
  assert.ok(!JSON.stringify(remotes).includes('fixture-secret'))
  assert.equal(remotes.at(-2).max_articles, 2)
  mark('Juejin author and Feishu app credentials create and sync successfully; mobile form fits and secrets are not returned')

  const space = await json('/api/knowledge-space')
  assert.equal(space.merged_count, 2)
  await waitFor(`${text('.knowledge-organization')}.includes('份资料整理为')`)
  const mergedCards = await evaluate('document.querySelectorAll(".knowledge-card").length')
  await click('.knowledge-organization input')
  await waitFor(`document.querySelectorAll('.knowledge-card').length === ${mergedCards + 2}`)
  await click('.knowledge-organization input')
  await waitFor(`document.querySelectorAll('.knowledge-card').length === ${mergedCards}`)
  await clickText('.knowledge-topic-buttons button', '素材授权')
  await waitFor(`${text('.knowledge-list-caption')}.includes('匹配')`)
  await clickText('.knowledge-card button', '飞书素材授权')
  await waitFor('!!document.querySelector(".knowledge-citations")')
  await evaluate(`document.querySelector('.knowledge-citations').open = true`)
  assert.match(await evaluate(text('.knowledge-citations')), /失效.*缺失页/)
  await clickText('.knowledge-citations button', '检查外链可用性')
  await waitFor(`${text('.knowledge-citations')}.includes('可访问且页面包含目标锚点')`)
  await browser.screenshot(path.join(output, 'knowledge-citations-desktop.png'))
  await clickText('.modal-header button', '')
  await clickText('.knowledge-topic-buttons button', '全部主题')
  await clickText('.knowledge-card button', '仓库制作规范')
  await waitFor(`${text('.knowledge-relations')}.includes('2 份资料合并为相同正文')`)
  await evaluate(`document.querySelectorAll('.knowledge-relations details').forEach(el => el.open = true)`)
  assert.match(await evaluate(text('.knowledge-relations')), /github.com/)
  assert.match(await evaluate(text('.knowledge-relations')), /atomgit.com/)
  await sleep(300)
  await browser.screenshot(path.join(output, 'knowledge-merged-desktop.png'))
  await clickText('.modal-header button', '')
  mark('duplicate views collapse and expand; topic filtering, multiple provenance and internal/external citation states are visible')

  await evaluate(`history.replaceState(history.state, '', ${JSON.stringify('#/projects/' + manifest.project_id + '/team')})`)
  await send('Page.reload')
  // WebSocket 连上时面板会重新拉取运行详情（connection.restored），先等详情稳定再断言。
  const opened = `(() => { const el = document.querySelector('details.run-context'); if (!el) return '';
    el.closest('.chat-records').open = true; el.open = true; return el.innerText })()`
  const stable = async () => {
    for (let attempt = 0; attempt < 50; attempt++) {
      const first = await evaluate(opened)
      await sleep(400)
      if (first.includes('知识目录 · 专家按需查阅') && first === await evaluate(opened)) return first
    }
    throw Error('run context did not settle: ' + await evaluate('document.body.innerText'))
  }
  const body = await stable()
  // 单专家模式只冻结适用于该专家的知识：只给音效师的条目不进目录。
  assert.match(body, /1 条知识 · 按需查阅 1\/1/)
  assert.doesNotMatch(body, /跳跃音效风格/)
  assert.match(body, /平台跳跃手感规范 · v1 · 已查阅（网页小游戏工程师）· \d+ 字/)
  assert.match(body, /引用的知识\s*项目约定 · v1/)
  const run = await json(`/api/runs/${manifest.run_id}`)
  assert.equal(run.knowledge_reads[0].knowledge_id, manifest.jump_id)
  await evaluate(`document.querySelector('details.run-context').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'run-context.png'))
  mark('run details count on-demand reads and show the frozen v1 catalog entry the expert actually read')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('details.run-context').scrollIntoView({block:'start'})`)
  await sleep(300)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'run-context-mobile.png'))
  mark('390px layout has no page overflow with the knowledge catalog open')

  const knowledgeChip = '.revise-composer button[aria-label="移除 知识库"]'
  assert.equal(await evaluate(`!!document.querySelector('${knowledgeChip}')`), false)
  await click('.revise-composer .plus-trigger')
  await clickText('[role="menuitemcheckbox"]', '使用知识库')
  assert.ok(await evaluate(`!!document.querySelector('${knowledgeChip}')`))
  await click('.sidebar-toggle')
  await click('.sidebar .side-label button[title="查看全部项目"]')
  await waitFor('!!document.querySelector(".project-card")')
  await click('.project-card')
  await waitFor(`!!document.querySelector('textarea[aria-label="给专家团的需求"]:enabled')`)
  assert.equal(await evaluate(`!!document.querySelector('${knowledgeChip}')`), false)
  await setValue('textarea[aria-label="给专家团的需求"]', '介绍已有制作规范，本次不使用知识库')
  await waitFor('!!document.querySelector(".run-prompt") && !!document.querySelector(".request-composer .send-button:enabled")')
  await click('button[aria-label="发送给专家团"]')
  await waitFor(`${opened}.includes('本次未启用知识库')`)
  const latest = (await json(`/api/projects/${manifest.project_id}/runs`))[0]
  const optedOut = await json(`/api/runs/${latest.id}`)
  assert.equal(optedOut.knowledge_enabled, false)
  assert.deepEqual(optedOut.context.knowledge_catalog, [])
  assert.deepEqual(optedOut.context.knowledge_index, [])
  assert.ok(!optedOut.knowledge_reads?.length)
  await browser.screenshot(path.join(output, 'knowledge-task-toggle.png'))
  mark('composer knowledge toggle persists an empty knowledge context while preserving other task capabilities')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, consoleErrors: browser.consoleErrors,
    note: 'scripted model fixture; not live model acceptance' }, null, 2))
  console.log('OUTPUT: ' + output)
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
