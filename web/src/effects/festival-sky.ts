import { clamp, glow, ramp, random, streak, type Effect2DModule, type RGB } from '../effects-2d.ts'

const duration = 2.2, turn = Math.PI * 2

// 烟花升空后，外层柳枝受阻力减速再下垂，内层的亮点先熄灭。
function bloom(ctx: CanvasRenderingContext2D, c: RGB[], seed: number, t: number, x: number, y: number, size: number, hue: number) {
  const r = random(seed), life = size > .9 ? 1.56 : 1.16
  if (t < 0) {
    if (t < -.46) return
    const height = -y * (-t / .46) ** 1.7, px = x + Math.sin(t * 11) * 3
    streak(ctx, px + 1, Math.min(8, y + height + 53), px, y + height, 2.8, c[5], 1)
    glow(ctx, px, y + height, 13, c[6], c[hue], .9)
    return
  }
  if (t > life) return
  const burst = 1 - clamp(t / .27)
  glow(ctx, x, y, 72 * size, c[6], c[hue], burst * .81)
  for (let i = 0; i < 68; i++) {
    const angle = i * 2.39996 + r.range(-.044, .044), outer = i % 4 !== 1
    const born = r.range(0, .055), progress = (t - born) / (life * r.range(.74, 1))
    const radius = size * (outer ? r.range(74, 97) : r.range(26, 45))
    const dx = Math.cos(angle) * radius, dy = Math.sin(angle) * radius, gravity = r.range(31, 65) * size
    const flicker = r.range(0, turn), width = r.range(1.1, 2.6) * size
    if (progress < 0 || progress >= 1) continue
    const fade = clamp((1 - progress) * 2.1), spark = .68 + .32 * Math.sin(flicker + t * 26)
    const color = c[outer ? hue : 5]
    let prevX = x, prevY = y
    for (let j = 4; j >= 0; j--) {
      const u = Math.max(0, progress - j * .045), spread = 1 - Math.exp(-4.6 * u)
      const px = x + dx * spread, py = y + dy * spread + gravity * u * u
      if (j < 4) streak(ctx, prevX, prevY, px, py, width * (1 - j * .17), color, fade * (.92 - j * .23))
      prevX = px; prevY = py
    }
    glow(ctx, prevX, prevY, 6.5 * size, c[6], color, fade * spark)
    if (spark > .79) streak(ctx, prevX - 2.6 * size, prevY, prevX, prevY, 1.5 * size, c[6], fade)
  }
}

const festivalSky: Effect2DModule = {
  meta: { size: [320, 280], origin: [160, 254], duration, loop: false, fps: 30,
    palette: ['#20183d', '#52307a', '#b47fff', '#27d5f9', '#ff5d7b', '#ffcf63', '#fffee6'] },
  draw(ctx, t, { palette, seed }) {
    if (t >= duration) return
    const c = ramp(palette)
    ctx.globalCompositeOperation = 'lighter'
    bloom(ctx, c, seed + 1, t - .39, -81, -92, .69, 3)
    bloom(ctx, c, seed, t - .64, 3, -142, 1, 4)
    bloom(ctx, c, seed + 2, t - .97, 87, -95, .64, 2)
  },
}
export default festivalSky
