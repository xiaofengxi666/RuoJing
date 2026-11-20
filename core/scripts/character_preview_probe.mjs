import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

export async function openCharacterPreview({ executable, profile, width, height, origin, readOnly = false }) {
  const { chromium } = createRequire(import.meta.url)('playwright-core')
  const context = await chromium.launchPersistentContext(profile, { executablePath: executable, headless: true,
    chromiumSandbox: true, viewport: { width, height }, deviceScaleFactor: 1, timeout: 20000 })
  try {
    const blocked = []
    await context.route(/^https?:\/\//, route => {
      const request = route.request(), url = new URL(request.url())
      const allowed = !readOnly || ['GET', 'HEAD'].includes(request.method()) || (request.method() === 'POST' && url.pathname === '/api/access/url')
      if (url.origin === origin && allowed) return route.continue()
      blocked.push({ method: request.method(), path: url.origin + url.pathname })
      return route.abort()
    })
    const page = context.pages()[0] ?? await context.newPage(), cdp = await context.newCDPSession(page)
    const errors = [], consoleErrors = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => {
      if (message.type() !== 'error') return
      const source = message.location().url?.split('?')[0]
      consoleErrors.push(source ? `${message.text()} (${source})` : message.text())
    })
    const evaluate = expression => page.evaluate(expression)
    return { errors, consoleErrors, blocked, evaluate,
      send(method, args) {
        if (method === 'Page.addScriptToEvaluateOnNewDocument') return page.addInitScript({ content: args.source })
        if (method === 'Page.navigate') return page.goto(args.url, { waitUntil: 'domcontentloaded' })
        return cdp.send(method, args)
      },
      click: selector => page.locator(selector).first().click(), screenshot: filename => page.screenshot({ path: filename }),
      async waitFor(expression, label, timeout = 15000) {
        const deadline = Date.now() + timeout
        while (Date.now() < deadline) {
          if (await evaluate(expression)) return
          await delay(100)
        }
        throw Error(`Timed out: ${label}\n${await page.locator('body').innerText()}`)
      },
      inspectPreview: output => inspectPreview(page, output, { width, height }),
      async inspectRenderPanel(output) {
        const mobile = { width: 390, height: 844 }
        await page.setViewportSize(mobile)
        try {
          await page.locator('.cw-render-result').scrollIntoViewIfNeeded()
          const box = await page.locator('.cw-render-result img').boundingBox()
          assert.ok(box && box.width > 240 && box.x >= 0 && box.x + box.width <= mobile.width)
          const overflow = await page.locator('.cw-render-return').evaluate(panel => panel.scrollWidth - panel.clientWidth)
          assert.ok(overflow <= 1, `Mobile render panel overflow: ${overflow}px`)
          await page.screenshot({ path: path.join(output, 'mobile-external-render.png') })
          return { viewport: mobile, atlas_width: box.width, overflow }
        } finally { await page.setViewportSize({ width, height }) }
      }, close: () => context.close() }
  } catch (error) { await context.close(); throw error }
}

async function silhouette(canvas) {
  const pixelsPng = await canvas.screenshot({ scale: 'css', style: '.model-viewer-playback,.model-inspection-info{visibility:hidden!important}' })
  return canvas.evaluate(async (_, png) => {
    const image = new Image()
    image.src = 'data:image/png;base64,' + png
    await image.decode()
    const sample = document.createElement('canvas')
    sample.height = 128; sample.width = Math.max(1, Math.round(128 * image.width / image.height))
    const paint = sample.getContext('2d', { willReadFrequently: true })
    paint.drawImage(image, 0, 0, sample.width, sample.height)
    const pixels = paint.getImageData(0, 0, sample.width, sample.height).data
    let left = sample.width, right = -1, top = sample.height, bottom = -1, count = 0, mask = ''
    for (let y = 0; y < sample.height; y++) for (let x = 0; x < sample.width; x++) {
      const index = 4 * (y * sample.width + x)
      const lit = Math.max(pixels[index], pixels[index + 1], pixels[index + 2]) > 120
      mask += lit ? '1' : '0'
      if (!lit) continue
      count++; left = Math.min(x, left); right = Math.max(x, right); top = Math.min(y, top); bottom = Math.max(y, bottom)
    }
    return { mask, count, width: sample.width, height: sample.height, bounds: [left, top, right, bottom] }
  }, pixelsPng.toString('base64'))
}

async function inspectPreview(page, output, desktop) {
  const canvas = page.locator('.cw-preview .model-viewer-canvas canvas').first(), results = {}
  for (const [device, size] of [['desktop', desktop], ['mobile', { width: 390, height: 844 }]]) {
    await page.setViewportSize(size)
    const frames = []
    for (const view of ['正面', '右侧']) {
      await page.locator('.cw-views').getByRole('button', { name: view, exact: true }).click()
      await canvas.scrollIntoViewIfNeeded()
      await page.waitForFunction(() => {
        const element = document.querySelector('.cw-preview canvas')
        return element && Math.abs(element.width / element.height - element.clientWidth / element.clientHeight) < .01
      })
      const frame = await silhouette(canvas), [left, top, right, bottom] = frame.bounds
      assert.ok(frame.count > .005 * frame.mask.length && bottom - top > .13 * frame.height, `${device}/${view}: empty or tiny model ${frame.bounds}`)
      assert.ok(left > 0 && right < frame.width - 1 && top > 0 && bottom < frame.height - 1, `${device}/${view}: clipped model ${frame.bounds}`)
      frames.push(frame)
      if (view === '正面') {
        const box = await canvas.boundingBox()
        assert.ok(box && box.x >= -1 && box.x + box.width <= size.width + 1 && box.width > 100)
        if (device === 'mobile') assert.ok(box.width >= .85 * size.width, 'Mobile model preview should have its own row')
        await page.screenshot({ path: path.join(output, `${device}-saved-preview.png`) })
      }
    }
    const [front, side] = frames
    assert.equal(front.mask.length, side.mask.length)
    const changed = [...front.mask].filter((value, index) => value !== side.mask[index]).length
    assert.ok(changed > front.count * .08, `${device}: changing camera did not change the visible model`)
    results[device] = { viewport: size, front_bounds: front.bounds, side_bounds: side.bounds, lit_pixels: front.count, changed_pixels: changed }
  }
  await page.setViewportSize(desktop)
  await page.locator('.cw-views').getByRole('button', { name: '正面', exact: true }).click()
  return results
}
