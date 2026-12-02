// 星矢箭雨 —— 若境自制的 3D 特效：three.js 渲染，未使用 pixelfx 代码。
//
// 时间线：0–0.6s 落点亮起六角法阵并越转越快；0.62s 起七支光矢自左上方加速坠落，接连钉入法阵，每支落地荡开一圈小冲击环；
// 1.32s 一支粗大的终结光矢落在阵心，白光炸开，大冲击环扩散，火花四溅；余光上浮后在 2.1s 全部消失。
// 落点由种子决定，命中时刻固定，训练场按 meta.hits 触发受击反馈。锚点在法阵中心。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, Streaks, TAU, drift, scatter, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { dial, frame, progress, shockwave } from './small-magic/materials.ts'

const duration = 2.1, FALL = .3, FINAL = 1.32
const VOLLEY = [.62, .7, .78, .86, .94, 1.02, 1.1]
// 光矢从落点的左上后方射来
const SKY: V3 = [-1.5, 5.4, -.6]

const arrowRain: Effect3DModule = {
  meta: frame(duration, ['#0d1a3a', '#1f3f7a', '#2f6fc4', '#58a8f0', '#9fd6ff', '#fff0b8', '#ffffff'], 'ground', {
    hits: [{ at: VOLLEY[0], power: .3 }, { at: VOLLEY[3], power: .3 }, { at: VOLLEY[6], power: .35 }, { at: FINAL, power: 1.1, crit: true }],
  }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed * 37 + 11)
    const circle = dial(C, 6, rng.range(0, TAU))
    const arrows = [...VOLLEY.map(land => {
      const a = rng.range(0, TAU), d = rng.range(.25, .95)
      return { land, at: [Math.cos(a) * d, 0, Math.sin(a) * d * .7] as V3, width: .07, wave: shockwave(C), reach: .55 }
    }), { land: FINAL, at: [0, 0, 0] as V3, width: .2, wave: shockwave(C), reach: 2.2 }]
    const ring = shockwave(C)
    const sparks = Array.from({ length: 26 }, () => {
      const dir = scatter(rng), speed = rng.range(3, 6.5)
      return { v: [dir[0] * speed, Math.abs(dir[1]) * speed * .8 + 1.2, dir[2] * speed] as V3, life: rng.range(.35, .7) }
    })
    const motes = Array.from({ length: 18 }, () => ({ a: rng.range(0, TAU), d: rng.range(.2, 1.3), rise: rng.range(.5, 1.2), born: FINAL + rng.range(0, .3), size: rng.range(.06, .12) }))
    const lights = new Glows(48), trails = new Streaks(40)
    root.add(circle.mesh, ring.mesh, ...arrows.map(arrow => arrow.wave.mesh), lights.points, trails.mesh)
    return { root, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const fade = 1 - progress(t, 1.6, 1.95)
      circle.set(1.35 * (.7 + .3 * outCubic(progress(t, 0, .45))), (.2 + .8 * progress(t, 0, .35)) * fade, 1.2 * t * t)
      lights.begin(); trails.begin()
      // 法阵中心的蓄光，箭雨落下时随之增强
      lights.add(0, .15, 0, .9 + .6 * progress(t, .5, FINAL), C[4], .35 * fade)
      for (const { land, at, width, wave, reach } of arrows) {
        const k = (t - land + FALL) / FALL
        if (k > 0 && k < 1) {
          // 加速坠落：位置按 k² 由天空插值到落点，尾端取稍早的位置
          const place = (u: number): V3 => { const e = u * u; return [at[0] + SKY[0] * (1 - e), SKY[1] * (1 - e), at[2] + SKY[2] * (1 - e)] }
          const head = place(k), tail = place(Math.max(0, k - .35))
          trails.add(head, tail, width * 2.2, C[3], .55); trails.add(head, tail, width, C[6], .95)
          lights.add(...head, width * 4, C[5], .8)
        }
        const age = t - land
        if (age >= 0 && age < .5) {
          const q = age / .5
          wave.set(reach * outCubic(q), .9 * (1 - q) ** 1.4)
          lights.add(at[0], .1, at[2], width * 9 * (1 - q), C[6], (1 - q) ** 2)
        } else wave.set(0, 0)
      }
      // 终结一击：白光、大冲击环、火花与上浮余光
      const blast = t - FINAL
      const q = clamp(blast / .7)
      ring.set(blast > 0 ? 2.8 * outCubic(q) : 0, .8 * (1 - q) ** 1.6)
      if (blast > 0) {
        const flash = (1 - clamp(blast / .3)) ** 2
        lights.add(0, .5, 0, 3.2 * flash + .2, C[6], flash)
        for (const { v, life } of sparks) {
          const k = blast / life
          if (k >= 1) continue
          const head = drift(v, 3, 6, blast), tail = drift(v, 3, 6, Math.max(0, blast - .07))
          trails.add([head[0], head[1] + .1, head[2]], [tail[0], tail[1] + .1, tail[2]], .06 * (1 - k * .5), k < .3 ? C[6] : C[5], (1 - k) ** 1.2)
        }
      }
      for (const m of motes) {
        const age = t - m.born, k = age / (duration - m.born)
        if (age <= 0 || k >= 1) continue
        lights.add(Math.cos(m.a) * m.d, age * m.rise, Math.sin(m.a) * m.d, m.size, C[5], Math.min(1, age * 6) * (1 - k) ** 1.5)
      }
      lights.end(); trails.end()
    } }
  },
}
export default arrowRain
