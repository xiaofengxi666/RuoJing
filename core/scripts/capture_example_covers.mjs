// Capture the real bundled games using ordinary browser input. No image generation or model calls.
import { createServer } from 'node:http'
import { mkdir, readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const examples = path.join(root, 'core/ruojing/examples')
const output = path.join(root, 'web/public/example-covers')
await mkdir(output, { recursive: true })
const ids = ['meteor-dodge', 'neon-breakout', 'memory-match']
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
const server = createServer(async (request, response) => {
  const [id, ...parts] = new URL(request.url, 'http://localhost').pathname.slice(1).split('/')
  if (!ids.includes(id) || parts.some(part => part.startsWith('.'))) { response.writeHead(404).end(); return }
  try {
    const name = path.join(examples, id, 'game', parts.join('/') || 'index.html')
    response.writeHead(200, { 'Content-Type': mime[path.extname(name)] || 'application/octet-stream' })
    response.end(await readFile(name))
  } catch { response.writeHead(404).end() }
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
let page
try {
  page = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER,
    profile: path.join(root, '.validation', `example-covers-${Date.now()}`), width: 960, height: 600 })
  for (const id of ids) {
    await page.send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/${id}/index.html` })
    await page.waitFor('typeof window.__ruojingInspect === "function"')
    await page.click('#start')
    if (id === 'neon-breakout') {
      await page.send('Input.dispatchKeyEvent', { type: 'keyDown', code: 'Space', key: ' ', windowsVirtualKeyCode: 32 })
      await page.send('Input.dispatchKeyEvent', { type: 'keyUp', code: 'Space', key: ' ', windowsVirtualKeyCode: 32 })
    }
    await sleep(650)
    await page.screenshot(path.join(output, id + '.png'))
    console.log('Captured ' + id)
  }
  if (page.errors.length || page.consoleErrors.length) throw Error(JSON.stringify([page.errors, page.consoleErrors]))
} finally {
  await page?.close()
  await new Promise(resolve => server.close(resolve))
}
