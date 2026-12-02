// 治愈泉涌 —— 若境自制的 2D 特效：Canvas 2D 绘制，未使用 pixelfx 代码。
//
// 循环 2.4 秒：脚下两圈椭圆光环交替扩开，一道柔光自地面升起；光点螺旋上浮，十字光标随之升起并淡出。
// 所有周期项在一个循环内走整数圈，首尾衔接。锚点在角色脚下。
import { glow, ramp, random, rgba, type Effect2DModule, type RGB } from '../effects-2d.ts'

const D = 2.4, TAU = Math.PI * 2, HEIGHT = 150

/** 圆角十字：两条交叉的圆头粗线。 */
function cross(ctx: CanvasRenderingContext2D, x: number, y: number, size: number, color: RGB, alpha: number) {
  if (alpha <= 0) return
  ctx.lineCap = 'round'
  for (const [width, a] of [[size * .9, alpha * .3], [size * .42, alpha]] as const) {
    ctx.lineWidth = width; ctx.strokeStyle = rgba(color, a)
    ctx.beginPath(); ctx.moveTo(x - size, y); ctx.lineTo(x + size, y); ctx.moveTo(x, y - size); ctx.lineTo(x, y + size); ctx.stroke()
  }
}

const healingSpring: Effect2DModule = {
  meta: {
    size: [192, 208], origin: [96, 178], duration: D, loop: true, fps: 30,
    // 治愈配色：深绿经嫩绿到白
    palette: ['#0e2a1f', '#1d5a3a', '#2f8f55', '#56c46f', '#a6ec8a', '#e4ffc0', '#ffffff'],
  },
  draw(ctx, t, { palette, seed }) {
    const C = ramp(palette), r = random(seed * 41 + 9), phase = t / D
    ctx.globalCompositeOperation = 'lighter'
    // 光柱：底部最亮，随呼吸明暗
    const breath = .5 + .5 * Math.sin(TAU * 2 * phase), column = ctx.createLinearGradient(0, 0, 0, -HEIGHT)
    column.addColorStop(0, rgba(C[4], .32 + .12 * breath)); column.addColorStop(.6, rgba(C[3], .12)); column.addColorStop(1, rgba(C[3], 0))
    ctx.fillStyle = column
    ctx.beginPath(); ctx.ellipse(0, -HEIGHT / 2, 22 + 4 * breath, HEIGHT / 2, 0, 0, TAU); ctx.fill()
    // 两圈地面光环相隔半个周期，由内向外扩开并淡出
    for (const offset of [0, .5]) {
      const q = (phase * 2 + offset) % 1, rx = 14 + 58 * q
      ctx.lineWidth = 2.6 * (1 - q) + .6; ctx.strokeStyle = rgba(q < .3 ? C[6] : C[4], Math.sin(Math.PI * q) * .85)
      ctx.beginPath(); ctx.ellipse(0, 0, rx, rx * .3, 0, 0, TAU); ctx.stroke()
    }
    glow(ctx, 0, 0, 36, C[5], C[3], .35 + .2 * breath)
    // 光点：沿螺旋上浮，越高越靠近中轴
    for (let i = 0; i < 26; i++) {
      const offset = r.next(), cycles = i % 3 ? 1 : 2, u = (phase * cycles + offset) % 1
      const a = r.range(0, TAU) + TAU * cycles * phase, radius = r.range(16, 46) * (1 - u * .45), size = r.range(1.4, 3)
      glow(ctx, Math.cos(a) * radius, -u * HEIGHT + Math.sin(a) * radius * .3, size * 2.4, C[6], C[i % 2 ? 4 : 5], Math.sin(Math.PI * u) ** 1.4 * .9)
    }
    // 十字光标：五枚错开升起，升到一半最亮
    for (let i = 0; i < 5; i++) {
      const u = (phase + i / 5 + r.range(-.04, .04)) % 1, x = r.range(-38, 38), sway = Math.sin(TAU * (phase + i / 5)) * 4
      cross(ctx, x + sway, -18 - u * (HEIGHT - 30), 4 + 2 * Math.sin(Math.PI * u), i % 2 ? C[5] : C[6], Math.sin(Math.PI * u) ** 1.2)
    }
  },
}
export default healingSpring
