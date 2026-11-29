import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { CASTER, Glows, HIT, Streaks, TAU, lerp, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress } from './small-magic/materials.ts'

const duration = 1.65, launch = .55, arrival = .91
const aperture = /* glsl */`
  uniform vec3 uInk, uBlue, uGold, uIvory;
  uniform float uTurn, uAlpha, uPulse;
  float line(float d, float halfWidth) {
    return 1. - smoothstep(halfWidth, halfWidth + max(fwidth(d), .004), abs(d));
  }
  void main() {
    vec2 p = vUv * 2. - 1.;
    float r = length(p), a = atan(p.y, p.x + .00001) + uTurn;
    float bezel = line(r - .91, .012) + .68 * line(r - .81, .007);
    float gap = smoothstep(.18, .4, abs(sin(a * 3.)));
    float band = line(r - .71, .042) * gap;
    float ticks = line(sin(24. * a), .12) * step(.83, r) * (1. - step(.89, r));
    float tooth = abs(fract(a / TAU * 6. + .5) - .5);
    float inlay = (1. - smoothstep(.017, .04, tooth + abs(r - .72) * .16)) * step(.48, r) * (1. - step(.79, r));
    float metal = min(1., bezel + ticks + inlay);
    float glass = (1. - smoothstep(.42, .74, r)) * .17;
    float light = min(1., metal + band);
    vec3 col = mix(uInk, mix(uBlue, uGold, metal), light);
    col = mix(col, uIvory, (.18 + .75 * uPulse) * metal);
    gl_FragColor = vec4(col, min(1., light + glass) * uAlpha);
  }`

function flight(u: number): V3 {
  return [lerp(CASTER[0], HIT[0], u), HIT[1] + .57 * Math.sin(Math.PI * u), .08 * Math.sin(TAU * u)]
}

