import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as THREE from 'three'
import { DEFAULT_EFFECT_OPTIONS, EFFECTS, EFFECTS_2D, EFFECTS_3D, EFFECT_FAMILIES, describeSheet, instantiateEffect, makePlayer, sheetJson } from '../src/pixel-effects.ts'
import { canRender3D, create3DFx, stageCamera } from '../src/effects-3d.ts'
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
  for (const effect of [...EFFECTS, ...EFFECTS_2D, ...EFFECTS_3D]) for (const speed of [.5, 1, 1.5, 2] as const) for (const mirror of [false, true]) {
    const meta = describeSheet(effect, { ...DEFAULT_EFFECT_OPTIONS, speed, mirror })
    const rows = Math.ceil(meta.frames / meta.columns)
    assert.ok(meta.frames > 0 && meta.frames <= 720)
    assert.ok(meta.columns * meta.frame_width <= 8192 && rows * meta.frame_height <= 8192)
    assert.ok((rows - 1) * meta.columns < meta.frames && rows * meta.columns >= meta.frames)
    assert.ok(Math.abs(meta.frames / meta.fps - effect.module.meta.duration / speed) < 1 / 30 + 1e-9)
    assert.equal(meta.origin[0], mirror ? meta.frame_width - effect.module.meta.origin[0] : effect.module.meta.origin[0])
    const saved = JSON.parse(sheetJson(meta, 'portal.png'))
    assert.deepEqual(saved.options, { ...DEFAULT_EFFECT_OPTIONS, speed, mirror })
    assert.equal(saved.image, 'portal.png'); assert.equal(saved.license, effect.kind ? undefined : 'MIT')
    assert.equal(meta.dimension, effect.kind === '3d' ? '3d' : '2d'); assert.equal(meta.style, effect.kind ? 'smooth' : 'pixel')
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

/** Node 没有 Canvas：记录 2D 特效的绘制调用，fill/stroke 次数代表画出的图形数。 */
function recorder() {
  const calls: string[] = [], gradient = { addColorStop: (offset: number, color: string) => { calls.push(`stop ${offset} ${color}`) } }
  const ctx = new Proxy({} as Record<string, unknown>, {
    get: (target, key: string) => key in target ? target[key] : (...args: unknown[]) => {
      calls.push(`${key}(${args.map(value => typeof value === 'number' ? value.toFixed(2) : String(value)).join(',')})`)
      return key.startsWith('create') ? gradient : undefined
    },
    set: (target, key: string, value) => { target[key] = value; calls.push(`${key}=${value}`); return true },
  })
  return { ctx: ctx as unknown as CanvasRenderingContext2D, calls, shapes: () => calls.filter(call => /^(fill|stroke)\(/.test(call)).length }
}

test('2D effects draw smooth shapes in their own family, leave an empty last frame and repeat by seed', () => {
  assert.deepEqual(EFFECT_FAMILIES['2d'].effects, EFFECTS_2D)
  assert.ok(EFFECTS_2D.length > 0 && EFFECTS_2D.every(effect => effect.kind === '2d' && effect.own && !EFFECTS.some(item => item.id === effect.id)))
  for (const effect of EFFECTS_2D) {
    const { duration, loop, size: [width, height] } = effect.module.meta
    const draw = (t: number, options = DEFAULT_EFFECT_OPTIONS) => {
      const record = recorder(), player = makePlayer(effect, options)
      player.fx.update(t); player.draw(record.ctx); return record
    }
    for (const t of [0, duration * .1, duration * .32, duration * .7]) assert.ok(draw(t).shapes() > 0, `${effect.id} is empty at ${t}s`)
    // 单次特效播完后留一帧空白；循环特效到时长处回到第一帧
    if (loop) assert.deepEqual(draw(duration).calls, draw(0).calls, effect.id + ' should wrap around to its first frame')
    else assert.equal(draw(duration).shapes(), 0, effect.id + ' should fade out completely')
    assert.ok(draw(duration * .32).calls.includes(`clearRect(0.00,0.00,${width.toFixed(2)},${height.toFixed(2)})`), 'each frame clears only its own cell')
    assert.deepEqual(draw(.5).calls, draw(.5).calls)
    assert.notDeepEqual(draw(.5).calls, draw(.5, { ...DEFAULT_EFFECT_OPTIONS, seed: 5 }).calls)
    assert.notDeepEqual(draw(.5).calls, draw(.5, { ...DEFAULT_EFFECT_OPTIONS, palette: 'gold' }).calls)
    assert.ok(draw(.5, { ...DEFAULT_EFFECT_OPTIONS, mirror: true }).calls.includes('scale(-1.00,1.00)'))
    const meta = describeSheet(effect, DEFAULT_EFFECT_OPTIONS), saved = JSON.parse(sheetJson(meta, 'bloom.png'))
    assert.equal(meta.style, 'smooth'); assert.equal(saved.source, '若境自制'); assert.equal(saved.license, undefined)
  }
  assert.equal(describeSheet(EFFECTS[0], DEFAULT_EFFECT_OPTIONS).style, 'pixel')
})

test('the self-made family gathers every own effect of both styles under unique ids, names and storage keys', () => {
  const all = [...EFFECTS, ...EFFECTS_2D, ...EFFECTS_3D], own = EFFECT_FAMILIES.own.effects
  assert.deepEqual(own.map(effect => effect.id).sort(), all.filter(effect => effect.own).map(effect => effect.id).sort())
  for (const kind of ['2d', '3d', undefined]) assert.ok(own.some(effect => effect.kind === kind), `own family lacks ${kind ?? 'pixel'} effects`)
  for (const effect of own) assert.match(effect.id, /^ruojing\/[a-z-]+$/)
  assert.equal(new Set(all.map(effect => effect.id)).size, all.length)
  assert.equal(new Set(all.map(effect => effect.name)).size, all.length)
  const families = Object.values(EFFECT_FAMILIES)
  assert.equal(new Set(families.map(family => family.storage)).size, families.length)
})

/** 3D 场景当前的状态：每个可见网格或光点组的世界矩阵、uniform 与已提交的顶点数据。Node 里没有 WebGL，用它代替画面比较。 */
function state(scene: THREE.Scene) {
  const parts: unknown[] = []
  scene.traverseVisible(node => {
    if (!(node instanceof THREE.Mesh || node instanceof THREE.Points)) return
    const { geometry, material } = node as THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>
    // 光点与光条组每帧重填缓冲（frustumCulled 关闭），只比较已提交的那部分；静态网格的几何体不随时间变化
    const used = geometry.index ? geometry.drawRange.count / 6 * 4 : geometry.drawRange.count
    const buffers = node.frustumCulled ? [] : Object.entries(geometry.attributes).map(([name, attribute]) =>
      [name, Array.from((attribute.array as Float32Array).slice(0, Math.min(used, attribute.count) * attribute.itemSize), round)])
    // uPhase 不取余地送进着色器，着色器里的周期项都走整数圈，所以按单位圆上的位置比较
    const uniforms = Object.entries(material.uniforms).map(([name, { value }]) =>
      [name, value instanceof THREE.Vector3 ? value.toArray().map(round) : name === 'uPhase' ? [Math.cos(value * Math.PI * 2), Math.sin(value * Math.PI * 2)].map(round)
        : typeof value === 'number' ? round(value) : null])
    parts.push({ matrix: node.matrixWorld.elements.map(round), uniforms, buffers })
  })
  return parts
}
function snapshot(effect: typeof EFFECTS_3D[number], t: number, options = DEFAULT_EFFECT_OPTIONS) {
  const fx = create3DFx(effect.module, { seed: options.seed, flip: false })
  fx.pose(t)
  const parts = state(fx.scene)
  fx.dispose()
  return parts
}
const round = (value: number) => Math.round(value * 1e4) / 1e4
// 循环特效的周期项在 t = 时长时恰好走完整数圈，浮点误差只在小数点后很多位，按此容差比较
const close = (a: unknown, b: unknown): boolean => Array.isArray(a) && Array.isArray(b) ? a.length === b.length && a.every((value, i) => close(value, b[i]))
  : a && b && typeof a === 'object' ? close(Object.values(a), Object.values(b as object)) : typeof a === 'number' && typeof b === 'number' ? Math.abs(a - b) < 2e-3 : a === b
const palette = (scene: THREE.Scene) => {
  const values: number[] = []
  scene.traverse(node => { for (const { value } of Object.values(((node as THREE.Mesh).material as THREE.ShaderMaterial | undefined)?.uniforms ?? {})) if (value instanceof THREE.Vector3) values.push(...value.toArray()) })
  return values
}

test('3D effects pose purely from time, loop seamlessly, end empty and vary by seed and palette', () => {
  assert.deepEqual(EFFECT_FAMILIES['3d'].effects, EFFECTS_3D)
  assert.ok(EFFECTS_3D.length >= 6 && EFFECTS_3D.every(effect => effect.kind === '3d' && effect.own && /^ruojing\/[a-z-]+$/.test(effect.id)))
  // Node 没有 WebGL：渲染器不可用，draw 只清空自己那一格，不抛错
  assert.equal(canRender3D(), false)
  for (const effect of EFFECTS_3D) {
    const { duration, loop, size: [width, height], origin, unit } = effect.module.meta
    for (const t of [0, duration * .1, duration * .32, duration * .7]) assert.ok(snapshot(effect, t).length > 0, `${effect.id} is empty at ${t}s`)
    if (loop) assert.ok(close(snapshot(effect, duration), snapshot(effect, 0)), effect.id + ' should wrap around to its first frame')
    else assert.equal(snapshot(effect, duration).length, 0, effect.id + ' should leave nothing visible on its last frame')
    // 场景只由时刻决定：先摆到后面再摆回来，与直接摆到该时刻相同
    const fx = create3DFx(effect.module, { seed: 4, flip: false })
    fx.pose(duration * .8); fx.pose(duration * .3)
    assert.ok(close(state(fx.scene), snapshot(effect, duration * .3)), effect.id + ' pose depends on what was shown before')
    fx.dispose()
    assert.ok(!close(snapshot(effect, duration * .3), snapshot(effect, duration * .3, { ...DEFAULT_EFFECT_OPTIONS, seed: 5 })), effect.id + ' ignores the seed')
    const tinted = create3DFx(effect.module, { palette: ['#000000', '#111111', '#222222', '#333333', '#444444', '#555555', '#666666'], seed: 4, flip: false })
    const plain = create3DFx(effect.module, { seed: 4, flip: false })
    assert.notDeepEqual(palette(tinted.scene), palette(plain.scene), effect.id + ' ignores the palette')
    tinted.dispose(); plain.dispose()
    const record = recorder(), mirrored = create3DFx(effect.module, { seed: 4, flip: true })
    mirrored.draw(record.ctx, 0, 0); mirrored.dispose()
    assert.deepEqual(record.calls, [`clearRect(0.00,0.00,${width.toFixed(2)},${height.toFixed(2)})`])
    // 相机把世界原点投到锚点像素，锚点处一个世界单位约为 meta.unit 像素
    const camera = stageCamera(effect.module.meta)
    const project = (x: number) => { const p = new THREE.Vector3(x, 0, 0).project(camera); return [(p.x + 1) / 2 * width, (1 - p.y) / 2 * height] }
    const [ox, oy] = project(0), [ux] = project(1)
    assert.ok(Math.abs(ox - origin[0]) < .01 && Math.abs(oy - origin[1]) < .01, `${effect.id} anchor drifts to ${ox},${oy}`)
    assert.ok(Math.abs(ux - ox - unit) / unit < .02, `${effect.id} unit scale is ${ux - ox}`)
  }
})

test('workbench restores a valid orbit only for its saved view', () => {
  const pose = { view: 'perspective', position: [3, 2, 7], target: [0, 1, 0], up: [0, 1, 0], zoom: 1.2 }
  assert.deepEqual(readCamera(JSON.stringify(pose), 'perspective'), pose)
  assert.equal(readCamera(JSON.stringify(pose), 'front'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, target: [null, 1, 0] }), 'perspective'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, zoom: 0 }), 'perspective'), null)
  assert.equal(readCamera('{', 'perspective'), null)
})
