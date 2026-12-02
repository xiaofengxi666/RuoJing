import test from 'node:test'
import assert from 'node:assert/strict'
import { composedEffect } from '../src/composed-effects.ts'
import { CUSTOM_EFFECT_ID, EFFECT_TEMPLATES, layerSeed, newEffectComposition, readEffectComposition, resizeEffectDuration, sampleEffectParticle, updateEffectLayer } from '../src/effect-composition.ts'
import { effectDataFromAsset, effectRecipeKey, effectResultIsCurrent } from '../src/canvas-effects.ts'
import { createNode, diffData, emptyDoc } from '../src/canvas.ts'
import { appendGraph } from '../src/canvas-workbench.ts'
import type { Asset, CanvasEffectData } from '../src/types.ts'

const data = (): CanvasEffectData => ({ effect_id: CUSTOM_EFFECT_ID, composition: newEffectComposition(),
  options: { palette: 'original', speed: 1, mirror: false, seed: 4 }, description: '', asset_id: null, rendered: null, workbench: { background: 'dark' } })

test('editable projects reject expensive, malformed and impossible imported timelines before rendering', () => {
  const valid = newEffectComposition(), layer = valid.layers[0]
  assert.deepEqual(readEffectComposition(valid), valid)
  for (const patch of [
    { duration: Infinity }, { duration: 7 }, { layers: Array(13).fill(layer) },
    { layers: [layer, layer] }, { dimension: '3d', style: 'pixel' },
    ...[{ start: 1.8 }, { count: 1.2 }, { count: 121 }, { opacity: NaN }, { type: '__proto__' },
      { color: 'url(http://example.invalid)' }, { id: '../file' }].map(value => ({ layers: [{ ...layer, ...value }] })),
    { layers: Array.from({ length: 6 }, (_, i) => ({ ...layer, id: `layer${i}`, count: 120 })) },
  ]) assert.equal(readEffectComposition({ ...valid, ...patch }), null, JSON.stringify(patch))
  assert.equal(readEffectComposition({ ...valid, layers: [] })?.layers.length, 0)
})

test('every starter template is a valid, playable project that renders in both 2D and 3D', () => {
  for (const [key, template] of Object.entries(EFFECT_TEMPLATES)) {
    const composition = template.build()
    assert.deepEqual(readEffectComposition(composition), composition, key + ' fails validation')
    assert.notEqual(template.build(), template.build(), key + ' must return a fresh copy')
    for (const dimension of ['2d', '3d'] as const) {
      const effect = composedEffect({ ...composition, dimension, style: dimension === '3d' ? 'smooth' : composition.style })
      if (effect.kind === '3d') {
        const stage = effect.module.build({ palette: effect.module.meta.palette, seed: 4 })
        stage.update(composition.duration * .4)
        let visible = 0
        stage.root.traverseVisible(() => visible++)
        assert.ok(visible > 1, `${key} 3D is empty`)
        // 每层只建一个绘制对象（光点组、网格或折线 + 光点），不再按粒子数建网格
        let draws = 0
        stage.root.traverse(node => { if ((node as { isMesh?: boolean; isPoints?: boolean; isLine?: boolean }).isMesh || (node as { isPoints?: boolean }).isPoints || (node as { isLine?: boolean }).isLine) draws++ })
        assert.ok(draws <= composition.layers.length * 2, `${key} 3D uses ${draws} draw objects`)
      } else if (effect.kind === '2d') {
        const calls: string[] = []
        const ctx = new Proxy({} as Record<string, unknown>, {
          get: (target, name: string) => name in target ? target[name] : (...args: unknown[]) => { calls.push(name); return name.startsWith('create') ? { addColorStop() {} } : undefined },
          set: (target, name: string, value) => { target[name] = value; calls.push(name); return true },
        }) as unknown as CanvasRenderingContext2D
        effect.module.draw(ctx, composition.duration * .4, { palette: effect.module.meta.palette, seed: 4 })
        assert.ok(calls.some(call => call === 'fill' || call === 'stroke' || call === 'fillRect'), `${key} 2D is empty`)
        assert.ok(!calls.includes('shadowBlur'), `${key} 2D still uses shadowBlur`)
      }
    }
  }
})

