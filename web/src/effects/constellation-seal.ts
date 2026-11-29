import { clamp, glow, outCubic, ramp, random, rgba, type Effect2DModule } from '../effects-2d.ts'

const duration = 1.9, turn = Math.PI * 2
const chart: [number, number][] = [[-47, 19], [-28, -12], [-9, -6], [12, -35], [43, -22], [26, 9], [44, 34]]

function glint(ctx: CanvasRenderingContext2D, x: number, y: number, radius: number) {
  const neck = radius * .16
  ctx.beginPath()
  ctx.moveTo(x, y - radius)
  ctx.quadraticCurveTo(x + neck, y - neck, x + radius * .72, y)
  ctx.quadraticCurveTo(x + neck, y + neck, x, y + radius)
  ctx.quadraticCurveTo(x - neck, y + neck, x - radius * .72, y)
  ctx.quadraticCurveTo(x - neck, y - neck, x, y - radius)
  ctx.fill()
}

const constellationSeal: Effect2DModule = {
  meta: { size: [224, 224], origin: [112, 112], duration, loop: false, fps: 30,
    palette: ['#151632', '#303164', '#5755ae', '#7c9aeb', '#accaef', '#efc478', '#fff3cc'] },
  draw(ctx, t, { palette, seed }) {
    if (t >= duration) return
    const c = ramp(palette), rng = random(seed)
    const open = outCubic(clamp(t / .47)), release = outCubic(clamp((t - 1.12) / .73))
    const fade = 1 - clamp((t - 1.30) / .6), linked = clamp((t - .18) / .77) * (chart.length - 1)
    ctx.save()
    ctx.scale(.37 + .63 * open + .16 * release, .37 + .63 * open + .16 * release)
    ctx.rotate(-.29 + .18 * open + .14 * release)
    glow(ctx, 0, 0, 78, c[2], c[1], .46 * fade)
    ctx.globalCompositeOperation = 'lighter'
    // Two oblique orbits pass behind the engraved dial.
    for (let i = 0; i < 2; i++) {
      ctx.beginPath()
      ctx.ellipse(0, 0, 84 - i * 5, 30 + i * 7, -.44 + i * 1.38, 0, turn)
      ctx.lineWidth = i ? .8 : 1.35
      ctx.strokeStyle = rgba(c[i ? 3 : 5], .75 * fade)
      ctx.stroke()
    }
    ctx.save()
    ctx.rotate(-.54 + .53 * open + .24 * t)
    for (let i = 0; i < 48; i++) {
      const major = i % 6 === 0, radius = major ? 60 : 65
      ctx.beginPath(); ctx.moveTo(0, -radius); ctx.lineTo(0, major ? -74 : -68)
      ctx.lineWidth = major ? 1.7 : .9; ctx.strokeStyle = rgba(c[5], (major ? .92 : .63) * fade); ctx.stroke()
      if (major) {
        ctx.beginPath(); ctx.arc(0, 0, 72, -Math.PI / 2 + .044, -Math.PI / 2 + turn / 8 - .085)
        ctx.lineWidth = 1.2; ctx.stroke()
        ctx.fillStyle = rgba(c[6], fade); glint(ctx, 0, -72, 3.4)
      }
      ctx.rotate(turn / 48)
    }
    ctx.restore()

    for (let i = 0; i < 36; i++) {
      const a = rng.range(0, turn), r = Math.sqrt(rng.next()) * 62, phase = rng.range(0, turn)
      ctx.fillStyle = rgba(c[4], (.30 + .25 * Math.sin(phase + t * 4)) * fade)
      ctx.beginPath(); ctx.arc(Math.cos(a) * r, Math.sin(a) * r, rng.range(.45, 1.05), 0, turn); ctx.fill()
    }
    // The pen follows the actual polyline. Each joint lights as the pen reaches it.
    for (let i = 0; i < chart.length; i++) {
      const [x, y] = chart[i], weight = clamp(linked - i + 1)
      if (!weight) continue
      if (i < chart.length - 1) {
        const [nx, ny] = chart[i + 1], k = clamp(linked - i)
        const px = x + (nx - x) * k, py = y + (ny - y) * k
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(px, py)
        ctx.strokeStyle = rgba(c[3], .32 * fade); ctx.lineWidth = 4; ctx.stroke()
        ctx.strokeStyle = rgba(c[5], fade); ctx.lineWidth = 1.35; ctx.stroke()
        if (k > 0 && k < 1) { ctx.fillStyle = rgba(c[6], fade); glint(ctx, px, py, 7) }
      }
      const size = (i === 3 ? 10 : 5.5) * weight
      glow(ctx, x, y, size * 1.9, c[5], c[3], .65 * fade)
      ctx.fillStyle = rgba(c[6], fade); glint(ctx, x, y, size)
    }
    const echo = clamp((t - 1.02) / .66)
    if (echo > 0 && echo < 1) {
      const [x, y] = chart[3]
      ctx.beginPath(); ctx.arc(x, y, 6 + 42 * outCubic(echo), 0, turn)
      ctx.lineWidth = 2 - echo; ctx.strokeStyle = rgba(c[4], (1 - echo) ** 2); ctx.stroke()
      ctx.fillStyle = rgba(c[6], 1 - echo); glint(ctx, x, y, 5 + 15 * (1 - echo) ** 2)
    }
    ctx.restore()
  },
}
export default constellationSeal