const siderealTransit: Effect3DModule = {
  meta: { size: [320, 208], origin: [204, 151], unit: 42, duration, loop: false, fps: 30,
    palette: ['#17182e', '#393166', '#655bb4', '#8798e8', '#a5ddfc', '#e9b868', '#fff2c9'],
    hits: [{ at: arrival, power: 1.13, crit: true }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), c = ramp(palette), rng = random(seed)
    const gates = [.08, .44, .80].map((u, i) => {
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), shader(aperture, {
        uInk: tint(c[1]), uBlue: tint(c[3]), uGold: tint(c[5]), uIvory: tint(c[6]), uTurn: 0, uAlpha: 1, uPulse: 0,
      }, { blend: 'alpha', side: THREE.DoubleSide }))
      mesh.position.set(...flight(u))
      mesh.rotation.set(-.16 + .12 * i, -.97 - .08 * i, .17)
      root.add(mesh)
      return { mesh, u, spin: rng.range(-.45, .45), radius: .83 + .10 * i }
    })
    const arrow = new THREE.Mesh(new THREE.OctahedronGeometry(1), shader(`
      uniform vec3 uShade, uGold, uIvory;
      void main() {
        vec3 n = flatNormal(vView);
        float light = smoothstep(-.65, .82, dot(n, normalize(vec3(-.2,.8,.55))));
        vec3 col = mix(uShade, uGold, light);
        gl_FragColor = vec4(mix(col, uIvory, smoothstep(.33, .94, vPos.x) + .3 * light), 1.);
      }`, { uShade: tint(c[2]), uGold: tint(c[5]), uIvory: tint(c[6]) }, { blend: 'solid' }))
    const sparks = Array.from({ length: 44 }, (_, i) => {
      const a = rng.range(0, TAU), strength = rng.range(.38, 1.65)
      return { v: [(.4 + Math.cos(a)) * strength, Math.sin(a) * strength * .82, rng.range(-.56, .56)] as V3,
        life: rng.range(.24, .68), delay: rng.range(0, .045), color: c[i % 3 === 0 ? 3 : 5] }
    })
    const dust = Array.from({ length: 26 }, () => ({ u: rng.next(), a: rng.range(0, TAU), r: rng.range(.16, .69) }))
    const glows = new Glows(8), stars = new Glows(dust.length + sparks.length + 4, { shape: 'star' })
    const trails = new Streaks(sparks.length + 36)
    root.add(arrow, glows.points, trails.mesh, stars.points)
    return { root, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const shot = progress(t, launch, arrival), [x, y, z] = flight(shot)
      glows.begin(); stars.begin(); trails.begin()
      gates.forEach(({ mesh, u, spin, radius }, i) => {
        const opened = outCubic(progress(t + .045, i * .10, .36 + i * .10))
        const crossedAt = lerp(launch, arrival, u), ringAge = t - crossedAt
        const pulse = Math.max(0, 1 - Math.abs(ringAge) / .14)
        const fade = 1 - progress(ringAge, .10, .44)
        mesh.visible = opened > 0 && fade > 0
        mesh.scale.setScalar(radius * opened * (1 + .38 * outCubic(clamp(ringAge / .3))))
        mesh.material.uniforms.uTurn.value = spin + (i % 2 ? -1 : 1) * (1.4 * t + pulse * .16)
        mesh.material.uniforms.uAlpha.value = opened * fade
        mesh.material.uniforms.uPulse.value = pulse
      })
      const charge = outCubic(progress(t, 0, launch))
      arrow.visible = t < arrival
      arrow.position.set(x, y, z)
      arrow.rotation.set(0, 0, Math.atan(.57 * Math.PI * Math.cos(Math.PI * shot) / (HIT[0] - CASTER[0])))
      arrow.rotateX(1.8 * t)
      arrow.scale.set((.16 + .55 * charge) * (1 + .45 * Math.sin(Math.PI * shot)), .06 + .13 * charge, .06 + .13 * charge)
      if (arrow.visible) {
        glows.add(x, y, z, .5 + .85 * charge, c[3], .7)
        stars.add(x, y, z, .32 + .66 * charge, c[6], .95)
      }
      const trailTime = (t - launch) / (arrival - launch)
      for (let i = 0; i < 12; i++) {
        const head = flight(clamp(trailTime - i * .058)), tail = flight(clamp(trailTime - (i + 1) * .058))
        if (head[0] === tail[0]) continue
        const strength = (1 - i / 12) * (1 - progress(t, arrival, arrival + .2))
        trails.add(head, tail, .32 * strength, c[3], .78 * strength)
        trails.add(head, tail, .12 * strength, c[6], strength)
        trails.add([head[0], head[1] - .14, head[2]], [tail[0], tail[1] - .14, tail[2]], .045, c[5], strength)
      }
      for (const mote of dust) {
        const [mx, my, mz] = flight(mote.u), a = mote.a + t * 2.7
        const lit = .18 + .82 * Math.max(0, 1 - Math.abs(shot - mote.u) * 4)
        stars.add(mx, my + Math.sin(a) * mote.r, mz + Math.cos(a) * mote.r, .10 + .13 * lit, c[4],
          lit * (1 - progress(t, arrival, arrival + .3)))
      }
      const impact = t - arrival
      if (impact >= 0) {
        const flash = 1 - progress(impact, 0, .32)
        glows.add(...HIT, 2.45 * flash, c[5], flash)
        stars.add(...HIT, 3.35 * flash, c[6], flash)
        for (const spark of sparks) {
          const age = impact - spark.delay
          if (age <= 0 || age >= spark.life) continue
          const at = (k: number): V3 => [HIT[0] + spark.v[0] * k, HIT[1] + spark.v[1] * k, HIT[2] + spark.v[2] * k]
          const k = age / spark.life, tip = at(outCubic(k))
          trails.add(tip, at(outCubic(clamp((age - .085) / spark.life))), .055, spark.color, 1 - k)
          stars.add(...tip, .10 + .15 * (1 - k), spark.color, 1 - k * k)
        }
      }
      trails.end(); glows.end(); stars.end()
    } }
  },
}
export default siderealTransit
