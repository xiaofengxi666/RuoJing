// 星辉护盾 —— 若境自制的像素特效，不属于 pixelfx 上游的特效集合。
// 只调用 vendor/pixelfx 核心提供的 Painter 绘制接口与数学、粒子工具；造型、动画与配色均为原创，未复制上游特效代码。
//
// 画面：一个罩住角色的六边形能量球。球面网格缓慢转动，一道扫光自下而上掠过，
// 每个循环受到三次冲击并荡开涟漪；球体下缘没入地面，交出一圈光环，两颗星点绕球飞行。
// drawBack 画角色身后的半球与地面光，draw 画角色身前的半球、轮廓与火花。
import { TAU, clamp, smooth, ease, fit, rand, rng, cycle, burst, fly, sparkle } from '../vendor/pixelfx/src/core/index.js'

// D 循环秒数；R 球半径；CY 球心高度（y 向上为负）；SY 地面的纵向压缩；N 赤道一圈的六边形数；SPIN 每个循环转过的格数
const D = 4, R = 38, CY = -27, SY = 0.3, N = 16, SPIN = 2, HITS = 3, HIT_LIFE = 1.15
// A 斜俯视投影的系数；RG 球体与地面交线的半径；RO 星点轨道半径；H 六边形行距
const A = 1 + SY * SY, RG = Math.sqrt(R * R - CY * CY), RO = R + 6, H = Math.sqrt(3) / 2
// 扫光前进的方向：自下而上，略偏向右前方
const AX = 0.28, AY = -0.93, AZ = 0.24
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map(v => (v + 0.5) / 16)
const ORBITS = [{ tilt: 0.5, turn: 1 }, { tilt: -0.8, turn: -1 }]
const CELL = { u: 0, v: 0, m: 0 }

export const meta = {
  name: 'Star shield',
  desc: 'A hexagonal energy bubble around a character: a slowly turning grid, a rising sweep of light, impact ripples, a ring where it meets the ground and two orbiting stars.',
  tags: ['shield', 'barrier', 'bubble', 'hexagon', 'defense', 'aura', 'loop'],
  size: [112, 104],
  origin: [56, 88],
  duration: D,
  loop: true,
  fps: 30,
  bg: 'ground',
  // 星辉配色：深靛蓝的暗部过渡到青蓝，高光偏暖白
  options: { palette: ['#101536', '#1d2a6e', '#2a4fae', '#3a82d8', '#5cb8ec', '#9fe6f2', '#fff3c4', '#ffffff'], seed: 7 },
}

/** 把连续亮度落到色阶上，相邻两级之间用有序抖动过渡，保持像素画的硬边。 */
function step(C, f, x, y) {
  const i = Math.floor(f), up = f - i > BAYER[((Math.floor(y) & 3) << 2) | (Math.floor(x) & 3)]
  return C[clamp(up ? i + 1 : i, 0, C.length - 1)]
}

/** 尖顶六边形网格：写出 (u, v) 所在格的格心，以及到格心的六边形距离 m（0 在格心，0.5 在边线上）。 */
function hexAt(u, v, out) {
  const ia = Math.round(u), ka = Math.round(v / (2 * H)), ax = u - ia, ay = v - 2 * H * ka
  const ib = Math.round(u - 0.5), kb = Math.round((v - H) / (2 * H)), bx = u - 0.5 - ib, by = v - H - 2 * H * kb
  const near = ax * ax + ay * ay <= bx * bx + by * by, dx = Math.abs(near ? ax : bx), dy = Math.abs(near ? ay : by)
  out.u = near ? ia : ib + 0.5
  out.v = near ? 2 * H * ka : H * (2 * kb + 1)
  out.m = Math.max(dx, dx * 0.5 + dy * H)
}

/** 每帧共用的状态：扫光位置、受击点与涟漪进度、微光相位。受击时刻与落点由 seed 决定。 */
function scene(t, o) {
  const ph = t / D, seed = o.seed | 0, g = rng(seed, 31), hits = []
  for (let j = 0; j < HITS; j++) {
    const r = rng(seed, j, 57), born = ((j + 0.2 + 0.25 * r.next()) / HITS) * D
    const lon = r.range(-0.95, 0.95), lat = r.range(-0.7, 0.2), age = (((t - born) % D) + D) % D
    if (age >= HIT_LIFE) continue
    const q = age / HIT_LIFE, x = Math.sin(lon) * Math.cos(lat), y = Math.sin(lat), z = Math.cos(lon) * Math.cos(lat)
    hits.push({ j, age, x, y, z, r: 0.12 + ease.outQuad(q) * 1.55, w: 0.15 + 0.1 * q, k: Math.pow(1 - q, 1.5),
      flash: 1 - smooth(0, 0.28, age), sx: x * R, sy: CY + y * R + z * R * SY })
  }
  return { ph, seed, hits, sweep: -1.5 + 3 * ((ph + 0.35) % 1), pulse: 0.9 + 0.1 * Math.sin(ph * TAU * 2),
    f1: g.range(0, TAU), f2: g.range(0, TAU), f3: g.range(0, TAU) }
}

