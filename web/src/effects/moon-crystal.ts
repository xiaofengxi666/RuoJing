// 月晶拾取 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0s 触碰，月晶弹起、晶芯的弯月闪亮；两条光带绕着晶体盘旋，四角星光在周围亮起，金色光屑自外圈加速收向中心；
// 0.62s 起晶体连同光带收成一线，0.82s 化作一枚星芒和一圈细环，光点上浮淡出，最后一帧为空。
// 晶体和光带是有体积的实物，用普通混合绘制，晶体能遮住绕到背后的光带；发光用叠加，只取配色中偏亮的 C[3]–C[6]。
import { clamp, glow, outCubic, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

type Point = [number, number]
const TAU = Math.PI * 2
// D 总时长；TAKE 晶体开始收拢的时刻；GONE 晶体收成一点、星芒闪出的时刻；LEAN 晶体的倾角
const D = 1.2, TAKE = .62, GONE = .82, LEAN = .13
// 晶体轮廓（顶、右肩、右腰、底、左腰、左肩）、内侧台面，以及轮廓各边所在刻面的受光程度（光从左上来）
const GEM: Point[] = [[0, -45], [24, -9], [17, 9], [0, 47], [-17, 9], [-24, -9]]
const TABLE: Point[] = GEM.map(([x, y]) => [x * .52, y * .5 - 2])
const SHADE = [.5, .24, 0, .3, .7, 1]

const mix = (a: RGB, b: RGB, k: number): RGB => [Math.round(a[0] + (b[0] - a[0]) * k), Math.round(a[1] + (b[1] - a[1]) * k), Math.round(a[2] + (b[2] - a[2]) * k)]
const outBack = (x: number) => 1 + 2.7 * (x - 1) ** 3 + 1.7 * (x - 1) ** 2

function trace(ctx: CanvasRenderingContext2D, points: Point[]) {
  ctx.beginPath()
  for (const [x, y] of points) ctx.lineTo(x, y)
  ctx.closePath()
}

/** 四角星光：尖角之间向内凹，竖向略长，外面裹一团柔光。 */
function sparkle(ctx: CanvasRenderingContext2D, C: RGB[], x: number, y: number, size: number, alpha: number) {
  if (alpha <= 0 || size <= .2) return
  const w = size * .78, k = size * .1
  ctx.fillStyle = rgba(C[6], alpha)
  ctx.beginPath(); ctx.moveTo(x, y - size)
  ctx.quadraticCurveTo(x + k, y - k, x + w, y); ctx.quadraticCurveTo(x + k, y + k, x, y + size)
  ctx.quadraticCurveTo(x - k, y + k, x - w, y); ctx.quadraticCurveTo(x - k, y - k, x, y - size)
  ctx.fill()
  glow(ctx, x, y, size * .7, C[6], C[4], alpha * .75)
}

/** 月晶：六个刻面围着中间的台面，lit 越大越接近白色。sx 收到 0 时晶体消失。 */
function gem(ctx: CanvasRenderingContext2D, C: RGB[], sx: number, sy: number, lit: number, rise: number) {
  if (sx <= 0) return
  const tone = (shade: number) => mix(mix(C[2], C[4], shade), C[6], lit)
  ctx.save(); ctx.translate(0, rise); ctx.rotate(LEAN); ctx.scale(sx, sy)
  ctx.globalCompositeOperation = 'source-over'
  trace(ctx, GEM); ctx.fillStyle = rgba(tone(.5), .94); ctx.fill()
  for (let i = 0; i < 6; i++) {
    const j = (i + 1) % 6
    trace(ctx, [GEM[i], GEM[j], TABLE[j], TABLE[i]]); ctx.fillStyle = rgba(tone(SHADE[i]), .94); ctx.fill()
  }
  const face = ctx.createLinearGradient(-10, -24, 9, 22)
  face.addColorStop(0, rgba(mix(tone(1), C[6], .3), .96)); face.addColorStop(.5, rgba(tone(.5), .96)); face.addColorStop(1, rgba(tone(.16), .96))
  trace(ctx, TABLE); ctx.fillStyle = face; ctx.fill()
  // 棱线：台面与各棱用细白线勾出，轮廓的白边更亮
  ctx.lineWidth = .8; ctx.strokeStyle = rgba(C[6], .5)
  ctx.beginPath()
  for (let i = 0; i < 6; i++) { ctx.moveTo(...GEM[i]); ctx.lineTo(...TABLE[i]) }
  ctx.stroke()
  trace(ctx, TABLE); ctx.stroke()
  trace(ctx, GEM); ctx.lineWidth = 1.5; ctx.strokeStyle = rgba(mix(C[4], C[6], .7 + .3 * lit), .96); ctx.stroke()
  ctx.restore()
  ctx.globalCompositeOperation = 'lighter'
}

/** 晶芯：台面里的弯月和围着它的柔光，power 越大越亮。 */
function core(ctx: CanvasRenderingContext2D, C: RGB[], sx: number, sy: number, power: number, alpha: number, rise: number) {
  if (alpha <= 0) return
  glow(ctx, 0, rise - 2, 10 + 26 * power * power, C[6], C[4], alpha * Math.min(1, .12 + .8 * power * power))
  if (sx <= .25) return
  // 弯月：大圆的左半弧接上偏右小圆的弧，两弧在交点处收成月尖
  const R = 11, r = 9.2, d = 5, x = (d * d + R * R - r * r) / (2 * d), y = Math.sqrt(R * R - x * x), a = Math.atan2(y, x), b = Math.atan2(y, x - d)
  ctx.save(); ctx.translate(0, rise); ctx.rotate(LEAN); ctx.scale(sx, sy); ctx.translate(.5, -1.5); ctx.rotate(-.6)
  ctx.beginPath(); ctx.arc(0, 0, R, a, TAU - a); ctx.arc(d, 0, r, TAU - b, b, true); ctx.closePath()
  ctx.fillStyle = rgba(C[6], alpha); ctx.fill()
  ctx.restore()
  glow(ctx, 0, rise - 2, 15, C[6], C[4], alpha * .3)
}

/** 光带：沿倾斜的椭圆轨道绕晶体盘旋的一条缎带，两端收尖。near 为假时画整条，为真时只补画绕到晶体前面的那几段。 */
function ribbon(ctx: CanvasRenderingContext2D, C: RGB[], t: number, index: number, near: boolean, take: number) {
  const grow = outCubic(clamp(t / .34)), alpha = (1 - take) ** .8
  if (alpha <= 0 || grow <= 0) return
  const n = 40, span = 4.2 * grow * (1 - .45 * take), head = 1.9 + index * Math.PI + 5 * t + 4 * take * take
  const a = (index ? 41 : 35) * (1 - .86 * take), b = a * .3, lift = (index ? -9 : 8) * (1 - take), tilt = index ? -.5 : -.3
  const cos = Math.cos(tilt), sin = Math.sin(tilt)
  const at = (u: number): Point => {
    const g = head - span * (1 - u), x = a * Math.cos(g), y = b * Math.sin(g) + lift * (g - head + span / 2)
    return [x * cos - y * sin, x * sin + y * cos]
  }
  const spine: [number, number, number, number][] = [], front: boolean[] = []
  for (let i = 0; i <= n; i++) {
    const u = i / n, [x, y] = at(u), [x0, y0] = at(u - .01), [x1, y1] = at(u + .01), length = Math.hypot(x1 - x0, y1 - y0) || 1
    const w = 6.4 * (1 - .5 * take) * Math.sin(Math.PI * u ** 1.7) ** .8
    spine.push([x, y, -(y1 - y0) / length * w, (x1 - x0) / length * w])
    front.push(Math.sin(head - span * (1 - (i + .5) / n)) > 0)
  }
  const band = (from: number, to: number, k: number) => {
    ctx.beginPath()
    for (let i = from; i <= to; i++) ctx.lineTo(spine[i][0] + spine[i][2] * k, spine[i][1] + spine[i][3] * k)
    for (let i = to; i >= from; i--) ctx.lineTo(spine[i][0] - spine[i][2] * k, spine[i][1] - spine[i][3] * k)
    ctx.closePath()
  }
  const paint = (from: number, to: number) => {
    ctx.globalCompositeOperation = 'source-over'
    band(from, to, 1); ctx.fillStyle = rgba(C[3], alpha * .82); ctx.fill()
    ctx.globalCompositeOperation = 'lighter'
    band(from, to, .4); ctx.fillStyle = rgba(C[4], alpha * .5); ctx.fill()
  }
  if (!near) return paint(0, n)
  for (let i = 0; i < n;) {
    let j = i
    while (j < n && front[j] === front[i]) j++
    if (front[i]) paint(i, j)
    i = j
  }
}

/** 光屑：菱形的金色碎片自外圈旋入中心，越近越快，身后拖一道光尾。 */
function flecks(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 31 + 7)
  for (let i = 0; i < 13; i++) {
    const a = r.range(0, TAU), d0 = r.range(50, 84), born = r.range(0, .3), life = r.range(.4, .52), turn = r.range(.5, 1.2), size = r.range(2, 3.4)
    const k = (t - born) / life
    if (k <= 0 || k >= 1) continue
    const at = (s: number): Point => { const d = d0 * (1 - s ** 2.4), g = a + turn * s; return [Math.cos(g) * d, Math.sin(g) * d] }
    const [x0, y0] = at(Math.max(0, k - .12)), [x, y] = at(k), alpha = Math.min(1, k * 6), s = size * (1 - .4 * k)
    streak(ctx, x0, y0, x, y, s * .7, C[5], alpha * .6)
    ctx.fillStyle = rgba(i % 4 ? C[5] : C[6], alpha)
    ctx.beginPath(); ctx.moveTo(x, y - s * 1.6); ctx.lineTo(x + s * .85, y); ctx.lineTo(x, y + s * 1.6); ctx.lineTo(x - s * .85, y); ctx.closePath(); ctx.fill()
  }
}

