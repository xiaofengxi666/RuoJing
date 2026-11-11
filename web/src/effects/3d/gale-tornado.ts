// 苍岚龙卷 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 循环 2.4 秒：内外两层漏斗形气流绕轴旋转，斜向的风纹自下而上游走，轮廓的鼓包随之上移；
// 整道龙卷的上端绕着圈摆动，前后两面分开绘制，背面更暗；碎屑拖着短尾贴着风壁盘旋上升，地面一圈尘浪跟着旋转。
// 风纹、鼓包、摆动与碎屑在一个循环里都走整数圈，首尾自然衔接。锚点在龙卷脚下的地面中心。
import * as THREE from 'three'
import { ramp, random } from '../../effects-2d.ts'
import { NOISE, Streaks, TAU, VARYINGS, ground, lerp, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 循环时长；H 龙卷高度；SWAY 顶端摆动的幅度
const D = 2.4, H = 3.9, SWAY = .3
// 风壁：底部半径、顶部半径、高度比例、每循环转的圈数、风纹的扭转、不透明度
const LAYERS = [[.26, 1.42, 1, 1, 2.2, .8], [.12, .78, .93, 2, 3.4, .95]]

/** 龙卷中轴在高度 v（0–1）处的水平偏移：越往上摆得越开，一个循环绕一圈。 */
const axis = (v: number, phase: number) => { const lean = TAU * (phase + .45 * v); return [Math.sin(lean) * SWAY * v * v, Math.cos(lean) * SWAY * v * v] }
const profile = (v: number, base: number, top: number) => lerp(base, top, v ** 1.6)

// 把单位圆柱塑成漏斗：半径随高度放大并带着向上游走的鼓包，中轴按 axis 摆动
const FUNNEL = VARYINGS + NOISE + /* glsl */`
uniform float uPhase, uHeight, uBase, uTop, uOffset;
void main() {
  float v = uv.y;
  float radius = mix(uBase, uTop, pow(v, 1.6)) * (1. + .07 * sin(TAU * (2. * v - 2. * uPhase) + uOffset));
  float lean = TAU * (uPhase + .45 * v);
  vec3 p = vec3(position.x * radius + sin(lean) * ${SWAY} * v * v, v * uHeight, position.z * radius + cos(lean) * ${SWAY} * v * v);
  vUv = uv; vPos = p;
  vec4 mv = modelViewMatrix * vec4(p, 1.);
  vNormal = normalMatrix * normalize(vec3(position.x, -.3, position.z)); vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`
const WIND = /* glsl */`
uniform vec3 uShade, uBody, uLight; uniform float uPhase, uSeed, uTurns, uTwist, uAlpha;
void main() {
  float v = vUv.y;
  float n = tfbm(vec2(vUv.x * 4. + v * uTwist - uPhase * 4. * uTurns, v * 6. - uPhase * 6.) + uSeed, vec2(4., 6.));
  // 细风纹：沿气流方向拉长的噪声，被扭转拉成斜线，只在气流浓的地方出现
  float fine = tnoise(vec2(vUv.x * 5. + v * uTwist * 1.6 - uPhase * 5. * uTurns, v * 24. - uPhase * 24.) + uSeed, vec2(5., 24.));
  float body = smoothstep(.28, .62, n), streak = smoothstep(.6, .9, fine) * smoothstep(.3, .6, n) + smoothstep(.66, .86, n) * .6;
  float fade = smoothstep(0., .1, v) * smoothstep(1., .6, v);
  // 侧向的风壁淡出，不留下硬的轮廓线
  float face = pow(abs(dot(normalize(vNormal), normalize(vView))), 1.3);
  gl_FragColor = vec4(mix(mix(uShade, uBody, body), uLight, min(1., streak)), min(1., (body * .6 + streak * .5) * fade * face * uAlpha * 1.3));
}`
const DUST = /* glsl */`
uniform vec3 uBody, uLight; uniform float uPhase, uSeed;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU;
  float arms = smoothstep(.36, .72, tfbm(vec2(a * 6. + r * 2.5 - uPhase * 6., r * 4.) + uSeed, vec2(6., 64.)));
  gl_FragColor = vec4(mix(uBody, uLight, arms * .6), arms * smoothstep(1., .5, r) * smoothstep(.04, .3, r) * .62);
}`

const galeTornado: Effect3DModule = {
  meta: {
    size: [224, 256], origin: [112, 218], duration: D, loop: true, fps: 30, unit: 46,
    // 苍岚配色：由深灰蓝经雾蓝到近白
    palette: ['#131c26', '#2a3b4d', '#4a6a82', '#7fa3ba', '#aecbdb', '#d8e9f1', '#f7fcff'],
    // 持续伤害：每个循环刮中四次
    hits: [{ at: .3, power: .32 }, { at: .9, power: .32 }, { at: 1.5, power: .32 }, { at: 2.1, power: .32 }],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 67 + 11), offset = seedOffset(seed)
    const root = new THREE.Group()
    const dust = new THREE.Mesh(ground(1.9), shader(DUST, { uBody: tint(C[3]), uLight: tint(C[5]), uPhase: 0, uSeed: offset }, { blend: 'alpha' }))
    root.add(dust)
    // 每层风壁拆成背面与正面两张网格，按「外背 → 内背 → 内正 → 外正」的顺序叠加，背面更暗更淡
    const tube = new THREE.CylinderGeometry(1, 1, 1, 56, 36, true)
    const walls = LAYERS.flatMap(([base, top, height, turns, twist, alpha], layer) => [THREE.BackSide, THREE.FrontSide].map(side => {
      const back = side === THREE.BackSide
      const mesh = new THREE.Mesh(tube, shader(WIND, {
        uShade: tint(C[back ? 2 : 3]), uBody: tint(C[back ? 3 : 4]), uLight: tint(C[back ? 5 : 6]),
        uPhase: 0, uSeed: offset + layer * 3.7, uTurns: turns, uTwist: twist, uAlpha: alpha * (back ? .55 : 1),
        uHeight: H * height, uBase: base, uTop: top, uOffset: layer * 2.1,
      }, { blend: 'alpha', side, vertex: FUNNEL }))
      mesh.renderOrder = back ? layer : 3 - layer; mesh.frustumCulled = false
      root.add(mesh)
      return mesh
    }))
    // 碎屑：贴着外层风壁盘旋上升，每循环升起 1–2 次、绕轴 2–3 圈
    const debris = new Streaks(34)
    const chips = Array.from({ length: 34 }, (_, i) => ({
      start: r.range(0, 1), passes: 1 + i % 2, turns: 2 + i % 2, angle: r.range(0, TAU), reach: r.range(.92, 1.32),
      width: r.range(.045, .09), bright: i % 3 === 0,
    }))
    debris.mesh.renderOrder = 4
    root.add(debris.mesh)
    /** 碎屑在 lag 之前（以循环的比例计）所处的位置；v 为此刻升到的高度比例。 */
    const at = (chip: typeof chips[number], phase: number, v: number, lag = 0): [number, number, number] => {
      const height = v - chip.passes * lag, [x, z] = axis(height, phase - lag)
      const a = chip.angle + TAU * chip.turns * (phase - lag) + 2 * height, radius = profile(height, LAYERS[0][0], LAYERS[0][1]) * chip.reach
      return [x + Math.sin(a) * radius, height * H * .92, z + Math.cos(a) * radius]
    }
    return {
      root,
      update(t) {
        const phase = t / D
        dust.material.uniforms.uPhase.value = phase
        for (const wall of walls) wall.material.uniforms.uPhase.value = phase
        debris.begin()
        for (const chip of chips) {
          const v = (chip.passes * phase + chip.start) % 1
          // 尾端取稍早一刻的位置；刚升起时尾巴还没拉开，不画
          if (v > .03) debris.add(at(chip, phase, v), at(chip, phase, v, .014), chip.width, chip.bright ? C[6] : C[5], Math.sin(Math.PI * v) ** .7 * (chip.bright ? .95 : .7))
        }
        debris.end()
      },
    }
  },
}
export default galeTornado
