// 星轨法球 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 循环 3 秒：悬在半空的能量球表面有流光游走，边缘发亮；三道星环套在球外，各自倾斜着绕竖轴进动，
// 转到近处更亮、远处变暗，环上的刻度与两颗拖尾光点沿环滑行；星屑绕球缓缓公转并闪烁，地面映出一圈转动的虚线光环。
// 进动、滑行、公转与闪烁在一个循环里都走整数圈，首尾自然衔接。锚点在法球正下方的地面。
import * as THREE from 'three'
import { ramp, random } from '../../effects-2d.ts'
import { Glows, TAU, ground, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 循环时长；Y 法球中心离地高度
const D = 3, Y = 1.35
// 星环：半径、倾角、进动圈数、沿环滑行圈数、起始方位、刻度数
const RINGS = [[.6, 1.15, -2, 2, 0, 24], [.8, .72, 1, -1, 2.1, 36], [1, 1.38, -1, 1, 4.4, 48]]

const CORE = /* glsl */`
uniform vec3 uBody, uRim; uniform float uPhase, uSeed;
void main() {
  vec3 n = normalize(vNormal), v = normalize(vView);
  float rim = pow(1. - abs(dot(n, v)), 1.7);
  float flow = tfbm(vec2(vUv.x * 8. + uPhase * 8. + uSeed, vUv.y * 5. - uPhase * 5.), vec2(8., 5.));
  float vein = smoothstep(.5, .78, flow);
  gl_FragColor = vec4(mix(uBody, uRim, min(1., rim + vein * .6)), .28 + rim * .72 + vein * .5);
}`
const WIRE = /* glsl */`
uniform vec3 uColor; uniform float uRadius;
void main() { gl_FragColor = vec4(uColor, .3 + .7 * nearness(uRadius)); }`
const BAND = /* glsl */`
uniform vec3 uColor; uniform float uRadius, uTicks;
void main() {
  float k = fract(atan(vPos.y, vPos.x) / TAU * uTicks);
  gl_FragColor = vec4(uColor, smoothstep(.42, .5, k) * smoothstep(1., .92, k) * (.16 + .6 * nearness(uRadius)));
}`
const FLOOR = /* glsl */`
uniform vec3 uColor, uHot; uniform float uPhase, uAlpha;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU;
  float pool = pow(max(0., 1. - r), 2.) * .6;
  float ring = smoothstep(.04, 0., abs(r - .7)) * (.35 + .65 * step(.5, fract(a * 12. + uPhase)));
  float inner = smoothstep(.025, 0., abs(r - .48)) * .45;
  gl_FragColor = vec4(mix(uColor, uHot, min(1., pool + ring * .5)), (pool + ring * .8 + inner) * uAlpha);
}`

const astralOrb: Effect3DModule = {
  meta: {
    size: [208, 224], origin: [104, 194], duration: D, loop: true, fps: 30, unit: 62,
    // 星轨配色：由深紫经堇色到粉白
    palette: ['#1a0b33', '#3b1a73', '#6a2fc0', '#9a55f0', '#c48bff', '#ecc8ff', '#fff6ff'],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 61 + 7)
    const root = new THREE.Group(), orb = new THREE.Group()
    const floor = new THREE.Mesh(ground(1.3), shader(FLOOR, { uColor: tint(C[4]), uHot: tint(C[6]), uPhase: 0, uAlpha: 1 }))
    const core = new THREE.Mesh(new THREE.SphereGeometry(.34, 32, 20), shader(CORE, { uBody: tint(C[4]), uRim: tint(C[6]), uPhase: 0, uSeed: seedOffset(seed) }))
    const light = new Glows(2, { depthTest: false })
    root.add(floor, orb); orb.add(core, light.points)
    const rings = RINGS.map(([radius, tilt, precession, slide, start, ticks]) => {
      const pivot = new THREE.Group(), comets = new Glows(24)
      pivot.add(new THREE.Mesh(new THREE.TorusGeometry(radius, .015, 8, 96), shader(WIRE, { uColor: tint(C[5]), uRadius: radius })))
      pivot.add(new THREE.Mesh(new THREE.RingGeometry(radius + .035, radius + .1, 96, 1), shader(BAND, { uColor: tint(C[4]), uRadius: radius, uTicks: ticks }, { side: THREE.DoubleSide })))
      // 两颗光点相隔半圈，身后各拖一串渐小的光点；它们随星环一起滑行，位置只需摆一次
      comets.begin()
      for (const lead of [0, Math.PI]) for (let k = 0; k < 12; k++) {
        const a = lead - Math.sign(slide) * k * .075, fade = 1 - k / 12
        comets.add(Math.cos(a) * radius, Math.sin(a) * radius, 0, (k ? .17 : .3) * fade + .03, k ? C[5] : C[6], fade ** 1.6)
      }
      comets.end()
      pivot.add(comets.points); orb.add(pivot)
      return { pivot, tilt, precession, slide, start }
    })
    // 星屑：散在球外一层壳上，一半顺转一半逆转
    const dust = new Glows(30, { shape: 'star' })
    const motes = Array.from({ length: 30 }, (_, i) => ({
      angle: r.range(0, TAU), height: r.range(-.95, .95), radius: r.range(1.05, 1.32), turn: i % 2 ? 1 : -1,
      size: r.range(.1, .2), blink: 2 + i % 3, phase: r.range(0, 1), bright: i % 4 === 0,
    }))
    orb.add(dust.points)
    return {
      root,
      update(t) {
        const phase = t / D, pulse = .5 + .5 * Math.sin(TAU * 2 * phase)
        orb.position.y = Y + .07 * Math.sin(TAU * phase)
        core.material.uniforms.uPhase.value = phase
        floor.material.uniforms.uPhase.value = phase; floor.material.uniforms.uAlpha.value = .75 + .25 * pulse
        light.begin(); light.add(0, 0, 0, 2.2 + .25 * pulse, C[4], .4 + .12 * pulse); light.add(0, 0, 0, .85, C[6], .9); light.end()
        for (const { pivot, tilt, precession, slide, start } of rings) pivot.rotation.set(tilt, start + TAU * precession * phase, TAU * slide * phase, 'YXZ')
        dust.begin()
        for (const m of motes) {
          const a = m.angle + TAU * m.turn * phase, flat = Math.sqrt(1 - m.height * m.height) * m.radius
          const glint = .5 + .5 * Math.sin(TAU * (m.blink * phase + m.phase))
          dust.add(Math.cos(a) * flat, m.height * m.radius, Math.sin(a) * flat, m.size * (.6 + .6 * glint), m.bright ? C[6] : C[5], .25 + .75 * glint ** 2)
        }
        dust.end()
      },
    }
  },
}
export default astralOrb
