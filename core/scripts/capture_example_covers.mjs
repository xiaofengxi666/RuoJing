// Capture the real bundled games using ordinary browser input. No image generation or model calls.
// Writes web/public/example-covers/<id>.png at 1280×720; encode each as the example's 16:9 cover.webp afterwards.
import { createServer } from 'node:http'
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const examples = path.join(root, 'core/ruojing/examples')
const output = path.join(root, 'web/public/example-covers')
const vendor = path.join(root, 'core/ruojing/engines/vendor')
await mkdir(output, { recursive: true })
const ids = ['tile-stack', 'fog-tide', 'merge-drop']
const selected = process.argv.length > 3 ? process.argv.slice(3) : ids
if (!selected.every(id => ids.includes(id))) throw Error('Unknown example: ' + selected.join(', '))
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.webp': 'image/webp', '.json': 'application/json' }
const server = createServer(async (request, response) => {
  const [id, ...parts] = new URL(request.url, 'http://localhost').pathname.slice(1).split('/')
  if (!ids.includes(id) || parts.some(part => part.startsWith('.'))) { response.writeHead(404).end(); return }
  try {
    const name = path.join(examples, id, 'game', parts.join('/') || 'index.html')
    // Shared three.js builds live in core/ruojing/engines/vendor, the same fallback the app uses.
    const data = await readFile(name).catch(error => parts[0] === 'vendor' ? readFile(path.join(vendor, ...parts.slice(1))) : Promise.reject(error))
    response.writeHead(200, { 'Content-Type': mime[path.extname(name)] || 'application/octet-stream' })
    response.end(data)
  } catch { response.writeHead(404).end() }
})

async function pointer(page, type, x, y) {
  await page.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 })
}

// Each game is played for a few seconds so the cover shows a real mid-game moment.
const scenes = {
  async 'tile-stack'(page) {
    await page.click('#start')
    await page.waitFor("window.__ruojingInspect().phase === 'playing'")
    await sleep(1200)
    // Take a matching triple and two more free tiles so the tray and the pop effect both show.
    for (let n = 0; n < 5; n++) {
      await page.evaluate(`(() => { const free = [...document.querySelectorAll('#board .tile[data-id]:not(.covered):not([hidden])')];
        const counts = {}; for (const t of free) counts[t.dataset.kind] = (counts[t.dataset.kind] || 0) + 1;
        const pick = free.find(t => counts[t.dataset.kind] >= 3) || free[0]; pick.click() })()`)
      await sleep(260)
    }
    await sleep(350)
  },
  async 'fog-tide'(page) {
    // Take the left lane, then run until the squad is shooting into the first full-width horde.
    await page.send('Input.dispatchKeyEvent', { type: 'keyDown', code: 'ArrowLeft', key: 'ArrowLeft' })
    await page.send('Input.dispatchKeyEvent', { type: 'keyUp', code: 'ArrowLeft', key: 'ArrowLeft' })
    await page.click('#start')
    await page.waitFor("window.__ruojingInspect().phase === 'run'")
    await page.waitFor("window.__ruojingInspect().z >= 52", 'squad reaches the first horde', 20000)
  },
  async 'merge-drop'(page) {
    await page.click('#start')
    await page.waitFor("window.__ruojingInspect().phase === 'playing'")
    const box = await page.evaluate("(() => { const r = document.querySelector('#box').getBoundingClientRect(); return [r.left, r.top, r.width, r.height] })()")
    for (const x of [180, 120, 240, 90, 270, 150, 210, 60, 300, 180, 130, 230]) {
      const px = box[0] + x / 360 * box[2]
      const py = box[1] + box[3] * 0.5
      await pointer(page, 'mousePressed', px, py)
      await pointer(page, 'mouseReleased', px, py)
      await sleep(620)
      if (await page.evaluate("window.__ruojingInspect().phase !== 'playing'")) break
    }
    await sleep(900)
  },
}

await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
let page
const profile = await mkdtemp(path.join(tmpdir(), 'rj-example-covers-'))
try {
  page = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER, profile, width: 1280, height: 720 })
  await page.send('Emulation.setScrollbarsHidden', { hidden: true })
  for (const id of selected) {
    await page.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 720, deviceScaleFactor: 1, mobile: false })
    await page.send('Page.addScriptToEvaluateOnNewDocument', { source: 'window.__ruojingSeed = 783' })
    await page.send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/${id}/index.html` })
    await page.waitFor('typeof window.__ruojingInspect === "function"')
    await sleep(300)
    await scenes[id](page)
    await page.screenshot(path.join(output, id + '.png'))
    console.log('Captured ' + id)
  }
  if (page.errors.length || page.consoleErrors.length) throw Error(JSON.stringify([page.errors, page.consoleErrors]))
} finally {
  await page?.close()
  await rm(profile, { recursive: true, force: true }).catch(() => {})
  await new Promise(resolve => server.close(resolve))
}
