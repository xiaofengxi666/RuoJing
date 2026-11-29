import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, HIT, Streaks, TAU, ground, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress, shockwave } from './small-magic/materials.ts'

const duration = 2.25, bloom = .86

// The central fold and rolled edges stay visible as a petal hinges out of the bud.
function petalGeometry() {
  const pos: number[] = [], uv: number[] = [], faces: number[] = []
  const rows = 20, cols = 8
  for (let row = 0; row <= rows; row++) {
    const v = row / rows, arch = Math.sin(Math.PI * v), width = .007 + .57 * arch ** .81 * (.66 + .57 * v)
    for (let col = 0; col <= cols; col++) {
      const u = col / cols, s = u * 2 - 1
      pos.push(s * width, 1.72 * v - .09 * s * s * arch,
        .38 * v * v - .17 * arch + .33 * s * s * arch + .055 * Math.abs(s) * arch)
      uv.push(u, v)
      if (row < rows && col < cols) {
        const i = row * (cols + 1) + col
        faces.push(i, i + 1, i + cols + 1, i + 1, i + cols + 2, i + cols + 1)
      }
    }
  }
  const geo = new THREE.BufferGeometry()
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2))
  geo.setIndex(faces); geo.computeVertexNormals()
  return geo
}

const waterSilk = /* glsl */`
  uniform vec3 uDeep, uJade, uFoam, uGold;
  uniform float uTime, uAlpha;
  void main() {
    float s = abs(2. * vUv.x - 1.), h = vUv.y;
    float rim = 1. - abs(dot(normalize(vNormal), normalize(vView)));
    float edge = smoothstep(.82, 1., s) + smoothstep(.86, .99, h);
    float vein = 1. - smoothstep(.018, .072, s);
    float curl = sin(h * 8. - uTime * 3. + s * 2.6) * .035;
    float branch = abs(fract(h * 2.8 - .84 * s + curl) - .5);
    float threads = (1. - smoothstep(.011, .047, branch)) * sin(h * TAU * .5) * s * (1. - s);
    float wake = 1. - smoothstep(.012, .050, abs(h - (.55 + .23 * s * s + curl)));
    vec3 col = mix(uDeep, uJade, smoothstep(.03, .84, h) * .82 + .18 * rim);
    col = mix(col, uFoam, clamp(.80 * edge + .37 * vein + .37 * wake + threads + .16 * rim, 0., 1.));
    col = mix(col, uGold, .70 * smoothstep(.86, .99, h));
    gl_FragColor = vec4(col, (.62 + .25 * min(1., edge + vein + wake) + .12 * rim) * uAlpha);
  }`