/** 星光：晶体上方、左侧、右下各有一枚固定的四角星，另有几枚随种子散在外圈，依次亮起又收暗。 */
function sparkles(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 37 + 11)
  const stars: [number, number, number, number, number][] = [[7, -66, 17, .06, .68], [-50, -13, 12, .16, .6], [39, 35, 10, .24, .54]]
  for (let i = 0; i < 4; i++) {
    const a = r.range(0, TAU), d = r.range(48, 72)
    stars.push([Math.cos(a) * d, Math.sin(a) * d * .9, r.range(4, 6.5), r.range(.1, .5), r.range(.26, .4)])
  }
  for (const [x, y, size, born, life] of stars) {
    const q = (t - born) / life
    if (q > 0 && q < 1) sparkle(ctx, C, x, y, size * Math.sin(Math.PI * q) ** .6, 1)
  }
}

/** 收拢之后：中心闪出一枚星芒，一圈细环扩开，光点向上飘散并闪烁着淡出。 */
function vanish(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const b = t - GONE, y = -6, q = (b + .05) / .34
  if (q <= 0) return
  if (q < 1) sparkle(ctx, C, 0, y, 34 * Math.sin(Math.PI * q ** .55), 1)
  const p = b / .36
  if (p > 0 && p < 1) {
    ctx.lineWidth = 2.4 * (1 - p) + .5; ctx.strokeStyle = rgba(C[4], (1 - p) ** 1.5)
    ctx.beginPath(); ctx.arc(0, y, 6 + 42 * outCubic(p), 0, TAU); ctx.stroke()
  }
  if (b <= 0) return
  const r = random(seed * 17 + 3), left = D - GONE, fade = (1 - clamp(b / left)) ** 1.4
  for (let i = 0; i < 12; i++) {
    const a = r.range(-Math.PI * .98, -Math.PI * .02), v = r.range(40, 110), phase = r.range(0, TAU), size = r.range(1.2, 2.4)
    const d = v / 3 * (1 - Math.exp(-3 * b))
    glow(ctx, Math.cos(a) * d + Math.sin(b * 5 + phase) * 2, y + Math.sin(a) * d - 16 * b, size * 3, C[6], i % 3 ? C[4] : C[5], fade * (.6 + .4 * Math.sin(b * 22 + phase)))
  }
}

