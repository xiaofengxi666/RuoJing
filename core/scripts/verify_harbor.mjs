// Run after npm --prefix web run build. Uses an isolated Web project, Edge and the production APIs.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'harbor-' + Date.now())
await mkdir(output, { recursive: true })
console.log('Evidence', output)
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const number = server.address().port
    server.close(() => resolve(number))
  })
})
const base = 'http://127.0.0.1:' + port, token = randomUUID()
// Keep lazy-loaded chunk URLs stable even when another local build refreshes web/dist.
const dist = path.join(output, 'dist')
await cp(path.resolve(process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist')), dist, { recursive: true })
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_WEB_DIST: dist,
  RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(env.RUOJING_PYTHON || path.join(root, '.venv/Scripts/python.exe'),
  ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
  { env, cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
for (const pipe of [server.stdout, server.stderr]) pipe.on('data', chunk => { log += chunk.toString() })

async function api(endpoint, body) {
  const response = await fetch(base + '/api' + endpoint, {
    method: body ? 'POST' : 'GET', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) throw Error(endpoint + ' ' + await response.text())
  return response.json()
}

// The sandbox relay and its nested srcdoc can be hosted in a separate renderer.
async function demoContext(send) {
  const targets = (await send('Target.getTargets')).targetInfos.filter(info => info.type === 'iframe')
  for (const target of [null, ...targets]) {
    const session = target && (await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId
    const frames = [(await send('Page.getFrameTree', {}, session || undefined)).frameTree]
    while (frames.length) {
      const { frame, childFrames } = frames.pop()
      frames.push(...(childFrames ?? []))
      if (frame.url !== 'about:srcdoc') continue
      const { executionContextId } = await send('Page.createIsolatedWorld',
        { frameId: frame.id, worldName: 'component-demo-acceptance' }, session || undefined)
      const inspect = async expression => {
        const result = await send('Runtime.evaluate', { contextId: executionContextId, expression, returnByValue: true }, session || undefined)
        assert.equal(result.exceptionDetails, undefined)
        return result.result.value
      }
      if (await inspect("!!document.querySelector('#sample > *')")) return inspect
    }
  }
  assert.fail('missing rendered component in the sandbox')
}

async function checkDemos(catalog, shot) {
  const { send, evaluate, waitFor, click } = browser
  const actions = {
    'mini-game-lobby': ['.mini-lobby__start', 'onStart'],
    'rpg-lobby-ui': ['.rpg-lobby__start', 'onStart'],
    'relic-gallery': ['[data-key=view-spark]', 'onInspect'],
    'save-slots': ['[data-key=slot-ocean]', 'onLoad'],
    'daily-signin': ['[data-key=day-book]', 'onClaim'],
    'hero-profile': ['[data-key=upgrade]', 'onLevelUp'],
    'battle-hud': ['[data-key=cast-dash]', 'onCast'],
    'voyage-map': ['[data-key=go]', 'onTravel'],
    'quest-board': ['[data-key=task-fish]', 'onClaim'],
    'relic-draft': ['[data-key=item-bell]', 'onChoose'],
    'scene-dialogue': ['[data-key=choice-whale]', 'onLine'],
    'travel-pack': ['[data-key=show-key]', 'onSelect'],
    'pause-settings': ['[data-key=motion]', 'onChange'],
    'effect-player': ['[data-key=play]', null],
    'tideline-battle': ['[data-key=speed]', 'onSpeed'],
    'tideline-crew': ['[data-key=unit-2]', 'onInspect'],
    'tideline-intel': ['[data-key=wave-2]', 'onWave'],
  }
  const ready = "!!document.querySelector('.game-component-demo-stage[data-status=ready]')"
  const viewport = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
  const motion = value => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value }] })
  await waitFor(`document.querySelectorAll('.game-component-try').length === ${Object.keys(actions).length}`, 'all demos')
  for (const { name, id, preview } of catalog.filter(item => item.preview)) {
    if (id === 'daily-signin') await viewport(1140, 668)
    await click('[aria-label="试用' + name + '"]')
    await waitFor(ready, name + ' mounted', 14000)
    await evaluate("Promise.all(document.querySelector('.game-component-demo').getAnimations().map(a => a.finished)).then(() => true)")
    const inspect = await demoContext(send)
    for (let attempt = 0; attempt < 20; attempt++) {
      if (await inspect(`innerWidth===${preview.width} && innerHeight===${preview.height}`)) break
      await sleep(50)
    }
    assert.deepEqual(await inspect('[innerWidth,innerHeight]'), [preview.width, preview.height])
    assert.ok(await inspect("document.querySelector('#sample > *').getBoundingClientRect().height > 100"), name + ' visible')
    const [selector, event] = actions[id]
    if (id === 'tideline-battle' || id === 'tideline-intel') {
      for (let i = 0; i < 50 && await inspect("!!document.querySelector('.rjt-loading')"); i++) await sleep(50)
      assert.ok(await inspect("document.querySelector('.rjt-map canvas').width > 200"), id + ' embedded textures')
    }
    if (id === 'relic-gallery') {
      assert.equal(await inspect("document.querySelector('.rjh-heading strong').textContent"), '星航图鉴')
    }
    if (id === 'rpg-lobby-ui' || id === 'mini-game-lobby') {
      assert.ok(await inspect("document.querySelector('.rpg-lobby__character, .mini-lobby__scene').naturalWidth > 0"))
    }
    if (id === 'scene-dialogue') {
      for (let i = 0; i < 50 && !await inspect("!!document.querySelector('[data-key=choice-whale]')"); i++) await sleep(50)
      assert.match(await inspect("document.querySelector('.rjh-speech').textContent"), /今晚，你想去哪里？/)
    }
    if (id === 'hero-profile' || id === 'daily-signin') {
      assert.ok(await inspect("getComputedStyle(document.querySelector('.rjh-figure')).backgroundImage.startsWith('url(')"))
    }
    await sleep(290)
    // A clipped CDP screenshot changes the emulated viewport during capture.
    // Keep both cross-process frames at the size where the user will click.
    await shot('demo-' + id)
    if (id === 'daily-signin') {
      assert.ok(await evaluate("document.querySelector('.game-component-demo iframe').getBoundingClientRect().width < 960"))
    }
    // Use real pointer input through both frame boundaries and the design-size transform.
    const interact = async (target, context = inspect, touch = false) => {
      const point = await context(`(() => {
        const button = document.querySelector(${JSON.stringify(target)})
        const r = button.getBoundingClientRect()
        const hit = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2)
        if (hit?.closest('button') !== button || button.disabled) return {target: button.dataset.key,disabled:button.disabled,hit:hit?.className}
        return [(r.x + r.width/2)/innerWidth, (r.y + r.height/2)/innerHeight]
      })()`)
      assert.ok(Array.isArray(point), JSON.stringify(point))
      const coords = await evaluate(`(() => {
        const r = document.querySelector('.game-component-demo iframe').getBoundingClientRect()
        return {x:r.left + r.width * ${point[0]}, y:r.top + r.height * ${point[1]}}
      })()`)
      if (touch) {
        await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ ...coords, id: 1 }] })
        await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
        return
      }
      await send('Input.dispatchMouseEvent', { type:'mouseMoved', ...coords })
      await sleep(180)
      for (const type of ['mousePressed', 'mouseReleased']) {
        await send('Input.dispatchMouseEvent', { type, ...coords, button: 'left', clickCount: 1 })
      }
    }
    const before = await inspect(`document.querySelector('${selector}').textContent`)
    await interact(selector)
    if (id === 'relic-draft') await interact('[data-key=confirm]')
    if (id === 'save-slots') {
      await interact('[data-key=load]')
      await interact('[data-key=load-ok]')
    }
    if (event) await waitFor(`document.querySelector('.game-component-demo-stage output').textContent.startsWith('${event}(')`, id + ' callback')
    else assert.notEqual(await inspect(`document.querySelector('${selector}').textContent`), before)
    const hasEffect = `(() => {
      const c = document.querySelector('.game-component-demo-stage canvas')
      return !!c && c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(v => v > 0)
    })()`
    if (['save-slots','daily-signin','relic-draft','hero-profile','quest-board','scene-dialogue','battle-hud'].includes(id)) {
      await waitFor(hasEffect, id + ' action effect')
    }
    if (id === 'daily-signin') {
      await motion('reduce')
      await waitFor("!document.querySelector('.game-component-demo-stage canvas')", 'stop active reward effect')
      await motion('no-preference')
    }
    if (id === 'battle-hud') {
      assert.match(await inspect("document.querySelector('.rjh-vitals').innerText"), /55 \/ 100/)
      await interact('[data-key=cast-tide]')
      await waitFor("document.querySelector('.game-component-demo-stage output').textContent.startsWith('onCast(\"tide\"')", 'star whale cast')
      await waitFor(hasEffect, 'star whale rendered')
      await sleep(660)
      await shot('demo-whale')
      await waitFor('!' + hasEffect, 'single pass ends')
    }
    if (id === 'travel-pack') {
      await interact('[data-key=show-herb]')
      await interact('[data-key=use]')
      assert.equal(await inspect("document.querySelector('[data-key=show-herb] small').textContent"), '4')
      await waitFor(hasEffect, id + ' heal feedback')
    }
    await click('.game-component-demo-tools button:nth-child(2)')
    await waitFor("document.querySelector('.game-component-demo iframe').width === '320'", id + ' narrow')
    await sleep(150)
    assert.deepEqual(await inspect('[innerWidth,innerHeight]'), [320, 568])
    if (id.startsWith('tideline-')) {
      assert.ok(await inspect(`[...document.querySelectorAll('.rjt-panel, .rjt-shell')].every(el =>
        el.clientWidth >= el.scrollWidth && el.clientHeight >= el.scrollHeight)`), id + ' narrow layout')
    }
    if (id === 'tideline-battle') {
      await interact('[data-key=cell-3-4]', inspect, true)
      assert.equal(await inspect("document.querySelector('[data-key=cell-3-4]').getAttribute('aria-pressed')"), 'true')
      for (const key of ['unit-2', 'cell-6-4', 'dir-2']) await interact('[data-key=' + key + ']', inspect, true)
      await waitFor("document.querySelector('.game-component-demo-stage output').innerText.startsWith('onDeploy(2, 6, 4, 2)')", 'touch deployment')
      assert.equal(await inspect("document.querySelector('[data-key=unit-2] small').textContent"), '在场')
    }
    if (id === 'hero-profile') {
      await viewport(390, 844)
      await motion('reduce')
      await click('.game-component-demo-tools button:last-child')
      await waitFor(ready, 'reduced motion demo mounted')
      const reloaded = await demoContext(send)
      await interact('[data-key=upgrade]', reloaded, true)
      await waitFor("document.querySelector('.game-component-demo-stage output').innerText.startsWith('onLevelUp(')", 'touch upgrade')
      assert.ok(await evaluate("!document.querySelector('.game-component-demo-stage canvas')"))
      await shot('demo-touch')
      await motion('no-preference')
      await viewport(1500, 1060)
    }
    if (id === 'voyage-map') {
      assert.ok(await inspect("document.querySelector('.rjh-heading').textContent.includes('听风礁')"))
      await shot('demo-narrow')
      await click('.game-component-demo-tools button:last-child')
      await waitFor(ready, name + ' reset')
      assert.ok(await (await demoContext(send))("document.querySelector('.rjh-heading').textContent.includes('灯港')"))
    }
    await click('.game-component-demo [aria-label="关闭弹窗"]')
    await waitFor("!document.querySelector('.game-component-demo')", id + ' closed')
    if (id === 'daily-signin') await viewport(1500, 1060)
    console.log('PASS interactive demo', id)
  }
}

