// 赤刃连斩 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0–0.12s 刀尖在左上方闪出一点寒光；0.04s 第一刀自左上斩向右下，0.16s 第二刀自左下斩向右上，
// 两道弯月刀光交叉成 X，各自在受击点闪出星芒与火花，留下细长的斩痕；0.29s 第三刀横斩收尾，约 0.31s 命中：
// 闪光与十字星芒炸开，冲击环扩散，集中线向外飞散，火花与刀光碎片四溅；X 斩痕随之向两侧裂开消散，
// 横斩的斩痕停留片刻后同样裂开；余光点缓缓上浮，1.15s 时全部淡出，最后一帧为空。
// 锚点在受击点，攻击者在左侧；攻击者在右侧时打开水平镜像。全部用叠加混合，只取配色中偏亮的 C[3]–C[6]。
import { clamp, glow, outCubic, outQuart, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

/** 一刀：刀光是以 (cx, cy) 为圆心、半径 r 的圆弧，start 起手后用 swing 秒自 a0 扫到 a1；width 为刀光最厚处，
 *  scar 为刀光中点处的挥动方向（斩痕与火花沿它展开），hit 为刀头扫过中点、命中受击点的时刻，power 为这一刀的力度。 */
type Slash = { start: number; swing: number; cx: number; cy: number; r: number; a0: number; a1: number; width: number; scar: number; hit: number; power: number }

const TAU = Math.PI * 2
// D 总时长；DRAG 火花与碎片的阻尼；TILT 冲击环压扁的比例
const D = 1.15, DRAG = 3.4, TILT = .55

/** 由刀光中点 (px, py)、中点处的外法线角 m、半径 r、半张角 h 与挥动方向 dir（1 为顺时针）确定一刀。 */
function slash(start: number, swing: number, px: number, py: number, m: number, r: number, h: number, dir: 1 | -1, width: number, power: number): Slash {
  return { start, swing, cx: px - r * Math.cos(m), cy: py - r * Math.sin(m), r, a0: m - dir * h, a1: m + dir * h, width, power,
    scar: m + dir * Math.PI / 2,
    // 刀头按 outQuart 扫过，outQuart(x) = 0.5 时到达中点
    hit: start + swing * (1 - .5 ** .25) }
}

// 两道斜斩的圆心都在左侧（攻击者一侧），刀光外凸朝右；横斩半径更大、更厚，略向右下压
const SLASHES = [
  slash(.04, .11, -5, -7, -Math.PI / 4, 120, .7, 1, 24, .55),
  slash(.16, .11, -5, 7, Math.PI / 4, 120, .7, -1, 24, .55),
  slash(.29, .15, 4, -14, -Math.PI / 2 + .25, 170, .6, 1, 36, 1),
]
const FINISH = SLASHES[2], FIN = FINISH.hit

const angle = (s: Slash, u: number) => s.a0 + (s.a1 - s.a0) * u
/** 刀光的截面形状：两端收尖，最厚处靠近刀头。 */
const shape = (u: number) => Math.sin(Math.PI * u ** 1.7)

/** 自 (x, y) 向 angle 方向伸出的一道尖芒，根部最亮，到尖端淡出。 */
function ray(ctx: CanvasRenderingContext2D, x: number, y: number, angle: number, length: number, width: number, color: RGB, alpha: number) {
  if (alpha <= 0 || length <= 0) return
  const dx = Math.cos(angle), dy = Math.sin(angle), fill = ctx.createLinearGradient(x, y, x + dx * length, y + dy * length)
  fill.addColorStop(0, rgba(color, alpha)); fill.addColorStop(1, rgba(color, 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.moveTo(x - dy * width, y + dx * width); ctx.lineTo(x + dx * length, y + dy * length); ctx.lineTo(x + dy * width, y - dx * width); ctx.closePath(); ctx.fill()
}

/** 沿 angle 方向的细长光片，两端收尖、中段最宽：用于斩痕和刀光碎片。 */
function sliver(ctx: CanvasRenderingContext2D, x: number, y: number, angle: number, length: number, width: number, color: RGB, alpha: number) {
  if (alpha <= 0 || length <= 0 || width <= 0) return
  const hx = Math.cos(angle) * length / 2, hy = Math.sin(angle) * length / 2, nx = -Math.sin(angle) * width, ny = Math.cos(angle) * width
  ctx.fillStyle = rgba(color, alpha)
  ctx.beginPath(); ctx.moveTo(x - hx, y - hy)
  ctx.quadraticCurveTo(x + nx, y + ny, x + hx, y + hy); ctx.quadraticCurveTo(x - nx, y - ny, x - hx, y - hy)
  ctx.fill()
}

/** 弯月刀光的一层：沿弧自 from 到 to（a0→a1 的比例），在半径 base 与 base + width·shape(u) 之间成带，width 为负时向内。
 *  尾部透明、刀头最亮；分段填充，叠加混合下相邻两段的抗锯齿边缘相加，不留接缝。 */
function band(ctx: CanvasRenderingContext2D, s: Slash, from: number, to: number, base: number, width: number, fill: string | CanvasGradient, alpha: number) {
  if (alpha <= 0 || width === 0 || to - from < .004) return
  const n = 20, edge = (u: number) => { const g = angle(s, from + (to - from) * u); return [Math.cos(g), Math.sin(g)] }
  ctx.fillStyle = fill
  let [c0, s0] = edge(0)
  for (let i = 0; i < n; i++) {
    const u0 = i / n, u1 = (i + 1) / n, [c1, s1] = edge(u1), w0 = base + width * shape(u0), w1 = base + width * shape(u1)
    ctx.globalAlpha = alpha * ((u0 + u1) / 2) ** 1.4
    ctx.beginPath()
    ctx.moveTo(s.cx + c0 * base, s.cy + s0 * base); ctx.lineTo(s.cx + c1 * base, s.cy + s1 * base)
    ctx.lineTo(s.cx + c1 * w1, s.cy + s1 * w1); ctx.lineTo(s.cx + c0 * w0, s.cy + s0 * w0)
    ctx.closePath(); ctx.fill()
    c0 = c1; s0 = s1
  }
  ctx.globalAlpha = 1
}

/** 一道刀光：刀头先快后慢地扫过，整道弯月在挥完时最完整，随后尾部追上刀头、刀光收短变细；外沿是白热的刃口，向内渐暗，向外泛出光晕，两侧拖着细风线。 */
function blade(ctx: CanvasRenderingContext2D, C: RGB[], s: Slash, t: number) {
  const age = t - s.start
  if (age <= 0) return
  const head = outQuart(clamp(age / s.swing)), tail = clamp((age - s.swing * .75) / (s.swing * 2.2)) ** 1.6, span = head - tail
  if (span < .004) return
  const w = s.width * Math.min(1, span / .5), { cx, cy, r } = s
  // 刃身：向内由透明过渡到刃口的白
  const body = ctx.createRadialGradient(cx, cy, r - w, cx, cy, r)
  body.addColorStop(0, rgba(C[3], 0)); body.addColorStop(.3, rgba(C[3], .55)); body.addColorStop(.62, rgba(C[4], .9))
  body.addColorStop(.86, rgba(C[5], 1)); body.addColorStop(1, rgba(C[6], 1))
  band(ctx, s, tail, head, r, -w, body, 1)
  // 光晕：自刃口向外淡出
  const halo = ctx.createRadialGradient(cx, cy, r, cx, cy, r + w * .6)
  halo.addColorStop(0, rgba(C[5], .7)); halo.addColorStop(.35, rgba(C[4], .3)); halo.addColorStop(1, rgba(C[3], 0))
  band(ctx, s, tail, head, r, w * .6, halo, 1)
  // 刃口：贴着外沿的一道细白线
  band(ctx, s, tail, head, r + .8, -Math.max(1.2, w * .16), rgba(C[6], 1), 1)
  // 风线：刀光内外各一道细线，只跟在刀头后面一小段
  const wind = Math.max(tail, head - .38), sweep = 1 - clamp(age / (s.swing * 1.6))
  band(ctx, s, wind, head - .03, r + w * .9, 1.4, rgba(C[5], 1), .55 * sweep)
  band(ctx, s, Math.max(tail, head - .3), head - .06, r - w * 1.35, -1.2, rgba(C[4], 1), .45 * sweep)
  // 刀头：扫动中的一点亮光
  if (head < 1) {
    const g = angle(s, head), x = cx + Math.cos(g) * (r - 2), y = cy + Math.sin(g) * (r - 2)
    glow(ctx, x, y, 8 + w * .5, C[6], C[5], (1 - head) ** .5)
  }
}

/** 起手：刀尖在第一刀的起点闪出一点四角寒光。 */
function glint(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const q = t / .12
  if (q >= 1) return
  const s = SLASHES[0], x = s.cx + Math.cos(s.a0) * s.r, y = s.cy + Math.sin(s.a0) * s.r
  const alpha = (.5 + .5 * clamp(q * 4)) * (1 - clamp((q - .35) / .65)) ** 1.4
  glow(ctx, x, y, 13, C[6], C[4], alpha)
  for (let k = 0; k < 4; k++) ray(ctx, x, y, Math.PI / 4 + .5 * q + k * TAU / 4, k % 2 ? 9 : 20, 1.3, C[6], alpha)
}

/** 斩痕：受击点上一道细长的光痕，命中瞬间沿挥动方向伸出；到 split 时一分为二向两侧裂开，同时变细淡出，end 时消失。 */
function scar(ctx: CanvasRenderingContext2D, C: RGB[], s: Slash, t: number, split: number, end: number) {
  const age = t - s.hit
  if (age <= 0 || t >= end) return
  const L = 80 + 70 * s.power, grow = outQuart(clamp(age / .07)), length = L * grow
  const dx = Math.cos(s.scar), dy = Math.sin(s.scar), nx = -dy, ny = dx
  // 伸出时尾端固定在后方，光痕向前长
  const x = dx * (length - L) / 2, y = dy * (length - L) / 2
  const k = clamp((t - split) / (end - split))
  if (k <= 0) {
    const shimmer = .88 + .12 * Math.sin(age * 70)
    sliver(ctx, x, y, s.scar, length * 1.05, 4.5 + 2 * s.power, C[4], .4 * shimmer)
    sliver(ctx, x, y, s.scar, length, 1.4 + .6 * s.power, C[6], shimmer)
    return
  }
  // 裂开：刚裂开时亮一下，随后两片分离、变细、淡出
  const gap = 2 + (8 + 6 * s.power) * outCubic(k), alpha = (1 - k) ** 1.6 * (1 + .6 * (1 - clamp(k / .15)))
  for (const side of [-1, 1]) {
    const ox = x + nx * gap * side, oy = y + ny * gap * side
    sliver(ctx, ox, oy, s.scar, length * (1 + .12 * k), 4 * (1 - k) + 1, C[4], alpha * .35)
    sliver(ctx, ox, oy, s.scar, length * (1 + .12 * k), 1.3 * (1 - k) + .4, C[6], Math.min(1, alpha))
  }
}

/** 命中：受击点的闪光、沿斩痕方向的十字星芒，以及主要顺着挥动方向飞溅的火花；力度越大越亮、火花越多。 */
function hit(ctx: CanvasRenderingContext2D, C: RGB[], s: Slash, t: number, seed: number, index: number) {
  const age = t - s.hit, k = s.power
  if (age <= 0) return
  const q = clamp(age / (.12 + .12 * k))
  if (q < 1) glow(ctx, 0, 0, 12 + 34 * k * outCubic(q), C[6], C[4], (1 - q) ** 2)
  const f = clamp(age / (.16 + .16 * k))
  if (f < 1) {
    const length = (40 + 70 * k) * outQuart(clamp(age / .05)) * (1 - f * .5), alpha = (1 - f) ** 1.5
    for (let j = 0; j < 4; j++) ray(ctx, 0, 0, s.scar + j * TAU / 4, j % 2 ? length * .45 : length, j % 2 ? 2 : 3.2, j % 2 ? C[5] : C[6], alpha)
    glow(ctx, 0, 0, 6 + 4 * k, C[6], C[6], alpha)
  }
  const r = random(seed * 37 + index * 101 + 3), n = Math.round(4 + 20 * k * k)
  for (let j = 0; j < n; j++) {
    // 七成顺着挥动方向，其余向斩痕两侧崩开
    const side = r.next(), a = s.scar + (side < .7 ? r.range(-.7, .7) : (side < .85 ? -1 : 1) * Math.PI / 2 + r.range(-.4, .4))
    const v = r.range(150, 320) * (.7 + .3 * k), life = r.range(.22, .45) * (.8 + .4 * k), w = r.range(1.4, 2.8), p = age / life
    if (p >= 1) continue
    const at = (sec: number) => { const d = v / DRAG * (1 - Math.exp(-DRAG * sec)); return [Math.cos(a) * d, Math.sin(a) * d + 70 * sec * sec] }
    const [x0, y0] = at(Math.max(0, age - .05)), [x1, y1] = at(age)
    streak(ctx, x0, y0, x1, y1, w * (1 - p * .5), p < .25 ? C[6] : j % 3 ? C[5] : C[4], (1 - p) ** 1.2)
  }
}

/** 收尾的冲击：沿横斩方向压扁的冲击环，以及一圈向外飞散的集中线。 */
function impact(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const q = clamp(b / .45)
  if (q < 1) {
    ctx.save(); ctx.rotate(FINISH.scar); ctx.scale(1, TILT)
    const radius = 80 * outCubic(q), width = 13 * (1 - q) + 2, alpha = (1 - q) ** 1.6
    const r0 = Math.max(0, radius - width), r1 = radius + width * .35, fill = ctx.createRadialGradient(0, 0, r0, 0, 0, r1)
    fill.addColorStop(0, rgba(C[3], 0)); fill.addColorStop(.7, rgba(C[4], alpha * .5)); fill.addColorStop(.9, rgba(C[6], alpha)); fill.addColorStop(1, rgba(C[5], 0))
    ctx.fillStyle = fill
    ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); ctx.arc(0, 0, r0, 0, TAU, true); ctx.fill()
    ctx.restore()
  }
  const r = random(seed * 19 + 11)
  for (let j = 0; j < 14; j++) {
    const a = j * TAU / 14 + r.range(-.16, .16), delay = r.range(0, .04), reach = r.range(64, 92), p = (b - delay) / .28
    if (p <= 0 || p >= 1) continue
    // 竖直方向略压扁，集中线不至于冲出画幅的上下沿
    const e = outCubic(p), inner = 22 + reach * e, outer = inner + 34 * (1 - p) + 6, cx = Math.cos(a), cy = Math.sin(a) * .72
    streak(ctx, cx * inner, cy * inner, cx * outer, cy * outer, 1.8 * (1 - p) + .6, j % 2 ? C[5] : C[4], (1 - p) ** 1.4 * .85)
  }
}

/** 刀光碎片：顺着横斩方向抛出的细长光片，边飞边翻转，正对时闪亮。 */
function shards(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 43 + 17)
  for (let j = 0; j < 9; j++) {
    const a = FINISH.scar + r.range(-1.1, 1.1), v = r.range(90, 210), life = r.range(.4, .7), size = r.range(4, 8), spin = r.range(-14, 14), turn = r.range(0, TAU)
    const p = b / life
    if (p <= 0 || p >= 1) continue
    const d = v / (DRAG * .8) * (1 - Math.exp(-DRAG * .8 * b)), x = Math.cos(a) * d, y = Math.sin(a) * d + 90 * b * b
    const flip = Math.abs(Math.cos(spin * b + turn)), alpha = (1 - p) ** 1.2 * (.4 + .6 * flip)
    sliver(ctx, x, y, turn + spin * b * .5, size * 2.4, size * (.25 + .45 * flip), flip > .8 ? C[6] : C[5], alpha)
  }
}

/** 余光：沿横斩散落的光点缓缓上浮、闪烁，在特效结束前淡出。 */
function motes(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 23 + 5), left = D - FIN - .04
  for (let j = 0; j < 12; j++) {
    const along = r.range(-64, 64), off = r.range(-14, 14), born = r.range(.06, .3), rise = r.range(12, 34), phase = r.range(0, TAU), size = r.range(.9, 2)
    const age = b - born, q = age / (left - born)
    if (age <= 0 || q >= 1) continue
    const x = Math.cos(FINISH.scar) * along - Math.sin(FINISH.scar) * off + Math.sin(age * 3 + phase) * 3
    const y = Math.sin(FINISH.scar) * along + Math.cos(FINISH.scar) * off - rise * age
    glow(ctx, x, y, size * 2.4, C[6], C[4], Math.min(1, age * 8) * (1 - q) ** 1.5 * (.6 + .4 * Math.sin(age * 14 + phase)))
  }
}

const bladeCombo: Effect2DModule = {
  meta: {
    size: [256, 192], origin: [128, 96], duration: D, loop: false, fps: 30,
    // 赤刃配色：深酒红的暗部经朱红过渡到橘粉，高光为暖白
    palette: ['#1f0a14', '#4f0f24', '#8f1a35', '#d93a4a', '#ff7a6b', '#ffd0b8', '#fffaf5'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), b = t - FIN
    ctx.globalCompositeOperation = 'lighter'
    glint(ctx, C, t)
    scar(ctx, C, SLASHES[0], t, FIN + .03, FIN + .4)
    scar(ctx, C, SLASHES[1], t, FIN + .03, FIN + .4)
    scar(ctx, C, FINISH, t, FIN + .14, FIN + .56)
    for (const s of SLASHES) blade(ctx, C, s, t)
    if (b > 0) impact(ctx, C, b, seed)
    SLASHES.forEach((s, i) => hit(ctx, C, s, t, seed, i))
    if (b > 0) { shards(ctx, C, b, seed); motes(ctx, C, b, seed) }
  },
}
export default bladeCombo
