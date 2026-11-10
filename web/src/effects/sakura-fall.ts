// 樱花飘落 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑的花瓣与柔光，不做像素化，未使用 pixelfx 代码。
//
// 循环 6 秒：远、中、近三层花瓣随风斜落，边落边左右摆动、翻转；几粒柔光在其间缓缓上浮。
// 每片花瓣在一个循环里落下整数次，位置只取决于它在这一趟里的进度；出现和消失处都淡入淡出，
// 所以首尾自然衔接，也不会在画面边缘被切断。锚点在画面中心。
// 花瓣是实体而不是光，按普通透明度绘制，用配色里的 C[3]–C[5]；柔光用叠加，取 C[4]、C[5]。
import { clamp, glow, ramp, random, rgba, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 循环时长；TOP、FALL 花瓣出现的高度与下落的距离；DRIFT 一趟里被风带向右侧的距离
const D = 6, TOP = -96, FALL = 190, DRIFT = 34
// 远、中、近三层：片数、大小、不透明度、每个循环落下的次数
const LAYERS = [{ count: 9, scale: .62, alpha: .6, passes: 1 }, { count: 10, scale: .88, alpha: .85, passes: 1 }, { count: 7, scale: 1.2, alpha: 1, passes: 2 }]

/** 一片花瓣：基部收尖，顶端有一个小缺口；由基部的深粉过渡到顶端的浅色。画在原点，朝上。 */
function petal(ctx: CanvasRenderingContext2D, C: RGB[], alpha: number) {
  const fill = ctx.createLinearGradient(0, 7, 0, -7)
  fill.addColorStop(0, rgba(C[3], alpha)); fill.addColorStop(.5, rgba(C[4], alpha)); fill.addColorStop(1, rgba(C[5], alpha))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.moveTo(0, 7)
  ctx.bezierCurveTo(-5.6, 3, -6.2, -3.6, -2.3, -7)
  ctx.lineTo(0, -4.4); ctx.lineTo(2.3, -7)
  ctx.bezierCurveTo(6.2, -3.6, 5.6, 3, 0, 7)
  ctx.fill()
}

/** 三层花瓣：远处的小而淡、落得慢，近处的大而清晰、落得快。每层的出发时刻和横向位置都均匀错开，避免扎堆。 */
function petals(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 47 + 5)
  for (const { count, scale, alpha, passes } of LAYERS) for (let i = 0, shift = r.next(); i < count; i++) {
    const x0 = -84 + 134 * ((i * .618 + shift + r.range(0, .06)) % 1), phase = (i + r.range(.1, .9)) / count, sway = r.range(6, 15), swing = r.range(1, 2.4), lean = r.range(0, TAU)
    const spin = r.range(1.5, 5) * (r.next() < .5 ? -1 : 1), turn = r.range(0, TAU), flip = r.range(1.2, 3.2), size = scale * r.range(.85, 1.15)
    const u = (t / D * passes + phase) % 1, fade = clamp(u / .12) * clamp((1 - u) / .16)
    if (fade <= 0) continue
    const x = x0 + DRIFT * u + sway * Math.sin(TAU * swing * u + lean), y = TOP + FALL * u + 3 * Math.sin(TAU * swing * 2 * u + lean)
    const face = Math.cos(TAU * flip * u + turn)
    ctx.save(); ctx.translate(x, y); ctx.rotate(turn + spin * u + .5 * Math.sin(TAU * swing * u + lean))
    ctx.scale(size * (Math.abs(face) < .18 ? .18 : face), size)
    petal(ctx, C, alpha * fade)
    ctx.restore()
  }
}

/** 柔光：几粒慢慢上浮、明灭的光点，给画面一点空气感。 */
function motes(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 53 + 17)
  ctx.globalCompositeOperation = 'lighter'
  for (let i = 0; i < 8; i++) {
    const x0 = r.range(-84, 84), y0 = r.range(-60, 84), phase = r.next(), rise = r.range(22, 46), size = r.range(2.5, 6), twinkle = r.range(0, TAU)
    const u = (t / D + phase) % 1, alpha = Math.sin(Math.PI * u) ** 1.5 * (.42 + .16 * Math.sin(TAU * 3 * u + twinkle))
    glow(ctx, x0 + 8 * Math.sin(TAU * u + twinkle), y0 - rise * u, size, C[5], C[4], alpha)
  }
  ctx.globalCompositeOperation = 'source-over'
}

const sakuraFall: Effect2DModule = {
  meta: {
    size: [224, 224], origin: [112, 112], duration: D, loop: true, fps: 30,
    // 樱花配色：由深莓红经樱粉到近白
    palette: ['#3b1830', '#7a2f55', '#c2557f', '#ee8fae', '#f9bfd0', '#fde3ea', '#fffafa'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette)
    motes(ctx, C, t, seed)
    petals(ctx, C, t, seed)
  },
}
export default sakuraFall
