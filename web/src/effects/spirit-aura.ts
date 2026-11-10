// 灵焰斗气 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 循环 2 秒：脚下的光斑随呼吸明暗，两圈弧段贴地反向转动；四层焰舌由外到内一层比一层亮，
// 边缘的波纹自下而上游走，尖端左右摆动；两侧各有一簇向外倾斜的副焰，与主焰错开摆动；
// 焰絮自两侧升起并向中间收拢，细长的火星贴着外沿上窜。
// 波纹在一个循环里走整数圈，焰絮和火星各升起整数次，所以首尾自然衔接。锚点在脚下的地面中心。
// 只用配色中偏亮的 C[3]–C[6]：导出后按普通透明度叠在游戏画面上，暗色会把场景压黑。
import { clamp, glow, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 循环时长；TILT 地面上的圆压扁成椭圆的比例
const D = 2, TILT = .3

const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k].map(Math.round) as RGB

/** 脚下：随呼吸明暗的光斑，外圈十二段、内圈六段弧线反向转动，一个循环各转过整数段。 */
function ground(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const beat = Math.sin(TAU * 2 * t / D)
  ctx.save(); ctx.scale(1, TILT)
  glow(ctx, 0, 0, 74, C[5], C[3], .62 + .1 * beat)
  ctx.lineCap = 'round'
  for (const [radius, count, turns, width, alpha] of [[60, 12, 2, 3, .75], [42, 6, -1, 2.2, .55]]) {
    const step = TAU / count, a0 = step * turns * t / D
    ctx.lineWidth = width; ctx.strokeStyle = rgba(C[5], alpha + .15 * beat)
    for (let k = 0; k < count; k++) { ctx.beginPath(); ctx.arc(0, 0, radius, a0 + k * step, a0 + (k + .58) * step); ctx.stroke() }
  }
  ctx.restore()
}

/** 焰舌：自地面向上收成尖的焰形。中轴越往上摆得越开，两侧宽度各自起伏，波纹自下而上游走；颜色自根部向尖端淡出。 */
function tongue(ctx: CanvasRenderingContext2D, t: number, width: number, height: number, lean: number, color: RGB, alpha: number) {
  const a = TAU * t / D, n = 40, base = width * .72
  const at = (s: number, side: number) => {
    const w = width * (.72 + .28 * Math.sin(Math.PI * Math.min(1, s / .35) / 2)) * (1 - s ** 1.7) ** .75
    const swell = 1 + .16 * Math.min(1, s * 4) * Math.sin(TAU * 3 * s - 5 * a + lean + side * 1.3)
    return [(3 + 10 * s) * s * Math.sin(TAU * 1.4 * s - 3 * a + lean) + side * w * swell, -height * s]
  }
  const fill = ctx.createLinearGradient(0, base * TILT, 0, -height)
  fill.addColorStop(0, rgba(color, alpha * .2)); fill.addColorStop(.12, rgba(color, alpha)); fill.addColorStop(.6, rgba(color, alpha * .78)); fill.addColorStop(1, rgba(color, alpha * .3))
  ctx.fillStyle = fill
  ctx.beginPath()
  for (let i = 0; i <= n; i++) { const [x, y] = at(i / n, -1); ctx.lineTo(x, y) }
  for (let i = n; i >= 0; i--) { const [x, y] = at(i / n, 1); ctx.lineTo(x, y) }
  ctx.ellipse(0, 0, base, base * TILT, 0, 0, Math.PI)
  ctx.closePath(); ctx.fill()
}

/** 焰絮：贴地生成、纵向拉长的柔光，上升时向中轴收拢并缩小，颜色渐深后淡出，让焰舌的边缘不那么硬。 */
function wisps(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 73 + 31), count = 20
  for (let i = 0; i < count; i++) {
    const x0 = (i % 2 ? 1 : -1) * r.range(18, 50), phase = (i * .618 + r.range(0, .08)) % 1, passes = i % 4 ? 2 : 3
    const rise = r.range(84, 160), size = r.range(10, 18), sway = r.range(2, 6), lean = r.range(0, TAU)
    const u = (t / D * passes + phase) % 1, alpha = Math.min(1, u * 8) * (1 - u) ** 1.2 * .5
    if (alpha <= 0) continue
    const x = x0 * (1 - .78 * u ** 1.3) + sway * Math.sin(TAU * 2 * u + lean), y = -4 - rise * u ** .9
    ctx.save(); ctx.translate(x, y); ctx.scale(1, 1.75)
    glow(ctx, 0, 0, size * (1 - .68 * u), mix(C[5], C[4], clamp(u * 1.6)), mix(C[4], C[3], clamp(u * 1.3)), alpha)
    ctx.restore()
  }
}

/** 火星：贴着灵焰外沿快速上窜的细光条，头亮尾淡。 */
function sparks(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 79 + 37), count = 12
  for (let i = 0; i < count; i++) {
    const x0 = (i % 2 ? 1 : -1) * r.range(22, 62), phase = (i + r.range(.1, .9)) / count, passes = i % 3 ? 2 : 3
    const rise = r.range(100, 172), length = r.range(16, 30), w = r.range(1.2, 2)
    const u = (t / D * passes + phase) % 1, x = x0 * (1 - .45 * u), y = -6 - rise * u, tail = length * Math.min(1, u * 4)
    streak(ctx, x + x0 * .45 * tail / rise, y + tail, x, y, w, i % 3 ? C[5] : C[6], Math.sin(Math.PI * u) ** .8 * .9)
  }
}

const spiritAura: Effect2DModule = {
  meta: {
    size: [192, 224], origin: [96, 196], duration: D, loop: true, fps: 30,
    // 灵焰配色：由深海蓝经湛蓝到冰青，高光为近白
    palette: ['#0b1430', '#16306b', '#1f5fae', '#2f9be0', '#5fd0f5', '#b4f0ff', '#f4fdff'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette)
    ctx.globalCompositeOperation = 'lighter'
    ground(ctx, C, t)
    // 两侧的副焰：各两层，向外倾斜，摆动与主焰错开，让轮廓分出三个焰尖
    for (const side of [-1, 1]) {
      ctx.save(); ctx.translate(side * 42, 0); ctx.rotate(side * .13)
      tongue(ctx, t, 15, 98, 3.3 + side, C[3], .5)
      tongue(ctx, t, 8, 64, 5.2 + side, C[5], .4)
      ctx.restore()
    }
    tongue(ctx, t, 52, 172, 0, C[3], .62)
    tongue(ctx, t, 39, 144, 1.9, C[4], .5)
    tongue(ctx, t, 26, 110, 4.1, C[5], .45)
    tongue(ctx, t, 13, 72, 2.7, C[6], .4)
    wisps(ctx, C, t, seed)
    sparks(ctx, C, t, seed)
  },
}
export default spiritAura
