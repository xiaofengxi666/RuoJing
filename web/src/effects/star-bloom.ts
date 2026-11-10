// 星芒绽放 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0–0.24s 光点旋入中心蓄光，两道细环向中心收束，中心转出一枚四角星芒；0.24s 绽放出十字星芒、放射光线与闪光，冲击环和三道弧光向外扩散，
// 火花拖着光尾飞散；余辉光点上浮闪烁，1.4s 时全部淡出，最后一帧为空。
// 只用配色中偏亮的 C[3]–C[6]：导出后按普通透明度叠在游戏画面上，暗色会把场景压黑。
import { clamp, glow, outCubic, outQuart, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 总时长；BURST 绽放时刻；R 冲击环最大半径；DRAG 火花的阻尼
const D = 1.4, BURST = .24, R = 84, DRAG = 3.2

/** 自中心向 angle 方向伸出的一道尖芒，根部最亮，到尖端淡出。 */
function ray(ctx: CanvasRenderingContext2D, angle: number, length: number, width: number, color: RGB, alpha: number) {
  if (alpha <= 0 || length <= 0) return
  const x = Math.cos(angle), y = Math.sin(angle), fill = ctx.createLinearGradient(0, 0, x * length, y * length)
  fill.addColorStop(0, rgba(color, alpha)); fill.addColorStop(1, rgba(color, 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.moveTo(-y * width, x * width); ctx.lineTo(x * length, y * length); ctx.lineTo(y * width, -x * width); ctx.closePath(); ctx.fill()
}

/** 蓄光：光点从外圈旋入中心，越近越快；两道细环先后向中心收束，越收越亮；
 *  中心光团随之变大变亮，并转出一枚四角星芒，转到正位时正好接上绽放的十字星芒。 */
function gather(ctx: CanvasRenderingContext2D, C: RGB[], q: number, seed: number) {
  const r = random(seed * 31 + 1)
  for (let i = 0; i < 16; i++) {
    const a = r.range(0, TAU), d0 = r.range(40, 76), delay = r.range(0, .4), turn = r.range(.5, 1.1)
    const k = (q - delay) / (1 - delay)
    if (k <= 0) continue
    const at = (s: number) => { const d = d0 * (1 - s * s), g = a + turn * s; return [Math.cos(g) * d, Math.sin(g) * d] }
    const [x0, y0] = at(Math.max(0, k - .22)), [x1, y1] = at(k)
    streak(ctx, x0, y0, x1, y1, 2.4, i % 3 ? C[5] : C[6], Math.min(1, k * 3))
  }
  for (const delay of [0, .35]) {
    const k = (q - delay) / (1 - delay)
    if (k <= 0) continue
    ctx.lineWidth = 1 + 1.6 * k; ctx.strokeStyle = rgba(delay ? C[5] : C[4], Math.min(1, k * 4) * (.3 + .45 * k))
    ctx.beginPath(); ctx.arc(0, 0, 9 + 57 * (1 - k * k), 0, TAU); ctx.stroke()
  }
  glow(ctx, 0, 0, 8 + 16 * q * q, C[6], C[3], .35 + .65 * q)
  ctx.save(); ctx.rotate(-1.4 * (1 - q))
  for (let k = 0; k < 4; k++) ray(ctx, k * TAU / 4, 4 + 24 * q * q, 1 + 1.6 * q, C[6], q * q)
  ctx.restore()
}

/** 绽放瞬间的闪光：先撑开再迅速收暗，不留下覆盖整个冲击范围的底色。 */
function flash(ctx: CanvasRenderingContext2D, C: RGB[], b: number) {
  const q = clamp(b / .32)
  if (q < 1) glow(ctx, 0, 0, 16 + 30 * outCubic(q), C[6], C[3], (1 - q) ** 2)
}

/** 冲击环：外沿最亮、向内拖出渐隐的光晕，扩开时由粗变细；内环稍晚出发，断成随转动的虚线段。 */
function rings(ctx: CanvasRenderingContext2D, C: RGB[], b: number) {
  const q = clamp(b / .55)
  if (q < 1) {
    const radius = R * outCubic(q), width = 12 * (1 - q) + 2, alpha = (1 - q) ** 1.6
    const r0 = Math.max(0, radius - width), r1 = radius + width * .35, fill = ctx.createRadialGradient(0, 0, r0, 0, 0, r1)
    fill.addColorStop(0, rgba(C[3], 0)); fill.addColorStop(.7, rgba(C[4], alpha * .5))
    fill.addColorStop(.88, rgba(C[6], alpha)); fill.addColorStop(1, rgba(C[5], 0))
    ctx.fillStyle = fill
    ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); ctx.arc(0, 0, r0, 0, TAU, true); ctx.fill()
  }
  const p = clamp((b - .06) / .45)
  if (p > 0 && p < 1) {
    ctx.lineWidth = 2 * (1 - p) + .6; ctx.strokeStyle = rgba(C[5], (1 - p) ** 1.5)
    ctx.setLineDash([7, 10]); ctx.lineDashOffset = -40 * b
    ctx.beginPath(); ctx.arc(0, 0, R * .64 * outCubic(p), 0, TAU); ctx.stroke()
    ctx.setLineDash([])
  }
}

/** 三道弧光：从中心甩出并旋转扩开。厚度在靠近头部处最大，头尾都收成尖。 */
function arcs(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const q = clamp(b / .6)
  if (q >= 1) return
  const e = outCubic(q), radius = 12 + 58 * e, spin = random(seed * 17 + 5).range(0, TAU) + 2.6 * e
  const span = .7 + .7 * e, thick = 6 * (1 - q) + .8, alpha = (1 - q) ** 1.5, n = 18
  for (let k = 0; k < 3; k++) {
    const a0 = spin + k * TAU / 3
    ctx.beginPath()
    for (let i = 0; i <= n; i++) { const g = a0 + span * i / n; ctx.lineTo(Math.cos(g) * radius, Math.sin(g) * radius) }
    for (let i = n; i >= 0; i--) {
      const u = i / n, g = a0 + span * u, inner = radius - thick * Math.sin(Math.PI * u ** 1.8)
      ctx.lineTo(Math.cos(g) * inner, Math.sin(g) * inner)
    }
    ctx.closePath()
    ctx.fillStyle = rgba(C[4], alpha * .8); ctx.fill()
    ctx.lineWidth = 1.2; ctx.strokeStyle = rgba(C[6], alpha)
    ctx.beginPath(); ctx.arc(0, 0, radius, a0 + span * .25, a0 + span); ctx.stroke()
  }
}

/** 火花：带阻尼向外飞散并略微下坠，用拖尾表现速度。 */
function sparks(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 13 + 7)
  for (let i = 0; i < 30; i++) {
    const a = r.range(0, TAU), v = r.range(130, 290), life = r.range(.4, .8), w = r.range(1.8, 3.2), q = b / life
    if (q >= 1) continue
    const at = (s: number) => { const d = v / DRAG * (1 - Math.exp(-DRAG * s)); return [Math.cos(a) * d, Math.sin(a) * d + 36 * s * s] }
    const [x0, y0] = at(Math.max(0, b - .1)), [x1, y1] = at(b)
    streak(ctx, x0, y0, x1, y1, w * (1 - q * .6), q < .3 ? C[6] : i % 3 ? C[5] : C[4], (1 - q) ** 1.1)
  }
}

/** 十字星芒：绽放时瞬间拉长，随后缓慢旋转收短；斜向四道短芒更细更淡。外围一圈长短不一的放射光线一闪而过。 */
function flare(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const fade = (1 - clamp((b - .05) / .45)) ** 1.4, length = 80 * outQuart(clamp(b / .09)) * (.55 + .45 * fade)
  if (fade <= 0) return
  const r = random(seed * 29 + 11), burst = (1 - clamp(b / .3)) ** 2, reach = outQuart(clamp(b / .12))
  for (let i = 0; i < 14; i++) {
    const a = r.range(0, TAU), l = r.range(28, 70)
    ray(ctx, a, l * reach, r.range(.8, 1.6), i % 2 ? C[5] : C[4], burst * .9)
  }
  ctx.save(); ctx.rotate(.35 * b)
  for (let k = 0; k < 8; k++) ray(ctx, k * TAU / 8, k % 2 ? length * .45 : length, k % 2 ? 2 : 3.6, k % 2 ? C[5] : C[6], fade * (k % 2 ? .7 : 1))
  ctx.restore()
  glow(ctx, 0, 0, 7, C[6], C[6], fade)
}

/** 余辉：散落在冲击范围内的光点缓缓上浮、闪烁，在特效结束时淡出；其中几颗带四角星光。 */
function embers(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 23 + 3), left = D - BURST
  for (let i = 0; i < 18; i++) {
    const a = r.range(0, TAU), d = r.range(14, 58), born = r.range(.12, .4), rise = r.range(14, 32), phase = r.range(0, TAU), size = r.range(1, 2.2)
    const age = b - born
    if (age <= 0) continue
    const q = clamp(age / (left - born)), x = Math.cos(a) * d + Math.sin(age * 3 + phase) * 3, y = Math.sin(a) * d - rise * age
    const alpha = Math.min(1, age * 8) * (1 - q) ** 1.5 * (.55 + .45 * Math.sin(age * 18 + phase))
    glow(ctx, x, y, size * 2.6, C[6], C[4], alpha * .8)
    if (i % 4 || alpha <= 0) continue
    ctx.save(); ctx.translate(x, y)
    for (let k = 0; k < 4; k++) ray(ctx, k * TAU / 4, size * 5, .8, C[6], alpha)
    ctx.restore()
  }
}

const starBloom: Effect2DModule = {
  meta: {
    size: [192, 192], origin: [96, 96], duration: D, loop: false, fps: 30,
    // 星芒配色：深靛紫的暗部经粉紫过渡到暖金，高光为白
    palette: ['#1a1240', '#3b2a8c', '#6a4fd8', '#9b7cf5', '#f0a6e8', '#ffe2a8', '#ffffff'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), b = t - BURST
    ctx.globalCompositeOperation = 'lighter'
    if (b < 0) return gather(ctx, C, t / BURST, seed)
    flash(ctx, C, b)
    rings(ctx, C, b)
    arcs(ctx, C, b, seed)
    sparks(ctx, C, b, seed)
    flare(ctx, C, b, seed)
    embers(ctx, C, b, seed)
  },
}
export default starBloom
