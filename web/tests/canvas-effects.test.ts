import test from 'node:test'
import assert from 'node:assert/strict'
import { connectionError, createNode, defaultData, diffData, emptyDoc, estimateHeight, isGenerationNode, nodeSummary, pendingChanges, syncPrompt } from '../src/canvas.ts'
import { effectDataFromAsset, effectRecipeKey, effectResultIsCurrent } from '../src/canvas-effects.ts'
import { CanvasMediaStore, sameMediaDocument } from '../src/canvas-media-store.ts'
import { appendGraph } from '../src/canvas-workbench.ts'
import type { Asset, CanvasNode } from '../src/types.ts'

const effectNode = () => createNode('effect', 10, 20) as Extract<CanvasNode, { type: 'effect' }>
const asset: Asset = { id: 'fx_saved', kind: 'image', name: '命中火花.png', path: 'assets/fx.png', url: '/files/fx.png',
  preview_url: null, source: 'pixel_effect', prompt: '', created_at: '', meta: { pixel_effect: {
    format: 'pixelfx-spritesheet', version: 1, effect_id: 'impacts/hit-spark',
    options: { palette: 'frost', speed: .5, mirror: true, seed: 42 },
  } } }

test('effect nodes connect to rules and games and stay outside media generation workflows', () => {
  const effect = effectNode(), rule = createNode('rule', 0, 0), game = createNode('game', 0, 0), image = createNode('image', 0, 0)
  assert.ok(estimateHeight(effect) > 300)
  assert.equal(isGenerationNode(effect), false)
  assert.equal(connectionError([effect, rule, game], [], effect.id, rule.id, 'influence'), null)
  assert.equal(connectionError([effect, rule, game], [], rule.id, effect.id, 'dependency'), null)
  assert.equal(connectionError([effect, rule, game], [], effect.id, game.id, 'influence'), null)
  assert.match(connectionError([effect, image], [], effect.id, image.id, 'influence')!, /文本或图片/)
  const other = defaultData('effect'); other.options.seed = 99
  assert.equal(effect.data.options.seed, 4)
})

test('restoring an effect asset preserves its recipe without sharing mutable metadata', () => {
  const restored = effectDataFromAsset(asset)!
  assert.equal(restored.asset_id, asset.id)
  assert.equal(restored.options.mirror, true)
  assert.equal(restored.options.speed, .5)
  const effect = effectNode(); Object.assign(effect.data, restored)
  assert.equal(effectResultIsCurrent(effect.data), true)
  effect.data.options.seed++
  assert.equal(effectResultIsCurrent(effect.data), false)
  assert.equal(restored.rendered?.options.seed, 42)
  assert.equal((asset.meta.pixel_effect as { options: { seed: number } }).options.seed, 42)
})

test('plain images and unsupported or incomplete effect metadata cannot be restored', () => {
  assert.equal(effectDataFromAsset({ ...asset, meta: {} }), null)
  assert.equal(effectDataFromAsset({ ...asset, kind: 'video' }), null)
  const sheet = asset.meta.pixel_effect as Record<string, unknown>
  for (const invalid of [{ ...sheet, version: 2 }, { ...sheet, effect_id: '../invalid' }, { ...sheet, options: {} },
    { ...sheet, options: { ...defaultData('effect').options, speed: 3 } },
    { ...sheet, options: { ...defaultData('effect').options, seed: -1 } },
    { ...sheet, options: { ...defaultData('effect').options, mirror: 'false' } }]) {
    assert.equal(effectDataFromAsset({ ...asset, meta: { pixel_effect: invalid } }), null)
  }
})

test('changing any render parameter expires a saved atlas; preview and usage changes do not', () => {
  const effect = effectNode(); Object.assign(effect.data, effectDataFromAsset(asset))
  effect.data.description = '敌人受击时播放'; effect.data.workbench.background = 'checker'
  assert.equal(effectResultIsCurrent(effect.data), true)
  for (const patch of [{ effect_id: 'holy/heal' }, ...[{ palette: 'gold' }, { speed: 2 }, { mirror: false }, { seed: 1 }].map(options => ({ options: { ...effect.data.options, ...options } }))]) {
    assert.equal(effectResultIsCurrent({ ...effect.data, ...patch } as typeof effect.data), false)
  }
  const { palette, speed, seed, mirror } = effect.data.options
  assert.equal(effectRecipeKey(effect.data), effectRecipeKey({ effect_id: effect.data.effect_id, options: { seed, mirror, speed, palette } }))
})

test('sync detects effect and atlas changes while ignoring workbench settings and receipts', () => {
  const effect = effectNode(), before = structuredClone(effect.data)
  effect.data.workbench.background = 'light'; effect.data.rendered = { effect_id: effect.data.effect_id, options: { ...effect.data.options } }
  assert.deepEqual(diffData(before, effect.data), [])
  effect.synced = structuredClone(effect.data)
  effect.data.options.palette = 'gold'; effect.data.asset_id = 'new_atlas'; effect.data.description = '拾取金币时播放'
  assert.deepEqual(diffData(effect.synced, effect.data).map(d => d.kind === 'text' && d.field), ['options', 'asset_id', 'description'])
  const pending = pendingChanges({ ...emptyDoc(), nodes: [effect] })
  assert.equal(pending.length, 1)
  assert.match(syncPrompt('测试游戏', pending, new Set()), /new_atlas/)
  assert.match(nodeSummary(effect), /impacts\/hit-spark/)
})

test('effect asset subscriptions update on content and saves without reacting to canvas movement', () => {
  const effect = effectNode(); Object.assign(effect.data, effectDataFromAsset(asset))
  const doc = { ...emptyDoc(), nodes: [effect] }, store = new CanvasMediaStore(doc)
  let updates = 0; store.subscribeNode(effect.id, () => updates++)
  store.rememberAssets([asset])
  assert.equal(store.getNodeSnapshot(effect.id).asset, asset)
  const moved = { ...doc, nodes: [{ ...effect, x: 999 }] }
  assert.equal(sameMediaDocument(doc, moved), true)
  assert.equal(store.setDoc(moved), false)
  assert.equal(updates, 1)
  store.setDoc({ ...doc, nodes: [{ ...effect, data: { ...effect.data, asset_id: null } }] })
  assert.equal(store.getNodeSnapshot(effect.id).asset, undefined)
  assert.equal(updates, 2)
})

test('reusing an effect template preserves the saved recipe and clears game sync state', () => {
  const effect = effectNode(); Object.assign(effect.data, effectDataFromAsset(asset)); effect.synced = structuredClone(effect.data)
  const copied = appendGraph(emptyDoc(), { ...emptyDoc(), nodes: [effect] }, { x: 100, y: 200 }).nodes[0]
  assert.equal(copied.type, 'effect')
  if (copied.type !== 'effect') throw Error('Expected effect node')
  assert.notEqual(copied.id, effect.id)
  assert.equal(copied.synced, null)
  assert.equal(effectResultIsCurrent(copied.data), true)
  copied.data.options.seed++
  assert.equal(effect.data.options.seed, 42)
})
