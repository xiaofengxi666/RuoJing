// 流星坠击 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0–0.42s 流星拖着火尾自左上方斜坠，沿途甩落火星，落点的地面被越照越亮；0.42s 砸中地面，闪光炸开，
// 冲击环贴地扩散，地面崩开七道灼热的裂纹，火舌呈扇形向上喷起，火团翻卷着上升变暗，碎屑带着光尾抛出后下坠；
// 之后裂纹冷却、地面余烬缓缓熄灭、零星火星上浮，1.7s 时全部淡出，最后一帧为空。
// 锚点在落点的地面中心；需要自右上方坠落时打开水平镜像。只用配色中偏亮的 C[3]–C[6]。
import { clamp, glow, outCubic, outQuart, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 总时长；HIT 落地时刻；SX, SY 流星出现的位置；TILT 地面上的圆压扁成椭圆的比例；DRAG 碎屑的阻尼
const D = 1.7, HIT = .42, SX = -112, SY = -158, TILT = .3, DRAG = 5

const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k].map(Math.round) as RGB

/** 自 (x, y) 向 angle 方向伸出的一道尖芒，根部最亮，到尖端淡出。 */
function ray(ctx: CanvasRenderingContext2D, x: number, y: number, angle: number, length: number, width: number, color: RGB, alpha: number) {
  if (alpha <= 0 || length <= 0) return
  const dx = Math.cos(angle), dy = Math.sin(angle), fill = ctx.createLinearGradient(x, y, x + dx * length, y + dy * length)
  fill.addColorStop(0, rgba(color, alpha)); fill.addColorStop(1, rgba(color, 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.moveTo(x - dy * width, y + dx * width); ctx.lineTo(x + dx * length, y + dy * length); ctx.lineTo(x + dy * width, y - dx * width); ctx.closePath(); ctx.fill()
}

/** 坠落的流星：越接近地面越快。外层宽火尾、内层亮芯，头部是一团白热的光；落地后火尾留在空中，向落点收短并消散。 */
function meteor(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const k = clamp(t / HIT) ** 1.6, after = clamp((t - HIT) / .45)
  if (after >= 1) return
  const tail = Math.max(0, k - .62 * (1 - after)), x0 = SX * (1 - tail), y0 = SY * (1 - tail), x1 = SX * (1 - k), y1 = SY * (1 - k)
  const alpha = (.45 + .55 * clamp(t / .06)) * (1 - after) ** 1.2
  streak(ctx, x0, y0, x1, y1, 24 * (1 - after * .6), C[3], alpha * .6)
  streak(ctx, x0, y0, x1, y1, 14 * (1 - after * .6), C[4], alpha * .85)
  streak(ctx, x0 + (x1 - x0) * .3, y0 + (y1 - y0) * .3, x1, y1, 6 * (1 - after * .5), C[6], alpha)
  if (after > 0) return
  glow(ctx, x1, y1, 24, C[5], C[4], alpha)
  glow(ctx, x1, y1, 10, C[6], C[6], alpha)
}

/** 落点预兆：流星逼近时地面先被照亮，光斑随距离缩短变大变亮，落地一刻接上余烬的余光。 */
function target(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const k = clamp(t / HIT) ** 1.6
  ctx.save(); ctx.scale(1, TILT)
  glow(ctx, 0, 0, 18 + 40 * k, C[5], C[3], .5 * k)
  ctx.restore()
}

/** 沿途甩落的火星：在流星经过处出现，带着一点惯性飘开并熄灭。 */
function shed(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 41 + 9)
  for (let i = 0; i < 14; i++) {
    const at = r.range(.08, .96), side = r.range(-9, 9), life = r.range(.28, .55), vx = r.range(-14, 26), vy = r.range(8, 46), size = r.range(1.2, 2.4)
    const born = HIT * at ** (1 / 1.6), age = t - born
    if (age <= 0 || age >= life) continue
    const q = age / life, x = SX * (1 - at) + side * .8 + vx * age, y = SY * (1 - at) - side * .6 + vy * age
    glow(ctx, x, y, size * 3, q < .3 ? C[6] : C[5], q < .5 ? C[4] : C[3], (1 - q) ** 1.3)
  }
}

/** 落地的闪光与贴地扩开的两道冲击环。 */
function blast(ctx: CanvasRenderingContext2D, C: RGB[], b: number) {
  const f = clamp(b / .24)
  if (f < 1) glow(ctx, 0, -20, 22 + 36 * outCubic(f), C[6], C[4], (1 - f) ** 1.8)
  ctx.save(); ctx.scale(1, TILT)
  for (const [delay, span, reach, strength] of [[0, .55, 104, 1], [.1, .6, 70, .7]]) {
    const q = (b - delay) / span
    if (q <= 0 || q >= 1) continue
    const radius = reach * outCubic(q), width = 16 * (1 - q) + 2, alpha = (1 - q) ** 1.5 * strength
    const r0 = Math.max(0, radius - width), r1 = radius + width * .3, fill = ctx.createRadialGradient(0, 0, r0, 0, 0, r1)
    fill.addColorStop(0, rgba(C[3], 0)); fill.addColorStop(.7, rgba(C[4], alpha * .55)); fill.addColorStop(.9, rgba(C[6], alpha)); fill.addColorStop(1, rgba(C[5], 0))
    ctx.fillStyle = fill
    ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); ctx.arc(0, 0, r0, 0, TAU, true); ctx.fill()
  }
  ctx.restore()
}

