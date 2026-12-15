// 灯港的三款像素动画。只使用本地 pixelfx 的绘制接口，图案、运动和色阶均为原创。
import { TAU, clamp, fit, rng, sparkle } from '../vendor/pixelfx/src/core/index.js'

// 玻璃风铃的背光、远侧高光和花纹都在罩内。纸签各行依次滞后，末端摆幅最大。
const bell = [
  '........11111........',
  '.......1555511.......',
  '.....11244443211.....',
  '....1233555443221....',
  '...125664444443321...',
  '..12565433333333221..',
  '..15654222222223321..',
  '.1255422222222223321.',
  '.1564322222222222331.',
  '.1543222222222222331.',
  '.1443222222222222341.',
  '.1432222222222222331.',
  '.1332222222222222231.',
  '.1322222222222222231.',
  '122333222222222333221',
  '134554433333334455431',
  '.1156665555555555411.',
  '...111144444441111...',
  '.......1111111.......',
]

export const windChime = {
  meta: { size: [88, 104], origin: [44, 88], duration: 3.2, loop: true, fps: 30,
    options: { palette: ['#101637', '#30346f', '#355f94', '#37a1be', '#7ae6e3', '#ffbd67', '#fffbd7'], seed: 4 } },
  draw(p, t, { palette, seed }) {
    const c = fit(palette, 7), phase = TAU * t / this.meta.duration, r = rng(seed, 21)
    const swing = Math.sin(phase * 2), x = Math.round(swing * 3), y = -62 + Math.round(2 * Math.sin(phase))
    const pulse = Math.abs(swing) ** 8
    for (let j = 0; j < 2; j++) {
      const u = (2 * t / this.meta.duration + j * .5) % 1
      const radius = 11 + 22 * u, alpha = Math.sin(Math.PI * u)
      for (let i = 0; i < 162; i++) {
        const a = i / 162 * TAU
        if (Math.cos(5 * a + phase) < -.56) continue
        p.dot(Math.cos(a) * radius, Math.sin(a) * radius * .23, c[i % 13 < 3 ? 6 : 4], alpha * .85)
      }
    }
    for (let i = 0; i < 15; i++) {
      const u = (t / this.meta.duration + r.next()) % 1
      const px = Math.sin(phase + r.range(0, TAU)) * 4 + r.range(-27, 27), py = -77 * u
      const a = Math.sin(u * Math.PI)
      p.dot(px, py, c[i % 3 ? 4 : 5], a)
      if (a > .92 && i % 4 === 1) sparkle(p, px, py, 2, c[6], c[4], .25)
    }
    const clapper = x - Math.round(5 * Math.sin(2 * phase - .7))
    p.glow(x, y + 6, 31, c[4], .27 + .3 * pulse)
    p.ring(x, y - 19, 3.4, 1.5, c[5])
    p.sprite(bell, { 1: c[1], 2: c[2], 3: c[3], 4: c[4], 5: c[5], 6: c[6] }, x - 21, y - 16, { scale: 2 })
    // 鱼纹与日光沿球面游过。
    const fish = Math.round(9 * Math.sin(phase)), side = Math.cos(phase) > 0 ? 1 : -1
    p.ellipse(x + fish, y + 6, 5, 3, c[5])
    p.tri(x + fish - side * 3, y + 6, x + fish - side * 9, y + 2, x + fish - side * 9, y + 9, c[5])
    p.px(x + fish + side * 2, y + 5, c[0])
    p.glow(x + fish, y + 6, 10, c[5], .36)
    p.line(x, y + 17, clapper, y + 28, c[5])
    for (let i = 0; i <= 20; i++) {
      const u = i / 20, sx = Math.round(clapper + u * 10 * Math.sin(2 * phase - 1.2 - u)), sy = y + 27 + i
      p.rect(sx - 4, sy, 9, 1, c[1])
      p.rect(sx - 3, sy, 7, 1, c[i === 2 || i >= 18 ? 5 : 4])
      if (i > 4 && i < 15 && i !== 9) p.rect(sx - 1, sy, 2, 1, c[2])
    }
    p.circle(clapper, y + 23, 3, c[1]); p.circle(clapper, y + 22, 2, c[5])
    if (pulse > .04) sparkle(p, x + 14, y - 6, 1 + 4 * pulse, c[6], c[5], pulse * .56)
  },
}

const heart = [
  '..111...111..',
  '.15551.14441.',
  '1566551444441',
  '1565444444341',
  '1544444444331',
  '1444444443331',
  '.13444443331.',
  '..134443331..',
  '...1333331...',
  '....12321....',
  '.....121.....',
  '......1......',
]

