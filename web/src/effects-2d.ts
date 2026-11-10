// 若境自制 2D 特效的运行时：直接用 Canvas 2D 绘制，保留抗锯齿、渐变与叠加发光，不做像素化。
// 与 pixelfx 播放器同形（t / update / draw(ctx, x, y)），预览、导出精灵图与保存项目共用一套流程。

export type Effect2DOptions = { palette: string[]; seed: number }
export type Effect2DModule = {
  meta: { size: [number, number]; origin: [number, number]; duration: number; loop: boolean; fps: number; palette: string[] }
  /** ctx 已平移到锚点并按镜像翻转；t 为本次播放的秒数（循环特效已取余）。 */
  draw(ctx: CanvasRenderingContext2D, t: number, o: Effect2DOptions): void
}
export type RGB = [number, number, number]

export function create2DFx(module: Effect2DModule, { palette, seed, flip }: { palette?: string[]; seed: number; flip: boolean }) {
  const { size: [w, h], origin: [ox, oy], duration, loop } = module.meta
  const options = { palette: palette ?? module.meta.palette, seed }
  let t = 0
  return {
    get t() { return t },
    update(dt: number) { t += dt },
    /** 只清除并绘制 (x, y) 处的一格，导出精灵图时各帧互不叠加。 */
    draw(ctx: CanvasRenderingContext2D, x = 0, y = 0) {
      ctx.save()
      ctx.clearRect(x, y, w, h)
      ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip()
      ctx.translate(x + (flip ? w - ox : ox), y + oy)
      if (flip) ctx.scale(-1, 1)
      module.draw(ctx, loop ? t % duration : Math.min(t, duration), options)
      ctx.restore()
    },
  }
}

export const clamp = (x: number, a = 0, b = 1) => x < a ? a : x > b ? b : x
export const outCubic = (x: number) => 1 - (1 - x) ** 3
export const outQuart = (x: number) => 1 - (1 - x) ** 4

/** 把 #rrggbb 配色解析为 RGB 色阶。 */
export const ramp = (palette: string[]): RGB[] => palette.map(hex => {
  const value = parseInt(hex.slice(1, 7), 16)
  return [value >> 16 & 255, value >> 8 & 255, value & 255]
})
export const rgba = ([r, g, b]: RGB, a: number) => `rgba(${r},${g},${b},${clamp(a).toFixed(3)})`

/** 由种子决定的伪随机序列（mulberry32），同一种子每帧得到同一组粒子。 */
export function random(seed: number) {
  let s = seed | 0
  const next = () => {
    s = s + 0x6d2b79f5 | 0
    let r = Math.imul(s ^ s >>> 15, 1 | s)
    r = r + Math.imul(r ^ r >>> 7, 61 | r) ^ r
    return ((r ^ r >>> 14) >>> 0) / 4294967296
  }
  return { next, range: (a: number, b: number) => a + (b - a) * next() }
}

/** 拖尾光条：尾端收成一点、头部为圆，沿长度由透明渐变到 color，用于火花和聚光粒子的动态模糊。 */
export function streak(ctx: CanvasRenderingContext2D, x0: number, y0: number, x1: number, y1: number, width: number, color: RGB, alpha: number) {
  const dx = x1 - x0, dy = y1 - y0, length = Math.hypot(dx, dy), r = width / 2
  if (alpha <= 0 || r <= 0) return
  if (length > .5) {
    const nx = -dy / length * r, ny = dx / length * r, fill = ctx.createLinearGradient(x0, y0, x1, y1)
    fill.addColorStop(0, rgba(color, 0)); fill.addColorStop(1, rgba(color, alpha))
    ctx.fillStyle = fill
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1 + nx, y1 + ny); ctx.lineTo(x1 - nx, y1 - ny); ctx.closePath(); ctx.fill()
  }
  ctx.fillStyle = rgba(color, alpha)
  ctx.beginPath(); ctx.arc(x1, y1, r, 0, Math.PI * 2); ctx.fill()
}

/** 柔光圆斑：中心 inner 色向外过渡到 outer 色并淡出。 */
export function glow(ctx: CanvasRenderingContext2D, x: number, y: number, radius: number, inner: RGB, outer: RGB, alpha: number) {
  if (alpha <= 0 || radius <= 0) return
  const fill = ctx.createRadialGradient(x, y, 0, x, y, radius)
  fill.addColorStop(0, rgba(inner, alpha)); fill.addColorStop(.35, rgba(outer, alpha * .55)); fill.addColorStop(1, rgba(outer, 0))
  ctx.fillStyle = fill
  ctx.beginPath(); ctx.arc(x, y, radius, 0, Math.PI * 2); ctx.fill()
}
