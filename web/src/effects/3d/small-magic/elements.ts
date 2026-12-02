import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../../effects-2d.ts'
import { CASTER, Glows, ground, lerp, NOISE, seedOffset, shader, Streaks, TAU, tint, VARYINGS, type Effect3DModule, type V3 } from '../../../effects-3d.ts'
import { envelope, frame, progress, ribbon, scorch, shockwave, surface } from './materials.ts'

export const flameColors = ['#231823', '#513030', '#9c321e', '#ed561d', '#ff9029', '#ffcf63', '#fff2c6']
const air = ['#263738', '#3e5955', '#70948a', '#9cbdae', '#b9decb', '#dffff0', '#f8ffed']
const green = ['#152f24', '#2c5942', '#4d8951', '#73b74c', '#a7dd58', '#f7d983', '#fff8db']

const FLAME_VERTEX = VARYINGS + NOISE + /* glsl */`
uniform float uTime, uSeed;
void main() {
  float h = uv.y;
  float gust = .8 + .35 * sin(uTime * 13. + h * 4. + uSeed);
  float breakup = noise3(vec3(position.x * 2. + uSeed, h * 5. - uTime * 5., position.z * 2.));
  float radius = (.67 - .62 * h + .27 * sin(h * 3.14)) * gust * (.51 + .93 * breakup);
  vec3 p = vec3(position.x * radius + .3 * h * h * sin(uTime * 11. + uSeed),
    h, position.z * radius + .15 * h * h * cos(uTime * 9. + uSeed));
  vec4 mv = modelViewMatrix * vec4(p, 1.);
  vUv = uv; vPos = p;
  vNormal = normalMatrix * normalize(vec3(position.x, .12, position.z)); vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`

const FLAME = /* glsl */`
uniform vec3 uCoal, uOrange, uHot;
uniform float uTime, uSeed, uStrength;
void main() {
  float h = vUv.y;
  float noise = fbm3(vPos * vec3(6., 3.9, 6.) + vec3(uSeed, -uTime * 6., .0));
  float wisps = noise3(vPos * vec3(16., 5., 16.) + vec3(uSeed * .7, -uTime * 9., 0.));
  float facing = max(0., dot(normalize(vNormal), normalize(vView)));
  float edge = smoothstep(.02, .44, facing);
  float life = 1. - smoothstep(.44, 1., h + .58 * (noise - .5));
  float heat = .98 - .66 * h + .14 * edge + .67 * (noise - .5) + .33 * (wisps - .5);
  vec3 orange = mix(uCoal, uOrange, smoothstep(.14, .73, heat));
  vec3 c = mix(orange, uHot, .86 * smoothstep(.73, 1.14, heat));
  float density = smoothstep(.26, .57, mix(noise, wisps, .34));
  float base = .48 + .52 * smoothstep(0., .13, h);
  gl_FragColor = vec4(c, min(1., uStrength * edge * life * density * base));
}`

