import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'

export async function returnRenderFrames({ browser, workflow, output, proofDir, modelHash, field }) {
  const { send, click, evaluate, waitFor } = browser
  const names = ['turn_1.png', 'turn_2.png', 'turn_10.png']
  let frames, proof
  if (proofDir) {
    proof = JSON.parse(await readFile(path.join(proofDir, 'proof.json'), 'utf8'))
    assert.equal(proof.source_sha256, modelHash, 'UE must have imported these exact approved model bytes')
    assert.ok(proof.light_changed_pixels > 0)
    frames = await Promise.all(['turn_0001.png', 'turn_0002.png', 'turn_0010.png'].map(name => readFile(path.join(proofDir, name))))
  } else {
    const fixture = await evaluate(`['#cf833a','#7eac58','#519fae'].map((color, index) => {
      const c = document.createElement('canvas'); c.width = c.height = 32; const ctx = c.getContext('2d');
      ctx.fillStyle = color; ctx.fillRect(5 + index, 4, 18, 24); return c.toDataURL().split(',')[1]; })`)
    frames = fixture.map(data => Buffer.from(data, 'base64'))
  }
  for (const [index, name] of names.entries()) await writeFile(path.join(output, name), frames[index])
  const before = (await workflow()).workflow.versions[0]
  await click('.cw-render-return > summary')
  await field('.cw-render-return select', proof ? 'ue' : 'other', 'select')
  await field('.cw-render-return label:nth-child(2) select', 'turntable', 'select')
  await field('.cw-render-row input:not([type])', 'turntable')
  const { root } = await send('DOM.getDocument', {})
  const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: '.cw-render-files input' })
  await send('DOM.setFileInputFiles', { nodeId, files: [names[2], names[0], names[1]].map(name => path.join(output, name)) })
  await waitFor(`document.querySelector('.cw-render-order ol')?.children.length === 3`, 'three return frames selected')
  assert.deepEqual(await evaluate(`Array.from(document.querySelectorAll('.cw-render-order li'), item => item.textContent)`), names)
  await click('.cw-render-return button[type=submit]')
  await waitFor(`document.querySelector('.cw-render-result img')?.naturalWidth > 0 && [...document.querySelectorAll('.cw-render-result a')].every(link => link.href)`, 'registered sprite preview and sidecar links')
  const updated = (await workflow()).workflow.versions[0], record = updated.render_sheets.at(-1)
  assert.deepEqual(updated.stages, before.stages)
  assert.equal(updated.final_asset_id, before.final_asset_id)
  assert.equal(updated.delivery_package, undefined)
  const { sheet, pixels } = await evaluate(`(async () => {
    const links = document.querySelectorAll('.cw-render-result a'); const sheet = await (await fetch(links[1].href)).json();
    const image = document.querySelector('.cw-render-result img'), cell = document.createElement('canvas');
    cell.width = sheet.frame_width; cell.height = sheet.frame_height; const ctx = cell.getContext('2d', { willReadFrequently:true });
    const files = ${JSON.stringify(frames.map(frame => frame.toString('base64')))}; const counts = [];
    for (const [index, file] of files.entries()) {
      ctx.clearRect(0,0,cell.width,cell.height); ctx.drawImage(image, -index * cell.width, 0);
      const packed = ctx.getImageData(0,0,cell.width,cell.height).data;
      const source = new Image(); source.src = 'data:image/png;base64,' + file; await source.decode();
      ctx.clearRect(0,0,cell.width,cell.height); ctx.drawImage(source,0,0); const raw = ctx.getImageData(0,0,cell.width,cell.height).data;
      if (!packed.every((value, offset) => value === raw[offset])) throw Error('frame pixels differ: '+index);
      counts.push(raw.filter((value, offset) => (offset % 4 === 3) && value > 0).length);
    } return {sheet, pixels:counts}; })()`)
  assert.ok(pixels.every(count => count > 0 && count < sheet.frame_width * sheet.frame_height))
  assert.deepEqual(sheet.render_manifest.frames.map(frame => frame.sha256), frames.map(frame => createHash('sha256').update(frame).digest('hex')))
  assert.equal(sheet.render_manifest.model_sha256, modelHash)
  assert.equal(sheet.render_manifest.renderer, proof ? 'ue' : 'other')
  assert.equal(sheet.animations[0].name, 'turntable')
  await evaluate(`document.querySelector('.cw-render-result').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'external-render.png'))
  const mobile = browser.inspectRenderPanel ? await browser.inspectRenderPanel(output) : undefined
  const url = await evaluate(`document.querySelector('.cw-render-result a').href`)
  const atlas = Buffer.from(await (await fetch(url)).arrayBuffer())
  assert.equal(createHash('sha256').update(atlas).digest('hex'), record.sha256)
  await writeFile(path.join(output, 'external-atlas.png'), atlas)
  return { renderer: record.renderer, modelHash, atlasSha256: record.sha256, jsonSha256: record.json_sha256, pixels, width: sheet.frame_width, height: sheet.frame_height,
    mobile, lightChangedPixels: proof?.light_changed_pixels, engine: proof?.engine }
}
