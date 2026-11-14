// 特效训练场的运行时：把带命中时刻的 3D 攻击特效放进一个可以转动镜头的立体场地里连续释放，
// 并在每次命中时叠加打击反馈——镜头震动、顿帧、镜头推近、全屏闪光、速度线、伤害数字与靶子击退，各项强度都可调。
// 这些反馈属于游戏镜头与界面，不会烘进精灵图；训练场用来在导出前看清一招放进游戏后的观感。
// 场地与反馈的手感改写自创作者自制的 Canvas 3D 演示页「3D 攻击特效」，用 three.js 重新实现，未使用 pixelfx 代码。
//
// createArena 只搭场景、推进时间，不依赖浏览器，可在 Node 测试里运行；mountArena 负责 WebGL 渲染、叠加层与镜头操作。
import * as THREE from 'three'
import { clamp, ramp, type RGB } from './effects-2d.ts'
import { CASTER, Glows, HIT, RING, TAU, disposeTree, ground, shader, tint, type Effect3DModule, type Effect3DStage, type EffectHit, type V3 } from './effects-3d.ts'

/** 打击反馈与场地的可调项。前五项是倍率（0 为关闭，1 为演示页原有的强度）；speed 为时间流速。 */
export type ArenaSettings = {
  shake: number; hitstop: number; punch: number; flash: number; knockback: number; speed: number
  lines: boolean; numbers: boolean; drift: boolean; auto: boolean; target: boolean
}
export const ARENA_DEFAULTS: ArenaSettings = { shake: 1, hitstop: 1, punch: 1, flash: 1, knockback: 1, speed: 1, lines: true, numbers: true, drift: true, auto: true, target: true }
export type ArenaSkill = { id: string; name: string; module: Effect3DModule }
export type ArenaStats = { combo: number; total: number }
type Look = { palette?: string[]; seed: number }
type Cast = { skill: ArenaSkill; look: string; stage: Effect3DStage; holder: THREE.Group; t: number; total: number; hits: EffectHit[]; next: number; color: RGB }

// ANCHOR 靶子脚下的地面，即特效的锚点；施法者按特效的站位约定站在它左侧。FOCUS 镜头注视的位置，在两者中间
const ANCHOR: V3 = [1.8, 0, 0], FOCUS: V3 = [0, 1.1, 0]
// 循环特效在训练场里播放的圈数，以及进场、退场时缩放过渡的时间
const LAPS = 2, BLEND = .25
// 连击计数在最后一次命中后保留的时间；伤害数字停留的时间；速度线停留的时间（秒）
const COMBO_HOLD = 2.2, NUMBER_LIFE = 1.25, LINES_LIFE = .28
// 镜头：最近与最远距离、俯仰范围（弧度）
const NEAR = 3.4, FAR = 12, LOW = .06, HIGH = 1.25
const VIOLET: RGB = [176, 110, 255], CYAN: RGB = [90, 200, 255], WHITE: RGB = [255, 255, 255]

