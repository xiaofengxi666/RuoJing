import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../../effects-2d.ts'
import { CASTER, Glows, HIT, lerp, seedOffset, shader, Streaks, TAU, tint, type Effect3DModule, type V3 } from '../../../effects-3d.ts'
import { envelope, frame, progress, ribbon, shockwave, surface } from './materials.ts'

const azure = ['#182439', '#29455c', '#407896', '#63aed6', '#8ed8ff', '#c1ecff', '#f0fcff']
const stone = ['#252636', '#3d4150', '#585d70', '#7a808d', '#a7a396', '#d4cbbb', '#ece4d6']
const lightningHit = .27
export const lightning: Effect3DModule = {
  meta: frame(.94, azure, 'cast', { hits: [{ at: lightningHit, power: .75 }] }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    // A second discharge follows a different set of forks on the same channel.
    const arcs = Array.from({ length: 2 }, (_, pass) => {
      const group = new THREE.Group(), nodes = Array.from({ length: 15 }, (_, i) => {
        const u = i / 14, w = Math.sin(Math.PI * u)
        return new THREE.Vector3(lerp(CASTER[0], HIT[0], u), HIT[1] + w * rng.range(-.33, .38), w * rng.range(-.24, .24))
      })
      const paths = [nodes, ...[4, 7, 10].map((k, i) => {
        const p = nodes[k], sign = i % 2 ? -1 : 1
        return [p, p.clone().add(new THREE.Vector3(.12, sign * .28, .12)),
          p.clone().add(new THREE.Vector3(.38, sign * .22, .22)), p.clone().add(new THREE.Vector3(.55, sign * .47, .17))]
      })]
      const strokes = paths.map((path, j) => {
        const strip = ribbon(u => {
          const index = Math.min(Math.floor(u * (path.length - 1)), path.length - 2)
          return path[index].clone().lerp(path[index + 1], u * (path.length - 1) - index)
        }, () => new THREE.Vector3(0, j === 0 ? .15 : .065, .015), C, path.length - 1)
        group.add(strip); return strip
      })
      root.add(group)
      return { group, strokes, start: lightningHit + .12 * pass }
    })
    const glow = new Glows(34), wave = shockwave(C)
    const flecks = Array.from({ length: 32 }, () => ({ a: rng.range(0, TAU), reach: rng.range(.55, 1.4), lift: rng.range(-.3, 1.4) }))
    root.add(glow.points, wave.mesh)
    return { root, update(t) {
      root.visible = t < lightning.meta.duration
      for (const arc of arcs) {
        const age = progress(t, arc.start, arc.start + .21)
        arc.group.visible = t >= arc.start && age < 1
        // 电弧按固定节拍明暗闪烁，只取决于 t，逐帧烘焙时也一致
        const flicker = .62 + .38 * Math.abs(Math.sin(t * 97 + arc.start * 31))
        for (const strip of arc.strokes) strip.material.uniforms.uAlpha.value = (1 - age) ** 1.4 * flicker * 1.25
      }
      const charge = progress(t, 0, lightningHit), flash = progress(t, lightningHit, .61)
      glow.begin()
      glow.add(...CASTER, .16 + charge * 1.05, C[5], 1 - flash)
      if (t >= lightningHit) glow.add(...HIT, .35 + (1 - flash) * 1.9, C[6], 1 - flash)
      for (const p of flecks) {
        const age = progress(t, lightningHit, .94), r = p.reach * outCubic(age)
        glow.add(r * Math.cos(p.a), HIT[1] + p.lift * age - .8 * age * age, r * Math.sin(p.a), .11, C[5], envelope(t, .25, .29, .37, .94))
      }
      glow.end()
      wave.set(.2 + flash * 1.25, envelope(t, lightningHit, .30, .34, .61))
    } }
  },
}

