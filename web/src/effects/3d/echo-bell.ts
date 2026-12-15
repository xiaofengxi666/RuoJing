import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, HIT, Streaks, TAU, ground, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress, shockwave } from './small-magic/materials.ts'

const duration = 2, impact = 21 / 30, echo = 34 / 30
const bronze = /* glsl */`
  uniform vec3 uDark, uGreen, uGold, uHot;
  uniform float uAlpha, uHeat;
  void main() {
    float h = vPos.y, a = TAU * vUv.x;
    vec3 n = normalize(vNormal), v = normalize(vView);
    float grain = noise3(vPos * 6.);
    vec3 patina = mix(uDark, uGreen, .16 + .71 * grain);
    vec3 base = facet(n, v, uDark * .7, patina, uGreen, uGold * .42, 42.);
    float gilded = 1. - smoothstep(.022, .037, min(abs(h - .48), abs(h - 1.65)));
    float seam = 1. - smoothstep(.08, .18, abs(sin(a * 4.)));
    float band = 1. - smoothstep(.015, .032, abs(h - .26 - .064 * sin(a * 12.)));
    // 菱形雷纹沿钟身环绕，腰线、钟肩和下口分别镶金。
    vec2 p = vec2(fract(vUv.x * 8.) - .5, (h - 1.06) * .74);
    float d = abs(p.x) + abs(p.y);
    float mark = 1. - smoothstep(.012, .037, abs(d - .29));
    float sun = 1. - smoothstep(.05, .17, length(p * vec2(.85, 1.)));
    float relief = max(mark, max(sun, .78 * seam)) * step(.48, h) * step(h, 1.65);
    float edge = max(1. - smoothstep(.07, .10, h), smoothstep(1.92, 2.04, h));
    float gold = max(max(gilded, relief), max(edge, band));
    vec3 gilding = mix(uGold * .62, uHot, .2 + .36 * max(0., n.y) + .44 * uHeat);
    vec3 c = mix(base, gilding, gold);
    c += uGold * uHeat * (.21 + .70 * exp(-h * 3.));
    gl_FragColor = vec4(c, uAlpha);
  }`