/** 地裂：落点向四周崩开的七道灼热裂纹，贴着地面，根部粗、末梢收尖；由白热冷却成橙红后熄灭。
 *  每道裂纹画成一整片多边形，避免加色叠加时在折点处叠出亮斑。 */
function cracks(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const fade = (1 - clamp(b / .9)) ** 1.3, reach = outQuart(clamp(b / .14))
  if (fade <= 0) return
  const r = random(seed * 47 + 17), hot = mix(C[6], C[4], clamp(b / .45)), n = 4
  for (let i = 0; i < 7; i++) {
    let a = TAU * (i + r.range(.15, .85)) / 7
    const length = r.range(30, 68) * reach, points = [[0, 0]]
    for (let j = 1; j <= n; j++) { a += r.range(-.32, .32); const d = length * j / n; points.push([Math.cos(a) * d, Math.sin(a) * d * TILT]) }
    for (const [width, color, alpha] of [[3.2, C[3], .5], [1.2, hot, 1]] as [number, RGB, number][]) {
      const side = (j: number, sign: number) => {
        const [x, y] = points[j], [px, py] = points[Math.max(0, j - 1)], [qx, qy] = points[Math.min(n, j + 1)]
        const l = Math.hypot(qx - px, qy - py) || 1, w = sign * width * (1 - j / n)
        return [x - (qy - py) / l * w, y + (qx - px) / l * w]
      }
      ctx.fillStyle = rgba(color, alpha * fade)
      ctx.beginPath()
      for (let j = 0; j <= n; j++) { const [x, y] = side(j, 1); ctx.lineTo(x, y) }
      for (let j = n - 1; j >= 0; j--) { const [x, y] = side(j, -1); ctx.lineTo(x, y) }
      ctx.closePath(); ctx.fill()
    }
  }
}

/** 火舌：落点向上呈扇形喷出的尖芒，瞬间伸长后收短。 */
function crown(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const fade = (1 - clamp(b / .36)) ** 1.5, reach = outQuart(clamp(b / .1)) * (.6 + .4 * fade)
  if (fade <= 0) return
  const r = random(seed * 29 + 5)
  for (let i = 0; i < 11; i++) {
    const a = -Math.PI * (.08 + .84 * (i + r.range(.1, .9)) / 11), length = r.range(46, 92), width = r.range(2.2, 5)
    ray(ctx, 0, -2, a, length * reach, width, i % 3 ? C[5] : C[6], fade * (i % 2 ? .75 : 1))
  }
}

