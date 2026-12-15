import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import {
  ALL_EFFECTS, ARENA_SKILLS, DEFAULT_EFFECT_OPTIONS, EFFECT_FAMILIES, describeSheet,
  instantiateEffect, makePlayer, matchesEffectSearch, type PixelEffect,
} from '../src/pixel-effects.ts'
import { clearFrame, composite, createFrame } from '../src/vendor/pixelfx/library.js'
import { effectPlayerParams, withComponentReference } from '../src/game-components.ts'
import { emptyDoc } from '../src/canvas.ts'
import type { Asset, InstalledGameComponent } from '../src/types.ts'

const harbor = ALL_EFFECTS.filter(fx => matchesEffectSearch(fx, '灯港'))

test('the harbor series is searchable in the library, workbench and arena', () => {
  assert.equal(harbor.length, 12)
  for (const fx of harbor) {
    assert.equal(fx.series, '灯港')
    assert.ok(fx.own && EFFECT_FAMILIES.own.effects.includes(fx))
    assert.ok(EFFECT_FAMILIES[fx.kind ?? 'pixel'].effects.includes(fx))
    assert.ok(fx.previewTime && fx.previewTime < fx.module.meta.duration)
  }
  const skills = ARENA_SKILLS.filter(fx => fx.series === '灯港')
  assert.deepEqual(skills.map(s => s.name), ['鸣钟震波', '星鲸跃潮'])
  for (const skill of skills) {
    const hits = skill.module.meta.hits!
    assert.equal(hits.length, 2)
    assert.ok(hits.some(hit => hit.crit))
    assert.ok(hits.every(hit => Number.isInteger(hit.at * 30)))
  }
})

test('pixel previews follow their seed, palette and loop, and one-shots clear their last frame', () => {
  for (const fx of harbor.filter((effect): effect is PixelEffect => !effect.kind)) {
    const { size, duration, loop } = fx.module.meta
    const frame = createFrame(...size)
    function draw(time: number, seed = 4, palette: 'original' | 'gold' = 'original') {
      clearFrame(frame)
      const player = instantiateEffect(fx, { ...DEFAULT_EFFECT_OPTIONS, seed, palette })
      player.update(time)
      player.draw(frame)
      const bytes = new Uint8ClampedArray(frame.w * frame.h * 4)
      composite(frame, bytes, null)
      return bytes
    }
    const time = fx.previewTime!, pixels = draw(time)
    assert.deepEqual(pixels, draw(time))
    assert.notDeepEqual(pixels, draw(time, 5))
    assert.notDeepEqual(pixels, draw(time, 4, 'gold'))
    if (loop) assert.deepEqual(draw(duration), draw(0))
    else assert.ok(draw(duration).every(n => n === 0))
  }
})

test('each smooth animation draws only finite coordinates including before the first burst', () => {
  for (const fx of harbor.filter(effect => effect.kind === '2d')) {
    const validate = (...args: unknown[]) => {
      for (const arg of args) if (typeof arg === 'number') assert.ok(Number.isFinite(arg), fx.id)
      return { addColorStop: validate }
    }
    const ctx = new Proxy({}, { get: () => validate }) as CanvasRenderingContext2D
    const player = makePlayer(fx)
    for (let i = 0; i < fx.module.meta.duration * 30; i++) {
      player.draw(ctx)
      player.fx.update(1 / 30)
    }
  }
})