const fireHit = .82
export const fire: Effect3DModule = {
  meta: frame(2.22, flameColors, 'cast', { hits: [{ at: fireHit, power: .85 }] }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const core = new THREE.Mesh(new THREE.IcosahedronGeometry(1, 3), shader(`
      uniform vec3 uRed, uGold, uHot; uniform float uTime, uSeed;
      void main() {
        float n = fbm3(vPos * 3.2 + vec3(-uTime * 3., uSeed, 0.));
        float f = max(0., dot(normalize(vNormal), normalize(vView)));
        vec3 c = mix(uRed, uGold, smoothstep(.16, .58, n + .17 * f));
        gl_FragColor = vec4(mix(c, uHot, .86 * smoothstep(.55, .89, n + .17 * f)), 1.);
      }`, { uRed: tint(C[2]), uGold: tint(C[4]), uHot: tint(C[6]), uTime: 0, uSeed: seedOffset(seed) }, { blend: 'solid' }))
    const cinders = new Glows(66), trail = new Streaks(64)
    const shock = shockwave(C), impact = new Glows(47), sparks = new Streaks(46), smoke = new Glows(18, { blend: 'alpha' })
    const heat = new THREE.Mesh(ground(1.45), shader(`
      uniform vec3 uCoal, uRed; uniform float uTime, uAlpha;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float n = fbm3(vec3(p * 3.6, .1 * uTime));
        float falloff = 1. - smoothstep(.22, .94, length(p) + .31 * (n - .5));
        gl_FragColor = vec4(mix(uCoal, uRed, n * (1. - uTime * .38)), falloff * uAlpha);
      }`, { uCoal: tint(C[0]), uRed: tint(C[3]), uTime: 0, uAlpha: 0 }, { blend: 'alpha' }))
    const cylinder = new THREE.CylinderGeometry(1, 1, 1, 16, 10, true)
    const flames = Array.from({ length: 12 }, (_, i) => {
      const angle = i * 2.4 + rng.range(-.35, .35)
      const mesh = new THREE.Mesh(cylinder, shader(FLAME, {
        uCoal: tint(C[2]), uOrange: tint(C[3]), uHot: tint(C[5]),
        uTime: 0, uSeed: seedOffset(seed) + i * 1.2, uStrength: 0,
      }, { blend: 'alpha', vertex: FLAME_VERTEX }))
      mesh.frustumCulled = false
      mesh.rotation.y = angle
      const reach = rng.range(.24, 1.22), height = Math.max(.72, (2.8 - reach) * rng.range(.61, 1.1))
      return { mesh, angle, reach, height, span: rng.range(.64, 1.18), delay: rng.range(0, .055) }
    })
    // 落点烧出一块焦痕，裂缝先透出火光再冷却成炭黑
    const burn = scorch(C, seedOffset(seed) + 3.1, 1.3)
    root.add(burn.mesh, heat, shock.mesh, core, ...flames.map(p => p.mesh), cinders.points, trail.mesh, impact.points, sparks.mesh, smoke.points)
    const motes = Array.from({ length: 64 }, () => ({ angle: rng.range(0, TAU), phase: rng.next(), radius: rng.range(.07, .34), size: rng.range(.08, .23) }))
    const fragments = Array.from({ length: 46 }, () => ({
      angle: rng.range(0, TAU), travel: rng.range(.56, 2.2), lift: rng.range(2, 5.3),
      width: rng.range(.035, .12), life: rng.range(.32, .88),
    }))
    const ash = Array.from({ length: 18 }, () => ({ angle: rng.range(0, TAU), reach: rng.range(.13, .84), height: rng.range(.42, 1.46) }))
    function position(t: number): V3 {
      const u = progress(t, .28, fireHit)
      return [lerp(CASTER[0], 0, u), CASTER[1] + Math.sin(Math.PI * u) * .36, 0]
    }
    return { root, update(t) {
      root.visible = t < fire.meta.duration
      core.visible = t < fireHit
      const p = position(t), charge = progress(t, 0, .28)
      core.position.set(...p); core.scale.setScalar(.07 + charge * .18)
      core.material.uniforms.uTime.value = t
      cinders.begin(); trail.begin()
      if (core.visible) cinders.add(...p, .6 + charge * .75, C[4], .9)
      for (const m of motes) {
        const age = (t * 2.8 + m.phase) % 1, emitted = t - age * .28
        if (emitted >= fireHit) continue
        const base = position(emitted), angle = m.angle + emitted * 3
        const radius = m.radius * (.25 + age)
        const head: V3 = [base[0] - age * .25, base[1] + radius * Math.sin(angle) + age * age * .28, radius * Math.cos(angle)]
        cinders.add(...head, m.size * (1.2 - age), C[age < .5 ? 5 : 3], (1 - age) * charge)
        trail.add(head, [head[0] - .23 * (1 - age), head[1] + .03, head[2]], m.size * .45, C[4], 1 - age)
      }
      cinders.end(); trail.end()
      const s = t - fireHit, flash = envelope(s, 0, .023, .041, .1)
      const pulse = progress(s, 0, .55)
      shock.set(.18 + 1.72 * outCubic(pulse), .47 * envelope(s, 0, .035, .085, .55))
      const embers = .56 * envelope(s, 0, .11, .44, 1.4)
      heat.visible = embers > .002
      heat.position.y = .022
      heat.material.uniforms.uTime.value = s; heat.material.uniforms.uAlpha.value = embers
      burn.set(outCubic(progress(s, 0, .22)), 1 - progress(s, .08, 1.15), .82 * envelope(s, 0, .04, .95, 1.36))
      for (const p of flames) {
        const strength = envelope(s, p.delay, p.delay + .073, p.delay + .3, p.delay + p.span)
        const grow = outCubic(progress(s, p.delay, p.delay + .12)), drift = progress(s, .19, 1.35)
        const reach = p.reach * (.49 + .43 * grow + drift * .21)
        p.mesh.visible = strength > .002
        p.mesh.position.set(Math.cos(p.angle) * reach, .06, Math.sin(p.angle) * reach)
        p.mesh.scale.set(.21 + .26 * grow, p.height * grow * (1 - drift * .56), .21 + .26 * grow)
        p.mesh.material.uniforms.uTime.value = t
        p.mesh.material.uniforms.uStrength.value = strength * 1.38
      }
      impact.begin(); sparks.begin(); smoke.begin()
      impact.add(0, .68, 0, 1.5, C[3], .65 * flash)
      impact.add(.09, .8, .05, .43, C[6], .8 * flash)
      for (const p of fragments) {
        if (s < 0 || s >= p.life) continue
        const at = (age: number): V3 => {
          const reach = outCubic(clamp(age / p.life)) * p.travel
          return [reach * Math.cos(p.angle), .47 + age * (p.lift - 3.9 * age), reach * Math.sin(p.angle)]
        }
        const head = at(s), fade = (1 - s / p.life) ** .9
        sparks.add(head, at(Math.max(0, s - .062)), p.width, C[3], .85 * fade)
        impact.add(...head, p.width * 2.4, C[p.travel > 1.42 ? 4 : 5], fade * .46)
      }
      const smokeAge = progress(s, .18, 1.4)
      for (const p of ash) {
        const r = p.reach * (1 + smokeAge * .36)
        smoke.add(r * Math.cos(p.angle), .47 + p.height * smokeAge, r * Math.sin(p.angle), .36 + .78 * smokeAge,
          C[1], .33 * Math.sin(Math.PI * smokeAge))
      }
      impact.end(); sparks.end(); smoke.end()
    } }
  },
}

