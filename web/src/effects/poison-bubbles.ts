// 毒沼气泡 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑的液面、气泡与柔光，不做像素化，未使用 pixelfx 代码。
//
// 循环 4 秒：一摊毒液的边缘缓缓游走；液面上的气泡鼓成半球，涨到最大后破裂，溅起几滴毒液并荡开一圈波纹；
// 小气泡脱离液面摇晃着上浮，在半空破掉；毒雾贴着液面升起，液面上偶尔闪过几点反光。
// 每个气泡在一个循环里走整数趟，形态只取决于它在这一趟里的进度，所以首尾自然衔接。锚点在毒沼中心。
// 毒液和气泡是实体，按普通透明度绘制，用配色里的 C[1]–C[5]；毒雾、闪光和反光用叠加，取偏亮的 C[3]–C[6]。
import { clamp, glow, outCubic, ramp, random, rgba, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 循环时长；RX、RY 毒沼的半径；TILT 地面上的圆压扁成椭圆的比例；POP 液面气泡破裂时在一趟里的进度；LIFT 小气泡破掉时的进度
const D = 4, RX = 82, RY = 21, TILT = RY / RX, POP = .62, LIFT = .86

/** 毒沼的轮廓：椭圆边缘叠上两组游走的波，一个循环里各走整数圈。 */
function outline(ctx: CanvasRenderingContext2D, t: number, rx: number, ry: number) {
  const a = TAU * t / D
  ctx.beginPath()
  for (let i = 0; i < 64; i++) {
    const g = TAU * i / 64, k = 1 + .035 * Math.sin(3 * g + a) + .026 * Math.sin(5 * g - 2 * a + 1.3)
    ctx.lineTo(Math.cos(g) * rx * k, Math.sin(g) * ry * k)
  }
  ctx.closePath()
}

/** 毒沼：外围一圈毒光，下沿露出一道深色的厚度，液面由中心的亮绿过渡到边缘的深色，左上方有两段高光。 */
function pool(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  ctx.globalCompositeOperation = 'lighter'
  ctx.save(); ctx.scale(1, TILT)
  glow(ctx, 0, 0, 98, C[4], C[3], .3 + .05 * Math.sin(TAU * t / D))
  ctx.restore()
  ctx.globalCompositeOperation = 'source-over'
  ctx.save(); ctx.translate(0, 3.5)
  outline(ctx, t, RX, RY); ctx.fillStyle = rgba(C[1], .92); ctx.fill()
  ctx.restore()
  ctx.save(); ctx.scale(1, TILT)
  const fill = ctx.createRadialGradient(-16, -22, 4, 0, 0, RX * 1.06)
  fill.addColorStop(0, rgba(C[4], .96)); fill.addColorStop(.4, rgba(C[3], .96)); fill.addColorStop(.82, rgba(C[2], .96)); fill.addColorStop(1, rgba(C[1], .96))
  outline(ctx, t, RX, RX); ctx.fillStyle = fill; ctx.fill()
  ctx.restore()
  ctx.lineCap = 'round'; ctx.lineWidth = 2; ctx.strokeStyle = rgba(C[5], .5)
  ctx.beginPath(); ctx.ellipse(0, 0, RX * .8, RY * .7, 0, Math.PI * 1.1, Math.PI * 1.42); ctx.stroke()
  ctx.beginPath(); ctx.ellipse(0, 0, RX * .8, RY * .7, 0, Math.PI * 1.48, Math.PI * 1.56); ctx.stroke()
}

/** 一个气泡：半透明的球体，边缘一圈亮线，左上有高光点。dome 为真时只露出液面以上的半球。 */
function orb(ctx: CanvasRenderingContext2D, C: RGB[], x: number, y: number, r: number, alpha: number, dome: boolean) {
  if (alpha <= 0 || r <= 0) return
  const fill = ctx.createRadialGradient(x - r * .3, y - r * .4, r * .1, x, y - (dome ? r * .2 : 0), r)
  fill.addColorStop(0, rgba(C[5], alpha * .6)); fill.addColorStop(.65, rgba(C[3], alpha * .3)); fill.addColorStop(1, rgba(C[4], alpha * .7))
  ctx.beginPath()
  if (dome) { ctx.arc(x, y, r, Math.PI, TAU); ctx.ellipse(x, y, r, r * .3, 0, 0, Math.PI) } else ctx.arc(x, y, r, 0, TAU)
  ctx.closePath()
  ctx.fillStyle = fill; ctx.fill()
  ctx.lineWidth = 1.1; ctx.strokeStyle = rgba(C[5], alpha * .9); ctx.stroke()
  ctx.fillStyle = rgba(C[6], alpha * .95)
  ctx.beginPath(); ctx.ellipse(x - r * .38, y - r * .46, r * .2, r * .13, -.6, 0, TAU); ctx.fill()
}

/** 破裂瞬间的闪光。 */
function burst(ctx: CanvasRenderingContext2D, C: RGB[], x: number, y: number, radius: number, s: number) {
  if (s >= .16) return
  ctx.globalCompositeOperation = 'lighter'
  glow(ctx, x, y, radius, C[6], C[4], (1 - s / .16) ** 2 * .8)
  ctx.globalCompositeOperation = 'source-over'
}

/** 液面气泡：鼓成半球，涨到最大后破裂——荡开一圈贴着液面的波纹，溅起的毒液划着弧线落回液面。靠后的先画。 */
function domes(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 43 + 7), count = 8
  for (let i = 0; i < count; i++) {
    const y = -12 + 24 * (i + r.range(.15, .85)) / count, x = r.range(-1, 1) * (RX - 24) * Math.sqrt(1 - (y / RY) ** 2)
    const passes = i % 3 ? 1 : 2, phase = (i * .618 + r.range(0, .1)) % 1, size = r.range(7, 13), wobble = r.range(0, TAU), drops = random(seed * 59 + i * 7 + 1)
    const u = (t / D * passes + phase) % 1
    if (u < POP) {
      const k = u / POP
      orb(ctx, C, x, y, size * (.12 + .88 * outCubic(k)) * (1 + .04 * Math.sin(TAU * 3 * k + wobble)), Math.min(1, k * 8), true)
      continue
    }
    // s 为破裂后经过的秒数
    const s = (u - POP) * D / passes, q = s / .55
    if (q < 1) {
      const reach = size * (1 + 1.5 * outCubic(q))
      ctx.lineWidth = 1.8 * (1 - q) + .4; ctx.strokeStyle = rgba(C[5], (1 - q) ** 1.4 * .9)
      ctx.beginPath(); ctx.ellipse(x, y, reach, reach * .3, 0, 0, TAU); ctx.stroke()
    }
    for (let j = 0; j < 5; j++) {
      const a = -Math.PI * drops.range(.14, .86), v = drops.range(52, 108), life = drops.range(.4, .62), w = drops.range(1.3, 2.5), p = s / life
      if (p >= 1) continue
      const px = x + Math.cos(a) * v * s * .6, py = y - size * .4 + Math.sin(a) * v * s + 170 * s * s
      ctx.fillStyle = rgba(j % 2 ? C[4] : C[5], (1 - p) ** .8 * clamp((y + 5 - py) / 5))
      ctx.beginPath(); ctx.arc(px, py, w * (1 - .35 * p), 0, TAU); ctx.fill()
    }
    burst(ctx, C, x, y - size * .4, size * 1.5, s)
  }
}