async function checkTideline(catalog, shot) {
  const { send, evaluate, waitFor, click } = browser
  const items = catalog.filter(c => c.tags.includes('潮痕防线'))
  assert.equal(items.length, 3)
  const project = await api('/projects', { name: '潮痕组件验收', engine: 'web', dimension: '2d' })
  const endpoint = '/projects/' + project.id
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: base + '/#/components/' + project.id })
  await waitFor(`document.querySelector('[aria-label="目标项目"]')?.value === ${JSON.stringify(project.id)}`, 'component project')
  await waitFor("document.querySelectorAll('.game-component-cover img').length >= 3")
  await evaluate("[...document.querySelectorAll('.game-components-scopes button')].find(b => b.textContent.includes('潮痕防线')).click()")
  await waitFor("document.querySelectorAll('.game-component-card').length === 3")
  await evaluate("Promise.all([...document.querySelectorAll('.game-component-cover img')].map(el => el.decode())).then(() => true)")
  await shot('tideline-components')
  for (const { id, name } of items) {
    const install = '[data-component=' + id + '] .game-component-actions button.primary'
    await waitFor(`!document.querySelector('${install}').disabled`)
    await click(install)
    await waitFor(`document.querySelector('.game-components-notice')?.textContent.includes('${name}')`, 'install ' + id)
  }
  const { doc } = await api(endpoint + '/canvas')
  assert.deepEqual(doc.nodes.filter(n => n.type === 'component').map(n => n.data.component_id).sort(), items.map(c => c.id).sort())
  const slots = ['battle', 'crew', 'intel'].map((name, i) => ({
    id: name, name, component_id: 'tideline-' + name, x: 320 * i, y: 0, width: 320, height: 568,
  }))
  const layout = { slug: 'tideline', screen: { width: 960, height: 568 }, slots }
  const { url } = await api(endpoint + '/pages/preview', { layout })
  await send('Page.navigate', { url })
  const loaded = "document.querySelectorAll('.rjt-panel').length === 3 && !document.querySelector('.rjt-loading')"
  await waitFor(loaded, 'three components on a fresh canvas page')
  await shot('tideline-page')
  await evaluate(`(async () => {
    const { mountPage } = await import('./page.js')
    window.results = []
    window.casts = []
    window.tides = []
    window.page = mountPage(document.querySelector('#app'), {
      battle: {
        onWave: (stage, wave) => page.slots.intel.update({ stage, wave }),
        onBudget: budget => page.slots.crew.update({ budget }),
        onCast: id => casts.push(id),
        onTide: (x, y, swept) => tides.push([x, y, swept]),
        onFinish: (...args) => results.push(args)
      },
      crew: { onChoose: (id, dir) => page.slots.battle.select(id, dir) }
    })
    window.battle = page.slots.battle
  })()`)
  await waitFor(loaded, 'remounted page')
  const press = (key, slot = 'battle') => click('[data-slot=' + slot + '] [data-key=' + key + ']')
  await press('cell-3-2')
  assert.deepEqual(await evaluate('battle.state().gate'), { x: 3, y: 2 })
  assert.equal(await evaluate('battle.openGate(5, 3)'), false)
  assert.equal(await evaluate('battle.openGate(3, 4)'), true)
  assert.equal(await evaluate('battle.state().dp'), 34)
  await press('unit-2', 'crew')
  await press('rotate', 'crew')
  assert.deepEqual(await evaluate('page.slots.crew.current()'), { id: 2, dir: 3 })
  await press('choose', 'crew')
  assert.equal(await evaluate("document.querySelector('[data-key=cell-5-3]').disabled"), true)
  await press('cell-6-4')
  assert.equal(await evaluate("document.querySelector('[data-key=dir-3]').getAttribute('aria-pressed')"), 'true')
  await press('dir-2')
  await evaluate('battle.update({stage: 1, hints: false})')
  assert.equal(await evaluate('battle.state().dp'), 19)
  assert.equal(await evaluate("document.querySelector('[data-slot=crew] .rjt-bar b').textContent"), '费用 19')
  await press('unit-2')
  await press('recall')
  assert.equal(await evaluate('battle.state().dp'), 34)
  await press('drill')
  await press('pause')
  const tick = await evaluate('battle.state().tick')
  await sleep(240)
  assert.equal(await evaluate('battle.state().tick'), tick)
  await press('takeover')
  assert.equal(await evaluate("document.querySelector('[data-key=unit-2]').disabled"), false)
  await press('restart')
  await evaluate('battle.update({ speed: 3 })')
  await press('drill')
  await waitFor('results.length > 0', 'exercise completion', 45000)
  assert.deepEqual(await evaluate('results'), [[1, 3, 29, true]])
  assert.deepEqual(await evaluate('casts'), [1, 4, 0, 1, 4, 0])
  assert.deepEqual(await evaluate('[tides.length, tides[0], tides.at(-1)]'), [9, [3, 4, 1], [3, 2, 9]])
  assert.equal(await evaluate('page.slots.intel.current().wave'), 3)
  await press('again')
  await evaluate('battle.update({ stage: 3, supply: 5, durability: 8 })')
  assert.deepEqual(await evaluate('[battle.state().dp, battle.state().life]'), [53, 8])
  await evaluate('page.destroy()')
  assert.equal(await evaluate("document.querySelectorAll('.rjt-panel').length"), 0)
  console.log('PASS Tideline catalog, installation, canvas, deployment, takeover, star rating and wave sync')
}

