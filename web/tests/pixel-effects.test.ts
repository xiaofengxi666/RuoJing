import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DEFAULT_EFFECT_OPTIONS, EFFECTS, describeSheet, instantiateEffect, sheetJson } from '../src/pixel-effects.ts'
import { createFrame, composite } from '../src/vendor/pixelfx/library.js'
import { readCamera } from '../src/model-viewer-state.ts'

test('every selectable effect renders visible pixels with its original palette and transparent alpha', () => {
  for (const effect of EFFECTS) {
    const frame = createFrame(...effect.module.meta.size), pixels = new Uint8ClampedArray(frame.w * frame.h * 4)
    const fx = instantiateEffect(effect)
    fx.update(Math.min(effect.module.meta.duration * .32, 1)); fx.draw(frame); composite(frame, pixels, null)
    const alpha = pixels.filter((_, index) => index % 4 === 3)
    assert.ok(alpha.some(value => value > 0), effect.id + ' is empty')
    assert.ok(alpha.some(value => value < 255), effect.id + ' lost transparency')
  }
})

test('export layout covers every frame at every supported speed and retains the mirrored anchor', () => {
  for (const effect of EFFECTS) for (const speed of [.5, 1, 1.5, 2] as const) for (const mirror of [false, true]) {
    const meta = describeSheet(effect, { ...DEFAULT_EFFECT_OPTIONS, speed, mirror })
    const rows = Math.ceil(meta.frames / meta.columns)
    assert.ok(meta.frames > 0 && meta.frames <= 720)
    assert.ok(meta.columns * meta.frame_width <= 8192 && rows * meta.frame_height <= 8192)
    assert.ok((rows - 1) * meta.columns < meta.frames && rows * meta.columns >= meta.frames)
    assert.ok(Math.abs(meta.frames / meta.fps - effect.module.meta.duration / speed) < 1 / 30 + 1e-9)
    assert.equal(meta.origin[0], mirror ? meta.frame_width - effect.module.meta.origin[0] : effect.module.meta.origin[0])
    const saved = JSON.parse(sheetJson(meta, 'portal.png'))
    assert.deepEqual(saved.options, { ...DEFAULT_EFFECT_OPTIONS, speed, mirror })
    assert.equal(saved.image, 'portal.png'); assert.equal(saved.license, 'MIT')
  }
})

test('saved rendering parameters reproduce pixels, while palette and seed edits change the result', () => {
  const draw = (palette: 'original' | 'violet', seed: number) => {
    const effect = EFFECTS[0], frame = createFrame(...effect.module.meta.size), pixels = new Uint8ClampedArray(frame.w * frame.h * 4)
    const fx = instantiateEffect(effect, { ...DEFAULT_EFFECT_OPTIONS, palette, seed })
    fx.update(.7); fx.draw(frame); composite(frame, pixels, null); return pixels
  }
  assert.deepEqual(draw('violet', 4), draw('violet', 4))
  assert.notDeepEqual(draw('violet', 4), draw('original', 4))
  assert.notDeepEqual(draw('violet', 4), draw('violet', 5))
})

test('workbench restores a valid orbit only for its saved view', () => {
  const pose = { view: 'perspective', position: [3, 2, 7], target: [0, 1, 0], up: [0, 1, 0], zoom: 1.2 }
  assert.deepEqual(readCamera(JSON.stringify(pose), 'perspective'), pose)
  assert.equal(readCamera(JSON.stringify(pose), 'front'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, target: [null, 1, 0] }), 'perspective'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, zoom: 0 }), 'perspective'), null)
  assert.equal(readCamera('{', 'perspective'), null)
})
