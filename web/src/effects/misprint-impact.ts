import { clamp, outCubic, random, ramp, rgba, type Effect2DModule } from '../effects-2d.ts'

const duration = .9, contact = .19
const hold = 2 / 30
type Point = [number, number]
// Asymmetric silhouette of the three ink plates. The long points lead the impact.
const burst: Point[] = [[-84, 6], [-33, -8], [-48, -29], [-20, -19], [-27, -58], [-5, -26],
  [12, -42], [8, -20], [73, -47], [36, -13], [88, -13], [39, 3], [64, 19], [22, 12],
  [30, 42], [5, 21], [-13, 48], [-13, 20], [-56, 36], [-36, 16]]
const bolt: Point[] = [[-64, 15], [-16, -10], [-20, -1], [40, -24], [14, -3], [46, -9], [-13, 19], [-6, 6]]

function polygon(ctx: CanvasRenderingContext2D, points: Point[]) {
  ctx.beginPath(); ctx.moveTo(...points[0])
  for (const [x, y] of points.slice(1)) ctx.lineTo(x, y)
  ctx.closePath()
}

const misprintImpact: Effect2DModule = {
  meta: { size: [256, 176], origin: [123, 88], duration, loop: false, fps: 30,
    palette: ['#151324', '#332640', '#f44872', '#29d4d2', '#ffc94c', '#ffed94', '#fff8db'] },
  draw(ctx, t, { palette, seed }) {
    if (t >= duration) return
    const c = ramp(palette), rng = random(seed)
    if (t < contact) {
      const k = clamp(t / contact)
      for (let i = 0; i < 5; i++) {
        const y = rng.range(-14, 14), x = -105 + k * (77 + i * 3)
        ctx.fillStyle = rgba(c[i % 2 ? 2 : 3], .58 + .42 * k)
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + 22 + 9 * k, y - 3); ctx.lineTo(x + 5, y + 2); ctx.fill()
      }
      return
    }
    const age = Math.max(0, t - contact - hold)
    // Hold the silhouette for two frames, then let the plates slip past each other.
    const slip = outCubic(clamp(age / .37)), fade = 1 - clamp((age - .16) / .37)
    if (fade > 0) {
      ctx.save(); ctx.rotate(-.08); ctx.scale(.86 + .22 * slip, .94 - .20 * slip)
      const offset = 4.5 + 7 * slip
      for (const [dx, dy, color] of [[-offset, 3, 2], [offset, -3, 3], [0, 0, 0]]) {
        ctx.save(); ctx.translate(dx, dy); polygon(ctx, burst); ctx.fillStyle = rgba(c[color], fade); ctx.fill(); ctx.restore()
      }
      ctx.save()
      polygon(ctx, burst); ctx.clip()
      ctx.rotate(-.28)
      ctx.fillStyle = rgba(c[3], fade * .86)
      ctx.beginPath()
      for (let x = -70; x < 76; x += 5) for (let y = -55; y < 57; y += 5) {
        const r = .35 + 1.6 * clamp((x + y + 62) / 130)
        ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, Math.PI * 2)
      }
      ctx.fill(); ctx.restore()
      polygon(ctx, bolt); ctx.lineWidth = 4.6; ctx.lineJoin = 'miter'; ctx.strokeStyle = rgba(c[0], fade); ctx.stroke()
      ctx.fillStyle = rgba(c[5], fade); ctx.fill()
      ctx.restore()
    }
    for (let i = 0; i < 21; i++) {
      const a = i * Math.PI * 2 / 21 + rng.range(-.11, .11), life = rng.range(.28, .64)
      const k = clamp(age / life), reach = rng.range(74, 111), base = rng.range(23, 40)
      const d = base + (reach - base) * outCubic(k), length = rng.range(6, 22) * (1 - k)
      if (k >= 1) continue
      ctx.save(); ctx.translate(Math.cos(a) * d, Math.sin(a) * d * .66); ctx.rotate(a)
      ctx.beginPath(); ctx.moveTo(-length, -1); ctx.lineTo(0, -2.1); ctx.lineTo(4, 0); ctx.lineTo(-length * .57, 1.4); ctx.closePath()
      ctx.fillStyle = rgba(c[[2, 3, 4, 6][i % 4]], 1 - k * k); ctx.fill(); ctx.restore()
    }
  },
}
export default misprintImpact