export const wind: Effect3DModule = {
  meta: frame(1.45, air, 'cast', { hits: [{ at: .78, power: .65 }] }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const gust = new THREE.Group()
    const bands = Array.from({ length: 3 }, (_, i) => {
      const setback = i * .31
      const band = ribbon(u => {
        const z = 2 * u - 1, crest = 1 - z * z
        return new THREE.Vector3(.39 * crest - .57 * Math.abs(z) - setback,
          .24 + (.55 - .16 * i) * crest + .065 * Math.sin(TAU * u + i), z * (1 + .08 * i))
      }, u => new THREE.Vector3(.14 + .08 * Math.sin(Math.PI * u), .08, .01), C)
      band.renderOrder = i + 1
      gust.add(band); return band
    })
    const lines = new Streaks(43, { blend: 'alpha' })
    const streamers = Array.from({ length: 43 }, () => ({
      lane: rng.range(-1, 1), trail: rng.range(.06, 1.83), length: rng.range(.35, 1.31),
      altitude: rng.range(.02, .82), phase: rng.range(0, TAU), width: rng.range(.026, .066),
    }))
    const leaf = new THREE.CircleGeometry(1, 4).rotateZ(Math.PI / 4)
    const leafMaterial = shader(`
      varying vec3 vLeafColor;
      uniform float uOpacity;
      void main() {
        float vein = 1. - smoothstep(.017, .11, abs(vUv.y - .5));
        gl_FragColor = vec4(vLeafColor * (.77 + .23 * vUv.x + .21 * vein), uOpacity);
      }`, { uOpacity: 0 }, { side: THREE.DoubleSide, blend: 'alpha', vertex: VARYINGS + `
      varying vec3 vLeafColor;
      void main() {
        vUv = uv;
        vLeafColor = instanceColor;
        gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.);
      }` })
    const leaves = new THREE.InstancedMesh(leaf, leafMaterial, 42)
    leaves.frustumCulled = false
    leaves.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    const leafPose = new THREE.Object3D()
    const seeds = Array.from({ length: leaves.count }, (_, i) => {
      const [r, g, b] = C[2 + i % 3]
      leaves.setColorAt(i, new THREE.Color(r / 255, g / 255, b / 255))
      return { lane: rng.range(-1.1, 1.1), lag: rng.range(.03, 1.03), phase: rng.range(0, TAU), size: rng.range(.036, .1) }
    })
    root.add(gust, lines.mesh, leaves)
    return { root, update(t) {
      root.visible = t < wind.meta.duration
      const travel = progress(t, .1, 1.28), strength = envelope(t, 0, .27, .84, 1.44)
      const x = lerp(CASTER[0] + .26, 1.48, travel ** .72), width = .28 + 1.52 * outCubic(travel)
      const height = .65 + .35 * Math.sin(travel * Math.PI)
      gust.position.set(x, .07, 0)
      gust.scale.set(.48 + .65 * outCubic(travel), height, width)
      for (const [i, band] of bands.entries()) band.material.uniforms.uAlpha.value = strength * (.72 - .15 * i)
      lines.begin()
      for (const line of streamers) {
        const undulate = Math.sin(line.phase + t * 11 + line.lane * 4)
        const lag = line.trail * (.28 + .72 * travel), z = line.lane * width + .16 * undulate * travel
        const y = .14 + line.altitude * height + .14 * undulate * (1 - travel)
        const leading = x - lag - .48 * line.lane ** 2
        const length = line.length * (.22 + .78 * travel)
        lines.add([leading, y, z], [leading - length, y * .54, z + .61 * line.lane * travel],
          line.width, C[line.altitude < .34 ? 4 : 6], strength * (.74 + .24 * undulate))
      }
      lines.end()
      leafMaterial.uniforms.uOpacity.value = .94 * strength
      for (const [i, m] of seeds.entries()) {
        const curl = m.phase + t * (8 + 2 * m.lag), spread = width * m.lane
        const size = m.size * strength
        leafPose.position.set(x - m.lag * (1.2 + travel), .18 + (.54 + .41 * Math.sin(curl)) * height, spread + .2 * Math.cos(curl))
        leafPose.rotation.set(curl, m.phase - 3 * t, curl * .66)
        leafPose.scale.set(size * 1.7, size, 1)
        leafPose.updateMatrix()
        leaves.setMatrixAt(i, leafPose.matrix)
      }
      leaves.instanceMatrix.needsUpdate = true
    } }
  },
}

