import { clamp, glow, ramp, random, rgba, streak, type Effect2DModule } from '../effects-2d.ts'

const duration = 2.4, turn = Math.PI * 2

// 雨滴和波纹同源。将每层雨点的一生均分到整数个周期，跨越循环缝时水花继续落下。
const rainPool: Effect2DModule = {
  meta: { size: [320, 240], origin: [160, 180], duration, loop: true, fps: 30,
    palette: ['#0a1e40', '#174379', '#336995', '#639ec9', '#8dd9ed', '#bbf2f6', '#f5ffff'] },
  draw(ctx, t, { palette, seed }) {
    const c = ramp(palette), r = random(seed), phase = t / duration
    ctx.lineCap = 'round'
    for (let depth = 0; depth < 3; depth++) {
      const scale = .53 + depth * .31, count = [41, 24, 14][depth]
      for (let i = 0; i < count; i++) {
        const u = (phase * (depth + 2) + (i + r.next()) / count) % 1
        const x = r.range(-122, 93), y = r.range(-34, -8) + depth * 26
        const height = 160 + y + r.range(-5, 9), drift = r.range(22, 43)
        const size = r.range(12, 26) * scale, hit = r.range(.34, .52)
        if (u < hit) {
          const q = u / hit, f = q * (.6 + .4 * q), px = x + drift * (1 - f), py = y - height * (1 - f)
          const len = (.75 + f) * scale * .08
          streak(ctx, px + drift * len, py - height * len, px, py, 1.34 * scale, c[4 + depth], .84 * scale * clamp(q * 6))
          continue
        }
        const k = (u - hit) / (1 - hit), alpha = (1 - k) ** 1.6
        const radius = size * Math.sqrt(k)
        ctx.lineWidth = scale * 1.1
        ctx.strokeStyle = rgba(c[3 + depth], alpha * .75)
        ctx.beginPath(); ctx.ellipse(x, y, radius, radius * .29, 0, 0, turn); ctx.stroke()
        ctx.strokeStyle = rgba(c[6], alpha)
        ctx.beginPath(); ctx.ellipse(x, y, radius * .84, radius * .22, 0, .93, 2.32); ctx.stroke()
        if (k >= .46 || depth === 0) continue
        const splash = k / .46
        glow(ctx, x, y, 12 * scale, c[5], c[3], .54 * (1 - splash))
        for (const side of [-1, 1]) {
          const px = x + side * splash * 9 * scale
          const py = y - 4 * (7 + side * 2) * scale * splash * (1 - splash)
          streak(ctx, px - side * 1.5, py + 3 * (1 - 2 * splash), px, py, 1.8 * scale, c[6], (1 - splash) * .9)
        }
      }
    }
  },
}
export default rainPool
