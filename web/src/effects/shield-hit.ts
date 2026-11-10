// 护盾受击 —— 若境自制的 2D 特效：Canvas 2D 绘制平滑渐变与叠加发光，不做像素化，未使用 pixelfx 代码。
//
// 时间线：0s 命中点闪出十字星芒，金色星芒向盾外炸开，一道冲击弧向盾外荡开；0–0.28s 冲击波前自命中点沿盾面扩向上下两端，
// 扫过之处显出弯月形的晶盾（内沿正中突出一个尖角，两侧凹成两道弯月），晶格逐片亮起，命中处凹下后回弹；
// 蛛网状裂纹自命中点崩开，先金后白、慢慢冷却；菱形晶片翻转着闪光飞出，火花拖尾飞溅。
// 0.5s 起晶盾自两端向命中点收拢，收拢处散成光尘上浮，裂纹随之消去；0.9s 前后收成命中点的一点星光，最后一帧为空。
// 锚点在命中点，盾面向左弯，打在另一侧时用镜像。盾体是半透明的晶体，用普通混合绘制；发光用叠加，只取配色中偏亮的 C[3]–C[6]。
import { clamp, glow, outCubic, outQuart, ramp, random, rgba, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

type Point = [number, number]
/** 本帧的盾面：at 把以盾面圆心为极点的坐标（g 为 0 时指向命中点）换成画布坐标，outline 描出盾面轮廓。 */
type Shield = { at: (r: number, g: number) => Point; outline: (ctx: CanvasRenderingContext2D) => void }
/** 晶格：points 为已向中心收缩的顶点，center 为中心，tone 决定深浅。 */
type Cell = { points: Point[]; center: Point; tone: number }
const TAU = Math.PI * 2
// D 总时长；R 盾面外沿的半径；T 盾面弯月部分的厚度；CUSP 内沿正中尖角额外突出的深度；A 盾面自命中点向上下各展开的角度；
// SPREAD 冲击传到盾尖的用时；DRAG 飞溅物的阻尼
// REACH 命中点到盾尖的距离，冲击波前扩到这么远时盾面全部显出；FOLD 晶盾开始收拢的时刻，再过 CLOSE 秒收成一点
const D = 1, R = 74, T = 26, CUSP = 26, A = 1.76, SPREAD = .28, DRAG = 3.4, REACH = 2 * R * Math.sin(A / 2) + 4, FOLD = .5, CLOSE = .4

/** 盾面在角度 g 处的厚度：向两端收尖；内沿正中另有一个向里突出的尖角，尖角两侧凹进去，内沿成了两道相接的弯月。 */
const thick = (g: number) => { const u = clamp(Math.abs(g) / A); return T * Math.cos(u * Math.PI / 2) ** .8 + CUSP * Math.max(0, 1 - u / .42) ** 1.7 }
/** 收拢时还留着的盾面半径（以命中点为圆心）：先慢后快地缩向命中点，FOLD + CLOSE 时为 0。 */
const folded = (t: number) => (REACH + 6) * (1 - clamp((t - FOLD) / CLOSE) ** 2)
/** 离命中点 distance 远的盾沿位置所对的角度（忽略凹陷），用来让两端亮点贴着盾沿滑动。 */
const angleAt = (distance: number) => Math.min(A, 2 * Math.asin(Math.min(1, distance / (2 * R))))

/** 以各顶点为控制点、过各边中点描出圆角的闭合曲线，晶格因此边角圆润。 */
function rounded(ctx: CanvasRenderingContext2D, points: Point[]) {
  const n = points.length, mid = (a: Point, b: Point): Point => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
  ctx.beginPath(); ctx.moveTo(...mid(points[n - 1], points[0]))
  for (let i = 0; i < n; i++) ctx.quadraticCurveTo(...points[i], ...mid(points[i], points[(i + 1) % n]))
  ctx.closePath()
}

/** dent 为命中处向内凹下的像素，沿盾面向两侧按高斯衰减，盾面厚度不变。 */
function shield(dent: number): Shield {
  const at = (r: number, g: number): Point => { const k = r - dent * Math.exp(-((g / .38) ** 2)); return [k * Math.cos(g) - R, k * Math.sin(g)] }
  return {
    at,
    // 外沿是圆弧，内沿向两端收拢成尖
    outline(ctx) {
      const n = 40
      ctx.beginPath()
      for (let i = -n; i <= n; i++) ctx.lineTo(...at(R, A * i / n))
      for (let i = n; i >= -n; i--) { const g = A * i / n; ctx.lineTo(...at(R - thick(g), g)) }
      ctx.closePath()
    },
  }
}

/** 盾面的晶格：沿盾面分两层，每层一排圆角的六边形，层与层错开、分界略有起伏；各格向中心收进一点，格间露出发亮的脉络。 */
function cells(s: Shield, seed: number): Cell[] {
  const r = random(seed * 23 + 1), list: Cell[] = []
  // 四条分界线在盾面厚度里的位置（0 外沿、1 内沿），中间两条随角度起伏
  // 三条分界线在盾面厚度里的位置（0 外沿、1 内沿），中间一条随角度起伏
  const lines = [.08, .5, .94].map((base, k) => { const phase = r.range(0, TAU), swing = k === 1 ? .09 : 0; return (g: number) => base + swing * Math.sin(4 * g + phase) })
  const on = (k: number, g: number) => s.at(R - thick(g) * lines[k](g), g)
  for (let k = 0; k < 2; k++) {
    const n = 8 - k, step = A * 2 / n, offset = k ? .5 : r.range(-.15, .15)
    const cuts = Array.from({ length: n + 2 }, (_, i) => { const g = -A + step * (i - offset); return [g + r.range(-.06, .06), g + r.range(-.06, .06)] })
    for (let i = 0; i <= n; i++) {
      const [a0, b0] = cuts[i], [a1, b1] = cuts[i + 1]
      const corners = [on(k, a0), on(k, (a0 + a1) / 2), on(k, a1), on(k + 1, b1), on(k + 1, (b0 + b1) / 2), on(k + 1, b0)]
      const center: Point = [corners.reduce((sum, p) => sum + p[0], 0) / 6, corners.reduce((sum, p) => sum + p[1], 0) / 6]
      // 向中心收进 1.8 像素，太小的格子收成一点
      const points = corners.map(([x, y]): Point => { const d = Math.hypot(x - center[0], y - center[1]), f = Math.max(0, 1 - 1.8 / d); return [center[0] + (x - center[0]) * f, center[1] + (y - center[1]) * f] })
      list.push({ points, center, tone: r.next() })
    }
  }
  return list
}

/** 自命中点向 angle 方向伸出的一道尖芒，根部最亮，到尖端淡出。 */
function ray(ctx: CanvasRenderingContext2D, angle: number, length: number, width: number, color: RGB, alpha: number) {
  if (alpha <= 0 || length <= 0) return
  const x = Math.cos(angle), y = Math.sin(angle), fill = ctx.createLinearGradient(0, 0, x * length, y * length)
  fill.addColorStop(0, rgba(color, alpha)); fill.addColorStop(1, rgba(color, 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.moveTo(-y * width, x * width); ctx.lineTo(x * length, y * length); ctx.lineTo(y * width, -x * width); ctx.closePath(); ctx.fill()
}

/** 盾体：半透明的晶体。底色是发亮的脉络，上面铺一格格中间深、边缘浅的晶格；深浅不一。 */
function body(ctx: CanvasRenderingContext2D, s: Shield, C: RGB[], grid: Cell[], alpha: number) {
  if (alpha <= 0) return
  const fill = ctx.createRadialGradient(-R, 0, R - T - CUSP, -R, 0, R)
  fill.addColorStop(0, rgba(C[4], alpha * .62)); fill.addColorStop(.8, rgba(C[4], alpha * .78)); fill.addColorStop(1, rgba(C[6], alpha * .92))
  ctx.globalCompositeOperation = 'source-over'
  s.outline(ctx); ctx.fillStyle = fill; ctx.fill()
  ctx.save(); ctx.clip()
  for (const { points, center: [x, y], tone } of grid) {
    const size = Math.max(...points.map(([px, py]) => Math.hypot(px - x, py - y)))
    if (size < 1) continue
    // 渐变中心略偏向盾内，格子朝外沿的一侧透出亮光，像晶体的厚度
    const inner = ctx.createRadialGradient(x - size * .25, y, 0, x, y, size)
    inner.addColorStop(0, rgba(C[1], alpha * (.6 + .3 * tone))); inner.addColorStop(.65, rgba(C[2], alpha * .72)); inner.addColorStop(1, rgba(C[3], alpha * .62))
    rounded(ctx, points); ctx.fillStyle = inner; ctx.fill()
  }
  ctx.restore()
  ctx.globalCompositeOperation = 'lighter'
}

/** 盾沿：外沿一道白色亮边，外面裹着两层偏色的光晕；内沿一道细光勾出两道弯月和中间的尖角。 */
function rim(ctx: CanvasRenderingContext2D, s: Shield, C: RGB[], alpha: number) {
  if (alpha <= 0) return
  const n = 40, edge = (depth: (g: number) => number) => {
    ctx.beginPath(); for (let i = -n; i <= n; i++) { const g = A * i / n; ctx.lineTo(...s.at(R - depth(g), g)) }
  }
  ctx.lineCap = ctx.lineJoin = 'round'
  edge(() => .5)
  ctx.lineWidth = 14; ctx.strokeStyle = rgba(C[3], alpha * .12); ctx.stroke()
  ctx.lineWidth = 5; ctx.strokeStyle = rgba(C[4], alpha * .3); ctx.stroke()
  ctx.lineWidth = 1.6; ctx.strokeStyle = rgba(C[6], alpha * .95); ctx.stroke()
  edge(g => thick(g) - .5)
  ctx.lineWidth = 4; ctx.strokeStyle = rgba(C[3], alpha * .18); ctx.stroke()
  ctx.lineWidth = 1.1; ctx.strokeStyle = rgba(C[6], alpha * .6); ctx.stroke()
}

/** 晶格闪光：波前扫到的晶格亮起并描出白边，身后的晶格慢慢暗回去。调用前先裁到盾面之内。 */
function shimmer(ctx: CanvasRenderingContext2D, C: RGB[], grid: Cell[], radius: number, alpha: number) {
  if (alpha <= 0) return
  ctx.lineWidth = .9
  for (const { points, center } of grid) {
    const d = Math.hypot(...center), lit = alpha * Math.exp(-(((d - radius) / (d > radius ? 8 : 24)) ** 2))
    if (lit < .02) continue
    rounded(ctx, points); ctx.fillStyle = rgba(C[4], lit * .38); ctx.fill(); ctx.strokeStyle = rgba(C[6], lit * .75); ctx.stroke()
  }
}

/** 冲击波前：以命中点为圆心扩开的一圈亮带，前沿最亮，身后拖着渐隐的余光。调用前先裁到盾面之内。 */
function wave(ctx: CanvasRenderingContext2D, C: RGB[], radius: number, alpha: number) {
  if (alpha <= 0) return
  const r0 = Math.max(0, radius - 24), r1 = radius + 3, fill = ctx.createRadialGradient(0, 0, r0, 0, 0, r1)
  fill.addColorStop(0, rgba(C[4], 0)); fill.addColorStop(.6, rgba(C[4], alpha * .45)); fill.addColorStop(.89, rgba(C[6], alpha)); fill.addColorStop(1, rgba(C[6], 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); ctx.arc(0, 0, r0, 0, TAU, true); ctx.fill()
}

/** 裂纹：命中点崩出一小片放射的碎纹，外面一圈横纹把它们连成蛛网；两道主裂纹沿盾面折行着伸向上下两端，途中分岔，另有一道短些的。
 *  白色细芯外裹一层偏金的光，刚裂开时最烫最粗。调用前先裁到盾面之内。 */
function cracks(ctx: CanvasRenderingContext2D, s: Shield, C: RGB[], t: number, alpha: number, seed: number) {
  const grow = outCubic(clamp((t - .01) / .12)), web = outCubic(clamp((t - .04) / .1))
  if (alpha <= 0 || grow <= 0) return
  const r = random(seed * 41 + 9), heat = 1 - clamp(t / .35)
  // 裂纹在盾面上的坐标：u 沿盾面、向下为正，v 为自外沿向内的深度
  const on = ([u, v]: Point) => s.at(R - v, u / R)
  // portion：这条折线已经长出的比例
  const line = (path: Point[], portion: number, width: number) => {
    const f = clamp(portion) * (path.length - 1), whole = Math.floor(f)
    if (f <= 0) return
    const points = path.map(on)
    ctx.beginPath(); ctx.moveTo(...points[0])
    for (let i = 1; i <= whole; i++) ctx.lineTo(...points[i])
    if (whole < points.length - 1) { const [x0, y0] = points[whole], [x1, y1] = points[whole + 1]; ctx.lineTo(x0 + (x1 - x0) * (f - whole), y0 + (y1 - y0) * (f - whole)) }
    ctx.lineWidth = width * (2.6 + 2.6 * heat); ctx.strokeStyle = rgba(C[5], alpha * (.14 + .34 * heat)); ctx.stroke()
    ctx.lineWidth = width * .7; ctx.strokeStyle = rgba(C[6], alpha * .95); ctx.stroke()
  }
  ctx.lineCap = ctx.lineJoin = 'round'
  // 碎纹：heading 为 0 时直指盾内，±1.5 时贴着盾面
  const n = 7, spokes: Point[][] = []
  for (let i = 0; i < n; i++) {
    const heading = -1.5 + 3 * (i + r.range(.25, .75)) / n, length = r.range(10, 20), path: Point[] = [[0, 0]]
    for (let k = 1; k <= 3; k++) {
      const [u, v] = path[k - 1], a = heading + r.range(-.3, .3), step = length / 3 * r.range(.7, 1.3)
      path.push([u + Math.sin(a) * step, Math.max(1.5, v + Math.cos(a) * step)])
    }
    spokes.push(path); line(path, grow * 1.5, .9)
  }
  for (let i = 0; i < n - 1; i++) {
    const [p, q] = [spokes[i][2], spokes[i + 1][2]]
    line([p, [(p[0] + q[0]) / 2 * .85, (p[1] + q[1]) / 2 * .85], q], web, .7)
  }
  // 主裂纹：depth 为在盾面厚度里的位置（0 外沿、1 内沿），边走边折
  for (const [sign, reach] of [[-1, r.range(64, 84)], [1, r.range(58, 78)], [r.next() < .5 ? -1 : 1, r.range(32, 44)]]) {
    const path: Point[] = [[0, 0]], depths = [r.range(.3, .5)], steps = 6
    for (let k = 1; k <= steps; k++) {
      const u = sign * reach * k / steps * r.range(.85, 1.1), depth = clamp(depths[k - 1] + r.range(-.24, .24), .12, .88)
      depths.push(depth); path.push([u, thick(u / R) * depth])
    }
    line(path, grow, reach > 50 ? 1.3 : 1)
    // 岔：从第 2、4 节折向离得更远的那条边
    for (const from of [2, 4]) {
      const toward = depths[from] > .5 ? -1 : 1, fork: Point[] = [path[from]]
      for (let k = 1; k <= 2; k++) {
        const u = path[from][0] + sign * k * r.range(5, 9), depth = clamp(depths[from] + toward * k * r.range(.16, .26), .02, .98)
        fork.push([u, thick(u / R) * depth])
      }
      line(fork, (grow * steps - from) / 2, .75)
    }
  }
}

/** 冲击弧：自命中点向盾外荡开的一道弧形气浪。 */
function shock(ctx: CanvasRenderingContext2D, C: RGB[], t: number) {
  const q = clamp(t / .24), alpha = (1 - q) ** 1.4
  if (alpha <= 0) return
  ctx.lineCap = 'round'
  ctx.beginPath(); ctx.arc(0, 0, 10 + 52 * outCubic(q), -1.1, 1.1)
  ctx.lineWidth = 2 + 8 * (1 - q); ctx.strokeStyle = rgba(C[4], alpha * .3); ctx.stroke()
  ctx.lineWidth = .8 + 1.6 * (1 - q); ctx.strokeStyle = rgba(C[6], alpha * .85); ctx.stroke()
}

/** 命中点：第一帧闪出十字星芒，随即金色星芒向盾外炸开，盾内一侧只有几道短芒。 */
function burst(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const flash = (1 - clamp(t / .14)) ** 1.5
  if (flash > 0) for (const [a, length] of [[0, 56], [Math.PI, 30], [Math.PI / 2, 36], [-Math.PI / 2, 36]]) ray(ctx, a, length * (.6 + .4 * flash), 2.4, C[6], flash)
  const fade = (1 - clamp((t - .12) / .4)) ** 1.5, reach = outQuart(clamp(t / .07)) * (.6 + .4 * fade)
  if (fade > 0) {
    const r = random(seed * 29 + 5)
    for (let i = 0; i < 15; i++) {
      const out = i < 11, a = out ? -1.35 + 2.7 * (i + r.range(.1, .9)) / 11 : Math.PI + r.range(-.9, .9)
      const length = (out ? r.range(28, 58) : r.range(12, 24)) * reach
      ray(ctx, a, length, out ? r.range(2, 3.6) : 1.4, C[5], fade * (out ? .95 : .6))
      if (out) ray(ctx, a, length * .55, 1.2, C[6], fade)
    }
    // 三道最长的主芒
    for (const [a, length, width] of [[-.17, 74, 5], [.44, 60, 4], [-.8, 52, 3.6]]) {
      ray(ctx, a, length * reach, width, C[5], fade); ray(ctx, a, length * reach * .66, width * .45, C[6], fade)
    }
  }
  glow(ctx, 0, 0, 14 + 20 * outCubic(clamp(t / .18)), C[6], C[5], (1 - clamp(t / .45)) ** 1.5)
  glow(ctx, 0, 0, 24, C[6], C[6], 1 - t / .08)
}

/** 晶片：从命中点崩出的菱形碎片，大小不一，翻转着飞出并下坠，正面转向观者时闪一下；火花拖着光尾飞得更快、熄得更早。 */
function debris(ctx: CanvasRenderingContext2D, C: RGB[], t: number, seed: number) {
  const r = random(seed * 13 + 7), fly = (a: number, v: number, s: number): Point => {
    const d = v / DRAG * (1 - Math.exp(-DRAG * s)); return [Math.cos(a) * d, Math.sin(a) * d + 80 * s * s]
  }
  ctx.lineJoin = 'round'
  for (let i = 0; i < 9; i++) {
    const a = -1.4 + 2.8 * (i + r.range(.1, .9)) / 9, v = r.range(90, 200), life = r.range(.5, .75), size = i % 3 ? r.range(4.5, 7) : r.range(8, 11)
    const spin = r.range(-9, 9), tumble = r.range(10, 18) * (r.next() < .5 ? -1 : 1), turn = r.range(0, TAU), q = t / life
    if (q <= 0 || q >= 1) continue
    const [x, y] = fly(a, v, t), [x0, y0] = fly(a, v, Math.max(0, t - .05)), alpha = Math.min(1, q * 10) * (1 - q) ** 1.3, s = size * (1 - .3 * q)
    // face：晶片翻转时正面朝向观者的程度，1 为正对
    const face = Math.abs(Math.cos(turn + tumble * t)), glint = face ** 4
    streak(ctx, x0, y0, x, y, s * .5, C[4], alpha * .4)
    ctx.save(); ctx.translate(x, y); ctx.rotate(turn + spin * t); ctx.scale(.25 + .75 * face, 1)
    // 细长的菱形，沿中脊分成一明一暗两个面
    const top: Point = [0, -s], bottom: Point = [0, s * .9], left: Point = [-s * .36, -s * .12], right: Point = [s * .36, -s * .12]
    for (const [side, color, k] of [[left, C[3], .45], [right, C[4], .6]] as const) {
      ctx.beginPath(); ctx.moveTo(...top); ctx.lineTo(...side); ctx.lineTo(...bottom); ctx.closePath()
      ctx.fillStyle = rgba(color, alpha * (k + .4 * glint)); ctx.fill()
    }
    ctx.beginPath(); ctx.moveTo(...top); ctx.lineTo(...right); ctx.lineTo(...bottom); ctx.lineTo(...left); ctx.closePath()
    ctx.lineWidth = .9; ctx.strokeStyle = rgba(C[6], alpha * (.65 + .35 * glint)); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(...top); ctx.lineTo(...bottom); ctx.lineWidth = .6; ctx.strokeStyle = rgba(C[6], alpha * .5 * (.5 + glint)); ctx.stroke()
    ctx.restore()
    glow(ctx, x, y, s * 1.8, C[6], C[4], alpha * (glint - .4) * 1.2)
  }
  for (let i = 0; i < 18; i++) {
    const a = r.range(-1.4, 1.4), v = r.range(140, 270), life = r.range(.22, .5), w = r.range(1.4, 2.6), q = t / life
    if (q <= 0 || q >= 1) continue
    const [x0, y0] = fly(a, v, Math.max(0, t - .08)), [x1, y1] = fly(a, v, t)
    streak(ctx, x0, y0, x1, y1, w * (1 - q * .5), q < .3 ? C[6] : C[5], (1 - q) ** 1.1)
  }
}

/** 光尘：晶盾收拢时，收拢处的盾面散成光点，向上飘起后熄灭；离命中点越近散得越晚。 */
function motes(ctx: CanvasRenderingContext2D, s: Shield, C: RGB[], t: number, seed: number) {
  if (t < FOLD) return
  const r = random(seed * 17 + 3)
  for (let i = 0; i < 32; i++) {
    const g = r.range(-A * .92, A * .92), [x, y] = s.at(R - thick(g) * r.range(.1, .9), g), rise = r.range(8, 20), side = r.range(-6, 6), size = r.range(4, 7.5)
    // 收拢的半径扫过这一点时散开，最晚在最后一帧之前熄灭
    const born = FOLD + CLOSE * Math.sqrt(clamp(1 - Math.hypot(x, y) / (REACH + 6))), life = Math.min(r.range(.2, .32), .99 - born), q = (t - born) / life
    if (q <= 0 || q >= 1) continue
    const alpha = Math.min(1, q * 5) * (1 - q) ** 1.4, px = x + side * q, py = y - rise * outCubic(q)
    glow(ctx, px, py, size, C[6], C[4], alpha)
    ctx.fillStyle = rgba(C[6], alpha); ctx.beginPath(); ctx.arc(px, py, .9, 0, TAU); ctx.fill()
  }
}

const shieldHit: Effect2DModule = {
  meta: {
    size: [192, 192], origin: [116, 96], duration: D, loop: false, fps: 30,
    // 晶盾配色：深靛的暗部经堇紫到淡紫，星芒与裂纹为暖金，高光为白
    palette: ['#1c1440', '#3a2a80', '#6a52cc', '#9580ee', '#c8b8ff', '#ffd27a', '#ffffff'],
  },
  draw(ctx, t, { palette, seed }) {
    // 盾面在命中处先凹下，再像弹簧一样鼓出、回正
    const C = ramp(palette), s = shield(9 * Math.sin(26 * t) * Math.exp(-8 * t)), grid = cells(s, seed)
    // front / echo：冲击波前和紧随其后的一道余波扩到的距离；fold：收拢时还留着的盾面半径；seen：此刻显出的盾面半径
    const spread = outCubic(clamp(t / SPREAD)), front = 16 + (REACH - 16) * spread, lag = outCubic(clamp((t - .12) / (SPREAD + .14))), echo = 16 + (REACH - 16) * lag
    const fold = folded(t), seen = Math.min(front, fold), closing = t > FOLD ? Math.min(1, (t - FOLD) / .08) * (1 - clamp((t - FOLD) / CLOSE)) : 0
    const fade = 1 - .4 * clamp((t - FOLD) / CLOSE)
    ctx.globalCompositeOperation = 'lighter'
    // 盾面被打得向后一顿，随即弹回
    ctx.save(); ctx.translate(-3 * Math.exp(-9 * t) * Math.cos(34 * t), 0)
    if (seen > 0) {
      // 只显出波前已经扫过、还没收拢的盾面
      ctx.save(); ctx.beginPath(); ctx.arc(0, 0, seen, 0, TAU); ctx.clip()
      body(ctx, s, C, grid, fade)
      const white = (1 - clamp(t / .12)) ** 2 * .4
      if (white > 0) { s.outline(ctx); ctx.fillStyle = rgba(C[6], white); ctx.fill() }
      rim(ctx, s, C, fade)
      s.outline(ctx); ctx.clip()
      // 命中处的余热：先白后金，慢慢冷却
      glow(ctx, 0, 0, 16 + 28 * outCubic(clamp(t / .3)), C[6], C[5], .75 * (1 - clamp(t / .6)) ** 1.6)
      shimmer(ctx, C, grid, front, (1 - spread) ** .7)
      shimmer(ctx, C, grid, fold, closing)
      wave(ctx, C, front, (1 - spread) ** .7)
      wave(ctx, C, echo, t > .12 ? .5 * (1 - lag) ** .7 : 0)
      wave(ctx, C, fold, closing * .7)
      cracks(ctx, s, C, t, (1 - clamp((t - .35) / .5)) ** 1.2, seed)
      ctx.restore()
      // 波前（收拢时是收拢的边缘）与盾沿相交处的两点亮光，沿盾沿滑动
      for (const sign of [-1, 1]) {
        glow(ctx, ...s.at(R, sign * angleAt(front)), 10, C[6], C[4], (1 - spread) ** .7)
        glow(ctx, ...s.at(R, sign * angleAt(fold)), 9, C[6], C[4], closing * .8)
      }
    }
    motes(ctx, s, C, t, seed)
    ctx.restore()
    shock(ctx, C, t)
    burst(ctx, C, t, seed)
    debris(ctx, C, t, seed)
    // 晶盾收成命中点的一点星光
    const close = clamp((t - .8) / .19), twinkle = 4 * close * (1 - close)
    if (twinkle > 0) {
      for (const [a, length] of [[0, 20], [Math.PI, 20], [Math.PI / 2, 13], [-Math.PI / 2, 13]]) ray(ctx, a, length * (.5 + .5 * twinkle), 1.3, C[6], twinkle)
      glow(ctx, 0, 0, 12, C[6], C[4], twinkle * .8)
    }
  },
}
export default shieldHit
