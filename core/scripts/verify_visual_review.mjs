// Browser acceptance for the controlled visual-review fixture, using the built product UI.
import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { openBrowser } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((all, value, i, values) => {
  if (value.startsWith('--')) all.push([value.slice(2), values[i + 1]])
  return all
}, []))
if (!args.browser || !args.output || !args['pair-code']) throw Error('--browser, --output and --pair-code are required')
const output = path.resolve(args.output), base = args.base || 'http://127.0.0.1:18891'
const manifest = JSON.parse(await readFile(path.join(output, 'manifest.json'), 'utf8'))
const response = await fetch(base + '/api/access/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: args['pair-code'] }) })
assert.ok(response.ok, `Fixture pairing failed: ${response.status}`)
const session = await response.json()
const browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'browser') })
// The initial realtime connection can replace the first HTTP snapshot. Open only
// after the requested panel and its images survive that refresh.
const openTask = async title => {
  await browser.waitFor("!!document.querySelector('.live-state.online')", 'realtime connection ready')
  await browser.waitFor(`(async () => {
    const card=Array.from(document.querySelectorAll('.task-card')).find(el=>el.querySelector('.task-title')?.textContent===${JSON.stringify(title)});
    const toggle=card?.querySelector('.task-toggle');
    if (!toggle) return false;
    if (toggle.getAttribute('aria-expanded')!=='true') { toggle.click(); return false; }
    const record=card.querySelector('.playtest-record');
    if (!record) return false;
    record.open=true;
    const panel=record.querySelector('.visual-review');
    panel?.scrollIntoView({block:'start'});
    const images=Array.from(record.querySelectorAll('.visual-image img'));
    if (!panel || !images.length || !images.every(img=>img.complete && img.naturalWidth>0)) return false;
    await new Promise(resolve=>setTimeout(resolve,300));
    return panel.isConnected && record.open;
  })()`, `${title}: stable panel and authorized images`)
}
try {
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window===top && location.origin===${JSON.stringify(base)}) {
    sessionStorage.setItem('ruojing.session:'+location.origin, ${JSON.stringify(session.token)});
    localStorage.setItem('ruojing.lastProject', ${JSON.stringify(manifest.project_id)});
    localStorage.setItem('ruojing.view','project'); localStorage.setItem('ruojing.tab','team');
  }` })
  await browser.send('Page.navigate', { url: base })
  await openTask('本轮视觉对照')
  assert.equal(await browser.evaluate("document.querySelector('.visual-review').querySelectorAll('svg[onload]').length"), 0)
  assert.ok(await browser.evaluate("document.querySelector('.visual-review').innerText.includes('<svg onload=alert(1)>')"))
  await browser.click('.visual-issue-button')
  assert.equal(await browser.evaluate("document.querySelectorAll('.visual-region').length"), 1)
  await browser.evaluate("document.querySelector('.visual-review').scrollIntoView({block:'start'})")
  await browser.screenshot(path.join(output, 'desktop.png'))
  await browser.click('.visual-check input')
  assert.equal(await browser.evaluate("document.querySelectorAll('.visual-overlay').length"), 1)
  await browser.evaluate("(() => { const el=document.querySelector('[aria-label=\"同步缩放\"]'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'2'); el.dispatchEvent(new Event('input',{bubbles:true})); el.dispatchEvent(new Event('change',{bubbles:true})); })()")
  await browser.waitFor("document.querySelector('.visual-image').style.width==='200%'", 'zoom changes image size')
  await browser.click('.visual-check input')
  await browser.evaluate("(() => { const el=Array.from(document.querySelectorAll('.visual-controls label')).find(el=>el.innerText.includes('对照来源')).querySelector('select'); el.value='previous'; el.dispatchEvent(new Event('change',{bubbles:true})); })()")
  await browser.waitFor("document.querySelector('.visual-review').innerText.includes('修复前')", 'previous revision comparison')
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await browser.evaluate("document.querySelector('.visual-review').scrollIntoView({block:'start'})")
  assert.ok(await browser.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), 'mobile has no page overflow')
  // Show the unzoomed mobile pair in the saved evidence after checking zoom.
  await browser.evaluate("(() => { const el=document.querySelector('[aria-label=\"同步缩放\"]'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'1'); el.dispatchEvent(new Event('input',{bubbles:true})); el.dispatchEvent(new Event('change',{bubbles:true})); })()")
  await browser.screenshot(path.join(output, 'mobile.png'))
  await browser.evaluate("Array.from(document.querySelectorAll('.visual-feedback button')).find(el=>el.textContent==='要求修改').click()")
  await browser.waitFor("document.querySelector('.visual-review').innerText.includes('已发送补充要求')", 'feedback saved')
  const saved = await fetch(base + `/api/runs/${manifest.run_id}`, { headers: { Authorization: `Bearer ${session.token}` } }).then(r=>r.json())
  assert.ok(saved.steering.some(item=>item.text.includes('这处差异需要修改') && item.text.includes('证据 pt_')))
  const decision = saved.steering.find(item=>item.visual_decision?.action==='request_change')
  assert.ok(decision?.visual_decision.frame_sha256 && decision.visual_decision.actor==='user')
  await browser.send('Page.reload')
  await openTask('本轮视觉对照')
  await browser.waitFor("document.querySelector('.visual-review').innerText.includes('用户要求修改')", 'structured decision persists after reload')
  await browser.click('.visual-issue-button')
  await browser.evaluate("(() => { const el=document.querySelector('.visual-feedback input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'接受背景星点的差异，按钮布局仍须修改'); el.dispatchEvent(new Event('input',{bubbles:true})); })()")
  await browser.evaluate("Array.from(document.querySelectorAll('.visual-feedback button')).find(el=>el.textContent==='接受差异并反馈').click()")
  await browser.waitFor("document.querySelector('.visual-review').innerText.includes('用户接受差异')", 'second decision visible')
  const updated = await fetch(base + `/api/runs/${manifest.run_id}`, { headers: { Authorization: `Bearer ${session.token}` } }).then(r=>r.json())
  assert.equal(updated.steering.filter(item=>item.visual_decision).length, 2)
  assert.ok(updated.steering.some(item=>item.visual_decision?.reason==='接受背景星点的差异，按钮布局仍须修改'))
  assert.equal(updated.tasks.find(item=>item.id==='visual_current').experience.passed, false)
  await browser.evaluate("document.querySelector('.visual-issues').scrollIntoView({block:'center'})")
  assert.ok(await browser.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), 'feedback form fits mobile')
  await browser.screenshot(path.join(output, 'decisions-mobile.png'))
  await browser.evaluate("Array.from(document.querySelectorAll('.task-card')).find(el=>el.innerText.includes('本轮视觉对照')).querySelector('.task-toggle').click()")
  await openTask('预设截图标注')
  await browser.waitFor("document.querySelector('.playtest-record').innerText.includes('预设视觉场景')", 'preset label visible')
  const presetText = await browser.evaluate("document.querySelector('.playtest-record').innerText")
  for (const value of ['level_1 / hurt', '镜头 front', '400 ms', '真实操作另行验收', '预设状态检查通过']) assert.ok(presetText.includes(value), value)
  await browser.evaluate("document.querySelector('.playtest-record').scrollIntoView({block:'start'})")
  assert.ok(await browser.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), 'preset evidence fits mobile')
  await browser.screenshot(path.join(output, 'preset-mobile.png'))
  await browser.evaluate("(() => { const el=Array.from(document.querySelectorAll('.visual-controls label')).find(el=>el.innerText.includes('对照来源')).querySelector('select'); el.value='previous'; el.dispatchEvent(new Event('change',{bubbles:true})); })()")
  await browser.waitFor("!!document.querySelector('.visual-pixel-diff')", 'controlled pixel comparison visible')
  await browser.click('.visual-pixel-diff input')
  await browser.waitFor("Array.from(document.querySelectorAll('.visual-pixel-diff img')).some(img=>img.complete && img.naturalWidth>0)", 'pixel heatmap loads')
  assert.ok(await browser.evaluate("document.querySelector('.visual-pixel-diff').innerText.includes('不代表问题或改善')"))
  await browser.evaluate("document.querySelector('.visual-pixel-diff').scrollIntoView({block:'start'})")
  assert.ok(await browser.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), 'pixel comparison fits mobile')
  await browser.screenshot(path.join(output, 'pixel-diff-mobile.png'))
  assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors))
  assert.equal(browser.consoleErrors.length, 0, JSON.stringify(browser.consoleErrors))
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ passed: true, checks: ['reference comparison', 'authorized images', 'text escaping', 'issue highlighting', 'overlay', 'zoom', 'previous revision', 'mobile layout', 'structured decisions survive reload', 'decision reasons', 'old verdict remains immutable', 'controlled scene metadata and interaction limitation', 'controlled pixel heatmap and limitation', 'no browser errors'] }, null, 2))
  console.log('Visual review browser acceptance passed.')
} catch (error) {
  await browser.screenshot(path.join(output, 'failure.png'))
  await writeFile(path.join(output, 'failure.txt'), await browser.evaluate('document.body.innerText'))
  throw error
} finally { await browser.close() }