test('shortening a project and moving a layer preserve a valid timeline without negative lifetimes', () => {
  let c = newEffectComposition()
  c = updateEffectLayer(c, 'ring', { start: 1.9, duration: 3 })
  assert.ok(c.layers[1].start + c.layers[1].duration <= c.duration + .00001)
  c = resizeEffectDuration(c, .5)
  assert.ok(readEffectComposition(c))
  assert.ok(c.layers.every(layer => layer.duration >= .1 && layer.start + layer.duration <= .50001))
})

test('absolute-time particles are deterministic when scrubbing and respond to authored motion and seed', () => {
  const layer = newEffectComposition().layers[0], seed = layerSeed(4, layer.id)
  const before = sampleEffectParticle(layer, 0, .4, seed)!
  assert.ok(before && before.alpha > 0 && before.size > 0)
  sampleEffectParticle(layer, 0, .9, seed)
  assert.deepEqual(sampleEffectParticle(layer, 0, .4, seed), before)
  assert.notDeepEqual(sampleEffectParticle(layer, 0, .4, layerSeed(5, layer.id)), before)
  assert.notEqual(sampleEffectParticle({ ...layer, direction: 90 }, 0, .4, seed)!.y, before.y)
  assert.equal(sampleEffectParticle({ ...layer, enabled: false }, 0, .4, seed), null)
  assert.equal(sampleEffectParticle(layer, 0, 2, seed), null)
})

test('changing a layer expires its baked atlas while an AI proposal and prompt preserve the accepted result', () => {
  const d = data(); d.asset_id = 'saved'; d.rendered = structuredClone(d)
  assert.equal(effectResultIsCurrent(d), true)
  const promptOnly = { ...d, prompt: '制作新的蓝色法阵', ai_draft: { composition: newEffectComposition(), prompt: '另一特效', summary: '草稿' } }
  assert.equal(effectResultIsCurrent(promptOnly), true)
  assert.deepEqual(diffData(d, promptOnly), [])
  const changed = { ...d, composition: updateEffectLayer(d.composition!, 'ring', { start: .3 }) }
  assert.equal(effectResultIsCurrent(changed), false)
  assert.deepEqual(diffData(d, changed).map(item => item.kind === 'text' && item.field), ['composition'])
  // Canonical recipe comparisons do not depend on object property insertion order.
  assert.equal(effectRecipeKey({ ...d, composition: { ...d.composition!, layers: d.composition!.layers.map(l => Object.fromEntries(Object.entries(l).reverse()) as typeof l) } }), effectRecipeKey(d))
})

test('restoring and duplicating a custom effect retain independent editable projects and animation parameters', () => {
  const d = data(), asset: Asset = { id: 'fx_custom', kind: 'image', name: '我的特效.png', path: 'assets/custom.png', url: '/files/custom.png',
    source: 'effect_custom', preview_url: null, prompt: '', created_at: '', meta: { pixel_effect: {
      format: 'pixelfx-spritesheet', version: 1, ...d, style: 'smooth', dimension: '2d',
    } } }
  const restored = effectDataFromAsset(asset)!
  assert.ok(restored?.composition)
  assert.equal(effectDataFromAsset({ ...asset, meta: { pixel_effect: { ...asset.meta.pixel_effect as object, composition: null } } }), null)
  const node = createNode('effect', 0, 0); Object.assign(node.data, restored)
  const copy = appendGraph(emptyDoc(), { ...emptyDoc(), nodes: [node] }, { x: 100, y: 100 }).nodes[0]
  if (copy.type !== 'effect') throw Error('Wrong node type')
  copy.data.composition!.layers[0].color = '#ff0000'
  assert.equal(effectResultIsCurrent(copy.data), false)
  assert.equal(effectResultIsCurrent({ ...d, ...restored }), true)
  assert.notEqual(restored.composition!.layers[0].color, copy.data.composition!.layers[0].color)
  assert.equal((asset.meta.pixel_effect as typeof d).composition!.layers[0].color, '#c69bff')
})
