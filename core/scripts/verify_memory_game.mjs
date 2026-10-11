// Black-box interaction acceptance for the game produced by validate_game_workflow.py.
// Uses visible card labels and real browser input; never reads or changes the game's JS state.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, index, all) => {
  if (value.startsWith('--')) pairs.push([value.slice(2), all[index + 1]])
  return pairs
}, []))
if (!args.game || !args.browser || !args.output) throw Error('Required: --game <directory> --browser <Chromium> --output <directory>')
const output = path.resolve(args.output)
await mkdir(output, { recursive: true })
const port = Number(args.port ?? 18877)
const base = `http://127.0.0.1:${port}`
const server = spawn(process.env.PYTHON ?? 'python', ['-B', '-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', path.resolve(args.game)], {
  windowsHide: true, stdio: 'ignore',
})
let browser
const checks = []
const mark = name => { checks.push(name); console.log(`PASS: ${name}`) }
try {
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(base)).ok) break } catch {}
    if (server.exitCode !== null) throw Error('Static game server failed')
    await sleep(100)
  }
  browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome') })
  const { send, evaluate, waitFor, click } = browser
  const visible = selector => `!!document.querySelector(${JSON.stringify(selector)}) && !document.querySelector(${JSON.stringify(selector)}).hidden && document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect().height > 0`
  const card = i => `#board button:nth-child(${i + 1})`
  const labels = () => evaluate(`[...document.querySelectorAll('#board button')].map(el=>({label:el.getAttribute('aria-label') ?? el.textContent, disabled:el.disabled, text:el.textContent}))`)
  const face = item => item.label.match(/恒星|月球|太阳|彗星|行星|火箭/)?.[0]
  const flip = async (i, touch = false) => {
    await click(card(i), touch)
    return face((await labels())[i])
  }
  await send('Page.navigate', { url: base + '/index.html' })
  await waitFor(visible('#start'), 'start instructions')
  await waitFor(`document.readyState === 'complete'`, 'game modules loaded')
  assert.match(await evaluate('document.body.innerText'), /45/)
  await browser.screenshot(path.join(output, 'intro-desktop.png'))
  await click('#start')
  await waitFor(`document.querySelectorAll('#board button').length === 12`)
  assert.equal(await evaluate(`document.querySelector('#moves').textContent.trim()`), '0')
  assert.equal(await evaluate(`document.querySelector('#pairs').textContent.trim()`), '0')
  assert.ok((await labels()).every(item => !face(item)), 'covered card labels must not reveal answers')
  mark('start and 12 hidden accessible cards')

  // Focus a real button and dispatch keyboard events, rather than invoking game handlers.
  await evaluate(`document.querySelector(${JSON.stringify(card(0))}).focus()`)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r', unmodifiedText: '\r' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  await waitFor(`document.querySelector(${JSON.stringify(card(0))}).getAttribute('aria-label').match(/恒星|月球|太阳|彗星|行星|火箭/)`)
  assert.equal(await evaluate(`document.querySelector('#moves').textContent.trim()`), '0')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32, text: ' ', unmodifiedText: ' ' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 })
  assert.equal(await evaluate(`document.querySelector('#moves').textContent.trim()`), '0', 'same card must not count twice')
  await evaluate(`document.querySelector(${JSON.stringify(card(1))}).focus()`)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32, text: ' ', unmodifiedText: ' ' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 })
  assert.ok(face((await labels())[1]), 'Space flips another card')
  assert.equal(await evaluate(`document.querySelector('#moves').textContent.trim()`), '1')
  await sleep(1000)
  mark('keyboard activation and duplicate-card guard')

  await click('#pause')
  await waitFor(visible('#pause-panel'), 'manual pause')
  const frozen = await evaluate(`document.querySelector('#time').textContent`)
  await sleep(1400)
  assert.equal(await evaluate(`document.querySelector('#time').textContent`), frozen)
  await click('#resume')
  await waitFor(`document.querySelector('#pause-panel').hidden`)
  mark('pause freezes timer and resumes explicitly')
  // Blur uses the browser's DOM lifecycle event, without touching game internals.
  await evaluate(`window.dispatchEvent(new Event('blur'))`)
  await waitFor(visible('#pause-panel'), 'blur pause')
  const blurTime = await evaluate(`document.querySelector('#time').textContent`)
  await sleep(1300)
  await evaluate(`window.dispatchEvent(new Event('focus'))`)
  assert.equal(await evaluate(`document.querySelector('#time').textContent`), blurTime)
  assert.equal(await evaluate(`document.querySelector('#pause-panel').hidden`), false)
  await click('#resume')
  mark('blur event pauses and focus does not auto-resume')

  await click('#restart')
  await waitFor(`document.querySelector('#moves').textContent.trim() === '0' && document.querySelector('#pairs').textContent.trim() === '0'`)
  await browser.screenshot(path.join(output, 'game-desktop.png'))
  // Learn faces only after physically turning cards over, like a player taking notes.
  const memory = new Map(), matched = new Set()
  let mismatches = 0
  for (let turn = 0; turn < 28 && matched.size < 12; turn++) {
    const remaining = Array.from({ length: 12 }, (_, i) => i).filter(i => !matched.has(i))
    let pair = null
    for (const a of remaining) {
      const b = remaining.find(i => i !== a && memory.has(a) && memory.get(i) === memory.get(a))
      if (b !== undefined) { pair = [a, b]; break }
    }
    const a = pair?.[0] ?? remaining.find(i => !memory.has(i)) ?? remaining[0]
    const first = await flip(a)
    assert.ok(first, `card ${a} flips`)
    memory.set(a, first)
    const known = remaining.find(i => i !== a && memory.get(i) === first)
    const b = pair?.[1] ?? known ?? remaining.find(i => i !== a && !memory.has(i)) ?? remaining.find(i => i !== a)
    const second = await flip(b)
    assert.ok(second, `card ${b} flips`)
    memory.set(b, second)
    if (first === second) {
      matched.add(a); matched.add(b)
      await waitFor(`Number(document.querySelector('#pairs').textContent) === ${matched.size / 2}`)
    } else {
      mismatches++
      const third = remaining.find(i => i !== a && i !== b)
      if (third !== undefined) {
        await click(card(third))
        assert.equal(face((await labels())[third]), undefined, 'third card is locked during mismatch')
      }
      if (mismatches === 1) {
        await click('#pause')
        const pausedLabels = await labels()
        const pausedTime = await evaluate(`document.querySelector('#time').textContent`)
        await sleep(1200)
        assert.deepEqual(await labels(), pausedLabels, 'mismatched cards stay unchanged while paused')
        assert.equal(await evaluate(`document.querySelector('#time').textContent`), pausedTime)
        await click('#resume')
        assert.equal(face((await labels())[a]), first, 'resume retains the unfinished mismatch delay')
        mark('pause also freezes the mismatch delay')
      }
      await sleep(1000)
      assert.equal(face((await labels())[a]), undefined)
      assert.equal(face((await labels())[b]), undefined)
    }
  }
  assert.equal(matched.size, 12)
  assert.ok(mismatches > 0, 'random deck exercised mismatch')
  await waitFor(visible('#result'), 'winning result')
  const winText = await evaluate(`document.querySelector('#result').innerText`)
  assert.match(winText, /完成|成功|胜利/)
  await browser.screenshot(path.join(output, 'game-win.png'))
  const bestText = await evaluate(`document.querySelector('#best').textContent`)
  mark('mismatch lock, memory-based solution, six pairs and victory')

  await click('#again')
  await waitFor(`document.querySelector('#moves').textContent.trim() === '0' && document.querySelector('#pairs').textContent.trim() === '0'`)
  assert.ok((await labels()).every(item => !face(item)))
  mark('restart after victory clears old state')
  // Let the actual 45-second clock expire without changing the game's time source.
  await waitFor(visible('#result'), '45-second timer defeat', 50000)
  assert.match(await evaluate(`document.querySelector('#result').innerText`), /耗尽|结束|失败|遗憾|未完成/)
  mark('45-second timeout produces defeat')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await send('Page.reload')
  await waitFor(visible('#start'))
  await waitFor(`document.readyState === 'complete'`, 'mobile game modules loaded')
  assert.equal(await evaluate(`document.querySelector('#best').textContent`), bestText)
  mark('winning score survives page reload')
  await click('#start', true)
  await waitFor(`document.querySelectorAll('#board button').length === 12`)
  assert.ok(await flip(0, true))
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  assert.equal(await evaluate(`document.querySelector('#restart').getBoundingClientRect().bottom <= window.innerHeight`), true)
  assert.equal(await evaluate(`[...document.querySelectorAll('#board button')].every(el => { const r=el.getBoundingClientRect(); return r.width>=44 && r.height>=44 })`), true)
  await browser.screenshot(path.join(output, 'game-mobile.png'))
  mark('390px layout and touch input')

  await send('Page.addScriptToEvaluateOnNewDocument', { source: `Object.defineProperty(window,'localStorage',{configurable:true,get(){throw new DOMException('Acceptance storage disabled','SecurityError')}});window.AudioContext=window.webkitAudioContext=class {constructor(){throw Error('Acceptance audio disabled')}};` })
  await send('Page.reload')
  await waitFor(visible('#start'))
  await waitFor(`document.readyState === 'complete'`, 'fallback game modules loaded')
  await click('#sound', true)
  assert.match(await evaluate(`document.querySelector('#audio-note').textContent`), /不可用|静音/)
  assert.match(await evaluate(`document.querySelector('#storage-note').textContent`), /会话/)
  await click('#start', true)
  assert.ok(await flip(0, true))
  await click('#restart', true)
  assert.equal(await evaluate(`document.querySelector('#moves').textContent.trim()`), '0')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('storage/audio unavailable: game still starts, flips and restarts')
  const report = { passed: true, checks, mismatches, desktop: [1440,1000], mobile: [390,844], timeout: '45 real seconds', blur: 'DOM event injection', runtimeErrors: browser.errors, consoleErrors: browser.consoleErrors }
  await writeFile(path.join(output, 'browser-result.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report))
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'browser-result.json'), JSON.stringify({ passed: false, checks, error: String(error), runtimeErrors: browser?.errors, consoleErrors: browser?.consoleErrors }, null, 2))
  throw error
} finally {
  await browser?.close()
  server.kill()
}