export const ward: Effect3DModule = {
  meta: frame(1.35, ['#192931', '#2a414b', '#486377', '#5e95a4', '#8fd9d2', '#c9e0ef', '#f6fff0']),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed), facing = new THREE.Group()
    facing.position.y = 1.45; facing.rotation.set(-.16, .18, -.15)
    const outline = new THREE.Shape()
    outline.moveTo(0, .36); outline.lineTo(-.62, .76); outline.lineTo(-.51, 1.13)
    outline.lineTo(-.13, 1.40); outline.lineTo(.31, 1.24); outline.lineTo(.64, .91)
    outline.lineTo(.28, .65); outline.closePath()
    const petalGeometry = new THREE.ShapeGeometry(outline)
    const crystal = shader(`
      uniform vec3 uBody, uRim, uHot; uniform float uAlpha, uTime, uSeed;
      void main() {
        vec3 n = flatNormal(vView);
        float facets = .5 + .5 * cos(floor(vPos.x * 7. + vPos.y * 3. + uSeed) * 2.);
        float sweep = 1. - smoothstep(.015, .14, abs(fract(vPos.y * .52 - uTime * .9) - .5));
        float trace = 1. - smoothstep(.025, .08, abs(vPos.x + .21 * vPos.y));
        vec3 c = mix(uBody, uRim, .16 + .49 * facets + .12 * abs(n.y));
        gl_FragColor = vec4(mix(c, uHot, min(1., sweep * .65 + trace * .64)), uAlpha * (.56 + .34 * sweep));
      }`, { uBody: tint(C[3]), uRim: tint(C[4]), uHot: tint(C[6]), uAlpha: 0, uTime: 0, uSeed: seedOffset(seed) },
    { side: THREE.DoubleSide, blend: 'alpha' })
    const petals = Array.from({ length: 3 }, (_, i) => {
      const mesh = new THREE.Mesh(petalGeometry, crystal)
      mesh.rotation.z = i * TAU / 3
      facing.add(mesh)
      return mesh
    })
    const ripple = shockwave(C)
    ripple.mesh.position.set(0, 0, .11); ripple.mesh.rotation.x = Math.PI / 2
    const motes = new Glows(38)
    const beads = Array.from({ length: 36 }, (_, i) => ({ a: i * TAU / 36, r: rng.range(1.02, 1.13), size: rng.range(.06, .14) }))
    facing.add(ripple.mesh, motes.points); root.add(facing)
    return { root, face(yaw) { root.rotation.y = yaw }, update(t) {
      root.visible = t < ward.meta.duration
      const open = .08 + .92 * outCubic(progress(t, 0, .25)), fade = 1 - progress(t, .93, 1.35)
      const recoil = Math.sin(Math.PI * progress(t, .55, .85))
      facing.scale.setScalar(open * (1 - recoil * .065))
      crystal.uniforms.uAlpha.value = fade * (.77 + recoil * .23)
      crystal.uniforms.uTime.value = t
      for (const [i, mesh] of petals.entries()) {
        const a = i * TAU / 3
        mesh.rotation.set(.2 * Math.cos(a), .18 * Math.sin(a), a + (1 - open) * .43 + Math.sin(t * 4) * .05)
        mesh.position.set(-Math.sin(a) * .19 * recoil, Math.cos(a) * .19 * recoil, .05 * i)
      }
      ripple.set(.1 + 1.25 * outCubic(progress(t, .55, .98)), envelope(t, .54, .59, .68, .98))
      motes.begin()
      for (const b of beads) {
        const a = b.a + t * .65
        motes.add(Math.cos(a) * b.r, Math.sin(a) * b.r, .08 + Math.sin(3 * a) * .05, b.size, C[5], fade * (.43 + .39 * Math.cos(a * 3)))
      }
      motes.end()
    } }
  },
}

// A chipped block with inset bevels. Each row is offset by half a block.
function blockGeometry() {
  const shape = new THREE.Shape()
  shape.moveTo(-.42, -.19); shape.lineTo(-.34, -.24); shape.lineTo(.36, -.24)
  shape.lineTo(.43, -.13); shape.lineTo(.41, .18); shape.lineTo(.31, .24)
  shape.lineTo(-.38, .22); shape.lineTo(-.44, .12); shape.closePath()
  return new THREE.ExtrudeGeometry(shape, { depth: .43, bevelEnabled: true, bevelThickness: .055,
    bevelSize: .035, bevelSegments: 1, steps: 1 }).translate(0, 0, -.21)
}

