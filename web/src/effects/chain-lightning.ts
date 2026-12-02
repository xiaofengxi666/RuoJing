// 连锁雷击 —— 若境自制的 2D 特效：Canvas 2D 绘制，未使用 pixelfx 代码。
//
// 时间线：施法点先亮起电光；0.08s 起闪电依次跳向四个目标，每跳 0.14s，跳到时目标处闪光、荡开电环并溅出火花，
// 闪电随后闪烁着淡去，1.2s 时全部消失，最后一帧为空。锚点在施法点，目标在右侧；镜像后向左跳。
// 闪电的折线每帧按帧号重新抖动，播放与烘焙结果一致。
import { clamp, glow, outCubic, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

// D 总时长；FIRST 第一跳到达时刻；HOP 每跳间隔；LINGER 闪电到达后的余留时间；TARGETS 目标数
const D = 1.2, FIRST = .08, HOP = .14, LINGER = .36, TARGETS = 4, TAU = Math.PI * 2
type Point = [number, number]

/** 从 a 到 b 的一道闪电：外层光晕、中层电光、白热芯三遍描线，中段分出一根短叉。 */
function bolt(ctx: CanvasRenderingContext2D, a: Point, b: Point, seed: number, frame: number, width: number, C: RGB[], alpha: number) {
  const dx = b[0] - a[0], dy = b[1] - a[1], length = Math.hypot(dx, dy)
  if (length < 1 || alpha <= 0) return
  const r = random(seed * 977 + frame * 131), nx = -dy / length, ny = dx / length, points: Point[] = [a]
  for (let i = 1; i < 9; i++) {
    const u = i / 9, offset = r.range(-1, 1) * length * .1 * Math.sin(Math.PI * u)
    points.push([a[0] + dx * u + nx * offset, a[1] + dy * u + ny * offset])
  }
  points.push(b)
  const trace = () => { ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)) }
  ctx.lineJoin = 'round'; ctx.lineCap = 'round'
  trace(); ctx.strokeStyle = rgba(C[3], alpha * .32); ctx.lineWidth = width * 4.2; ctx.stroke()
  trace(); ctx.strokeStyle = rgba(C[5], alpha * .8); ctx.lineWidth = width * 1.6; ctx.stroke()
  trace(); ctx.strokeStyle = rgba(C[6], alpha); ctx.lineWidth = width * .6; ctx.stroke()
  const [mx, my] = points[3 + Math.floor(r.next() * 3)], fork = Math.atan2(dy, dx) + r.range(-1.1, 1.1), reach = length * r.range(.18, .32)
  ctx.beginPath(); ctx.moveTo(mx, my)
  ctx.lineTo(mx + Math.cos(fork) * reach * .5 + r.range(-4, 4), my + Math.sin(fork) * reach * .5 + r.range(-4, 4))
  ctx.lineTo(mx + Math.cos(fork) * reach, my + Math.sin(fork) * reach)
  ctx.strokeStyle = rgba(C[5], alpha * .7); ctx.lineWidth = width * .7; ctx.stroke()
}

/** 闪电跳到目标时：一闪白光，电环扩开，火花带着拖尾飞散。age 为到达后的秒数。 */
function strike(ctx: CanvasRenderingContext2D, [x, y]: Point, age: number, C: RGB[], seed: number) {
  if (age < .25) glow(ctx, x, y, 6 + 22 * outCubic(age / .2), C[6], C[4], (1 - age / .25) ** 1.5)
  const q = age / .4
  if (q < 1) {
    ctx.lineWidth = 2.4 * (1 - q) + .5; ctx.strokeStyle = rgba(C[5], (1 - q) ** 1.4)
    ctx.beginPath(); ctx.arc(x, y, 4 + 26 * outCubic(q), 0, TAU); ctx.stroke()
  }
  const r = random(seed)
  for (let i = 0; i < 8; i++) {
    const a = r.range(0, TAU), v = r.range(70, 150), life = r.range(.28, .5), k = age / life
    if (k >= 1) continue
    const at = (s: number): Point => { const d = v / 4 * (1 - Math.exp(-4 * s)); return [x + Math.cos(a) * d, y + Math.sin(a) * d + 40 * s * s] }
    const [x0, y0] = at(Math.max(0, age - .06)), [x1, y1] = at(age)
    streak(ctx, x0, y0, x1, y1, 1.8 * (1 - k * .5), k < .3 ? C[6] : C[5], (1 - k) ** 1.2)
  }
}

const chainLightning: Effect2DModule = {
  meta: {
    size: [288, 160], origin: [36, 100], duration: D, loop: false, fps: 30,
    // 雷电配色：深蓝经电蓝到白
    palette: ['#0b1030', '#1c2a6b', '#2f56c2', '#4f8ff0', '#8fd0ff', '#d4f2ff', '#ffffff'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), r = random(seed * 7 + 3), frame = Math.floor(t * 30)
    ctx.globalCompositeOperation = 'lighter'
    const nodes: Point[] = [[0, 0]]
    for (let k = 0; k < TARGETS; k++) nodes.push([58 + k * 58 + r.range(-8, 8), r.range(-36, 22)])
    // 施法点的电光：出手前最亮，第一跳后逐渐收暗
    if (t < .5) glow(ctx, 0, 0, 10 + 14 * clamp(t / FIRST), C[6], C[4], (1 - t / .5) ** 1.2)
    for (let k = 0; k < TARGETS; k++) {
      const at = FIRST + k * HOP, age = t - at, grow = clamp((t - (at - HOP * .45)) / (HOP * .45))
      if (grow > 0 && age < LINGER) {
        const [ax, ay] = nodes[k], [bx, by] = nodes[k + 1], tip: Point = [ax + (bx - ax) * grow, ay + (by - ay) * grow]
        const fade = age > 0 ? (1 - age / LINGER) ** 1.3 : 1
        bolt(ctx, nodes[k], tip, seed + k, frame, 2.6 - k * .3, C, fade * (.75 + .25 * Math.sin(frame * 2.3 + k)))
      }
      if (age >= 0) strike(ctx, nodes[k + 1], age, C, seed * 53 + k * 7)
    }
  },
}
export default chainLightning