/** 火团：自落点翻卷上升的几团火，由白热渐变为橙红并淡出。 */
function fireball(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 23 + 13)
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI * r.range(.12, .88), reach = r.range(10, 46), life = r.range(.42, .8), size = r.range(15, 27), rise = r.range(18, 52), delay = r.range(0, .08)
    const q = (b - delay) / life
    if (q <= 0 || q >= 1) continue
    const e = outCubic(q), x = Math.cos(a) * reach * e, y = Math.sin(a) * reach * e - rise * q - 6
    glow(ctx, x, y, size * (.55 + .7 * e), mix(C[6], C[4], q), mix(C[4], C[3], clamp(q * 1.4)), (1 - q) ** 1.5 * .9)
  }
}

/** 碎屑：带阻尼向上抛出、受重力下坠的火星，用拖尾表现速度；落回地面附近时熄灭。 */
function debris(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const r = random(seed * 13 + 7)
  for (let i = 0; i < 28; i++) {
    const a = -Math.PI * r.range(.1, .9), v = r.range(260, 600), life = r.range(.5, .95), w = r.range(1.8, 3.4), q = b / life
    if (q >= 1) continue
    const at = (s: number) => { const d = v / DRAG * (1 - Math.exp(-DRAG * s)); return [Math.cos(a) * d, Math.sin(a) * d + 230 * s * s] }
    const [x0, y0] = at(Math.max(0, b - .07)), [x1, y1] = at(b)
    streak(ctx, x0, y0, x1, y1, w * (1 - q * .5), q < .12 ? C[6] : i % 3 ? C[5] : C[4], (1 - q) ** 1.1 * clamp((14 - y1) / 14))
  }
}

/** 余烬：落点处一摊压扁的余光缓缓熄灭，几粒火星闪烁着上浮。 */
function embers(ctx: CanvasRenderingContext2D, C: RGB[], b: number, seed: number) {
  const left = D - HIT, fade = (1 - clamp(b / (left - .08))) ** 1.4
  ctx.save(); ctx.scale(1, TILT)
  glow(ctx, 0, 0, 64, C[5], C[3], (.6 + .4 * Math.min(1, b / .05)) * fade * .85)
  ctx.restore()
  const r = random(seed * 31 + 3)
  for (let i = 0; i < 14; i++) {
    const x0 = r.range(-52, 52), y0 = r.range(-8, 6), born = r.range(.1, .5), rise = r.range(22, 60), phase = r.range(0, TAU), size = r.range(.8, 2.1)
    const age = b - born
    if (age <= 0) continue
    const q = clamp(age / (left - born - .04)), x = x0 + Math.sin(age * 4 + phase) * 4, y = y0 - rise * age
    glow(ctx, x, y, size * 2.3, C[6], C[4], Math.min(1, age * 8) * (1 - q) ** 1.4 * (.6 + .4 * Math.sin(age * 16 + phase)))
  }
}

const meteorStrike: Effect2DModule = {
  meta: {
    size: [256, 224], origin: [136, 184], duration: D, loop: false, fps: 30,
    // 火焰配色：由暗红经橙到明黄，高光为白热
    palette: ['#2a0f1d', '#6b1a22', '#b5301f', '#ec6a22', '#ffab3d', '#ffe28a', '#fffbe8'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), b = t - HIT
    ctx.globalCompositeOperation = 'lighter'
    shed(ctx, C, t, seed)
    meteor(ctx, C, t)
    if (b < 0) return target(ctx, C, t)
    embers(ctx, C, b, seed)
    cracks(ctx, C, b, seed)
    blast(ctx, C, b)
    fireball(ctx, C, b, seed)
    crown(ctx, C, b, seed)
    debris(ctx, C, b, seed)
  },
}
export default meteorStrike
