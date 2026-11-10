// 升级光柱 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0s 脚下亮起光斑，两道光环贴地扩开，随后亮起一圈缓慢转动的法阵；0.04–0.36s 光柱自地面升起，先宽后收成细柱；
// 期间光丝沿柱身上窜，三枚箭头依次升起，四角星光在两侧闪烁；1.15s 起光柱收拢成一线并淡出，
// 同时一点亮光沿中线窜到柱顶，1.49s 绽成一枚四角星后熄灭，最后一帧为空。
// 锚点在脚下的地面中心。只用配色中偏亮的 C[3]–C[6]：导出后按普通透明度叠在游戏画面上，暗色会把场景压黑。
import { clamp, glow, outCubic, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

const TAU = Math.PI * 2
// D 总时长；H 光柱高度；CLOSE 开始收拢的时刻；TILT 地面上的圆压扁成椭圆的比例；TOP 收束星芒亮起的高度
const D = 1.8, H = 178, CLOSE = 1.15, TILT = .3, TOP = -132

/** 光柱：横向由亮芯向两侧淡出；纵向用 destination-out 擦出渐隐——顶端完全透明，地面以下几像素内收尾。须最先绘制。 */
function pillar(ctx: CanvasRenderingContext2D, C: RGB[], height: number, width: number, alpha: number) {
  if (alpha <= 0 || height <= 0 || width <= 0) return
  const body = ctx.createLinearGradient(-width, 0, width, 0), foot = 8, length = height + foot
  body.addColorStop(0, rgba(C[4], 0)); body.addColorStop(.26, rgba(C[4], alpha * .26)); body.addColorStop(.42, rgba(C[5], alpha * .62))
  body.addColorStop(.5, rgba(C[6], alpha)); body.addColorStop(.58, rgba(C[5], alpha * .62)); body.addColorStop(.74, rgba(C[4], alpha * .26)); body.addColorStop(1, rgba(C[4], 0))
  ctx.fillStyle = body
  ctx.beginPath(); ctx.rect(-width, -height, width * 2, length); ctx.fill()
  const fade = ctx.createLinearGradient(0, -height, 0, foot)
  fade.addColorStop(0, 'rgba(0,0,0,1)'); fade.addColorStop(.3, 'rgba(0,0,0,.55)'); fade.addColorStop(.62, 'rgba(0,0,0,.12)')
  fade.addColorStop(.82, 'rgba(0,0,0,0)'); fade.addColorStop(height / length, 'rgba(0,0,0,0)'); fade.addColorStop(1, 'rgba(0,0,0,1)')
  ctx.globalCompositeOperation = 'destination-out'
  ctx.fillStyle = fade
  ctx.beginPath(); ctx.rect(-width - 1, -height - 1, width * 2 + 2, length + 2); ctx.fill()
  ctx.globalCompositeOperation = 'lighter'
}

/** 贴地光环：向外扩开并由粗变细，外沿最亮、向内拖出渐隐的光晕。 */
function ring(ctx: CanvasRenderingContext2D, C: RGB[], q: number, reach: number, alpha: number) {
  if (q <= 0 || q >= 1 || alpha <= 0) return
  const radius = reach * outCubic(q), width = 13 * (1 - q) + 2, a = (1 - q) ** 1.5 * alpha
  const r0 = Math.max(0, radius - width), r1 = radius + width * .3
  ctx.save(); ctx.scale(1, TILT)
  const fill = ctx.createRadialGradient(0, 0, r0, 0, 0, r1)
  fill.addColorStop(0, rgba(C[3], 0)); fill.addColorStop(.7, rgba(C[4], a * .5)); fill.addColorStop(.9, rgba(C[6], a)); fill.addColorStop(1, rgba(C[5], 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); ctx.arc(0, 0, r0, 0, TAU, true); ctx.fill()
  ctx.restore()
}

/** 脚下的光斑：压扁的柔光，升级瞬间另有一团迅速撑开又收暗的闪光。 */
function ground(ctx: CanvasRenderingContext2D, C: RGB[], t: number, live: number) {
  ctx.save(); ctx.scale(1, TILT)
  glow(ctx, 0, 0, 62, C[6], C[4], .9 * Math.min(1, t / .1) * live)
  ctx.restore()
  const q = clamp(t / .3)
  if (q < 1) glow(ctx, 0, -12, 16 + 30 * outCubic(q), C[6], C[4], (1 - q) ** 2)
}

/** 光丝：沿柱身向上窜的细光条，头亮尾淡。 */
function threads(ctx: CanvasRenderingContext2D, C: RGB[], t: number, live: number, seed: number) {
  const r = random(seed * 19 + 3)
  for (let i = 0; i < 18; i++) {
    const x = r.range(-24, 24), born = r.range(.06, 1.2), life = r.range(.4, .7), reach = r.range(70, 150), length = r.range(16, 34), w = r.range(1.4, 2.6)
    const q = (t - born) / life
    if (q <= 0 || q >= 1) continue
    const y = -8 - reach * q
    streak(ctx, x, y + length * Math.min(1, q * 3), x, y, w, i % 3 ? C[5] : C[6], Math.sin(Math.PI * q) ** .7 * live)
  }
}

/** 上升箭头：圆角折线，外面裹一圈偏色的光晕；三枚依次升起并减速淡出。 */
function chevrons(ctx: CanvasRenderingContext2D, C: RGB[], t: number, live: number) {
  ctx.lineCap = ctx.lineJoin = 'round'
  for (let i = 0; i < 3; i++) {
    const q = (t - .2 - i * .17) / .85
    if (q <= 0 || q >= 1) continue
    const y = -26 - 120 * outCubic(q), size = 17 - i * 2, alpha = Math.min(1, q * 6) * (1 - q) ** 1.2 * live
    if (alpha <= 0) continue
    ctx.beginPath(); ctx.moveTo(-size, y + size * .62); ctx.lineTo(0, y); ctx.lineTo(size, y + size * .62)
    ctx.lineWidth = size * .6; ctx.strokeStyle = rgba(C[4], alpha * .4); ctx.stroke()
    ctx.lineWidth = size * .26; ctx.strokeStyle = rgba(C[6], alpha); ctx.stroke()
  }
}

/** 四角星：四个尖角、腰部内收，外面裹一团柔光。 */
function star(ctx: CanvasRenderingContext2D, C: RGB[], x: number, y: number, s: number, color: RGB, alpha: number) {
  const k = s * .17
  ctx.fillStyle = rgba(color, alpha * .95)
  ctx.beginPath(); ctx.moveTo(x, y - s); ctx.lineTo(x + k, y - k); ctx.lineTo(x + s, y); ctx.lineTo(x + k, y + k)
  ctx.lineTo(x, y + s); ctx.lineTo(x - k, y + k); ctx.lineTo(x - s, y); ctx.lineTo(x - k, y - k); ctx.closePath(); ctx.fill()
  glow(ctx, x, y, s * .7, C[6], C[4], alpha * .7)
}

/** 四角星光：在光柱两侧随机亮起，放大后收缩，略微上浮。 */
function sparkles(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 37 + 11)
  for (let i = 0; i < 12; i++) {
    const side = i % 2 ? 1 : -1, x = side * r.range(22, 72), y0 = r.range(-162, -18), born = r.range(.14, 1.3), life = r.range(.3, .48), size = r.range(5, 10)
    const q = (t - born) / life
    if (q <= 0 || q >= 1) continue
    star(ctx, C, x, y0 - 14 * q, size * Math.sin(Math.PI * q), i % 3 ? C[6] : C[5], 1)
  }
}

/** 脚下的法阵：一道细环套着一圈缓慢转动的短划，冲击环扫过后亮起，随光柱收拢淡出。 */
function rune(ctx: CanvasRenderingContext2D, C: RGB[], t: number, live: number) {
  const alpha = clamp((t - .12) / .3) * live
  if (alpha <= 0) return
  ctx.save(); ctx.scale(1, TILT)
  ctx.lineWidth = 1.6; ctx.strokeStyle = rgba(C[5], alpha * .5)
  ctx.beginPath(); ctx.arc(0, 0, 54, 0, TAU); ctx.stroke()
  // 半径 44 的一圈分成 16 段：每段 6 像素短划加 11.28 像素间隔
  ctx.lineWidth = 3; ctx.strokeStyle = rgba(C[5], alpha * .7)
  ctx.setLineDash([6, 11.28]); ctx.lineDashOffset = -22 * t
  ctx.beginPath(); ctx.arc(0, 0, 44, 0, TAU); ctx.stroke()
  ctx.setLineDash([])
  ctx.restore()
}

/** 收束：光柱收成一线时，一点亮光沿中线加速窜向柱顶，在 TOP 处绽成一枚四角星后熄灭。 */
function finale(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const q = (t - CLOSE) / .34, p = (t - CLOSE - .34) / .28
  if (q <= 0 || p >= 1) return
  if (q < 1) {
    const y = -10 + (TOP + 10) * q * q, alpha = Math.min(1, q * 5)
    streak(ctx, 0, y + 44 * Math.min(1, q * 3), 0, y, 3.4, C[6], alpha)
    glow(ctx, 0, y, 9, C[6], C[5], alpha * .8)
    return
  }
  star(ctx, C, 0, TOP, 22 * outCubic(clamp(p / .25)) * (1 - p) ** .7, C[6], (1 - p) ** .6)
  glow(ctx, 0, TOP, 26 * (1 - .5 * p), C[6], C[4], (1 - p) ** 1.5 * .8)
}

const levelUp: Effect2DModule = {
  meta: {
    size: [192, 232], origin: [96, 196], duration: D, loop: false, fps: 30,
    // 升级配色：由深褐经琥珀到明黄，高光为暖白
    palette: ['#2a1a0c', '#6e4310', '#b8781a', '#eda828', '#ffd24d', '#fff0a0', '#fffdf2'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), close = clamp((t - CLOSE) / .5), live = (1 - close) ** .8
    const width = (28 + 24 * (1 - outCubic(clamp(t / .55))) + 1.2 * Math.sin(t * 46)) * (1 - .93 * outCubic(close))
    ctx.globalCompositeOperation = 'lighter'
    pillar(ctx, C, H * outCubic(clamp((t - .04) / .32)), width, .95 * live)
    ground(ctx, C, t, live)
    rune(ctx, C, t, live)
    ring(ctx, C, t / .6, 84, 1)
    ring(ctx, C, (t - .24) / .6, 62, .8)
    threads(ctx, C, t, live, seed)
    chevrons(ctx, C, t, live)
    sparkles(ctx, C, t, seed)
    finale(ctx, C, t)
  },
}
export default levelUp