try {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw Error(log)
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    await sleep(100)
  }
  const project = await api('/projects', { name: '灯港交互验收', engine: 'web', dimension: '2d' })
  const projectPath = '/projects/' + project.id
  const catalog = await api('/game-components')
  const packages = catalog.filter(item => item.tags.includes('灯港'))
  assert.equal(packages.length, 12)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge'), width: 1500, height: 1060 })
  const { send, evaluate, waitFor, click } = browser
  const shot = name => browser.screenshot(path.join(output, name + '.png'))
  const motion = value => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value }] })
  const size = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
  const press = key => click('[data-key="' + key + '"]')
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `if(location.origin === '${base}') sessionStorage.setItem('ruojing.session:${base}', '${token}')`,
  })
  await send('Page.navigate', { url: base + '/#/components' })
  await waitFor(`document.querySelectorAll('.game-component-cover img').length === ${catalog.filter(c => c.preview).length}`, 'all catalog covers')
  await evaluate("Promise.all([...document.querySelectorAll('.game-component-cover img')].map(el => { el.loading = 'eager'; return el.decode() })).then(() => true)")
  await shot('all-components')
  await click('.game-components-scopes button:nth-child(2)')
  await waitFor("document.querySelectorAll('.game-component-card').length === 12", 'harbor catalog filter')
  await shot('harbor-components')
  await click('[data-component=relic-gallery] .game-component-try')
  const mounted = title => waitFor(`document.querySelector('.game-component-demo .modal-title')?.textContent === '${title}' &&
    !!document.querySelector('.game-component-demo-stage[data-status=ready]')`, title + ' switch')
  await mounted('星航图鉴')
  await click('.game-component-demo-tools button:nth-child(2)')
  await click('[aria-label="上一个组件"]')
  await mounted('透明特效播放器')
  assert.equal(await evaluate("document.querySelector('.game-component-demo-nav span').textContent"), '12 / 12')
  assert.equal(await evaluate("document.querySelector('.game-component-demo iframe').width"), '320')
  await click('[aria-label="下一个组件"]')
  await mounted('星航图鉴')
  assert.equal(await evaluate("document.querySelector('.game-component-demo-nav span').textContent"), '1 / 12')
  await click('.game-component-demo [aria-label="关闭弹窗"]')
  console.log('PASS filtered demo navigation, wraparound and retained screen size')
  await click('.game-components-scopes button:first-child')
  await checkDemos(catalog, shot)
  assert.deepEqual(await api(projectPath + '/components'), [])

  // Import a large package twice. An edited copy is installable but only the
  // unchanged catalog version can keep its cover and use the built-in demo.
  const map = packages.find(item => item.id === 'voyage-map')
  const { root: documentNode } = await send('DOM.getDocument')
  const { nodeId } = await send('DOM.querySelector', { nodeId: documentNode.nodeId, selector: '.game-components-page input[type=file]' })
  const importManifest = async component => {
    const file = path.join(output, component.name + '.json')
    await writeFile(file, JSON.stringify(component, null, 2))
    await send('DOM.setFileInputFiles', { nodeId, files: [file] })
    await waitFor(`document.querySelector('.game-components-notice')?.textContent.includes(${JSON.stringify(component.name)})`, 'import ' + component.name)
  }
  await importManifest({ ...map, name: '航线地图自定义版' })
  assert.equal(await evaluate("!!document.querySelector('[data-component=voyage-map] .game-component-try')"), false)
  await importManifest(map)
  await click('[data-component=voyage-map] .game-component-try')
  await mounted(map.name)
  await click('.game-component-demo [aria-label="关闭弹窗"]')
  console.log('PASS importing a modified manifest and restoring the original demo')

  await send('Page.navigate', { url: base + '/#/effects/own' })
  await waitFor("!!document.querySelector('.pfx-categories button')", 'effect list', 35000)
  await evaluate("[...document.querySelectorAll('.pfx-categories button')].find(b => b.textContent.startsWith('灯港')).click()")
  await waitFor("document.querySelectorAll('.pfx-card-main').length === 12", 'harbor filter')
  const names = await evaluate("[...document.querySelectorAll('.pfx-card-main strong')].map(el => el.textContent)")
  for (const [index, name] of names.entries()) {
    await click('[aria-label="选择' + name + '"]')
    await waitFor(`document.querySelector('.pfx-detail-heading h2')?.textContent === '${name}'`, name)
    if (name === '星鲸跃潮') await shot('effects')
    if (name === '踏浪水花') await click('.pfx-settings input[type="checkbox"]')
    await click('.pfx-project button.primary')
    await waitFor(`document.querySelector('[aria-label="恢复已保存特效"]')?.options.length === ${index + 2} || !!document.querySelector('.pfx-error')`,
      name + ' atlas upload', 120000)
    assert.equal(await evaluate("document.querySelector('.pfx-error')?.innerText || ''"), '')
    if (name === '踏浪水花') await click('.pfx-settings input[type="checkbox"]')
  }
  const assets = await api(projectPath + '/assets')
  assert.equal(assets.length, 12)
  assert.deepEqual(assets.find(asset => asset.meta.pixel_effect.name === '踏浪水花').meta.pixel_effect.origin, [60, 54])
  const koi = assets.find(asset => asset.meta.pixel_effect.name === '双鲤游印')
  await writeFile(path.join(output, 'sheets.json'), JSON.stringify(assets.map(asset => asset.meta.pixel_effect), null, 2))
  console.log('PASS all twelve sheet uploads')

  await click('[aria-label="资产与产物导航"] button:last-child')
  await waitFor("document.querySelectorAll('.game-component-try').length >= 12", 'interactive catalog')
  await waitFor("document.querySelectorAll('[data-component=effect-player] input[type=checkbox]').length === 12", 'project atlases')
  const search = '.game-components-search input'
  await click(search)
  await send('Input.insertText', { text: '灯港' })
  await waitFor("document.querySelectorAll('.game-component-card').length === 12", 'component search')
  await shot('catalog')
  const card = '[data-component="effect-player"]'
  await click(card + ' .game-component-links summary')
  await evaluate(`[...document.querySelectorAll('${card} .game-component-effects label')].find(label => label.textContent.includes('双鲤游印')).querySelector('input').click()`)
  await click(card + ' .game-component-actions button.primary')
  await waitFor("!!document.querySelector('.game-components-notice,.game-components-error')", 'player installation')
  const doc = (await api(projectPath + '/canvas')).doc
  const player = doc?.nodes.find(node => node.type === 'component' && node.data.component_id === 'effect-player')
  assert.equal(player?.data.params.image, koi.id)
  assert.equal(player.data.params.sheet.frames, 120)
  await click('.game-components-scopes button:last-child')
  await waitFor("document.querySelectorAll('.game-component-card').length === 1 && !!document.querySelector('[data-component=effect-player]')", 'installed filter')
  console.log('PASS catalog demo, asset link and component canvas node')
  for (const component of packages) {
    if (component.id !== 'effect-player') await api(projectPath + '/components', { component })
  }

  await send('Page.navigate', { url: base + '/#/effects/arena' })
  await waitFor("!!document.querySelector('.arena-view canvas')", 'WebGL arena', 30000)
  for (const name of ['鸣钟震波', '星鲸跃潮']) {
    assert.ok(await evaluate(`[...document.querySelectorAll('.arena-skills button')].some(el => {
      if (el.textContent !== '${name}') return false
      el.click()
      return true
    })`))
    await waitFor("!!document.querySelector('.arena-combo')", 'arena hit', 30000)
    await sleep(350)
    await shot('arena-' + name)
  }
  console.log('PASS both arena casts')

  for (const component of packages) {
    for (const narrow of [true, false]) {
      const { id, preview } = component
      const width = narrow ? 320 : preview.width, height = narrow ? 568 : preview.height
      const params = id === 'effect-player' ? player.data.params : {}
      const { url } = await api(projectPath + '/components/' + id + '/preview', { width, height, params })
      await size(width, height)
      await send('Page.navigate', { url })
      await waitFor(`location.href === ${JSON.stringify(url)} && !!document.querySelector('.rjh-panel')`, id + ' preview', 15000)
      await evaluate('document.fonts.ready.then(() => true)')
      await sleep(id === 'scene-dialogue' ? 900 : 320)
      await shot(id + (narrow ? '-narrow' : ''))
      const layout = await evaluate(`(() => {
        const panel = document.querySelector('.rjh-panel')
        return [panel.clientWidth, panel.scrollWidth, panel.clientHeight, panel.scrollHeight]
      })()`)
      console.log(id, layout)
      assert.ok(layout[1] <= layout[0] + 1, 'horizontal overflow ' + id)
      assert.ok(layout[3] <= layout[2] + 1, 'vertical overflow ' + id + ' at ' + width)
      const accessible = await evaluate(`[...document.querySelectorAll('button')].filter(el=>!el.getAttribute('aria-label') && !el.innerText.trim() && !el.hidden && el.offsetWidth).length`)
      assert.equal(accessible, 0, id + ' unlabeled buttons')
      if (id === 'daily-signin') {
        await press('theme')
        assert.ok(await evaluate("document.querySelector('.rjh-signin').classList.contains('poster')"))
        await sleep(230)
        await shot('daily-poster' + (narrow ? '-narrow' : ''))
        await press('theme')
      }
      if (id === 'relic-draft') {
        await press('item-moon')
        await sleep(240)
        await shot('relic-draft-selected' + (narrow ? '-narrow' : ''))
      }
      if (narrow && id === 'save-slots') {
        await press('slot-ocean')
        await press('rename')
        await send('Input.insertText', { text: '归航' })
        await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
        assert.equal(await evaluate("document.querySelector('.rjh-save-top strong').textContent"), '归航')
        await press('load')
        await shot('save-confirm-narrow')
        assert.ok(await evaluate("document.querySelector('[data-key=load-ok]').getBoundingClientRect().bottom <= innerHeight"))
        await press('load-ok')
        assert.equal(await evaluate("document.querySelector('.rjh-save[aria-current=true] b').textContent"), '归航')
      }
      if (narrow) continue

      // Re-mount the actual generated page with observable game callbacks.
      const events = component.interfaces.flatMap(line => line.match(/\bon[A-Z]\w{0,36}\b/g) || [])
      await evaluate(`(async () => {
        const { mountPage, PAGE } = await import('./page.js')
        window.calls = []
        const callbacks = Object.fromEntries(${JSON.stringify(events)}.map(name => [name, (...args) => { calls.push([name, ...args]) }]))
        const slot = PAGE.slots[0]
        const param = ${JSON.stringify(({ 'scene-dialogue': 'speed', 'battle-hud': 'name', 'effect-player': 'anchorX' })[id] || 'title')}
        const ref = { node_id: 'test', item_id: param }
        slot.bindings = { [param]: { $ref: ref } }
        let value = slot.options[param]
        const runtime = {
          get() { return value },
          subscribe(listener) {
            window.changeBound = next => { value = next; listener(ref) }
            return () => { delete window.changeBound }
          },
        }
        window.page = mountPage(document.querySelector('#app'), { preview: callbacks }, runtime)
        window.instance = page.slots.preview
      })()`)
      const calls = () => evaluate('window.calls')
      const disabled = key => evaluate(`document.querySelector('[data-key="${key}"]').disabled`)
      switch (id) {
        case 'daily-signin':
          assert.equal(await disabled('day-gem'), true)
          assert.equal(await disabled('day-spark'), true)
          await press('day-book')
          await evaluate("changeBound('今日签到')")
          assert.equal(await disabled('day-book'), true)
          assert.deepEqual(await evaluate('instance.claimed()'), ['ticket', 'gem', 'book'])
          assert.deepEqual(await calls(), [['onClaim', 'book', 3]])
          await evaluate("instance.update({days:7, onClaim:()=>false})")
          await press('day-spark')
          assert.equal(await disabled('day-spark'), false)
          await evaluate("instance.update({ended:true})")
          assert.equal(await disabled('day-spark'), true)
          break
        case 'hero-profile':
          await press('hero-fox')
          await evaluate("window.currentPortrait=document.querySelector('.rjh-figure');true")
          await press('skill-1')
          await press('upgrade')
          assert.ok(await evaluate("document.querySelector('.rjh-figure') === window.currentPortrait && !currentPortrait.classList.contains('rjh-enter')"))
          await evaluate("changeBound('队员详情')")
          assert.deepEqual(await calls(), [['onSelect','fox'],['onLevelUp','fox',27,3]])
          assert.deepEqual(await evaluate('(()=>{const {heroes,books}=instance.state();return [books, heroes[1].level,heroes[1].hp]})()'),[15,27,1793])
          await evaluate("instance.update({onLevelUp:()=>false})")
          await press('upgrade')
          assert.equal(await evaluate('instance.state().books'), 15)
          await evaluate('instance.update({books:0})')
          assert.equal(await disabled('upgrade'), true)
          await press('hero-whale')
          assert.equal(await evaluate("instance.state().activeId"), 'whale')
          break
        case 'relic-gallery':
          await press('view-spark')
          await press('favorite')
          await evaluate("changeBound('已发现')")
          assert.deepEqual(await calls(), [['onInspect','spark'],['onFavorite','spark',true]])
          assert.deepEqual(await evaluate('instance.favorites()'), ['moon','spark'])
          await press('back')
          await press('next')
          await press('view-shield')
          assert.equal(await evaluate("!!document.querySelector('[data-key=favorite]')"), false)
          await press('back')
          await press('group-favorite')
          assert.equal(await evaluate("document.querySelectorAll('.rjh-exhibit').length"), 2)
          break
        case 'save-slots':
          await press('slot-ocean')
          assert.equal(await evaluate('instance.current()'), 'moon')
          await press('list-relics')
          await press('rename')
          await evaluate("document.querySelector('.rjh-rename input').value='月夜新航程'")
          await press('rename-ok')
          assert.equal(await evaluate('instance.slots()[2].name'), '月夜新航程')
          await press('load'); await press('cancel')
          assert.equal(await evaluate('instance.current()'), 'moon')
          await press('load')
          await shot('save-confirm')
          await press('load-ok')
          await evaluate("changeBound('切换航行记录')")
          assert.equal(await evaluate('instance.current()'), 'ocean')
          assert.deepEqual(await calls(), [['onRename','ocean','月夜新航程'], ['onLoad','ocean','moon']])
          assert.equal(await disabled('load'), true)
          break
        case 'battle-hud':
          assert.equal(await disabled('cast-ward'), true)
          await press('cast-dash')
          assert.equal(await disabled('cast-dash'), true)
          await evaluate('instance.update({paused:true});instance.resetCooldowns()')
          assert.equal(await disabled('cast-dash'), true)
          await evaluate('instance.update({paused:false,energy:90})')
          assert.equal(await disabled('cast-ward'), false)
          assert.deepEqual(await calls(), [['onCast', 'dash', 10]])
          await evaluate('instance.update({transparent:true})')
          assert.equal(await evaluate("getComputedStyle(document.querySelector('.rj-page__slot')).pointerEvents"), 'none')
          assert.equal(await evaluate("getComputedStyle(document.querySelector('[data-key=cast-dash]')).pointerEvents"), 'auto')
          break
        case 'voyage-map':
          assert.equal(await disabled('pin-isle'), true)
          await press('route-garden'); await press('go')
          await evaluate("changeBound('新航线')")
          assert.equal(await evaluate('instance.current()'), 'garden')
          assert.equal(await evaluate("document.querySelector('.rjh-heading strong').textContent"), '新航线')
          await press('pin-isle'); await press('go')
          assert.equal(await evaluate('instance.current()'), 'isle')
          assert.deepEqual(await calls(), [['onTravel', 'garden', 'harbor'], ['onTravel', 'isle', 'garden'], ['onArrive', 'isle']])
          break
        case 'quest-board':
          await press('task-fish')
          await evaluate("changeBound('新委托')")
          assert.equal(await disabled('task-fish'), true)
          assert.deepEqual(await evaluate('instance.claimed()'), ['chart', 'fish'])
          await press('task-lights')
          assert.deepEqual(await calls(), [['onClaim', 'fish'], ['onTrack', '']])
          break
        case 'relic-draft':
          assert.equal(await disabled('confirm'), true)
          await press('compact')
          assert.equal(await evaluate("document.querySelector('[data-key=compact]').getAttribute('aria-checked')"),'true')
          await press('item-moon'); await press('item-bell'); await press('confirm')
          await evaluate("changeBound('已领取')")
          assert.equal(await disabled('confirm'), true)
          assert.equal(await evaluate('instance.choice()'), 'bell')
          assert.deepEqual(await calls(), [['onChoose', 'bell', 3]])
          await evaluate('instance.update({round:4})')
          assert.equal(await disabled('item-leaf'), false)
          break
        case 'scene-dialogue':
          await evaluate('changeBound(250)')
          assert.ok(await evaluate("!!document.querySelector('[data-key=skip]')"))
          await motion('reduce')
          await waitFor("!!document.querySelector('[data-key=choice-whale]')", 'finish dialogue on motion change', 1500)
          await motion('no-preference')
          await press('choice-whale')
          await evaluate('changeBound(0)')
          assert.match(await evaluate("document.querySelector('.rjh-speech').textContent"), /星鲸会从月影里跃出/)
          await press('advance')
          await evaluate('instance.finishTyping()')
          await press('advance')
          assert.deepEqual(await calls(), [['onChoice', 'whale', 'start'], ['onLine', 'bay'], ['onLine', 'bye'], ['onEnd', 'bye']])
          break
        case 'travel-pack':
          await press('show-key')
          assert.equal(await disabled('use'), true)
          await press('show-herb'); await press('use')
          assert.deepEqual(await calls(), [['onSelect', 'key'], ['onSelect', 'herb'], ['onUse', 'herb']])
          break
        case 'pause-settings':
          await press('motion')
          await evaluate("changeBound('已暂停')")
          assert.equal(await evaluate('instance.settings().reducedMotion'), true)
          await press('reset'); await press('restart'); await press('cancel')
          await press('restart'); await press('confirm'); await press('resume')
          assert.deepEqual((await calls()).map(call => call[0]), ['onChange', 'onChange', 'onRestart', 'onResume'])
          break
        case 'effect-player':
          await waitFor("document.querySelector('.rjh-status')?.textContent === '双鲤游印'", 'linked image load')
          await evaluate('instance.seek(33)')
          await evaluate('changeBound(48)')
          assert.equal(await evaluate("document.querySelector('[data-key=play]').textContent"), '播放')
          assert.equal(await evaluate("document.querySelector('output').textContent"), '34 / 120')
          assert.ok(await evaluate(`(() => { const c = document.querySelector('canvas')
            return c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(n => n > 0) })()`))
          await press('replay')
          await waitFor("document.querySelector('[data-key=play]').textContent === '暂停'", 'replay')
          await motion('reduce')
          await waitFor("document.querySelector('[data-key=play]').textContent === '播放'", 'motion preference pauses the player')
          await press('play')
          assert.equal(await evaluate("document.querySelector('[data-key=play]').textContent"), '暂停')
          await motion('no-preference')
          await evaluate(`(() => {
            window.hasPixels = () => {
              const c = document.querySelector('canvas')
              return c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(n => n > 0)
            }
            instance.update({image:null, sheet:null, controls:false, autoplay:false, once:true})
          })()`)
          assert.equal(await evaluate('hasPixels()'), false)
          assert.equal(await evaluate("getComputedStyle(document.querySelector('.rj-page__slot')).pointerEvents"), 'none')
          await evaluate('instance.replay()')
          assert.equal(await evaluate('hasPixels()'), true)
          await motion('reduce')
          await waitFor('!hasPixels()', 'clear passive effect on motion change', 1100)
          assert.deepEqual(await calls(), [])
          await evaluate('instance.replay()')
          assert.equal(await evaluate('hasPixels()'), true)
          await waitFor('calls.length === 1', 'one complete cycle')
          await motion('no-preference')
          assert.equal(await evaluate('hasPixels()'), false)
          assert.deepEqual(await calls(), [['onFinish']])
          break
      }
      await evaluate('page.destroy()')
      assert.equal(await evaluate("typeof window.changeBound"), 'undefined')
      assert.equal(await evaluate("document.querySelectorAll('.rjh-panel').length"), 0)
    }
  }
  await checkTideline(catalog, shot)
  assert.deepEqual(browser.consoleErrors, [])
  assert.deepEqual(browser.errors, [])
  console.log('PASS all twelve installed components, phone and design sizes, callbacks and disposal')
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    console.error(browser.errors, browser.consoleErrors)
  }
  console.error(log.slice(-1800))
  throw error
} finally {
  await browser?.close()
  server.kill()
}
