// 浮空灵晶 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 循环 4 秒：一枚六棱晶体悬在半空，略微倾斜着自转并上下浮动，棱面随转动依次受光、闪出高光，芯部透出柔光；
// 五枚小晶片绕着它公转并各自翻滚，转到背后时被主晶挡住；脚下的法阵缓缓转动，一束淡光自法阵升起，光尘沿光束上浮。
// 主晶每循环转半圈（六棱对称，首尾画面相同），公转、翻滚、法阵与光尘都走整数圈，首尾自然衔接。锚点在法阵中心的地面。
import * as THREE from 'three'
import { ramp, random, type RGB } from '../../effects-2d.ts'
import { Glows, TAU, ground, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 循环时长；Y 主晶中心离地高度
const D = 4, Y = 1.6
const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]

// 晶体：按面着色，正对相机的晶面透出芯部的光，上半截更亮
const GEM = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim, uGlow; uniform float uPulse;
void main() {
  vec3 n = flatNormal(vView), v = normalize(vView);
  vec3 c = facet(n, v, uDark, uMid, uLight, uRim, 36.);
  c += uGlow * pow(max(dot(n, v), 0.), 4.) * (.16 + .14 * uPulse);
  gl_FragColor = vec4(min(mix(c, uLight, smoothstep(.1, 1., vPos.y) * .22), 1.), 1.);
}`
// 法阵：两道圆环、一圈转动的刻度、两个反向的三角形（合成六芒星）与中心的光斑
const CIRCLE = /* glsl */`
uniform vec3 uColor, uHot; uniform float uPhase, uPulse;
float stroke(float d, float w) { return smoothstep(w, 0., abs(d)); }
float triangle(vec2 p, float turn) {
  float a = atan(p.y, p.x) + turn, seg = TAU / 3.;
  return cos(floor(.5 + a / seg) * seg - a) * length(p);
}
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU, turn = uPhase * TAU / 6.;
  float lines = stroke(r - .93, .028) + stroke(r - .74, .016) * .8;
  lines += step(.5, fract(a * 30. - uPhase * 3.)) * smoothstep(.035, .02, abs(r - .835)) * .7;
  lines += (stroke(triangle(p, turn) - .355, .02) + stroke(triangle(p, turn + TAU / 6.) - .355, .02)) * step(r, .74) * .75;
  float pool = pow(max(0., 1. - r), 2.2) * (.5 + .2 * uPulse);
  gl_FragColor = vec4(mix(uColor, uHot, min(1., lines * .6 + pool)), min(1., lines) * .85 + pool);
}`
const PILLAR = /* glsl */`
uniform vec3 uColor; uniform float uPhase, uSeed;
void main() {
  float rays = .5 + .5 * tnoise(vec2(vUv.x * 10. + uSeed, vUv.y * 2. - uPhase * 2.), vec2(10., 2.));
  float face = pow(abs(dot(normalize(vNormal), normalize(vView))), 1.6);
  gl_FragColor = vec4(uColor, pow(1. - vUv.y, 1.8) * rays * face * .36);
}`

const spiritCrystal: Effect3DModule = {
  meta: {
    size: [192, 240], origin: [96, 204], duration: D, loop: true, fps: 30, unit: 56,
    // 灵晶配色：由墨绿经翠绿到薄荷白
    palette: ['#06231c', '#0d4a38', '#168a62', '#2fc98a', '#74ecb4', '#c2fbdc', '#f4fff9'],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 79 + 19)
    const root = new THREE.Group()
    const circle = new THREE.Mesh(ground(1.4), shader(CIRCLE, { uColor: tint(C[4]), uHot: tint(C[6]), uPhase: 0, uPulse: 0 }))
    const pillar = new THREE.Mesh(new THREE.CylinderGeometry(.5, .62, 2.9, 40, 1, true).translate(0, 1.45, 0),
      shader(PILLAR, { uColor: tint(C[4]), uPhase: 0, uSeed: seedOffset(seed) }, { side: THREE.DoubleSide }))
    // 六棱双锥：下端短、上端长
    const facets = new THREE.LatheGeometry([new THREE.Vector2(0, -.78), new THREE.Vector2(.36, -.22), new THREE.Vector2(.36, .3), new THREE.Vector2(0, 1.02)], 6)
    const gemMaterial = () => shader(GEM, {
      uDark: tint(mix(C[1], C[2], .5)), uMid: tint(C[3]), uLight: tint(C[5]), uRim: tint(C[6]), uGlow: tint(C[5]), uPulse: 0,
    }, { blend: 'solid', side: THREE.DoubleSide })
    const gem = new THREE.Mesh(facets, gemMaterial())
    gem.rotation.order = 'ZYX'
    const core = new Glows(1, { depthTest: false }), glints = new Glows(3, { shape: 'star', depthTest: false }), motes = new Glows(22)
    root.add(circle, pillar, gem, motes.points, core.points, glints.points)
    const shards = Array.from({ length: 5 }, (_, i) => {
      const mesh = new THREE.Mesh(facets, gemMaterial())
      mesh.scale.setScalar(r.range(.2, .3))
      root.add(mesh)
      return { mesh, angle: TAU * i / 5 + r.range(-.3, .3), reach: r.range(.82, 1.08), height: r.range(-.5, .55), bob: r.range(0, 1), tumble: [i % 2 ? 1 : -1, i % 3 ? 2 : 1], lean: r.range(0, TAU) }
    })
    const dust = Array.from({ length: 22 }, (_, i) => ({
      start: r.range(0, 1), passes: 1 + i % 2, angle: r.range(0, TAU), reach: r.range(.2, 1.15), size: r.range(.1, .19), bright: i % 4 === 0,
    }))
    const sparkle = [[-.26, .52, .28, 0], [.3, -.1, .26, .37], [.05, .85, .12, .7]]
    return {
      root,
      update(t) {
        const phase = t / D, pulse = .5 + .5 * Math.sin(TAU * 2 * phase), y = Y + .1 * Math.sin(TAU * phase)
        circle.material.uniforms.uPhase.value = phase; circle.material.uniforms.uPulse.value = pulse
        pillar.material.uniforms.uPhase.value = phase
        // 每循环转半圈，即三个棱面；六棱对称，转过一个棱面就与原样重合，所以按棱面取余，首尾姿态完全相同
        gem.position.y = y; gem.rotation.set(0, 3 * phase % 1 * TAU / 6, .14)
        gem.material.uniforms.uPulse.value = pulse
        core.begin(); core.add(0, y + .1, 0, 2 + .2 * pulse, C[5], .3 + .1 * pulse); core.end()
        glints.begin()
        for (const [dx, dy, dz, shift] of sparkle) glints.add(dx, y + dy, dz, .66, C[6], Math.max(0, Math.sin(TAU * (2 * phase + shift))) ** 3)
        glints.end()
        for (const shard of shards) {
          const a = shard.angle + TAU * phase
          shard.mesh.position.set(Math.cos(a) * shard.reach, Y + shard.height + .09 * Math.sin(TAU * (phase + shard.bob)), Math.sin(a) * shard.reach)
          shard.mesh.rotation.set(shard.lean + TAU * shard.tumble[0] * phase, TAU * shard.tumble[1] * phase, .5)
          shard.mesh.material.uniforms.uPulse.value = pulse
        }
        motes.begin()
        for (const mote of dust) {
          const u = (mote.passes * phase + mote.start) % 1, a = mote.angle + 1.6 * u
          motes.add(Math.cos(a) * mote.reach * (1 - .35 * u), .05 + 2.85 * u, Math.sin(a) * mote.reach * (1 - .35 * u), mote.size, mote.bright ? C[6] : C[5], Math.sin(Math.PI * u) ** .8 * .8)
        }
        motes.end()
      },
    }
  },
}
export default spiritCrystal
