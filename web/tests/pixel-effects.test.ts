import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as THREE from 'three'
import { ARENA_SKILLS, DEFAULT_EFFECT_OPTIONS, EFFECTS, EFFECTS_2D, EFFECTS_3D, EFFECT_FAMILIES, describeSheet, instantiateEffect, makePlayer, matchesEffectSearch, sheetJson } from '../src/pixel-effects.ts'
import { ARENA_DEFAULTS, createArena, type ArenaSettings } from '../src/effects-arena.ts'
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
    if (effect.previewTime !== undefined) {
      assert.equal(meta.preview_frame, Math.round(effect.previewTime * meta.fps / speed))
      assert.ok(meta.preview_frame! < meta.frames)
    }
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
  for (const effect of all) assert.match(effect.id, /^[a-z-]+\/[a-z-]+$/)
  assert.equal(new Set(all.map(effect => effect.id)).size, all.length)
  assert.equal(new Set(all.map(effect => effect.name)).size, all.length)
  const families = Object.values(EFFECT_FAMILIES)
  assert.equal(new Set(families.map(family => family.storage)).size, families.length)
})

test('three original reference-inspired effect pairs are searchable from the effects library and canvas workbench', () => {
  const references = [
    ['崩坏星穹铁道', 'ruojing/constellation-seal', 'ruojing/sidereal-transit'],
    ['绝区零', 'ruojing/misprint-impact', 'ruojing/bass-quake'],
    ['原神', 'ruojing/leaf-current', 'ruojing/tide-lotus'],
  ] as const
  for (const [query, effect2d, effect3d] of references) {
    const matches = EFFECT_FAMILIES.own.effects.filter(effect => matchesEffectSearch(effect, query))
    assert.deepEqual(matches.map(effect => effect.id), [effect2d, effect3d])
  }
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
    if (node instanceof THREE.InstancedMesh) {
      buffers.push(['instanceMatrix', Array.from(node.instanceMatrix.array.subarray(0, node.count * 16), round)])
    }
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
const palette = (scene: THREE.Object3D) => {
  const values: number[] = []
  scene.traverse(node => { for (const { value } of Object.values(((node as THREE.Mesh).material as THREE.ShaderMaterial | undefined)?.uniforms ?? {})) if (value instanceof THREE.Vector3) values.push(...value.toArray()) })
  return values
}

test('3D effects pose purely from time, loop seamlessly, end empty and vary by seed and palette', () => {
  assert.deepEqual(EFFECT_FAMILIES['3d'].effects, EFFECTS_3D)
  assert.ok(EFFECTS_3D.length >= 6 && EFFECTS_3D.every(effect => effect.kind === '3d'))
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

test('Small Magic presets are selectable by source and keep the original game credit on export', () => {
  const adapted = EFFECTS_3D.filter(effect => effect.category === 'Small Magic')
  assert.deepEqual(adapted.map(effect => effect.id), [
    'fire', 'growth', 'explosion', 'time',
  ].map(key => 'small-magic/' + key))
  for (const query of ['Small Magic', 'small-magic']) {
    assert.deepEqual(EFFECTS_3D.filter(effect => matchesEffectSearch(effect, query)), adapted)
  }
  for (const effect of adapted) {
    assert.ok(!EFFECT_FAMILIES.own.effects.includes(effect))
    const exported = JSON.parse(sheetJson(describeSheet(effect, DEFAULT_EFFECT_OPTIONS), 'effect.png'))
    assert.equal(exported.source, 'https://patch.gg/play/blendi/small-magic')
    assert.equal(exported.reference_version, '2.2.1')
    assert.match(exported.attribution, /blendi/)
  }
})

test('the three original combat spells keep their saved IDs and export as Ruojing originals', () => {
  for (const [name, id] of [
    ['引力奇点', 'small-magic/singularity'], ['寒霜喷流', 'small-magic/frost'], ['断界斩', 'small-magic/cleave'],
  ]) {
    const effect = EFFECTS_3D.find(item => item.id === id)
    assert.ok(effect)
    assert.equal(effect.name, name)
    assert.equal(effect.category, '战斗')
    assert.deepEqual(EFFECT_FAMILIES.own.effects.filter(item => matchesEffectSearch(item, name)), [effect])
    assert.ok(matchesEffectSearch(effect, id))
    const exported = JSON.parse(sheetJson(describeSheet(effect, DEFAULT_EFFECT_OPTIONS), 'effect.png'))
    assert.equal(exported.effect_id, id)
    assert.equal(exported.source, '若境自制')
    assert.equal(exported.reference_version, undefined)
    assert.equal(exported.attribution, undefined)
  }
})

/** 固定序列的随机数，训练场的伤害、击退方向与自动演示因此可复现。 */
const sequence = () => { let k = 0; return () => (k = (k + .381966) % 1) }
const quiet: ArenaSettings = { ...ARENA_DEFAULTS, auto: false, drift: false }
const effect3D = (id: string) => EFFECTS_3D.find(effect => effect.id === id)!.module

test('attack effects declare ordered hit moments and the combo chains its three moves', () => {
  assert.deepEqual(ARENA_SKILLS.slice(0, 4).map(skill => skill.name), ['能量弹', '紫电斩', '天降陨星', '终极连招'])
  assert.deepEqual(ARENA_SKILLS.map(skill => skill.id).sort(), EFFECTS_3D.filter(effect => effect.module.meta.hits).map(effect => effect.id).sort())
  for (const { id, module: { meta } } of ARENA_SKILLS) {
    const hits = meta.hits!
    assert.ok(hits.length > 0 && hits.every(hit => hit.at >= 0 && hit.at < meta.duration && hit.power > 0), id + ' hit outside its timeline')
    assert.deepEqual(hits.map(hit => hit.at), hits.map(hit => hit.at).sort((a, b) => a - b), id + ' hits out of order')
  }
  const combo = effect3D('ruojing/ultimate-combo').meta, parts = ['ruojing/energy-bolt', 'ruojing/thunder-slash', 'ruojing/sky-meteor'].map(id => effect3D(id).meta)
  assert.equal(combo.hits!.length, parts.reduce((n, part) => n + part.hits!.length, 0))
  assert.ok(Math.abs(combo.duration - (3.15 + parts[2].duration)) < 1e-9)
  // 连招的画幅容得下每一招：按世界单位折算，锚点四周的余量都不小于单招
  const room = ({ size, origin, unit }: typeof combo) => [origin[0], origin[1], size[0] - origin[0], size[1] - origin[1]].map(pixels => pixels / unit)
  for (const part of parts) room(part).forEach((needed, side) => assert.ok(room(combo)[side] >= needed - 1e-9, `combo frame is too tight on side ${side}`))
  // 朝固定相机摆放的刀光可以整组转向镜头
  const slash = effect3D('ruojing/thunder-slash'), stage = slash.build({ palette: slash.meta.palette, seed: 4 })
  stage.face!(1.2)
  assert.equal(stage.root.rotation.y, 1.2)
})

test('phoenix rupture shows both impacts on their exact atlas frames after repeated time steps', () => {
  const effect = ARENA_SKILLS.find(skill => skill.id === 'ruojing/phoenix-rupture')
  assert.ok(effect?.own && effect.category === '战斗')
  const { hits, fps } = effect.module.meta
  assert.deepEqual(hits?.map(hit => [hit.at * fps, !!hit.crit]), [[12, false], [24, true]])
  const player = create3DFx(effect.module, { seed: DEFAULT_EFFECT_OPTIONS.seed, flip: false })
  for (const { at } of hits!) {
    player.rewind()
    for (let frame = 0; frame < at * fps; frame++) player.update(1 / fps)
    player.pose()
    assert.ok(close(state(player.scene), snapshot(effect, at)), `impact delayed at ${at}s`)
  }
  player.dispose()
})

test('the arena fires every hit once, applies adjustable feedback and cleans up after each cast', () => {
  for (const skill of ARENA_SKILLS) {
    const arena = createArena(ARENA_SKILLS, { ...quiet }, sequence())
    const idle = arena.scene.children.length, { duration, loop, hits } = skill.module.meta
    arena.cast(skill)
    assert.equal(arena.casts.length, 1)
    let peak = 0, stops = 0
    // 顿帧会拖慢特效的时间，多走几秒保证播完
    for (let i = 0; i < 60 * (duration * 2 + 4); i++) { arena.step(1 / 60); arena.pose(); peak = Math.max(peak, arena.feel.shake); if (arena.feel.hitstop > 0) stops++ }
    assert.equal(arena.casts.length, 0, skill.id + ' never finished')
    assert.equal(arena.scene.children.length, idle, skill.id + ' left objects in the scene')
    assert.ok(peak > 0 && stops > 0, skill.id + ' gave no feedback')
    assert.ok(arena.stats.total > 0)
    assert.equal(arena.numbers.length, 0)
    // 关掉顿帧、数字与速度线后这些反馈不再出现；循环特效播两圈，每圈的命中都算
    const calm = createArena([skill], { ...quiet, hitstop: 0, numbers: false, lines: false }, sequence())
    let count = 0
    calm.onStats = stats => { if (stats.combo) count++ }
    calm.cast(skill)
    for (let i = 0; i < 60 * (duration * 2 + 1); i++) {
      calm.step(1 / 60)
      assert.ok(calm.feel.hitstop <= 0 && calm.numbers.length === 0 && calm.lines.length === 0, skill.id + ' ignores disabled feedback')
    }
    assert.equal(count, hits!.length * (loop ? 2 : 1), skill.id + ' hit count')
    arena.dispose(); calm.dispose()
  }
})

test('arena feedback scales with its settings, slow motion stretches a cast and the camera stays in range', () => {
  const [bolt] = ARENA_SKILLS, hit = bolt.module.meta.hits![0].at
  const reach = (settings: Partial<ArenaSettings>) => {
    const arena = createArena([bolt], { ...quiet, hitstop: 0, ...settings }, sequence())
    const rest = arena.center()[0], home = arena.camera.position.clone()
    arena.cast(bolt)
    let pushed = 0, moved = 0
    for (let i = 0; i < 60 * 4; i++) { arena.step(1 / 60); arena.pose(); pushed = Math.max(pushed, arena.center()[0] - rest); moved = Math.max(moved, arena.camera.position.distanceTo(home)) }
    arena.dispose()
    return { pushed, moved }
  }
  const normal = reach({}), strong = reach({ knockback: 2 }), still = reach({ knockback: 0, shake: 0, punch: 0 })
  assert.ok(normal.pushed > .05 && strong.pushed > normal.pushed * 1.5)
  assert.ok(still.pushed < 1e-9 && still.moved < 1e-9 && normal.moved > .05)
  // 慢动作：0.3 倍速下命中晚到，真实时间约为原来的 1 / 0.3
  const slow = createArena([bolt], { ...quiet, speed: .3 }, sequence())
  slow.cast(bolt)
  let landed = 0
  for (let i = 1; i <= 60 * 8 && !landed; i++) { slow.step(1 / 60); if (slow.stats.combo) landed = i / 60 }
  assert.ok(Math.abs(landed - hit / .3) < .05, `slow-motion hit landed at ${landed}s`)
  // 连击计数在最后一次命中 2.2 秒后清零，总伤害保留到手动清空
  for (let i = 0; i < 60 * 12; i++) slow.step(1 / 60)
  assert.equal(slow.stats.combo, 0); assert.ok(slow.stats.total > 0)
  slow.resetStats(); assert.deepEqual(slow.stats, { combo: 0, total: 0 })
  slow.orbit(0, 1e6); slow.zoom(1e-6); slow.pose()
  assert.ok(slow.view.pitch <= 1.25 && slow.view.distance >= 3.4 && slow.camera.position.y > 0)
  slow.orbit(0, -1e6); slow.zoom(1e9)
  assert.ok(slow.view.pitch >= .06 && slow.view.distance <= 12)
  slow.dispose()
})

test('the arena demonstrates on its own, picks up a new look for later casts and caps simultaneous casts', () => {
  const arena = createArena(ARENA_SKILLS, { ...quiet, auto: true }, sequence())
  for (let i = 0; i < 60 * 2 && !arena.casts.length; i++) arena.step(1 / 60)
  assert.equal(arena.casts.length, 1, 'auto demo did not start')
  arena.settings = { ...quiet }
  for (let i = 0; i < 60 * 20; i++) arena.step(1 / 60)
  assert.equal(arena.casts.length, 0, 'auto demo kept casting after it was switched off')
  const [bolt] = ARENA_SKILLS, epoch = arena.epoch
  arena.cast(bolt)
  const before = palette(arena.casts[0].holder)
  arena.restyle({ palette: ['#000000', '#111111', '#222222', '#333333', '#444444', '#555555', '#666666'], seed: 9 })
  assert.equal(arena.epoch, epoch + 1)
  assert.deepEqual(palette(arena.casts[0].holder), before, 'a playing cast changed its look')
  arena.cast(bolt)
  assert.notDeepEqual(palette(arena.casts[1].holder), before)
  for (let i = 0; i < 8; i++) arena.cast(bolt)
  assert.equal(arena.casts.length, 6)
  arena.dispose()
  assert.equal(arena.casts.length, 0)
})

test('workbench restores a valid orbit only for its saved view', () => {
  const pose = { view: 'perspective', position: [3, 2, 7], target: [0, 1, 0], up: [0, 1, 0], zoom: 1.2 }
  assert.deepEqual(readCamera(JSON.stringify(pose), 'perspective'), pose)
  assert.equal(readCamera(JSON.stringify(pose), 'front'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, target: [null, 1, 0] }), 'perspective'), null)
  assert.equal(readCamera(JSON.stringify({ ...pose, zoom: 0 }), 'perspective'), null)
  assert.equal(readCamera('{', 'perspective'), null)
})