export const heartMend = {
  meta: { size: [96, 96], origin: [48, 74], duration: 1.2, loop: false, fps: 30,
    options: { palette: ['#21142d', '#562043', '#962756', '#df3563', '#ff6381', '#ffb992', '#fff5cb'], seed: 4 } },
  draw(p, t, { palette, seed }) {
    if (t >= this.meta.duration) return
    const c = fit(palette, 7), r = rng(seed, 8), enter = clamp(t / .33), exit = clamp((t - .72) / .48)
    const pal = { 1: c[1], 2: c[2], 3: c[3], 4: c[4], 5: c[5], 6: c[6] }
    const y = -4 - 18 * (1 - (1 - enter) ** 2) - 20 * exit
    for (let i = 0; i < 20; i++) {
      const age = (t - r.range(.28, .52)) / r.range(.42, .68)
      const a = r.range(0, TAU), radius = r.range(21, 40)
      if (age < 0 || age >= 1) continue
      const x = Math.cos(a) * radius * Math.sqrt(age), py = -22 + Math.sin(a) * 22 * Math.sqrt(age) - age * 11
      const alpha = 1 - age ** 2, arm = age < .58 ? 2 : 1
      p.line(x - arm, py, x + arm, py, c[5], alpha)
      p.line(x, py - arm, x, py + arm, c[6], alpha)
      p.glow(x, py, 6, c[4], alpha * .44)
    }
    if (t < .33) {
      for (const sign of [-1, 1]) {
        const x = sign * 24 * (1 - enter ** 2), py = y - 9 * Math.sin(Math.PI * enter)
        p.glow(x, py, 14, c[4], .48)
        p.sprite(heart, pal, Math.round(x - 6), Math.round(py - 6))
      }
    } else {
      const scale = t < .43 ? 3 : 2
      const alpha = clamp((1 - exit) * 1.6)
      p.glow(0, y, 31, c[4], .64 * alpha)
      p.sprite(heart, pal, -Math.floor(6.5 * scale), Math.round(y - 6 * scale), { scale, a: alpha })
      const glint = Math.sin(Math.PI * clamp((t - .42) / .48))
      if (glint > .1) sparkle(p, 10, y - 8, glint * 5, c[6], c[5], .5)
    }
  },
}

// 蹬地处的水冠裂成数瓣，每滴水都按自己的抛物线回到水面，再激起小波纹。
export const tideStep = {
  meta: { size: [112, 72], origin: [52, 54], duration: .8, loop: false, fps: 30,
    options: { palette: ['#0a2347', '#175693', '#197cc2', '#20b2e0', '#54ddf1', '#a2f9ff', '#fcffff'], seed: 4 } },
  draw(p, t, { palette, seed }) {
    if (t >= this.meta.duration) return
    const c = fit(palette, 7), r = rng(seed, 17), q = t / this.meta.duration
    const spread = 1 - (1 - q) ** 3, alpha = 1 - q ** 2
    for (let i = 0; i < 260; i++) {
      const a = TAU * i / 260, wave = Math.cos(a * 7 - 13 * t)
      if (wave < -.28) continue
      const radius = 5 + spread * 41 + wave
      const x = Math.cos(a) * radius + 3 * spread
      p.dot(x, Math.sin(a) * radius * .24, c[wave > .78 ? 6 : 4], alpha)
      p.dot(x * .75, Math.sin(a) * radius * .18 - 1, c[3], alpha * .7)
    }
    for (let i = 0; i < 13; i++) {
      const u = clamp(t / r.range(.26, .43))
      const sign = i % 2 ? 1 : -1, reach = sign * r.range(10, 40), height = r.range(8, 31)
      const f = Math.sin(Math.PI * Math.sqrt(u)), x = reach * (.18 + .82 * u), y = -height * f
      if (u >= 1) continue
      const base = x * .74, w = (1 - u) * 6
      p.tri(base - w, 1, base + w, 1, x, y, c[3])
      p.line(base + sign * w, 0, x, y, c[5])
      p.circle(x, y, 1 + w * .44, c[4]); p.ellipse(x, y - 1, 1 + w * .42, 1, c[6])
    }
    for (let i = 0; i < 24; i++) {
      const u = (t - r.range(0, .12)) / r.range(.27, .52), reach = r.range(-40, 45)
      const height = r.range(8, 44), endY = r.range(-5, 6)
      if (u < 0 || u >= 1.3) continue
      if (u < 1) {
        const x = u * reach, y = -4 * height * u * (1 - u) + u * endY
        p.line(x, y, x, y + (u < .5 ? 2 : -2), c[3])
        p.dot(x, y, c[6])
      } else p.ellipse(reach, endY, 2 + (u - 1) * 10, 1, c[5], (1.3 - u) * 3)
    }
  },
}