// 地面：向远处淡出的网格，被施法者、靶子与最近两次命中的光照亮。uLight 为光的 x、z 与半径，uGlow 为颜色与强度
const FLOOR = /* glsl */`
uniform vec3 uLight[4]; uniform vec4 uGlow[4];
void main() {
  vec2 cell = vPos.xz * 2.;
  vec2 grid = abs(fract(cell - .5) - .5) / fwidth(cell);
  float line = 1. - min(min(grid.x, grid.y), 1.);
  vec3 color = vec3(.1, .17, .34) * max(0., 1. - length(vPos.xz) / 7.) * line;
  for (int i = 0; i < 4; i++) {
    vec2 d = vPos.xz - uLight[i].xy;
    float k = uGlow[i].a * exp(-dot(d, d) / (uLight[i].z * uLight[i].z * .35));
    color += uGlow[i].rgb * k * (line * .8 + .14);
  }
  gl_FragColor = vec4(color, 1.);
}`
// 靶子：分面着色的水晶，受击时整体闪白
const GEM = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim; uniform float uFlash;
void main() {
  vec3 c = min(facet(flatNormal(vView), normalize(vView), uDark, uMid, uLight, uRim, 40.), 1.);
  gl_FragColor = vec4(mix(c, vec3(1.), uFlash), 1.);
}`
const LINE = /* glsl */`
uniform vec3 uColor; uniform float uAlpha;
void main() { gl_FragColor = vec4(uColor, uAlpha); }`

export type Arena = ReturnType<typeof createArena>

export function createArena(skills: ArenaSkill[], settings: ArenaSettings = { ...ARENA_DEFAULTS }, rng: () => number = Math.random) {
  const range = (a: number, b: number) => a + (b - a) * rng()
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(54, 1, .1, 200)
  // 镜头：yaw 与 pitch 由拖动改变，sway 为缓慢漂移的偏角
  const view = { yaw: -.32, pitch: .3, distance: 7.2, sway: 0, time: 0 }
  // 打击反馈的当前强度，命中时累加、随后衰减；倍率在用到的地方才乘上，拖动滑块时立即生效
  const feel = { shake: 0, punch: 0, flash: 0, color: WHITE, hitstop: 0 }
  const stats = { combo: 0, total: 0, hold: 0 }
  const target = { offset: new THREE.Vector3(), velocity: new THREE.Vector3(), spin: .6, turn: 0, flash: 0 }
  const casts: Cast[] = []
  const numbers: { position: V3; text: string; life: number; crit: boolean; color: RGB }[] = []
  const lines: { life: number; rays: [number, number, number][] }[] = []
  const lights: { color: RGB; radius: number; power: number; life: number; max: number }[] = []
  // 备用的特效场景：每款留一份已建好的，释放时直接取用，着色器不必在出手的瞬间编译。look 记下它所用的配色与种子
  const pool = new Map<string, { look: string; stages: Effect3DStage[] }>()
  let look: Look = { seed: 4 }, lookKey = '4|', epoch = 0, clock = 0, idle = 3.5

  const floor = new THREE.Mesh(ground(14), shader(FLOOR, { uLight: [0, 1, 2, 3].map(() => new THREE.Vector3(0, 0, 1)), uGlow: [0, 1, 2, 3].map(() => new THREE.Vector4()) }))
  // 靶子：悬空的六棱水晶，外面套一道缓缓转动的光环和五颗光点
  const dummy = new THREE.Group()
  const gem = new THREE.Mesh(new THREE.LatheGeometry([new THREE.Vector2(0, -.62), new THREE.Vector2(.36, 0), new THREE.Vector2(0, .62)], 6),
    shader(GEM, { uDark: tint([52, 30, 112]), uMid: tint([112, 72, 204]), uLight: tint([196, 168, 255]), uRim: tint([228, 208, 255]), uFlash: 0 }, { blend: 'solid', side: THREE.DoubleSide }))
  const halo = new THREE.Mesh(new THREE.TorusGeometry(.62, .006, 6, 72).rotateX(Math.PI / 2), shader(LINE, { uColor: tint(VIOLET), uAlpha: .4 }))
  halo.rotation.z = .24
  const aura = new Glows(8)
  dummy.add(gem, halo, aura.points)
  // 施法者：一团青色的光与三道各自转动的细环，脚下一圈光环标出站位
  const caster = new THREE.Group()
  caster.position.set(ANCHOR[0] + CASTER[0], CASTER[1], ANCHOR[2] + CASTER[2])
  const hoops = [.36, .44, .52].map((radius, i) => {
    const hoop = new THREE.Mesh(new THREE.TorusGeometry(radius, .005, 6, 64), shader(LINE, { uColor: tint(i === 1 ? WHITE : CYAN), uAlpha: .3 }))
    caster.add(hoop)
    return hoop
  })
  const core = new Glows(2)
  const mark = new THREE.Mesh(ground(.72), shader(RING, { uColor: tint(CYAN), uHot: tint(WHITE), uGrow: .8, uWidth: .1, uAlpha: .4 }))
  mark.position.y = -CASTER[1]
  caster.add(core.points, mark)
  // 环境：缓缓上浮的微光与远处的星点
  const motes = new Glows(70), stars = new Glows(140)
  const drifting = Array.from({ length: 70 }, () => ({ x: range(-5, 5), y: range(0, 2.8), z: range(-4.5, 3.6), rise: range(.02, .11), phase: range(0, TAU), size: range(.04, .1) }))
  stars.begin()
  for (let i = 0; i < 140; i++) {
    const a = range(0, TAU), lift = range(.08, 1.1), far = range(38, 60)
    stars.add(Math.cos(a) * Math.cos(lift) * far, Math.sin(lift) * far, Math.sin(a) * Math.cos(lift) * far, range(.25, .7), [200, 215, 255], range(.15, .7))
  }
  stars.end()
  scene.add(floor, stars.points, motes.points, caster, dummy)

  const build = (skill: ArenaSkill) => skill.module.build({ palette: look.palette ?? skill.module.meta.palette, seed: look.seed })
  /** 取这款特效的备用场景；配色或种子换过时先建新的再释放旧的，着色器程序不会因引用归零而被丢弃。 */
  function spare(skill: ArenaSkill) {
    let entry = pool.get(skill.id)
    if (entry?.look !== lookKey) {
      const stage = build(skill)
      for (const old of entry?.stages ?? []) disposeTree(old.root)
      entry = { look: lookKey, stages: [stage] }
      pool.set(skill.id, entry)
    }
    return entry
  }
  function retire(cast: Cast) {
    casts.splice(casts.indexOf(cast), 1)
    scene.remove(cast.holder); cast.holder.remove(cast.stage.root)
    const entry = pool.get(cast.skill.id)
    if (entry?.look === cast.look && entry.stages.length < 2) entry.stages.push(cast.stage)
    else disposeTree(cast.stage.root)
  }
  /** 靶子中心当前的位置：受击点加上被击退的偏移与悬浮的起伏。 */
  const center = (): V3 => [ANCHOR[0] + HIT[0] + target.offset.x, HIT[1] + target.offset.y + Math.sin(clock * 1.6) * .055, ANCHOR[2] + HIT[2] + target.offset.z]
  const report = () => arena.onStats?.({ combo: stats.combo, total: stats.total })

  function impact(cast: Cast, { power, crit }: EffectHit) {
    const s = arena.settings
    feel.shake += .17 * power; feel.punch = Math.min(1, feel.punch + .55 * power)
    feel.flash = Math.min(.75, feel.flash + .3 * power); feel.color = cast.color
    feel.hitstop = Math.max(feel.hitstop, .075 * Math.min(power, 1.6) * s.hitstop)
    lights.push({ color: cast.color, radius: 2.7 * Math.min(power, 2), power: 1.4 * power, life: .9, max: .9 })
    if (power >= 1 && s.lines) lines.push({ life: LINES_LIFE, rays: Array.from({ length: 70 }, () => [range(0, TAU), range(.25, .45), range(.5, 2.5)]) })
    const [x, y, z] = center()
    if (s.target) {
      // 被击向远离施法者的一侧，略带上下与前后的偏差
      target.flash = Math.max(target.flash, Math.min(1, .55 + .45 * power))
      target.velocity.add(new THREE.Vector3(1, range(-.2, .3), range(-.4, .4)).normalize().multiplyScalar(2.25 * power * s.knockback))
      target.spin += 7 * power * s.knockback
    }
    const damage = Math.round(power * range(1000, 1400) * (crit ? 2 : 1))
    // 连击时数字左右交替、逐个抬高，不叠在一起
    const slot = stats.combo
    if (s.numbers) numbers.push({ position: [x + (slot % 2 ? 1 : -1) * range(.35, .75), y + .5 + slot % 4 * .26 + range(0, .08), z], text: (crit ? '暴击 ' : '') + damage, life: NUMBER_LIFE, crit: !!crit, color: cast.color })
    stats.total += damage; stats.combo++; stats.hold = COMBO_HOLD
    report()
  }

  const arena = {
    scene, camera, skills, settings, view, feel, casts, numbers, lines, center,
    /** 连击数或总伤害变化时调用。 */
    onStats: undefined as ((stats: ArenaStats) => void) | undefined,
    /** 配色或种子每换一次加一；渲染端据此重新预热各款特效的着色器。 */
    get epoch() { return epoch },
    get stats(): ArenaStats { return { combo: stats.combo, total: stats.total } },
    /** 释放一招。byUser 为 false 时是自动演示放的，不推迟下一次自动演示。 */
    cast(skill: ArenaSkill, byUser = true) {
      const entry = spare(skill), stage = entry.stages.pop() ?? build(skill)
      const { duration, loop, hits = [], palette } = skill.module.meta, total = loop ? duration * LAPS : duration
      const holder = new THREE.Group()
      holder.position.set(...ANCHOR); holder.add(stage.root)
      // 朝固定相机摆放的特效（刀光）转向此刻的镜头
      arena.pose()
      stage.face?.(Math.atan2(camera.position.x - ANCHOR[0], camera.position.z - ANCHOR[2]))
      stage.update(0)
      scene.add(holder)
      casts.push({ skill, look: lookKey, stage, holder, t: 0, total, next: 0, color: ramp(look.palette ?? palette)[4],
        hits: Array.from({ length: loop ? LAPS : 1 }, (_, lap) => hits.map(hit => ({ ...hit, at: hit.at + lap * duration }))).flat() })
      // 同时最多六招，再多就让最早的一招提前收场
      if (casts.length > 6) retire(casts[0])
      idle = -total - (byUser ? 3 : 0)
    },
    /** 换配色或粒子种子：之后释放的招式用新的外观，正在播放的不受影响。 */
    restyle(next: Look) { look = next; lookKey = `${next.seed}|${next.palette?.join() ?? ''}`; epoch++ },
    /** 备好这款特效的场景并返回它的根节点，供渲染端预编译着色器；备用的那份正在播放时返回 null。 */
    warm(skill: ArenaSkill) { return spare(skill).stages[0]?.root ?? null },
    resetStats() { stats.combo = 0; stats.total = 0; stats.hold = 0; numbers.length = 0; report() },
    /** 推进 rdt 秒（真实时间）。特效、靶子与伤害数字按流速与顿帧折算后的时间走，镜头与反馈的衰减按真实时间走。 */
    step(rdt: number) {
      const s = arena.settings
      let scale = s.speed
      if (feel.hitstop > 0) { feel.hitstop -= rdt; scale *= .06 }
      const dt = rdt * scale
      clock += dt; view.time += rdt
      view.sway += ((s.drift ? Math.sin(view.time * .22) * .42 : 0) - view.sway) * Math.min(1, rdt * 3)
      for (const cast of [...casts]) {
        cast.t += dt
        while (cast.next < cast.hits.length && cast.t >= cast.hits[cast.next].at) impact(cast, cast.hits[cast.next++])
        if (cast.t >= cast.total) { retire(cast); continue }
        const { duration, loop } = cast.skill.module.meta
        cast.stage.update(loop ? cast.t % duration : cast.t)
        if (loop) cast.holder.scale.setScalar(Math.max(.001, Math.min(1, cast.t / BLEND, (cast.total - cast.t) / BLEND)))
      }
      feel.shake *= Math.exp(-7 * rdt); feel.punch *= Math.exp(-4.5 * rdt); feel.flash *= Math.exp(-9 * rdt)
      // 靶子：被弹簧拉回原位，转速回落到平时的慢转
      target.velocity.addScaledVector(target.offset, -55 * dt).multiplyScalar(Math.max(0, 1 - 7 * dt))
      target.offset.addScaledVector(target.velocity, dt)
      target.turn += target.spin * dt; target.spin += (.6 - target.spin) * Math.min(1, dt * 2.2); target.flash *= Math.exp(-7 * dt)
      for (const list of [numbers, lights]) for (let i = list.length - 1; i >= 0; i--) if ((list[i].life -= dt) <= 0) list.splice(i, 1)
      for (let i = lines.length - 1; i >= 0; i--) if ((lines[i].life -= rdt) <= 0) lines.splice(i, 1)
      for (const mote of drifting) { mote.y += mote.rise * dt; if (mote.y > 2.9) { mote.y = 0; mote.x = range(-5, 5); mote.z = range(-4.5, 3.6) } }
      if (stats.combo && (stats.hold -= rdt) <= 0) { stats.combo = 0; report() }
      idle += rdt
      if (s.auto && idle > 4.5 && skills.length) arena.cast(skills[Math.floor(rng() * skills.length) % skills.length], false)
    },
    /** 按当前状态摆好镜头、靶子、施法者与地面的光。 */
    pose() {
      const s = arena.settings, yaw = view.yaw + view.sway, shake = feel.shake * s.shake
      const [fx, fy, fz] = FOCUS.map(value => value + (rng() - .5) * shake)
      const distance = view.distance * (1 - feel.punch * .13 * s.punch), flat = Math.cos(view.pitch) * distance
      camera.position.set(fx + flat * Math.sin(yaw), fy + Math.sin(view.pitch) * distance, fz + flat * Math.cos(yaw))
      camera.lookAt(fx, fy, fz)
      camera.updateMatrixWorld()
      dummy.visible = s.target
      dummy.position.set(...center())
      gem.rotation.set(0, target.turn, clamp(-target.offset.x * 1.1, -.5, .5))
      gem.material.uniforms.uFlash.value = target.flash
      halo.rotation.y = clock * .7; halo.material.uniforms.uAlpha.value = .35 + .4 * target.flash
      aura.begin()
      aura.add(0, 0, 0, 2.1 + 1.8 * target.flash, VIOLET, .28 + .6 * target.flash); aura.add(0, .62, 0, .45, WHITE, .4 + .5 * target.flash)
      for (let k = 0; k < 5; k++) {
        const a = clock * 1.4 + k / 5 * TAU
        aura.add(Math.cos(a) * .62, Math.sin(a * 2) * .055, Math.sin(a) * .62, .16, VIOLET, .8)
      }
      aura.end()
      hoops.forEach((hoop, k) => { const a = clock * (1.1 + k * .55) + k * 2.1; hoop.rotation.set(a * .7, a, 0) })
      const pulse = 1 + Math.sin(clock * 4) * .06
      core.begin(); core.add(0, 0, 0, 1.15 * pulse, CYAN, .7); core.add(0, 0, 0, .36 * pulse, WHITE, 1); core.end()
      motes.begin()
      for (const mote of drifting) motes.add(mote.x + Math.sin(clock * .5 + mote.phase) * .1, mote.y, mote.z, mote.size * 3, [120, 150, 255], .25 + .15 * Math.sin(clock * 2 + mote.phase))
      motes.end()
      // 地面的光：施法者、靶子，再加最亮的两次命中
      const { uLight, uGlow } = floor.material.uniforms, [x, , z] = center()
      const lit = [
        { x: caster.position.x, z: caster.position.z, radius: 1.35, color: CYAN, power: .35 },
        { x, z, radius: 1.15, color: VIOLET, power: s.target ? .25 + .8 * target.flash : 0 },
        ...lights.map(light => ({ x: ANCHOR[0], z: ANCHOR[2], radius: light.radius, color: light.color, power: light.power * light.life / light.max })).sort((a, b) => b.power - a.power),
      ]
      for (let i = 0; i < 4; i++) {
        const light = lit[i]
        uLight.value[i].set(light?.x ?? 0, light?.z ?? 0, light?.radius ?? 1)
        uGlow.value[i].set((light?.color[0] ?? 0) / 255, (light?.color[1] ?? 0) / 255, (light?.color[2] ?? 0) / 255, light?.power ?? 0)
      }
    },
    /** 拖动镜头：dx、dy 为指针移动的像素。 */
    orbit(dx: number, dy: number) { view.yaw -= dx * .006; view.pitch = clamp(view.pitch + dy * .004, LOW, HIGH) },
    zoom(factor: number) { view.distance = clamp(view.distance * factor, NEAR, FAR) },
    /** 画面宽高比变化时调用；竖屏时加大视场角，两侧的施法者与靶子仍在画面内。 */
    resize(aspect: number) {
      camera.aspect = aspect; camera.fov = 2 * Math.atan(Math.tan(27 * Math.PI / 180) * Math.max(1, 1.12 / aspect)) * 180 / Math.PI
      camera.updateProjectionMatrix()
    },
    dispose() {
      for (const cast of [...casts]) retire(cast)
      for (const { stages } of pool.values()) for (const stage of stages) disposeTree(stage.root)
      pool.clear(); disposeTree(scene)
    },
  }
  arena.pose()
  return arena
}

/** 在 container 里挂上训练场的画面与叠加层并开始播放；浏览器无法创建 WebGL 上下文时返回 null。 */
export function mountArena(container: HTMLElement, arena: Arena) {
  const stage = document.createElement('canvas'), overlay = document.createElement('canvas')
  let renderer: THREE.WebGLRenderer
  try { renderer = new THREE.WebGLRenderer({ canvas: stage, antialias: true, powerPreference: 'high-performance' }) } catch { return null }
  overlay.className = 'arena-overlay'
  container.append(stage, overlay)
  const ctx = overlay.getContext('2d')!
  // 夜空：自上而下由深蓝过渡到近黑
  const sky = document.createElement('canvas')
  sky.width = 2; sky.height = 256
  const paint = sky.getContext('2d')!, fill = paint.createLinearGradient(0, 0, 0, 256)
  fill.addColorStop(0, '#0b1030'); fill.addColorStop(.55, '#070a1c'); fill.addColorStop(1, '#030409')
  paint.fillStyle = fill; paint.fillRect(0, 0, 2, 256)
  const backdrop = new THREE.CanvasTexture(sky)
  backdrop.colorSpace = THREE.SRGBColorSpace
  arena.scene.background = backdrop

  let width = 0, height = 0
  const fit = () => {
    const w = container.clientWidth, h = container.clientHeight, ratio = Math.min(window.devicePixelRatio || 1, 2)
    if (!w || !h || (w === width && h === height)) return
    width = w; height = h
    renderer.setPixelRatio(ratio); renderer.setSize(w, h, false)
    overlay.width = Math.round(w * ratio); overlay.height = Math.round(h * ratio)
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
    arena.resize(w / h)
  }
  const observer = new ResizeObserver(fit)
  observer.observe(container); fit()

  const point = new THREE.Vector3()
  /** 世界坐标投到叠加层上的像素位置；在镜头背后时返回 null。 */
  const project = ([x, y, z]: V3) => {
    point.set(x, y, z).project(arena.camera)
    return point.z > 1 ? null : { x: (point.x + 1) / 2 * width, y: (1 - point.y) / 2 * height, scale: height / 2 * arena.camera.projectionMatrix.elements[5] / Math.max(.1, arena.camera.position.distanceTo(point.set(x, y, z))) }
  }
  const css = ([r, g, b]: RGB, a: number) => `rgba(${r | 0},${g | 0},${b | 0},${clamp(a).toFixed(3)})`
  function drawOverlay() {
    const s = arena.settings
    ctx.clearRect(0, 0, width, height)
    // 速度线：自画面边缘指向靶子
    const hub = project(arena.center())
    if (hub) for (const burst of arena.lines) {
      const f = burst.life / LINES_LIFE, reach = Math.hypot(width, height)
      ctx.strokeStyle = css(WHITE, .35 * f)
      for (const [angle, start, thick] of burst.rays) {
        const from = start * Math.min(width, height) * (1.4 - f * .4)
        ctx.lineWidth = thick
        ctx.beginPath(); ctx.moveTo(hub.x + Math.cos(angle) * from, hub.y + Math.sin(angle) * from); ctx.lineTo(hub.x + Math.cos(angle) * reach, hub.y + Math.sin(angle) * reach); ctx.stroke()
      }
    }
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round'
    for (const number of arena.numbers) {
      const age = 1 - number.life / NUMBER_LIFE, at = project([number.position[0], number.position[1] + age * .6, number.position[2]])
      if (!at) continue
      // 弹出时先放大再回落
      const pop = age < .1 ? age / .1 * 1.5 : age < .22 ? 1.5 - (age - .1) / .12 * .5 : 1
      const size = (number.crit ? 40 : 28) * pop * clamp(at.scale / 110, .6, 1.6)
      ctx.globalAlpha = Math.min(1, number.life / NUMBER_LIFE * 3)
      ctx.font = `italic 900 ${size}px system-ui,"PingFang SC","Microsoft YaHei",sans-serif`
      ctx.lineWidth = size * .18; ctx.strokeStyle = css(number.color.map(value => value * .45) as RGB, 1); ctx.strokeText(number.text, at.x, at.y)
      ctx.fillStyle = number.crit ? '#fff3c4' : '#ffffff'; ctx.fillText(number.text, at.x, at.y)
    }
    ctx.globalAlpha = 1
    const flash = arena.feel.flash * s.flash
    if (flash > .005) { ctx.fillStyle = css(arena.feel.color.map(value => (value + 255) / 2) as RGB, flash * .55); ctx.fillRect(0, 0, width, height) }
  }

  // 预热：每帧备好一款特效并编译它的着色器，第一次出手时不卡顿；配色或种子换过后重来一遍
  let warmed = 0, seen = arena.epoch
  function render(rdt: number) {
    fit()
    if (seen !== arena.epoch) { seen = arena.epoch; warmed = 0 }
    if (warmed < arena.skills.length) {
      const root = arena.warm(arena.skills[warmed++])
      if (root) { arena.scene.add(root); renderer.compile(arena.scene, arena.camera); arena.scene.remove(root) }
    }
    arena.step(rdt); arena.pose()
    renderer.render(arena.scene, arena.camera)
    drawOverlay()
  }
  let frame = 0, last: number | undefined
  const tick = (time: number) => {
    frame = requestAnimationFrame(tick)
    const rdt = last === undefined ? 0 : Math.min((time - last) / 1000, .05)
    last = time
    if (!document.hidden) render(rdt)
  }
  frame = requestAnimationFrame(tick)

  // 镜头操作：单指或鼠标拖动旋转，滚轮或双指缩放
  const pointers = new Map<number, [number, number]>()
  let pinch = 0
  const spread = () => { const [a, b] = [...pointers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) }
  overlay.addEventListener('pointerdown', event => {
    overlay.setPointerCapture(event.pointerId); pointers.set(event.pointerId, [event.clientX, event.clientY])
    if (pointers.size === 2) pinch = spread()
  })
  overlay.addEventListener('pointermove', event => {
    const previous = pointers.get(event.pointerId)
    if (!previous) return
    if (pointers.size === 1) arena.orbit(event.clientX - previous[0], event.clientY - previous[1])
    pointers.set(event.pointerId, [event.clientX, event.clientY])
    if (pointers.size === 2 && pinch > 0) { const now = spread(); if (now > 0) { arena.zoom(pinch / now); pinch = now } }
  })
  const release = (event: PointerEvent) => { pointers.delete(event.pointerId); pinch = 0 }
  overlay.addEventListener('pointerup', release); overlay.addEventListener('pointercancel', release)
  overlay.addEventListener('wheel', event => { event.preventDefault(); arena.zoom(Math.exp(event.deltaY * .001)) }, { passive: false })

  return {
    /** 立即推进并重画一帧；页面在后台、浏览器不触发动画帧时也可用它检查画面。 */
    render,
    dispose() {
      cancelAnimationFrame(frame); observer.disconnect()
      arena.scene.background = null; backdrop.dispose()
      renderer.dispose(); renderer.forceContextLoss()
      stage.remove(); overlay.remove()
    },
  }
}
