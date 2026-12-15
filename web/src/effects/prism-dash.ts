import { clamp, glow, outCubic, ramp, random, rgba, streak, type Effect2DModule } from '../effects-2d.ts'

const duration = .7, turn = Math.PI * 2
const prismDash: Effect2DModule = {
  // 锚点为冲刺终点。各层风压依次留在经过的位置，末端的光束先到，碎片滞后。
  meta: { size: [304, 152], origin: [238, 76], duration, loop: false, fps: 30,
    palette: ['#1f144a', '#4b298c', '#744bee', '#5380ff', '#3ce4f6', '#bbffeb', '#ffffff'] },
  draw(ctx, t, { palette, seed }) {
    if (t >= duration) return
    const c = ramp(palette), r = random(seed), speed = clamp(t / .26), head = -186 * (1 - speed ** .85)
    const tail = -194 * (1 - clamp((t - .16) / .44) ** 1.8)
    const flash = 1 - clamp((t - .21) / .3)
    ctx.globalCompositeOperation = 'lighter'
    for (let k = 0; k < 3; k++) {
      const u = (t - k * .089) / .45
      if (u < 0 || u >= 1) continue
      const alpha = (1 - u) ** 1.35, radius = 17 + outCubic(u) * (38 + k * 4)
      const x = -179 + k * 66 - 13 * u
      ctx.save(); ctx.translate(x, 0); ctx.transform(.29, 0, -.22, 1, 0, 0)
      for (let i = 0; i < 5; i++) {
        const a = turn * (i / 5 + u * .47)
        ctx.strokeStyle = rgba(c[3], alpha * .38); ctx.lineWidth = 11 * (1 - u)
        ctx.beginPath(); ctx.arc(0, 0, radius, a, a + 1); ctx.stroke()
        ctx.strokeStyle = rgba(c[5], alpha); ctx.lineWidth = 2.4 * alpha + .48
        ctx.beginPath(); ctx.arc(0, 0, radius, a + .08, a + .94); ctx.stroke()
      }
      ctx.restore()
    }
    for (let i = 0; i < 16; i++) {
      const side = i % 2 ? 1 : -1
      const y = r.range(4, 44) * side, x = head + r.range(-24, 12), w = r.range(1, 4.5)
      streak(ctx, tail + r.range(-4, 12), y * 1.18, x, y * .46, w, c[i % 3 === 0 ? 5 : 2], flash * .84)
    }
    if (flash > 0) {
      const wash = ctx.createLinearGradient(tail, 0, head + 17, 0)
      wash.addColorStop(0, rgba(c[2], .02)); wash.addColorStop(.54, rgba(c[3], .59 * flash))
      wash.addColorStop(1, rgba(c[5], flash))
      for (const s of [-1, 1]) {
        ctx.fillStyle = wash
        ctx.beginPath(); ctx.moveTo(tail, 0); ctx.lineTo(head - 28, s * 16)
        ctx.lineTo(head - 37, s * 36); ctx.lineTo(head + 20, 0); ctx.closePath(); ctx.fill()
        ctx.strokeStyle = rgba(c[4], flash); ctx.lineWidth = 2
        ctx.beginPath(); ctx.moveTo(head - 36, s * 29); ctx.lineTo(head + 9, 0); ctx.stroke()
      }
      streak(ctx, tail, 0, head + 18, 0, 7, c[6], flash)
      glow(ctx, head, 0, 44, c[5], c[3], flash * .9)
    }
    for (let i = 0; i < 34; i++) {
      const born = r.range(0, .26), q = clamp((t - born) / .44)
      const a = r.range(0, turn), size = r.range(1, 4), spread = r.range(14, 59)
      const x = -186 * (1 - (born / .26) ** .85) - 29 * q + Math.cos(a) * 13
      const y = Math.sin(a) * spread * outCubic(q)
      if (q <= 0 || q >= 1) continue
      ctx.save(); ctx.translate(x, y); ctx.rotate(a + q * 3)
      ctx.fillStyle = rgba(c[i % 3 + 3], 1 - q ** 2)
      ctx.beginPath(); ctx.moveTo(0, -size); ctx.lineTo(size * .6, 0); ctx.lineTo(0, size * 2)
      ctx.lineTo(-size * .6, 0); ctx.closePath(); ctx.fill(); ctx.restore()
    }
  },
}
export default prismDash