/** 球面上某个方向的能量：扫光、受击涟漪，以及缓慢游走的微光。相位都按整数圈走，循环首尾相接。 */
function energy(S, x, y, z) {
  const d = (x * AX + y * AY + z * AZ - S.sweep) / 0.24
  let e = 0.95 * Math.exp(-d * d)
  for (const h of S.hits) {
    const ang = Math.acos(clamp(x * h.x + y * h.y + z * h.z, -1, 1)), dd = (ang - h.r) / h.w
    e += h.k * Math.exp(-dd * dd) + h.flash * Math.exp(-ang * ang / 0.1)
  }
  const f = Math.sin(7 * x + S.ph * TAU * 2 + S.f1) * Math.sin(6 * y - S.ph * TAU + S.f2) * Math.sin(5 * z + S.ph * TAU * 3 + S.f3)
  return (e + 0.45 * smooth(0.3, 0.8, f)) * S.pulse
}

/**
 * 逐像素画半个球壳。画面按「向前一格、向下 SY 格」的斜俯视投影：每个像素的视线与球相交于前后两点，
 * far 取后面那个；落在地面以下的部分不画，因此球体下缘正好停在地面光环上。
 */
function shell(p, C, S, far) {
  p.shade(-R - 1, CY - R * 1.05 - 1, R + 1, RG * SY + 2, (x, y, o) => {
    const dy = y - CY, rho2 = x * x + dy * dy / A
    if (rho2 >= R * R) return
    const root = Math.sqrt((R * R - rho2) * A), z = (SY * dy + (far ? -root : root)) / A, yw = y - z * SY
    if (yw > 0) return
    const edge = R - Math.sqrt(rho2), facing = root / (R * Math.sqrt(A)), rim = clamp(1 - (edge - 1.1) / 8)
    if (!far && edge < 2.3) {
      // 轮廓：两段亮弧沿着边缘追逐
      const ang = Math.atan2(dy, x), s = 0.5 + 0.38 * Math.sin(2 * ang - S.ph * TAU * 2) + 0.12 * Math.sin(5 * ang + S.ph * TAU * 3)
      if (edge < 1.1) o.c = s > 0.74 ? C[7] : s > 0.3 ? C[6] : C[5]
      else o.c = s > 0.74 ? C[6] : s > 0.3 ? C[5] : C[4]
      o.l = C[4]; o.k = 0.3 * S.pulse
      return
    }
    const nx = x / R, ny = (yw - CY) / R, nz = z / R, lat = Math.asin(clamp(ny, -1, 1))
    hexAt((Math.atan2(nx, nz) / TAU) * N + SPIN * S.ph, (lat / TAU) * N, CELL)
    // 整格取同一份能量，光掠过时一片片地亮起
    const latC = clamp((CELL.v * TAU) / N, -1.5, 1.5), lonC = ((CELL.u - SPIN * S.ph) / N) * TAU, cl = Math.cos(latC)
    const E = energy(S, Math.sin(lonC) * cl, Math.sin(latC), Math.cos(lonC) * cl)
    // 两极的格子被挤扁，淡出不画
    const pole = 1 - smooth(1.0, 1.3, Math.abs(lat)), line = CELL.m > 0.5 - 0.04 / Math.max(0.42, facing)
    if (far) {
      if (line) { o.c = E > 0.6 ? C[4] : E > 0.25 ? C[3] : C[2]; o.a = clamp(0.2 + 0.55 * E) * pole }
      else if (E > 0.3) { o.c = C[2]; o.a = clamp((E - 0.3) * 0.4) * pole }
      o.l = C[3]; o.k = 0.1 + 0.1 * E * pole
      return
    }
    if (line && pole > 0) {
      o.c = step(C, 3.4 + 3.1 * E + 0.9 * rim * rim, x, y)
      o.a = clamp(0.85 + E + 0.5 * rim * rim) * pole
    } else {
      // 格内越靠边越亮，读得出一片片的面；透明度取 1/4 的整数级，抖动落成规整的网点。靠近轮廓处是一圈半透明的厚边
      const fill = Math.round(clamp(E * 0.5 * (0.55 + CELL.m)) * pole * 4) / 4, glass = 0.5 * rim * rim
      if (fill > glass) { o.c = E > 0.9 ? C[5] : C[4]; o.a = fill }
      else if (glass > 0.02) { o.c = C[3]; o.a = glass }
    }
    o.l = C[4]; o.k = 0.16 * rim * rim + 0.22 * E * pole
  })
}

