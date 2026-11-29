import { clamp, ramp, random, rgba, type Effect2DModule, type RGB } from '../effects-2d.ts'

const duration = 3.2, turn = Math.PI * 2
type Point = [number, number]

function current(u: number, angle: number, radius: number): Point {
  const a = angle + u * turn * 1.22, spread = radius * (.82 + .18 * Math.sin(u * Math.PI))
  return [-32 + 64 * u + Math.sin(a) * spread, 64 - 131 * u + Math.cos(a) * 13]
}

// Sample both edges so the ribbon narrows to a brush tip at each end.
function breeze(ctx: CanvasRenderingContext2D, c: RGB[], angle: number, radius: number, width: number) {
  const left: Point[] = [], right: Point[] = []
  for (let i = 0; i <= 48; i++) {
    const u = i / 48, [x, y] = current(u, angle, radius), [nx, ny] = current(u + .002, angle, radius)
    const weight = width * Math.sin(Math.PI * u) ** .8 * (.36 + .64 * (.5 + .5 * Math.cos(angle + u * turn)))
    const scale = weight / Math.hypot(nx - x, ny - y), dx = (y - ny) * scale, dy = (nx - x) * scale
    left.push([x + dx, y + dy]); right.push([x - dx, y - dy])
  }
  const wash = ctx.createLinearGradient(-30, 65, 30, -70)
  wash.addColorStop(0, rgba(c[2], .05)); wash.addColorStop(.24, rgba(c[3], .62))
  wash.addColorStop(.55, rgba(c[5], .82)); wash.addColorStop(.78, rgba(c[3], .56)); wash.addColorStop(1, rgba(c[4], .03))
  ctx.fillStyle = wash; ctx.beginPath(); ctx.moveTo(...left[0])
  for (const p of left) ctx.lineTo(...p)
  for (let i = right.length - 1; i >= 0; i--) ctx.lineTo(...right[i])
  ctx.closePath(); ctx.fill()
  ctx.strokeStyle = rgba(c[5], .58); ctx.lineWidth = .85
  ctx.beginPath(); ctx.moveTo(...left[3])
  for (const p of left.slice(4, 45)) ctx.lineTo(...p)
  ctx.stroke()
}

function leaf(ctx: CanvasRenderingContext2D, c: RGB[], length: number, roll: number, gold: boolean, alpha: number) {
  ctx.scale(length, length * (.27 + .73 * Math.abs(Math.cos(roll))))
  ctx.beginPath(); ctx.moveTo(-1, .04)
  ctx.bezierCurveTo(-.46, -.75, .15, -.67, 1.13, -.18)
  ctx.bezierCurveTo(.52, -.02, -.04, .77, -1, .04); ctx.closePath()
  const wash = ctx.createLinearGradient(-.5, .45, .15, -.5)
  wash.addColorStop(0, rgba(c[gold ? 4 : 1], alpha)); wash.addColorStop(.48, rgba(c[gold ? 5 : 3], alpha))
  wash.addColorStop(1, rgba(c[gold ? 6 : 4], alpha)); ctx.fillStyle = wash; ctx.fill()
  ctx.strokeStyle = rgba(c[6], .82 * alpha); ctx.lineWidth = .073
  ctx.beginPath(); ctx.moveTo(-1.13, .13); ctx.quadraticCurveTo(-.09, -.19, .94, -.15)
  ctx.moveTo(-.25, -.04); ctx.lineTo(.10, -.40); ctx.moveTo(.05, -.095); ctx.lineTo(.46, .13); ctx.stroke()
}

const leafCurrent: Effect2DModule = {
  meta: { size: [224, 208], origin: [112, 104], duration, loop: true, fps: 30,
    palette: ['#123731', '#24604f', '#30957d', '#60c9a1', '#d4df85', '#bef4de', '#fff7c6'] },
  draw(ctx, t, { palette, seed }) {
    const c = ramp(palette), rng = random(seed), phase = t / duration, angle = phase * turn + rng.range(0, turn)
    ctx.save()
    breeze(ctx, c, angle + 2.55, 65, 2.8)
    breeze(ctx, c, angle, 60, 5.4)
    for (let i = 0; i < 32; i++) {
      const u = (phase + rng.next()) % 1, a = angle + rng.range(-.65, .65) + (i % 2 ? 0 : 2.55)
      const [x, y] = current(u, a, rng.range(43, 70)), size = rng.range(.7, 2)
      ctx.fillStyle = rgba(c[i % 3 ? 5 : 4], Math.sin(Math.PI * u) * .88)
      ctx.beginPath(); ctx.moveTo(x, y - size); ctx.lineTo(x + size * .65, y); ctx.lineTo(x, y + size)
      ctx.lineTo(x - size * .65, y); ctx.closePath(); ctx.fill()
    }
    for (let i = 0; i < 11; i++) {
      const u = (phase + (i + rng.range(.05, .68)) / 11) % 1, a = angle + (i % 2 ? 0 : 2.55) + rng.range(-.36, .36)
      const radius = rng.range(45, 65), [x, y] = current(u, a, radius), [nx, ny] = current(u + .008, a, radius)
      const length = rng.range(6.4, 12.4) * (i % 3 === 0 ? 1.3 : .85)
      ctx.save(); ctx.translate(x, y); ctx.rotate(Math.atan2(ny - y, nx - x) + .38 * Math.sin(a + u * turn))
      leaf(ctx, c, length, a + 2 * turn * u, i % 4 === 1, clamp(Math.sin(Math.PI * u) * 2.8))
      ctx.restore()
    }
    ctx.restore()
  },
}
export default leafCurrent