export const wall: Effect3DModule = {
  meta: frame(2.15, stone),
  build({ palette, seed }) {
    const root = new THREE.Group(), blocks = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const brick = blockGeometry(), rock = surface(C, seedOffset(seed)), dust = new Glows(50, { shape: 'puff', blend: 'alpha' })
    blocks.rotation.y = -.28
    const courses = Array.from({ length: 4 }, (_, row) => {
      const count = row % 2 ? 4 : 5
      return Array.from({ length: count }, (_, col) => {
        const x = (col - (count - 1) / 2) * .86, y = .25 + row * .47
        const mesh = new THREE.Mesh(brick, rock); blocks.add(mesh)
        return { mesh, x, y, z: rng.range(-.055, .055), angle: rng.range(-.035, .035),
          delay: row * .075 + Math.abs(x) * .045, kick: rng.range(.14, .48) }
      })
    }).flat()
    const puffs = Array.from({ length: 50 }, () => ({ x: rng.range(-2.1, 2.1), z: rng.range(-.45, .55), phase: rng.next(), size: rng.range(.26, .62) }))
    root.add(blocks, dust.points)
    return { root, update(t) {
      root.visible = t < wall.meta.duration
      for (const b of courses) {
        const rise = outCubic(progress(t + .03, b.delay, b.delay + .33))
        const fall = progress(t, 1.4 + .16 * b.kick, 2.12)
        const scale = rise * (1 - fall * fall)
        b.mesh.visible = scale > .003
        b.mesh.position.set(b.x * (1 + fall * .09), b.y * scale + .1 * Math.sin(rise * Math.PI), b.z + b.kick * fall)
        b.mesh.scale.set(1 - .25 * fall, scale, 1 - .2 * fall)
        b.mesh.rotation.set(fall * b.kick, b.angle, b.angle * (1 + fall * 5))
      }
      dust.begin()
      for (const p of puffs) {
        const s = t - (t < 1.35 ? 0 : 1.35) - .20 * p.phase, age = clamp(s / .68)
        dust.add(p.x * (.85 + .21 * age), .09 + age * (.27 + p.phase * .26), p.z * (1 + age), p.size * (.3 + age), C[4], Math.sin(Math.PI * age) * .52)
      }
      dust.end()
    } }
  },
}

export const dash: Effect3DModule = {
  meta: frame(.95, ['#253148', '#37475d', '#57748e', '#83a0bd', '#afc7d8', '#d3e4ec', '#f4f9f8'], 'cast'),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const wakes = Array.from({ length: 4 }, (_, i) => {
      const wave = shockwave(C); wave.mesh.rotation.z = -Math.PI * .49
      wave.mesh.position.set(CASTER[0] + .95 * i, .9 + .10 * i, 0); root.add(wave.mesh); return wave
    })
    const streaks = new Streaks(48), dust = new Glows(48, { blend: 'alpha' })
    const strands = Array.from({ length: 48 }, () => ({ a: rng.range(0, TAU), r: rng.range(.17, .56), lag: rng.range(0, .19), length: rng.range(.38, 1.6) }))
    root.add(streaks.mesh, dust.points)
    return { root, update(t) {
      root.visible = t < dash.meta.duration
      wakes.forEach((wave, i) => {
        const start = i * .084, age = progress(t, start, start + .58)
        wave.set(.1 + outCubic(age) * .8, (1 - age) * progress(t + .02, start, start + .045))
      })
      streaks.begin(); dust.begin()
      for (const p of strands) {
        const age = progress(t, p.lag, p.lag + .56), u = outCubic(age), x = lerp(CASTER[0], .38, u)
        const head: V3 = [x, .95 + Math.sin(p.a) * p.r + .24 * u, Math.cos(p.a) * p.r]
        const intensity = Math.sin(Math.PI * age)
        streaks.add(head, [Math.max(CASTER[0], x - p.length), head[1] - .10, head[2]], .105, C[5], intensity)
        const drift = progress(t, p.lag + .16, p.lag + .78)
        dust.add(CASTER[0] + p.lag * 17, .19 + drift * .43, head[2] * 1.45, .32 + drift * .48, C[3], Math.sin(Math.PI * drift) * .45)
      }
      streaks.end(); dust.end()
    } }
  },
}