const tideLotus: Effect3DModule = {
  meta: { size: [256, 224], origin: [128, 166], unit: 51, duration, loop: false, fps: 30,
    palette: ['#123044', '#186074', '#209baf', '#46c9c0', '#91e7d6', '#f5d98e', '#e9fff0'],
    hits: [{ at: bloom, power: .82 }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), c = ramp(palette), rng = random(seed)
    const sheet = petalGeometry()
    const silk = shader(waterSilk, { uDeep: tint(c[1]), uJade: tint(c[3]), uFoam: tint(c[6]), uGold: tint(c[5]), uTime: 0, uAlpha: 1 },
      { blend: 'alpha', side: THREE.DoubleSide })
    silk.forceSinglePass = true
    const offset = rng.range(0, TAU)
    const petals = [8, 6].flatMap((count, tier) => Array.from({ length: count }, (_, i) => {
      const angle = offset + (i + tier * .5) / count * TAU
      const mesh = new THREE.Mesh(sheet, silk)
      mesh.rotation.order = 'YXZ'
      root.add(mesh)
      return { mesh, angle, tier, delay: rng.range(-.07, .07), length: rng.range(.94, 1.06) }
    }))
    const pool = new THREE.Mesh(ground(2.24), shader(`
      uniform vec3 uWater, uFoam; uniform float uTime, uAlpha;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p), a = atan(p.y, p.x + .00001);
        float petal = .52 + .18 * cos(8. * a + .23 * sin(uTime * 2.));
        float ring = 1. - smoothstep(.007, .025, abs(r - petal));
        float caustic = pow(.5 + .5 * cos(50. * r - uTime * 8. + 2.2 * cos(5. * a)), 7.);
        float basin = 1. - smoothstep(.60, .87, r);
        gl_FragColor = vec4(mix(uWater, uFoam, ring * .76), (ring * .67 + basin * (.10 + caustic * .22)) * uAlpha);
      }`, { uWater: tint(c[2]), uFoam: tint(c[4]), uTime: 0, uAlpha: 1 }))
    const pearl = new THREE.Mesh(new THREE.LatheGeometry([
      [0, -.25], [.13, -.22], [.21, -.09], [.20, .035], [.12, .15], [.038, .29], [0, .39],
    ].map(([r, h]) => new THREE.Vector2(r, h)), 24), shader(`
      uniform vec3 uDeep, uGold, uFoam;
      void main() {
        vec3 n = normalize(vNormal), v = normalize(vView);
        float rim = pow(1. - abs(dot(n, v)), 1.7);
        float light = pow(max(0., dot(n, normalize(vec3(-.48,.58,.66)))), 12.);
        vec3 col = mix(uDeep, uGold, .48 + .44 * n.y);
        gl_FragColor = vec4(mix(col, uFoam, min(1., rim + light)), 1.);
      }`, { uDeep: tint(c[2]), uGold: tint(c[5]), uFoam: tint(c[6]) }, { blend: 'solid' }))
    const waves = [shockwave(c), shockwave(c)], glows = new Glows(3)
    const drops = Array.from({ length: 42 }, (_, i) => ({
      angle: rng.range(0, TAU), born: bloom + rng.range(-.02, .19), life: rng.range(.55, .90),
      height: rng.range(.46, 1.32), reach: rng.range(.88, 1.96), size: rng.range(.064, .125), color: c[i % 5 ? 4 : 5],
    }))
    const beads = new Glows(drops.length, { shape: 'puff' }), tails = new Streaks(drops.length)
    root.add(pool, pearl, ...waves.map(wave => wave.mesh), glows.points, tails.mesh, beads.points)
    return { root, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const rise = outCubic(progress(t, 0, .61)), fade = 1 - progress(t, 1.47, duration)
      const retreat = progress(t, 1.47, duration) ** 2
      pool.scale.setScalar(.25 + .75 * rise + .08 * retreat)
      pool.material.uniforms.uTime.value = t
      pool.material.uniforms.uAlpha.value = (.4 + .6 * rise) * fade
      silk.uniforms.uTime.value = t
      silk.uniforms.uAlpha.value = fade
      for (const { mesh, angle, tier, delay, length } of petals) {
        const opened = THREE.MathUtils.smootherstep(t, .31 + tier * .25 + delay, .99 + tier * .22 + delay)
        const rock = .07 * Math.sin((t - bloom) * 9 + delay) * opened * fade
        mesh.rotation.set(.03 + opened * (tier ? .52 : 1.04) + rock + retreat * .32, angle + .16 * rise, 0, 'YXZ')
        const baseRadius = .05 + .10 * opened
        mesh.position.set(Math.sin(mesh.rotation.y) * baseRadius, .07 + tier * .08, Math.cos(mesh.rotation.y) * baseRadius)
        const size = (.10 + .9 * rise) * (tier ? .85 : 1.10) * (1 - .47 * retreat)
        mesh.scale.set(size * (.32 + .68 * opened), size * length, size)
      }
      const pearlY = HIT[1] + .40 * Math.sin(Math.PI * progress(t, bloom, 1.67)) - .84 * (1 - rise)
      pearl.position.y = pearlY
      pearl.scale.setScalar((.25 + .75 * rise) * fade)
      for (const [i, at] of [bloom, bloom + .24].entries()) {
        const k = progress(t, at, at + .85)
        waves[i].set((i ? 1.91 : 2.40) * outCubic(k), .80 * (1 - k) ** 1.3)
      }
      glows.begin(); beads.begin(); tails.begin()
      glows.add(0, pearlY, 0, .4 + rise * .95, c[5], fade * .49)
      const flash = 1 - clamp(Math.abs(t - bloom) / .19)
      glows.add(...HIT, 1.72 * flash, c[6], .85 * flash)
      for (const d of drops) {
        const k = (t - d.born) / d.life
        if (k < 0 || k >= 1) continue
        const at = (u: number): V3 => {
          const r = .34 + d.reach * u
          return [Math.sin(d.angle) * r, .69 * (1 - u) + 4 * d.height * u * (1 - u), Math.cos(d.angle) * r]
        }
        const head = at(k), alpha = Math.min(1, (1 - k) * 4)
        beads.add(...head, d.size, d.color, alpha)
        tails.add(head, at(Math.max(0, k - .065)), d.size * .46, d.color, alpha * .65)
      }
      glows.end(); beads.end(); tails.end()
    } }
  },
}
export default tideLotus
