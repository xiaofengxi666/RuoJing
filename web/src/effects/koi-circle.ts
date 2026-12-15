import { glow, ramp, random, rgba, type Effect2DModule, type RGB } from '../effects-2d.ts'

const turn = Math.PI * 2, duration = 4
type Point = [number, number]

// 参数 u 沿鱼脊从鼻尖走向尾柄，v 是横向距离。斑纹、鱼鳞和鳍都随同一条脊线游动。
function koi(ctx: CanvasRenderingContext2D, c: RGB[], phase: number, warm: boolean) {
  const base = phase + (warm ? 0 : Math.PI), beat = phase * 5 + (warm ? 0 : 2)
  const spine = (u: number, v = 0): Point => {
    const a = base - 1.5 * u
    const r = 52 + 3 * Math.sin(phase * 2 - u * 2) + 6 * u ** 2 * Math.sin(beat - u * 5) + v
    return [r * Math.cos(a), r * Math.sin(a)]
  }
  const width = (u: number) => 19.5 * Math.max(0, Math.sin(Math.PI * u)) ** .52 * (1.05 - .86 * u) + u * 2
  const scale = warm ? c[3] : c[1], fin = warm ? c[4] : c[2]
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  // 双叶长尾和胸鳍：外缘滞后于根部，鳍条在透明薄膜下可见。
  for (const side of [-1, 1]) {
    for (const tail of [true, false]) {
      const u = tail ? .89 : .27, v = tail ? 0 : 9
      const flare = (tail ? 15 : 24) + 4 * Math.sin(beat + side)
      const a = spine(u, side * v), b = spine(u + .17, side * flare)
      const tip = spine(u + (tail ? .55 : .29), side * (flare + 4))
      const edge = spine(u + (tail ? .3 : .15), side * (tail ? 1 : v))
      const wash = ctx.createLinearGradient(...a, ...tip)
      wash.addColorStop(0, rgba(fin, .9)); wash.addColorStop(.66, rgba(fin, .58)); wash.addColorStop(1, rgba(c[6], .72))
      ctx.beginPath(); ctx.moveTo(...a); ctx.quadraticCurveTo(...b, ...tip)
      ctx.quadraticCurveTo(...edge, ...spine(u + .12, side * v)); ctx.closePath()
      ctx.fillStyle = wash; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = rgba(c[5], .8); ctx.stroke()
      ctx.strokeStyle = rgba(c[6], .55); ctx.lineWidth = .65
      ctx.beginPath(); ctx.moveTo(...a); ctx.quadraticCurveTo(...spine(u + .2, side * (flare + v) * .52), ...tip); ctx.stroke()
    }
  }
  ctx.beginPath()
  for (let i = 0; i <= 60; i++) {
    const u = i / 60
    ctx.lineTo(...spine(u, width(u)))
  }
  for (let i = 60; i >= 0; i--) {
    const u = i / 60
    ctx.lineTo(...spine(u, -width(u)))
  }
  ctx.closePath()
  const body = ctx.createLinearGradient(...spine(.38, -18), ...spine(.38, 18))
  body.addColorStop(0, rgba(c[2], .91)); body.addColorStop(.37, rgba(c[6], 1))
  body.addColorStop(.72, rgba(c[6], 1)); body.addColorStop(1, rgba(fin, .95))
  ctx.fillStyle = body; ctx.fill()
  ctx.lineWidth = 1.2; ctx.strokeStyle = rgba(c[6], .88); ctx.stroke()
  ctx.save(); ctx.clip()
  for (const [u, v, radius] of [[.16, 1, 7], [.40, -6, 9], [.52, 4, 7], [.59, 6, 5], [.78, -2, 5], [.96, 1, 4]]) {
    ctx.fillStyle = rgba(scale, .97)
    ctx.beginPath(); ctx.arc(...spine(u, v), radius, 0, turn); ctx.fill()
    ctx.fillStyle = rgba(fin, .85)
    ctx.beginPath(); ctx.arc(...spine(u + .027, v + 2), radius * .65, 0, turn); ctx.fill()
  }
  ctx.strokeStyle = rgba(c[6], .47); ctx.lineWidth = .8
  for (let i = 0; i < 8; i++) {
    const u = .3 + i * .065
    for (let j = -2; j <= 2; j++) {
      const v = j * 4.4 + i % 2 * 2.2
      ctx.beginPath(); ctx.moveTo(...spine(u, v - 2.2)); ctx.quadraticCurveTo(...spine(u + .055, v), ...spine(u, v + 2.2)); ctx.stroke()
    }
  }
  ctx.restore()
  for (const s of [-1, 1]) {
    ctx.beginPath(); ctx.arc(...spine(.144, s * 9), 2.1, 0, turn)
    ctx.fillStyle = rgba(c[0], 1); ctx.fill()
    ctx.lineWidth = 1; ctx.strokeStyle = rgba(c[5], 1); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(...spine(.06, s * 5))
    ctx.quadraticCurveTo(...spine(-.08, s * 11), ...spine(.065, s * 16)); ctx.stroke()
  }
}

const koiCircle: Effect2DModule = {
  meta: { size: [240, 240], origin: [120, 120], duration, loop: true, fps: 30,
    palette: ['#102741', '#195083', '#30b6bb', '#ed5340', '#ffa559', '#ffe3a1', '#ffffed'] },
  draw(ctx, t, { palette, seed }) {
    const c = ramp(palette), r = random(seed), phase = turn * t / duration
    glow(ctx, 0, 0, 102, c[1], c[2], .34)
    for (let i = 0; i < 30; i++) {
      const u = (t / duration + r.next()) % 1, a = r.range(0, turn) + phase * (i % 2 ? 1 : -1)
      const radius = r.range(8, 98), x = Math.cos(a) * radius, y = Math.sin(a) * radius
      const size = r.range(1, 3.6), alpha = Math.sin(Math.PI * u)
      ctx.lineWidth = .8; ctx.strokeStyle = rgba(c[2], alpha * .9)
      ctx.beginPath(); ctx.arc(x, y, size, 0, turn); ctx.stroke()
      ctx.strokeStyle = rgba(c[6], alpha)
      ctx.beginPath(); ctx.arc(x, y, size, -2.9, -1.6); ctx.stroke()
    }
    for (const warm of [false, true]) {
      const angle = phase + (warm ? 0 : Math.PI)
      for (let i = 0; i < 5; i++) {
        const radius = 77 + 5 * i + 5 * Math.sin(phase * 3 - i)
        ctx.strokeStyle = rgba(c[i === 0 ? 5 : 2], .66 - i * .12)
        ctx.lineWidth = i === 1 ? 2.2 : .95
        ctx.beginPath(); ctx.arc(0, 0, radius, angle - 2.86 + i * .35, angle - .18 + .4 * Math.cos(phase * 2 + i)); ctx.stroke()
      }
      koi(ctx, c, phase, warm)
    }
  },
}
export default koiCircle
