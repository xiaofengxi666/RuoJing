import { clamp, glow, outCubic, ramp, random, rgba, streak, type Effect2DModule } from '../effects-2d.ts'

const duration = 1.6, impact = 1, turn = Math.PI * 2
const tideWarning: Effect2DModule = {
  meta: { size: [256, 192], origin: [128, 118], duration, loop: false, fps: 30,
    palette: ['#391035', '#861540', '#d0294b', '#ff5536', '#ff9137', '#ffda74', '#fffcea'] },
  draw(ctx, t, { palette, seed }) {
    if (t >= duration) return
    const c = ramp(palette), r = random(seed), wind = clamp(t / impact)
    const q = clamp((t - impact) / (duration - impact)), alpha = 1 - q
    const beat = .5 - .5 * Math.cos(wind * wind * turn * 3), finish = outCubic(q)
    ctx.save(); ctx.scale(1, .46)
    const fill = ctx.createRadialGradient(0, 0, 0, 0, 0, 94)
    fill.addColorStop(0, rgba(c[1], .08 * alpha)); fill.addColorStop(.78, rgba(c[2], .21 * alpha))
    fill.addColorStop(1, rgba(c[3], (.55 + beat * .28) * alpha))
    ctx.fillStyle = fill
    ctx.beginPath(); ctx.arc(0, 0, 94, 0, turn); ctx.fill()
    ctx.lineWidth = 3; ctx.strokeStyle = rgba(c[4], .96 * alpha)
    ctx.stroke()
    // 固定外圈表示危险边界，内圈随时间逼近，压到圆心时正好结算。
    ctx.strokeStyle = rgba(c[5], .95 * alpha)
    ctx.lineWidth = 3 + 4 * beat
    ctx.beginPath(); ctx.arc(0, 0, t < impact ? 87 * (1 - wind) : 118 * finish, 0, turn); ctx.stroke()
    for (let i = 0; i < 48; i++) {
      const a = turn * i / 48
      ctx.save(); ctx.rotate(a)
      ctx.strokeStyle = rgba(c[wind * 48 >= i ? 6 : 3], alpha * .9)
      ctx.lineWidth = i % 4 ? 2 : 4
      ctx.beginPath(); ctx.moveTo(99, 0); ctx.lineTo(i % 4 ? 104 : 111, 0); ctx.stroke()
      if (i % 8 === 0) {
        ctx.translate(70 - 9 * beat, 0)
        ctx.beginPath(); ctx.moveTo(8, -12); ctx.lineTo(-5, 0); ctx.lineTo(8, 12); ctx.stroke()
      }
      ctx.restore()
    }
    ctx.restore()
    if (t < impact) {
      const y = -54 - beat * 4
      glow(ctx, 0, y, 48, c[4], c[3], .61 + .35 * beat)
      ctx.lineWidth = 3; ctx.lineJoin = 'round'; ctx.strokeStyle = rgba(c[5], .95)
      ctx.fillStyle = rgba(c[0], .89)
      ctx.beginPath(); ctx.moveTo(0, y - 33); ctx.lineTo(26, y); ctx.lineTo(0, y + 33); ctx.lineTo(-26, y); ctx.closePath(); ctx.fill(); ctx.stroke()
      ctx.fillStyle = rgba(c[6], 1)
      ctx.beginPath(); ctx.moveTo(-4, y - 16); ctx.lineTo(4, y - 16); ctx.lineTo(2.5, y + 4); ctx.lineTo(-2.5, y + 4); ctx.fill()
      ctx.beginPath(); ctx.arc(0, y + 12, 3.7, 0, turn); ctx.fill()
    } else {
      ctx.globalCompositeOperation = 'lighter'
      glow(ctx, 0, -12, 74, c[6], c[3], (1 - q) ** 3)
    }
    for (let i = 0; i < 42; i++) {
      const a = r.range(0, turn), size = r.range(1, 3), phase = (r.next() + t) % 1
      const radius = 84 + r.range(-5, 5) + finish * 23
      const x = Math.cos(a) * radius, y = Math.sin(a) * radius * .46
      if (t < impact) {
        streak(ctx, x, y - phase * 15, x, y - phase * 26, size, c[5], Math.sin(phase * Math.PI) * .88)
      } else {
        const h = (1 - q) * r.range(18, 70)
        streak(ctx, x, y - h * finish * .58, x, y - h * finish, size * 1.7, c[5], alpha)
      }
    }
  },
}
export default tideWarning