/** 球体与地面相交的一圈光环：远半圈压暗，近半圈提亮，三段亮斑绕圈流动。 */
function groundRing(p, C, S, far) {
  const n = Math.ceil(RG * TAU * 1.5)
  for (let i = 0; i < n; i++) {
    const g = (i / n) * TAU, s = Math.sin(g)
    if (s < 0 !== far) continue
    const lit = 0.5 + 0.5 * Math.sin(3 * g + S.ph * TAU * 2)
    p.px(Math.cos(g) * RG, s * RG * SY, far ? (lit > 0.8 ? C[5] : C[4]) : lit > 0.8 ? C[7] : lit > 0.4 ? C[6] : C[5])
  }
}

/** 从地面光环升起的细碎光点，贴着球壳向上收拢后淡出。 */
function specks(p, C, t, S, far) {
  cycle(t, D, 24, S.seed * 7 + 3, g => g.range(1.1, 1.9), (age, life, r) => {
    const g = r.range(0, TAU)
    if (Math.sin(g) < 0 !== far) return
    const q = age / life, rr = RG * r.range(0.9, 1.08) * (1 - 0.3 * q), rise = ease.outQuad(q) * r.range(16, 40)
    const x = Math.cos(g) * rr + Math.sin(q * TAU * r.range(0.6, 1.2) + g) * 1.5, y = Math.sin(g) * rr * SY - rise
    const a = Math.min(1, q * 6) * (1 - smooth(0.6, 1, q))
    p.dot(x, y, r.chance(0.25) ? C[7] : r.chance(0.5) ? C[6] : C[5], a)
    if (r.chance(0.35)) p.dot(x, y + 1, C[4], a * 0.7)
    p.glow(x, y, 3, C[5], 0.3 * a)
  })
}

/** 两颗绕球飞行的星点：轨道一正一反、倾角不同，各拖一条渐隐的尾迹，转到球后时变暗。 */
function orbiters(p, C, S, far) {
  ORBITS.forEach((orbit, k) => {
    const head = rand(S.seed, k, 5) * TAU + orbit.turn * S.ph * TAU
    const at = th => {
      const x = Math.cos(th) * RO, z = Math.sin(th) * RO
      return [x * Math.cos(orbit.tilt), CY + x * Math.sin(orbit.tilt) + z * SY, z]
    }
    for (let i = 14; i >= 1; i--) {
      const [x, y, z] = at(head - orbit.turn * i * 0.045)
      if (z < 0 === far) p.dot(x, y, i < 5 ? C[6] : i < 10 ? C[5] : C[4], (1 - i / 15) * (far ? 0.6 : 1))
    }
    const [x, y, z] = at(head)
    if (z < 0 === far) sparkle(p, x, y, far ? 1 : 2 + 0.6 * Math.sin(S.ph * TAU * 6 + k * 2), C[7], C[6], far ? 0.25 : 0.5)
  })
}

export function drawBack(p, t, o) {
  const C = fit(o.palette, 8), S = scene(t, o), rx = RG * 1.6, ry = rx * SY * 1.15
  // 护盾映在地面上的一片柔光
  p.shade(-rx, -ry, rx, ry, (x, y, out) => {
    const d = Math.hypot(x / rx, y / ry)
    if (d >= 1) return
    out.l = C[4]; out.k = 0.34 * (1 - d) * (1 - d) * S.pulse
  })
  orbiters(p, C, S, true)
  shell(p, C, S, true)
  groundRing(p, C, S, true)
  specks(p, C, t, S, true)
}

export function draw(p, t, o) {
  const C = fit(o.palette, 8), S = scene(t, o)
  shell(p, C, S, false)
  // 左上角的弧形高光，让球体读得出是光滑的曲面
  p.arc(0, CY, R - 5, u => 2.4 * Math.sin(u * Math.PI), -2.75, -2.05, u => (u > 0.25 && u < 0.75 ? C[7] : C[6]))
  p.px(Math.cos(-1.86) * (R - 6), CY + Math.sin(-1.86) * (R - 6), C[7])
  groundRing(p, C, S, false)
  specks(p, C, t, S, false)
  orbiters(p, C, S, false)
  // 受击点：一记十字闪光，几粒火花向外弹开
  for (const h of S.hits) {
    if (h.age < 0.32) {
      const k = 1 - h.age / 0.32
      sparkle(p, h.sx, h.sy, 1 + 3.4 * k, C[7], C[6], 0.6 * k)
      p.glow(h.sx, h.sy, 16, C[5], 0.5 * k)
    }
    if (h.age < 0.55) burst(6, S.seed * 13 + h.j, (r, i) => {
      const ang = r.range(0, TAU), sp = r.range(34, 78), vx = Math.cos(ang) * sp + h.x * 30, vy = Math.sin(ang) * sp + h.y * 30 - 12
      const [x1, y1] = fly(h.sx, h.sy, vx, vy, h.age, 150, 3.5), [x0, y0] = fly(h.sx, h.sy, vx, vy, Math.max(0, h.age - 0.035), 150, 3.5)
      p.line(x0, y0, x1, y1, i % 3 ? C[6] : C[7], 1 - h.age / 0.55)
    })
  }
}