// A folded leaf on each side of a tapered stem, grown in local coordinates.
function sprigGeometry() {
  const points: number[] = [], faces: number[] = []
  const tri = (a: V3, b: V3, c: V3) => { const i = points.length / 3; points.push(...a, ...b, ...c); faces.push(i, i + 1, i + 2) }
  tri([-.045, 0, 0], [.045, 0, 0], [.06, 1.2, 0])
  for (let i = 0; i < 6; i++) {
    const y = .11 + i * .17, angle = i * 2.4, w = .205 - i * .012
    const dx = Math.cos(angle), dz = Math.sin(angle)
    const base: V3 = [0, y, 0], tip: V3 = [dx * w * 3.35, y + .25, dz * w * 3.35]
    const mid: V3 = [dx * w * 1.65, y + .21, dz * w * 1.65]
    for (const sign of [-1, 1]) {
      const inner: V3 = [dx * w - sign * dz * w * .72, y + .10, dz * w + sign * dx * w * .72]
      const outer: V3 = [dx * w * 2.25 - sign * dz * w, y + .19, dz * w * 2.25 + sign * dx * w]
      tri(base, mid, inner); tri(mid, outer, inner); tri(mid, tip, outer)
    }
  }
  const geo = new THREE.BufferGeometry()
  geo.setAttribute('position', new THREE.Float32BufferAttribute(points, 3))
  geo.setIndex(faces); geo.computeVertexNormals()
  return geo
}

