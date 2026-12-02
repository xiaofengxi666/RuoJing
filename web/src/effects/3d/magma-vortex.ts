// 熔核漩涡 —— 若境自制的 3D 特效：three.js 渲染，未使用 pixelfx 代码。
//
// 循环 3 秒：地面一摊熔岩绕中心旋转，暗色的冷却壳在亮橙的岩浆上漂移；中心升起一根热流，
// 火星沿螺旋盘旋上升，顶端的余烬拖着短尾散开；外圈一道焦黑的裂纹环随热度明暗。
// 着色器里的流动与粒子的盘旋在一个循环内都走整数圈，首尾衔接。锚点在漩涡中心。
import * as THREE from 'three'
import { ramp, random } from '../../effects-2d.ts'
import { Glows, Streaks, TAU, ground, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

const D = 3, HEIGHT = 2.1

// 极坐标下的扭曲噪声：角度一圈对应噪声周期 8，时间每循环平移整数个周期
const POOL = /* glsl */`
uniform vec3 uCrust, uLava, uHot; uniform float uPhase, uSeed;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU;
  float twist = a * 8. + r * 5. - uPhase * 8.;
  float n = tfbm(vec2(twist + uSeed, r * 4. - uPhase * 4.), vec2(8., 4.));
  float crust = smoothstep(.42, .62, n);
  float edge = smoothstep(1., .72, r), core = smoothstep(.45, 0., r);
  vec3 col = mix(uLava, uCrust, crust);
  col = mix(col, uHot, core * (1. - crust * .7));
  float seam = (1. - smoothstep(.0, .05, abs(n - .52))) * (1. - crust);
  gl_FragColor = vec4(col + uHot * seam * .6, edge * (.55 + .45 * (1. - crust)));
}`
const CRACKS = /* glsl */`
uniform vec3 uColor, uHot; uniform float uPhase;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU;
  float band = smoothstep(.06, 0., abs(r - .86));
  float vein = step(.55, tnoise(vec2(a * 24., r * 6.), vec2(24., 6.)));
  float heat = .55 + .45 * sin(TAU * (uPhase * 2. + a * 3.));
  gl_FragColor = vec4(mix(uColor, uHot, heat), band * (.25 + .75 * vein) * heat);
}`

const magmaVortex: Effect3DModule = {
  meta: {
    size: [224, 232], origin: [112, 176], duration: D, loop: true, fps: 30, unit: 56,
    // 熔岩配色：焦黑经暗红、橙到亮黄
    palette: ['#1a0a08', '#3d140c', '#7a2410', '#c8461a', '#f08a2a', '#ffd166', '#fff4d6'],
  },
  build({ palette, seed }) {
    const C = ramp(palette), rng = random(seed * 59 + 13), root = new THREE.Group()
    const pool = new THREE.Mesh(ground(1.25), shader(POOL, { uCrust: tint(C[1]), uLava: tint(C[3]), uHot: tint(C[5]), uPhase: 0, uSeed: seedOffset(seed) }, { blend: 'alpha' }))
    const cracks = new THREE.Mesh(ground(1.5), shader(CRACKS, { uColor: tint(C[3]), uHot: tint(C[5]), uPhase: 0 }))
    pool.position.y = .01; cracks.position.y = .02
    const heat = new Glows(4), embers = new Glows(40), tails = new Streaks(40)
    root.add(pool, cracks, heat.points, tails.mesh, embers.points)
    // 火星：沿螺旋上升，一部分一个循环升两次；越高越靠近中轴，顶端散开
    const sparks = Array.from({ length: 40 }, (_, i) => ({
      offset: rng.next(), cycles: i % 3 ? 1 : 2, turns: i % 2 ? 1 : 1.5, angle: rng.range(0, TAU),
      radius: rng.range(.35, 1), size: rng.range(.05, .12), color: C[i % 4 ? 5 : 6],
    }))
    return { root, update(t) {
      const phase = t / D, pulse = .5 + .5 * Math.sin(TAU * 2 * phase)
      pool.material.uniforms.uPhase.value = phase; cracks.material.uniforms.uPhase.value = phase
      heat.begin()
      heat.add(0, .15, 0, 2.2 + .3 * pulse, C[4], .32 + .1 * pulse)
      heat.add(0, .6, 0, 1.1, C[5], .28)
      heat.add(0, 1.3, 0, .7, C[4], .16 + .08 * pulse)
      heat.end()
      embers.begin(); tails.begin()
      for (const s of sparks) {
        const at = (u: number): [number, number, number] => {
          // 下半段向中轴收拢，上半段散开
          const a = s.angle + TAU * (s.cycles * phase + s.turns * u), r = s.radius * (1 - .7 * Math.sin(Math.PI * u * .8))
          return [Math.cos(a) * r, u * HEIGHT, Math.sin(a) * r]
        }
        const u = (phase * s.cycles + s.offset) % 1, alpha = Math.sin(Math.PI * u) ** 1.3
        const head = at(u), tail = at(Math.max(0, u - .05))
        embers.add(...head, s.size * (1.2 - u * .5), s.color, alpha)
        tails.add(head, tail, s.size * .5, C[4], alpha * .6)
      }
      embers.end(); tails.end()
    } }
  },
}
export default magmaVortex