const echoBell: Effect3DModule = {
  meta: { size: [304, 304], origin: [152, 232], unit: 44, duration, loop: false, fps: 30,
    palette: ['#141b2b', '#183738', '#297667', '#d48737', '#ffd064', '#ffe390', '#ffffdf'],
    hits: [{ at: impact, power: 1.1, crit: true }, { at: echo, power: .55 }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), bell = new THREE.Group(), c = ramp(palette), rng = random(seed)
    const metal = shader(bronze, {
      uDark: tint(c[1]), uGreen: tint(c[2]), uGold: tint(c[4]), uHot: tint(c[6]), uAlpha: 0, uHeat: 0,
    }, { blend: 'alpha' })
    const shape = new THREE.LatheGeometry([
      [1.26, 0], [1.3, .038], [1.3, .09], [1.17, .18], [1.04, .41], [1.08, .48], [1.03, .52],
      [.91, 1.62], [.97, 1.65], [.89, 1.73], [.83, 1.87], [.67, 1.98], [.36, 2.07], [0, 2.07],
    ].map(([radius, y]) => new THREE.Vector2(radius, y)), 64)
    const handle = new THREE.Mesh(new THREE.TorusGeometry(.28, .081, 9, 32).translate(0, 2.22, 0), metal)
    bell.add(new THREE.Mesh(shape, metal), handle)
    const floor = new THREE.Mesh(ground(2.58), shader(`
      uniform vec3 uGold, uHot; uniform float uTurn, uAlpha;
      void main() {
        vec2 p = vUv * 2. - 1.; float r = length(p), a = atan(p.y, p.x + .00001);
        float halo = 1. - smoothstep(.001, .022, abs(r - .81));
        float segments = step(.54, fract(36. * (a / TAU + uTurn))) * (1. - smoothstep(.01, .04, abs(r - .88)));
        float scallop = abs(r - (.58 + .14 * cos(a * 8. - 8. * uTurn * TAU)));
        float line = 1. - smoothstep(.005, .023, scallop);
        gl_FragColor = vec4(mix(uGold, uHot, halo), (halo + .76 * segments + .68 * line + .17 * (1. - smoothstep(.48, .81, r))) * uAlpha);
      }`, { uGold: tint(c[4]), uHot: tint(c[6]), uTurn: 0, uAlpha: 1 }))
    const rings = [shockwave(c), shockwave(c), shockwave(c)]
    const glows = new Glows(6), sparks = new Glows(100, { shape: 'star' }), tails = new Streaks(100)
    const fragments = Array.from({ length: 96 }, (_, i) => {
      const after = i % 3 === 0
      return { born: (after ? echo : impact) + rng.range(0, .09), life: rng.range(.44, .77),
        height: rng.range(.45, 2.42) * (after ? .66 : 1), length: rng.range(.69, 1.82),
        angle: rng.range(0, TAU), size: rng.range(.06, .18) }
    })
    const runeOffset = rng.range(-.16, .16)
    root.add(bell, floor, glows.points, sparks.points, tails.mesh, ...rings.map(ring => ring.mesh))
    return { root, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const charge = progress(t, .21, impact), fade = 1 - progress(t, 1.24, 1.79)
      const age = Math.max(0, t - impact), resonance = Math.exp(-age * 5) * Math.sin(age * 23)
      const hit = Math.max(0, 1 - Math.abs(t - impact) * 6, .64 - Math.abs(t - echo) * 5)
      const swell = outCubic(progress(t, 0, .43))
      bell.visible = fade > 0
      bell.position.y = .045 + 2.14 * (1 - charge ** 3) + .36 * Math.abs(resonance) + .48 * (1 - fade)
      bell.rotation.set(.07 * resonance, runeOffset + .7 * (1 - swell) + .13 * age, -.10 * resonance)
      const size = (.25 + .75 * swell) * (.77 + .23 * fade)
      bell.scale.set(size * (1 + resonance * .11), size * (1 - resonance * .16), size * (1 + resonance * .11))
      metal.uniforms.uAlpha.value = (.44 + .56 * swell) * fade
      metal.uniforms.uHeat.value = hit
      floor.scale.setScalar(.24 + .76 * swell + .08 * age)
      floor.material.uniforms.uTurn.value = .12 * t + .09 * charge ** 2
      floor.material.uniforms.uAlpha.value = (.44 + .44 * swell) * (1 - progress(t, .98, duration))
      glows.begin(); sparks.begin(); tails.begin()
      for (const [i, at] of [impact, impact + .15, echo].entries()) {
        const u = progress(t, at, at + .72)
        rings[i].mesh.position.y = .05 + (i === 1 ? 1.62 * u : .04)
        rings[i].set(1.04 + 2.12 * outCubic(u), (1 - u) ** 1.25 * (t + 1e-7 >= at ? 1 : 0))
      }
      glows.add(...HIT, 4.8 * hit, c[5], hit * .98)
      glows.add(0, .15, .7, 3.2, c[3], fade * .7)
      for (const d of fragments) {
        const u = (t - d.born) / d.life
        if (u < 0 || u >= 1) continue
        const at = (v: number): V3 => {
          const r = .96 + d.length * v
          return [Math.cos(d.angle) * r, .11 + d.height * 4 * v * (1 - v), Math.sin(d.angle) * r]
        }
        const head = at(u), alpha = clamp((1 - u) * 2.4)
        sparks.add(...head, d.size * 1.5, c[6], alpha)
        tails.add(head, at(Math.max(0, u - .072)), d.size * .36, c[4], alpha)
      }
      glows.end(); sparks.end(); tails.end()
    } }
  },
}
export default echoBell