/** 小气泡：脱离液面后摇晃着上浮，越飘越慢，在半空破成一个小圈。 */
function floaters(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 61 + 19), count = 7
  for (let i = 0; i < count; i++) {
    const x0 = r.range(-58, 58), y0 = r.range(-9, 5), phase = (i + r.range(.1, .9)) / count, rise = r.range(46, 84), size = r.range(3, 6.4), sway = r.range(3, 8), lean = r.range(0, TAU)
    const u = (t / D + phase) % 1, k = Math.min(1, u / LIFT)
    const x = x0 + sway * k * Math.sin(TAU * 1.5 * k + lean), y = y0 - 4 - rise * outCubic(k) ** .7
    if (u < LIFT) { orb(ctx, C, x, y, size * (.4 + .6 * Math.min(1, k * 5)) * (1 + .05 * Math.sin(TAU * 4 * k + lean)), Math.min(1, k * 8), false); continue }
    const s = (u - LIFT) * D, q = s / .3
    if (q < 1) {
      ctx.lineWidth = 1.3 * (1 - q) + .3; ctx.strokeStyle = rgba(C[5], (1 - q) ** 1.5)
      ctx.beginPath(); ctx.arc(x, y, size * (1 + 1.3 * outCubic(q)), 0, TAU); ctx.stroke()
    }
    burst(ctx, C, x, y, size * 2, s)
  }
}

/** 毒雾：贴着液面升起的几团淡光，边升边散。 */
function vapour(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 67 + 23)
  for (let i = 0; i < 6; i++) {
    const x0 = r.range(-54, 54), phase = (i + r.range(.1, .9)) / 6, rise = r.range(38, 62), lean = r.range(0, TAU)
    const u = (t / D + phase) % 1
    glow(ctx, x0 + 9 * Math.sin(TAU * u + lean), -6 - rise * u, 12 + 14 * u, C[4], C[3], Math.sin(Math.PI * u) ** 1.3 * .2)
  }
}

/** 反光：液面上一闪而过的亮点。 */
function glints(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 71 + 29)
  for (let i = 0; i < 7; i++) {
    const y = r.range(-13, 13), x = r.range(-1, 1) * (RX - 16) * Math.sqrt(1 - (y / RY) ** 2), beat = 1 + i % 3, lean = r.range(0, TAU)
    glow(ctx, x, y, 3.4, C[6], C[5], Math.max(0, Math.sin(TAU * beat * t / D + lean)) ** 6 * .9)
  }
}

const poisonBubbles: Effect2DModule = {
  meta: {
    size: [208, 168], origin: [104, 124], duration: D, loop: true, fps: 30,
    // 毒液配色：由墨绿经草绿到黄绿，高光为淡黄白
    palette: ['#0d1f14', '#1b4a2a', '#2f8a3a', '#62c444', '#a6e85a', '#dcf99a', '#f9ffe6'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette)
    pool(ctx, C, t)
    domes(ctx, C, t, seed)
    floaters(ctx, C, t, seed)
    ctx.globalCompositeOperation = 'lighter'
    vapour(ctx, C, t, seed)
    glints(ctx, C, t, seed)
    ctx.globalCompositeOperation = 'source-over'
  },
}
export default poisonBubbles