test('the effect player takes only the selected atlas layout and preserves hand-edited canvas nodes', () => {
  const meta = describeSheet(harbor[0], { ...DEFAULT_EFFECT_OPTIONS, mirror: true, speed: 1.5 })
  const asset = { id: 'ast_sample', meta: { pixel_effect: { ...meta, composition: { large: 'x'.repeat(5000) } } } } as unknown as Asset
  const params = effectPlayerParams(asset)
  assert.equal(params.image, asset.id)
  assert.ok(JSON.stringify(params).length < 4000)
  assert.deepEqual((params.sheet as typeof meta).origin, meta.origin)
  assert.equal((params.sheet as typeof meta).frames, meta.frames)
  assert.deepEqual(effectPlayerParams(undefined), {})
  const installed = { id: 'effect-player', name: '透明特效播放器', version: '1.0.0', files: [], interfaces: [],
    effect_asset_ids: [asset.id], preview: { mount: 'mountEffectPlayer', entry: 'effect-player.js' } } as unknown as InstalledGameComponent
  const doc = withComponentReference(emptyDoc(), installed, [asset])!
  const node = doc.nodes[0]
  assert.equal(node.type, 'component')
  if (node.type !== 'component') throw new Error('missing component node')
  assert.deepEqual(node.data.params, params)
  node.data.params.anchorY = 62
  assert.equal(withComponentReference(doc, installed, []), null)
  assert.equal(node.data.params.anchorY, 62)
})

test('a field change sends only the affected options to stateful components and retains legacy update behavior', async () => {
  const { mountCanvasComponent } = await import(new URL('../../core/ruojing/canvas_bindings.mjs', import.meta.url).href)
  const title = { node_id: 'status', item_id: 'title' }
  const settings = { title: { $ref: title }, 'player.name': { $ref: title }, onClaim: { $rule: 'reward' } }
  const defaults = { player: { level: 9 }, claimedIds: ['first'], currentId: 'port', chosenId: '' }
  let text = '初始标题', change: ((ref: typeof title) => void) | undefined, result = {}
  const runtime = {
    get: () => text,
    subscribe(callback: (ref: typeof title) => void) { change = callback; return () => { change = undefined } },
    runRule: (key: string, arg: string) => [key, arg],
  }
  const mounted = mountCanvasComponent((_: unknown, options: Record<string, unknown>) => {
    assert.equal(options.title, '初始标题')
    assert.deepEqual(options.player, { name: '初始标题', level: 9 })
    return { updateBindings: (patch: object) => { result = patch } }
  }, null, settings, runtime, {}, defaults)
  text = '已领取'
  change!({ ...title, item_id: 'other' })
  assert.deepEqual(result, {})
  change!(title)
  assert.deepEqual(result, { title: text, player: { name: text, level: 9 } })
  assert.deepEqual(defaults.player, { level: 9 })
  mounted.destroy()
  assert.equal(change, undefined)
  let next
  const legacy = mountCanvasComponent(() => ({ update: (patch: object) => { next = patch } }), null, settings, runtime, {}, defaults)
  ;(change as unknown as (ref: typeof title) => void)(title)
  assert.deepEqual(next.claimedIds, ['first'])
  assert.deepEqual(next.onClaim('fish'), ['reward', 'fish'])
  legacy.destroy()
})

test('all harbor modules, their defaults and catalog covers are present', async () => {
  const folder = new URL('../../core/ruojing/component_assets/', import.meta.url)
  const items = JSON.parse(await readFile(new URL('catalog.json', folder), 'utf8'))
  const shared = await readFile(new URL('panel.js', folder), 'utf8')
  assert.equal(items.length, 12)
  for (const { id, preview, art } of items) {
    const code = await readFile(new URL(id + '.js', folder), 'utf8')
    const defaults = Object.fromEntries(preview.params.map((param: { key: string, default: unknown }) => [param.key, param.default ?? null]))
    const module = await import('data:text/javascript;base64,' + Buffer.from('const kit=' + JSON.stringify(id) + ', defaults=' + JSON.stringify(defaults) + ';\n' + shared + '\n' + code).toString('base64'))
    assert.equal(typeof module[preview.mount], 'function')
    for (const file of art) assert.ok((await readFile(new URL('art/' + file, folder))).length > 100)
    const cover = await readFile(new URL('../src/components/project/component-previews/' + id + '.webp', import.meta.url))
    assert.equal(cover.toString('ascii', 8, 12), 'WEBP')
  }
})