function blossomGeometry() {
  const positions: number[] = [], indices: number[] = []
  for (let i = 0; i < 5; i++) {
    const angle = i * TAU / 5, x = Math.cos(angle), z = Math.sin(angle), start = positions.length / 3
    const point = (r: number, y: number, w: number) => positions.push(r * x - w * z, y, r * z + w * x)
    point(.06, 0, 0)
    point(.49, .18, -.26)
    point(.83, .15, -.23)
    point(1, .23, 0)
    point(.83, .15, .23)
    point(.49, .18, .26)
    point(.66, .26, 0)
    for (let j = 0; j < 6; j++) indices.push(start + 6, start + (j + 1) % 6, start + j)
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geometry.setIndex(indices); geometry.computeVertexNormals()
  return geometry
}

export const growth: Effect3DModule = {
  meta: frame(2.5, green, 'cast'),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const wave = shockwave(C), pollen = new Glows(73), stream = new Streaks(72), crowns = new Glows(9, { blend: 'alpha' })
    const leaf = sprigGeometry(), petals = blossomGeometry(), mat = surface(C, seedOffset(seed))
    const bed = new THREE.Mesh(ground(2.01), shader(`
      uniform vec3 uGreen, uGold;
      uniform float uReach, uAlpha, uSeed;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p), a = atan(p.y, p.x);
        float noise = fbm3(vec3(p * 5., uSeed));
        float veins = pow(.5 + .5 * cos(5. * a - 13. * r + noise * 4.), 13.);
        float boundary = 1. - smoothstep(uReach - .11, uReach + .03, r + (noise - .5) * .17);
        float edge = 1. - smoothstep(.02, .067, abs(r - uReach + .06));
        float intensity = .24 * noise + .35 * veins * smoothstep(.05, .23, r) + .29 * edge * noise;
        gl_FragColor = vec4(mix(uGreen, uGold, .63 * max(veins, edge)), intensity * boundary * uAlpha);
      }`, { uGreen: tint(C[3]), uGold: tint(C[5]), uReach: 0, uAlpha: 0, uSeed: seedOffset(seed) }, { blend: 'alpha' }))
    bed.position.y = .018
    const petalMaterial = shader(`
      uniform vec3 uCenter, uPetal;
      void main() {
        float tip = smoothstep(.11, .91, length(vPos.xz));
        vec3 normal = flatNormal(vView);
        float shade = .76 + .24 * abs(dot(normal, normalize(vec3(-.4, .85, .4))));
        gl_FragColor = vec4(mix(uCenter, uPetal, tip) * shade, 1.);
      }`, { uCenter: tint(C[5]), uPetal: tint(C[6]) }, { blend: 'solid', side: THREE.DoubleSide })
    root.add(bed, wave.mesh, pollen.points, stream.mesh, crowns.points)
    const plants = Array.from({ length: 21 }, (_, i) => {
      const a = i * 2.4 + rng.range(-.18, .18), radius = Math.sqrt(i / 21) * 1.57
      const stem = new THREE.Group()
      stem.position.set(radius * Math.cos(a), .02, radius * Math.sin(a))
      stem.rotation.y = a
      stem.add(new THREE.Mesh(leaf, mat)); root.add(stem)
      const flower = i % 5 < 2 ? new THREE.Mesh(petals, petalMaterial) : null
      if (flower) { flower.position.set(.055, 1.16, 0); flower.rotation.x = rng.range(-.45, .45); stem.add(flower) }
      return { stem, flower, delay: .18 + radius * .39, height: rng.range(.61, 1.18) * (1.3 - .26 * radius), lean: rng.range(-.27, .27) }
    })
    const seeds = Array.from({ length: 72 }, () => ({ a: rng.range(0, TAU), offset: rng.next(), radius: rng.range(.08, 1.7), size: rng.range(.08, .23) }))
    return { root, update(t) {
      root.visible = t < growth.meta.duration
      const reach = outCubic(progress(t, .17, 1.35)), fade = 1 - progress(t, 1.78, 2.5)
      wave.set(.10 + 1.94 * reach, envelope(t, .13, .29, .45, 1.31) * .76)
      bed.material.uniforms.uReach.value = .88 * reach
      bed.material.uniforms.uAlpha.value = envelope(t, .08, .42, 1.54, 2.48)
      bed.visible = t > .08 && t < 2.48
      crowns.begin()
      for (const plant of plants) {
        const size = outCubic(progress(t, plant.delay, plant.delay + .65)) * fade
        plant.stem.visible = size > .002
        plant.stem.scale.set(.86 * size, plant.height * size, .86 * size)
        plant.stem.rotation.z = plant.lean + .085 * Math.sin(t * 3.5 + plant.delay * 8)
        if (plant.flower) {
          const open = outCubic(progress(t, plant.delay + .36, plant.delay + .81))
          plant.flower.visible = open > .002
          plant.flower.scale.setScalar(.26 * open)
          crowns.add(plant.stem.position.x, .08 + plant.height * size * 1.12, plant.stem.position.z, .48 * open, C[5],
            .64 * envelope(t, plant.delay + .32, plant.delay + .72, 1.56, 2.43))
        }
      }
      crowns.end(); pollen.begin(); stream.begin()
      pollen.add(...CASTER, .31 + .3 * progress(t, 0, .11), C[5], .64 * envelope(t, -.06, .11, .19, .43))
      for (const m of seeds) {
        const u = (t * .79 + m.offset) % 1, a = m.a + u * 1.19
        const pollenRadius = m.radius * reach * (.64 + .35 * u)
        pollen.add(Math.cos(a) * pollenRadius, .22 + u * 1.9, Math.sin(a) * pollenRadius, m.size,
          C[m.offset < .27 ? 4 : m.offset < .76 ? 5 : 6], Math.sin(Math.PI * u) * progress(t, .17, .56) * fade)
        const along = (2.05 * t + m.offset) % 1, emitted = t - along / 2.05
        if (emitted >= 0 && emitted < 1.3) {
          const side = Math.sin(along * Math.PI) * m.radius * .16, angle = m.a + along * 4
          const head: V3 = [lerp(CASTER[0], 0, along), lerp(CASTER[1], .19, along) + Math.sin(along * Math.PI) * .42 + side * Math.cos(angle), side * Math.sin(angle)]
          stream.add(head, [head[0] - .16, head[1] + .035, head[2]], m.size * .51, C[m.offset < .65 ? 4 : 6],
            Math.sin(Math.PI * along) * (1 - progress(emitted, 1.1, 1.3)))
        }
      }
      pollen.end(); stream.end()
    } }
  },
}