const moonCrystal: Effect2DModule = {
  meta: {
    size: [192, 192], origin: [96, 96], duration: D, loop: false, fps: 30,
    // 月晶配色：深紫的暗部经堇紫到淡紫，光屑为暖金，高光为白
    palette: ['#1b1038', '#3a2378', '#6b46c8', '#9a78ee', '#c9adff', '#ffd98a', '#ffffff'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), take = clamp((t - TAKE) / (GONE - TAKE)), scale = .62 + .38 * outBack(clamp(t / .14))
    // flash：触碰时晶芯的闪亮，0.1s 最亮，随后回落
    const flash = t < .1 ? .5 + 5 * t : Math.max(0, 1 - (t - .1) / .34)
    const sx = scale * (1 - take * take), sy = scale * (1 + .16 * take), rise = -6 * take
    ctx.globalCompositeOperation = 'lighter'
    ctx.lineJoin = 'round'
    glow(ctx, 0, 0, 60, C[4], C[3], (.34 + .3 * flash) * (1 - take))
    ribbon(ctx, C, t, 0, false, take); ribbon(ctx, C, t, 1, false, take)
    gem(ctx, C, sx, sy, clamp(.5 * flash + take ** 1.5), rise)
    core(ctx, C, sx, sy, .4 + .6 * flash + .9 * take, 1 - clamp((t - GONE) / .12), rise)
    ribbon(ctx, C, t, 0, true, take); ribbon(ctx, C, t, 1, true, take)
    flecks(ctx, C, t, seed)
    sparkles(ctx, C, t, seed)
    vanish(ctx, C, t, seed)
  },
}
export default moonCrystal
