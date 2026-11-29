import * as THREE from 'three'
import { outCubic, ramp, random } from '../../../effects-2d.ts'
import { Glows, ground, lerp, NOISE, seedOffset, shader, Streaks, TAU, tint, VARYINGS, type Effect3DModule, type V3 } from '../../../effects-3d.ts'
import galeTornado from '../gale-tornado.ts'
import { flameColors } from './elements.ts'
import { dial, envelope, frame, progress, shockwave, surface } from './materials.ts'

const eruption = .86
export const explosion: Effect3DModule = {
  meta: frame(2.9, flameColors, 'ground', { hits: [{ at: eruption, power: 1.7, crit: true }], unit: 38 }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const seals = [dial(C, 6, rng.next()), dial(C, 4, rng.next()), dial(C, 6, rng.next())]
    seals[1].mesh.position.y = 1.44
    seals[2].mesh.position.y = 3.51
    const shock = shockwave(C), sparks = new Glows(83), smoke = new Glows(36, { blend: 'alpha', shape: 'puff' })
    const embers = new Streaks(80), descent = new Streaks(6)
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 24, 1, true), shader(`
      uniform vec3 uHot, uFire;
      uniform float uAlpha, uAge;
      void main() {
        float filaments = pow(.5 + .5 * cos(TAU * (6. * vUv.x + vUv.y - uAge * 4.)), 3.);
        float vertical = smoothstep(0., .10, vUv.y) * (1. - smoothstep(.81, 1., vUv.y));
        float silhouette = abs(dot(normalize(vNormal), normalize(vView)));
        gl_FragColor = vec4(mix(uFire, uHot, filaments), uAlpha * vertical * (.28 + .72 * filaments) * silhouette);
      }`, { uHot: tint(C[6]), uFire: tint(C[3]), uAlpha: 0, uAge: 0 }))
    const cloud = new THREE.Group()
    const soot = shader(`
      uniform vec3 uSoot, uCoal, uFire, uGold, uHot;
      uniform float uTime, uSeed, uAlpha;
      void main() {
        vec3 roll = vPos * vec3(3.4, 4.7, 3.3) + vec3(uSeed, -uTime * 2.6, .57 * uTime);
        float churn = fbm3(roll), grain = noise3(roll * 2.8);
        float facing = max(0., dot(normalize(vNormal), normalize(vView)));
        float heat = .99 - uTime * .9 + 1.08 * (churn - .47) + .28 * (grain - .48) - .17 * vPos.y;
        vec3 c = mix(uSoot, uCoal, smoothstep(.13, .34, heat));
        c = mix(c, uFire, smoothstep(.41, .60, heat));
        c = mix(c, uGold, smoothstep(.58, .91, heat));
        c = mix(c, uHot, .72 * smoothstep(.89, 1.23, heat));
        float dust = smoothstep(.22, .62, churn + .11 * grain);
        float edge = smoothstep(.03, .33, facing) * (.42 + .58 * dust);
        gl_FragColor = vec4(c, min(1., uAlpha * edge * (1.02 + .25 * facing)));
      }`, { uSoot: tint(C[0]), uCoal: tint(C[2]), uFire: tint(C[3]), uGold: tint(C[5]), uHot: tint(C[6]),
      uTime: 0, uSeed: seedOffset(seed), uAlpha: 0 },
    { blend: 'alpha', vertex: VARYINGS + NOISE + `
      uniform float uTime, uSeed;
      void main() {
        vUv = uv; vPos = position;
        float billow = fbm3(position * 3.4 + vec3(uSeed, -uTime * 1.65, .3));
        vec3 p = position * (.76 + .46 * billow);
        vec4 mv = modelViewMatrix * vec4(p, 1.);
        vNormal = normalMatrix * normal; vView = -mv.xyz; gl_Position = projectionMatrix * mv;
      }` })
    const sphere = new THREE.IcosahedronGeometry(1, 4)
    const profiles = [
      { reach: .06, rise: 1.52, width: 1.62, height: .68, delay: 0 },
      { reach: .08, rise: .66, width: .63, height: 1.31, delay: .018 },
      ...Array.from({ length: 5 }, () => ({ reach: rng.range(.63, 1.38), rise: rng.range(.49, 1.15),
        width: rng.range(.48, .84), height: rng.range(.57, .98), delay: rng.range(.046, .16) })),
    ]
    const plumes = profiles.map((profile, i) => {
      const material = i === 0 ? soot : soot.clone(), mesh = new THREE.Mesh(sphere, material)
      const a = TAU * i / profiles.length + rng.range(-.31, .31)
      material.uniforms.uSeed.value = seedOffset(seed) + i * 4.9
      mesh.rotation.z = -.22 * Math.cos(a)
      mesh.rotation.x = .22 * Math.sin(a)
      cloud.add(mesh)
      return { ...profile, mesh, x: Math.cos(a), z: Math.sin(a) }
    })
    const debris = Array.from({ length: 80 }, () => ({ a: rng.range(0, TAU), speed: rng.range(.58, 4.3), lift: rng.range(.8, 4.5), phase: rng.next() }))
    const ash = Array.from({ length: 36 }, () => ({ a: rng.range(0, TAU), r: rng.range(.32, 1.42), rise: rng.range(.33, 1.29), size: rng.range(.43, 1.46) }))
    root.add(...seals.map(seal => seal.mesh), shock.mesh, shaft, cloud, sparks.points, smoke.points, descent.mesh, embers.mesh)
    return { root, update(t) {
      root.visible = t < explosion.meta.duration
      const charge = progress(t, .02, eruption), s = t - eruption, swell = outCubic(progress(s, 0, .46))
      seals[0].set(.31 + 1.97 * outCubic(charge), envelope(t, -.16, .39, eruption + .19, 1.72) * .94, t * .83)
      seals[1].set(.26 + 1.34 * charge, .63 * envelope(t, .15, .51, eruption, 1.14), t * -.92)
      seals[2].set(.23 + 1.16 * charge, .64 * envelope(t, .25, .60, eruption, 1.16), t * .38)
      const drop = progress(t, .63, eruption), shaftAlpha = envelope(t, .65, .81, .91, 1.08)
      shaft.visible = shaftAlpha > .002
      shaft.position.y = lerp(2.84, 1.89, drop)
      shaft.scale.set(.22 + swell * .22, lerp(1.38, 3.76, drop), .22 + swell * .22)
      shaft.material.uniforms.uAlpha.value = shaftAlpha * .66
      shaft.material.uniforms.uAge.value = t
      descent.begin()
      for (let i = 0; i < 6; i++) {
        const a = i * TAU / 6 + t * 17, x = .13 * Math.cos(a), z = .13 * Math.sin(a)
        descent.add([x, lerp(2.9, .22, drop), z], [-.3 * x, 3.76, -.3 * z], .024 + .016 * charge, C[i % 2 ? 6 : 5], shaftAlpha * .82)
      }
      descent.end()
      shock.set(.35 + 2.44 * outCubic(progress(s, 0, .72)), envelope(s, 0, .048, .10, .71))
      cloud.visible = s > 0 && s < 2.04
      for (const { mesh, x, z, delay, rise, reach, width, height } of plumes) {
        const age = s - delay, grown = outCubic(progress(age, 0, .43))
        const opacity = envelope(age, 0, .15, .86, 2.04 - delay)
        mesh.visible = opacity > .002
        mesh.material.uniforms.uTime.value = Math.max(0, age)
        mesh.material.uniforms.uAlpha.value = opacity
        const spread = reach * grown * (1 + .13 * Math.max(0, age))
        mesh.position.set(x * spread, .27 + grown * rise + .37 * Math.max(0, age), z * spread)
        mesh.scale.set(width * grown, height * grown, width * grown * .96)
      }
      sparks.begin(); embers.begin()
      const flash = envelope(s, -.035, .042, .088, .29)
      sparks.add(0, .81 + swell, 0, .66 + 2.4 * swell, C[6], flash)
      sparks.add(0, .44, 0, .85 + 3.76 * swell, C[4], flash * .82)
      for (const p of debris) {
        const a = p.a + Math.min(t, eruption) * 2.2
        if (s < 0) {
          const r = (.22 + .58 * (1 - charge)) * p.speed
          sparks.add(r * Math.cos(a), .12 + p.phase * charge * 1.8, r * Math.sin(a), .06 + .07 * p.phase, C[5], charge * .77)
        } else {
          const at = (age: number): V3 => {
            const r = p.speed * (1 - Math.exp(-1.8 * age)) / 1.8
            return [r * Math.cos(a), .25 + p.lift * age - 3.46 * age ** 2, r * Math.sin(a)]
          }
          const head = at(s), fade = 1 - progress(s, .28, .81 + .64 * p.phase)
          if (head[1] > 0) {
            embers.add(head, at(Math.max(0, s - .10)), .037 + .055 * p.phase, C[s < .19 ? 6 : 4], fade)
            sparks.add(...head, .07 + .08 * p.phase, C[5], fade * .69)
          }
        }
      }
      sparks.end(); embers.end()
      smoke.begin()
      const ashAge = progress(s, .33, 2.04), alpha = envelope(s, .37, .89, 1.41, 2.04)
      for (const p of ash) {
        const a = p.a + ashAge * .58, r = p.r * (.56 + ashAge * .97)
        smoke.add(r * Math.cos(a), 1.38 + ashAge * p.rise + s * .25, r * Math.sin(a),
          p.size * (.54 + ashAge * .73), C[p.r < .8 ? 0 : 1], alpha * .57)
      }
      smoke.end()
    } }
  },
}

const violet = ['#0c091a', '#2a193f', '#592b73', '#9949d8', '#df76e9', '#ffc88d', '#fff1e5']
const collapseStart = 1.63, collapseEnd = 2.01, singularityBurst = 2.16

const SINGULARITY_RIFT = /* glsl */`
uniform vec3 uShadow, uViolet, uRose, uGold, uWhite;
uniform float uSpread, uFlash, uSplit, uAlpha, uSeed;

float jag(float x, float seed) {
  float cell = floor(x);
  return mix(hash21(vec2(cell, seed)), hash21(vec2(cell + 1., seed)), fract(x)) - .5;
}
float etchedLine(float d, float w) {
  return 1. - smoothstep(w, w + max(.006, fwidth(d)), abs(d));
}
float branch(vec2 p, float span, float slope, float seed) {
  float end = span * uSpread;
  float lengthMask = smoothstep(-.025, .05, p.x) * (1. - smoothstep(end * .6, end + .005, p.x));
  float y = p.y - slope * p.x - .15 * jag(p.x * 7.8, seed) * smoothstep(0., .3, p.x);
  return etchedLine(y, .009 + .016 * uFlash) * lengthMask;
}
float plate(vec2 p, float span, float peak) {
  float t = p.x / span;
  float ridge = peak * max(0., 1. - abs(2.4 * t - .83));
  float ends = smoothstep(0., .07, t) * (1. - smoothstep(.85, 1., t));
  return ends * smoothstep(-.01, .03, p.y) * (1. - smoothstep(ridge - .015, ridge + .015, p.y));
}
void main() {
  vec2 p = vPos.xy;
  float x = p.x, along = abs(x) / (x < 0. ? 2.44 : 2.22);
  float reach = mix(.12, 1., uSpread);
  float tip = 1. - smoothstep(reach * .76, reach, along);
  float jitter = .23 * jag(x * 5.3, uSeed) * smoothstep(.04, .57, abs(x));
  float y = p.y - .255 * x - jitter;
  float teeth = .75 + .5 * jag(x * 8.6, uSeed + 14.1);
  float breadth = (.039 + .27 * uFlash + .09 * uSplit) * (1. - .77 * clamp(along, 0., 1.)) * teeth;
  float opening = y - .25 * breadth;
  float hollow = etchedLine(opening, breadth) * tip;
  float upper = etchedLine(opening - breadth, .008 + .012 * uFlash) * tip;
  float lower = etchedLine(opening + breadth, .008 + .019 * uFlash) * tip;
  float heart = etchedLine(opening + .18 * breadth, .009 + .31 * breadth * uFlash) * tip;
  float glow = (1. - smoothstep(.01, .17 + .26 * uFlash, abs(opening))) * tip;
  float branches = max(
    .86 * branch(vec2(-x - .18, y - .023), 1.49, .62, uSeed + 7.1),
    max(branch(vec2(x - .28, y), 1.36, .61, uSeed + 8.3),
      .68 * branch(vec2(x - .65, y + .07), 1.12, -.66, uSeed + 3.7)));
  float plates = max(
    plate(vec2(-x - .14, y - breadth * .45), 1.88, .48) * .84,
    max(plate(vec2(x - .26, -y - breadth * .61), 1.71, .46),
      plate(vec2(x - .37, y - breadth * .9), 1.47, .34) * .65)) * uSplit;
  float edges = max(max(upper, lower), branches);
  float glint = max(heart, max(lower * .79, branches * .48) * uFlash);
  vec3 color = mix(uShadow, uViolet, plates * .50);
  color = mix(color, mix(uViolet, uRose, max(upper, branches)), max(edges, .27 * glow));
  color = mix(color, uGold, glint * (.25 + .46 * uFlash));
  color = mix(color, uWhite, glint * (.24 + .71 * uFlash));
  float opacity = max(max(edges * .90, heart * (.36 + .60 * uFlash)), max(.60 * hollow, .76 * plates))
    + glow * (.20 + .35 * uFlash);
  gl_FragColor = vec4(color, min(1., opacity) * uAlpha);
}`

export const singularity: Effect3DModule = {
  meta: frame(3.1, violet, 'ground', { hits: [{ at: singularityBurst, power: 1.15 }] }),
  build({ palette, seed }) {
    const root = new THREE.Group(), well = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const centerY = 1.26
    well.position.y = centerY
    const core = new THREE.Mesh(new THREE.SphereGeometry(.59, 40, 28), shader(`
      uniform vec3 uDark, uHot;
      void main() {
        float rim = pow(1. - max(0., dot(normalize(vNormal), normalize(vView))), 4.8);
        gl_FragColor = vec4(mix(uDark * .19, uHot, rim), 1.);
      }`, { uDark: tint(C[0]), uHot: tint(C[3]) }, { blend: 'solid' }))
    const disk = new THREE.Mesh(ground(2.08), shader(`
      uniform vec3 uCool, uRose, uGold, uWhite; uniform float uTime, uSeed, uSqueeze;
      void main() {
        vec2 p = vUv * 2. - 1.; float r = length(p), a = atan(p.y,p.x);
        float twist = a - uTime * 2.3 / (.25 + r) + 9. * r;
        float filaments = fbm3(vec3(cos(twist)*2.8, sin(twist)*2.8, r*19. + uSeed));
        float inner = smoothstep(.251,.302,r), outer = 1. - smoothstep(.46,.98,r + (filaments-.5)*.24);
        float heat = (1. - smoothstep(.28,.84,r))*.64 + filaments*.62 + p.x*.10 + .16 * uSqueeze;
        vec3 c = mix(uCool, uRose, smoothstep(.25,.65,heat));
        c = mix(c, uGold, smoothstep(.60,.86,heat));
        c = mix(c, uWhite, smoothstep(.85,1.04,heat));
        gl_FragColor = vec4(c, inner*outer*(.13 + .87*smoothstep(.20,.72,filaments)));
      }`, { uCool: tint(C[3]), uRose: tint(C[4]), uGold: tint(C[5]), uWhite: tint(C[6]), uTime: 0, uSeed: seedOffset(seed), uSqueeze: 0 },
    { side: THREE.DoubleSide, blend: 'alpha' }))
    disk.rotation.z = -.17; disk.rotation.x = .18
    // Light from the far side curls over the silhouette, with the center still occluding it.
    const lens = new THREE.Mesh(new THREE.TorusGeometry(.60, .022, 8, 72, Math.PI * 1.18),
      shader('uniform vec3 uHot; void main(){ gl_FragColor = vec4(uHot, .61); }', { uHot: tint(C[4]) }))
    lens.rotation.z = -.25; lens.scale.y = 1.08
    const dust = new Streaks(68), jets = new Streaks(48), flash = new Glows(54), infall = new Streaks(42)
    const shock = shockwave(C)
    shock.mesh.material.uniforms.uColor.value = tint(C[4])
    shock.mesh.material.uniforms.uWidth.value = .15
    const imprint = new THREE.Mesh(ground(2.38), shader(`
      uniform vec3 uViolet, uBright;
      uniform float uAlpha, uAge, uSeed;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p), a = atan(p.y, p.x) + 2.4 * r + .6 * uAge;
        float streak = fbm3(vec3(vec2(cos(a), sin(a)) * 3.4, r * 12. + uSeed));
        float inner = (1. - smoothstep(.25, .67, r)) * .17;
        float outer = (1. - smoothstep(.028, .13, abs(r - .71 + .1 * streak))) * streak;
        gl_FragColor = vec4(mix(uViolet, uBright, outer), (inner + .58 * outer) * uAlpha);
      }`, { uViolet: tint(C[3]), uBright: tint(C[4]), uAlpha: 0, uAge: 0, uSeed: seedOffset(seed) }, { blend: 'alpha' }))
    imprint.position.y = .022
    const rift = new THREE.Mesh(new THREE.PlaneGeometry(5.12, 2.50), shader(SINGULARITY_RIFT, {
      uShadow: tint(C[0]), uViolet: tint(C[3]), uRose: tint(C[4]), uGold: tint(C[5]), uWhite: tint(C[6]),
      uSpread: 0, uFlash: 0, uSplit: 0, uAlpha: 0, uSeed: seedOffset(seed),
    }, { side: THREE.DoubleSide, blend: 'alpha' }))
    rift.position.y = centerY
    rift.renderOrder = 2
    jets.mesh.renderOrder = 3
    flash.points.renderOrder = 4
    const bits = Array.from({ length: 68 }, () => ({ a: rng.range(0, TAU), start: rng.next(), h: rng.range(-.55, .65), size: rng.range(.04, .11) }))
    const falling = Array.from({ length: 42 }, () => ({
      angle: rng.range(0, TAU), reach: rng.range(1.24, 2.68), height: rng.range(-.76, .82), delay: rng.range(0, .19), width: rng.range(.026, .06),
    }))
    const expelled = Array.from({ length: 48 }, () => ({
      angle: rng.range(0, TAU), reach: rng.range(1.0, 2.46), lift: rng.range(-1.14, 1.26),
      delay: rng.range(0, .095), life: rng.range(.41, .77), size: rng.range(.024, .086),
    }))
    const fracture = new THREE.IcosahedronGeometry(1, 0)
    const fractureSurface = shader(`
      uniform vec3 uShade, uStone, uRim, uHot;
      uniform float uAlpha, uHeat;
      void main() {
        vec3 n = flatNormal(vView);
        vec3 c = facet(n, normalize(vView), uShade, uStone, uRim, uRim, 60.);
        float seam = smoothstep(.4, .83, abs(vPos.y - .48 * vPos.x));
        gl_FragColor = vec4(mix(c, mix(uRim, uHot, uHeat), seam * .77), uAlpha);
      }`, { uShade: tint(C[0]), uStone: tint(C[1]), uRim: tint(C[4]), uHot: tint(C[5]), uAlpha: 0, uHeat: 0 }, { blend: 'alpha' })
    const fragments = Array.from({ length: 14 }, (_, i) => {
      const mesh = new THREE.Mesh(fracture, fractureSurface)
      const angle = TAU * i / 14 + rng.range(-.24, .24)
      mesh.renderOrder = 3
      root.add(mesh)
      return { mesh, angle, reach: rng.range(1.29, 2.23), lift: rng.range(-1.05, 1.17),
        width: rng.range(.075, .16), delay: rng.range(0, .094), roll: rng.range(-7, 7) }
    })
    well.add(core, disk, lens, dust.mesh)
    root.add(imprint, shock.mesh, well, infall.mesh, rift, jets.mesh, flash.points)
    return { root, face(yaw) { rift.rotation.y = yaw }, update(t) {
      root.visible = t < singularity.meta.duration
      const collapse = progress(t, collapseStart, collapseEnd)
      const scale = (.14 + .86 * outCubic(progress(t, 0, .64))) * (1 - collapse ** 2.15)
      well.visible = scale > .002
      well.scale.setScalar(scale)
      disk.material.uniforms.uTime.value = t + .88 * collapse ** 2
      disk.material.uniforms.uSqueeze.value = collapse
      imprint.visible = t < collapseEnd
      imprint.material.uniforms.uAlpha.value = scale * .86
      imprint.material.uniforms.uAge.value = t
      dust.begin()
      for (const bit of bits) {
        const u = (t * .68 + bit.start) % 1
        const at = (v: number): V3 => {
          const a = bit.a + 5 * v * v + t, r = lerp(2.42, .46, v)
          return [Math.cos(a) * r, bit.h * (1 - v) + .16 * Math.cos(a) * r, Math.sin(a) * r]
        }
        dust.add(at(u), at(Math.max(0, u - .045)), bit.size, C[4], Math.sin(Math.PI * u) * (1 - .49 * collapse))
      }
      dust.end()
      infall.begin()
      for (const m of falling) {
        const age = progress(t, collapseStart + m.delay, collapseEnd)
        if (age <= 0 || age >= 1) continue
        const at = (u: number): V3 => {
          const r = lerp(m.reach, .043, u ** 2.15), a = m.angle + 1.72 * u ** 2
          return [Math.cos(a) * r, centerY + m.height * (1 - u), Math.sin(a) * r]
        }
        infall.add(at(age), at(Math.max(0, age - .17)), m.width, C[m.height > .25 ? 5 : 4], Math.sin(Math.PI * age) ** .48)
      }
      infall.end()

      const sinceBurst = t - singularityBurst
      const wave = outCubic(progress(sinceBurst, 0, .62))
      const flare = envelope(sinceBurst, -.024, .017, .044, .19)
      const seam = envelope(sinceBurst, -.025, .023, .23, .91)
      rift.visible = seam > .002
      rift.material.uniforms.uSpread.value = outCubic(progress(sinceBurst, -.02, .125))
      rift.material.uniforms.uFlash.value = flare
      rift.material.uniforms.uSplit.value = envelope(sinceBurst, -.018, .068, .19, .48)
      rift.material.uniforms.uAlpha.value = seam
      shock.set(.21 + 2.48 * wave, .86 * envelope(sinceBurst, .018, .11, .23, .65))

      const pinch = envelope(t, collapseEnd - .035, collapseEnd + .023, singularityBurst, singularityBurst + .041)
      const fractureAlpha = envelope(sinceBurst, .018, .082, .32, .85)
      const strain = envelope(t, collapseStart, 1.80, 1.95, collapseEnd)
      fractureSurface.uniforms.uAlpha.value = Math.max(strain * .86, fractureAlpha)
      fractureSurface.uniforms.uHeat.value = flare
      for (const { mesh, angle, reach, lift, width, delay, roll } of fragments) {
        const age = sinceBurst - delay
        mesh.visible = strain > .002 || (age > 0 && fractureAlpha > .002)
        if (!mesh.visible) continue
        const u = age < 0 ? 1 - collapse ** 2.35 : outCubic(progress(age, 0, .62))
        const a = angle + .75 + (age < 0 ? (1 - u) * 1.36 : -u * .48)
        const r = reach * u
        mesh.position.set(r * Math.cos(a), centerY + lift * u - .33 * Math.max(0, age), r * Math.sin(a))
        mesh.rotation.set(angle + t * roll, t * 3.4 + angle, roll - t * 2.8)
        const size = width * (.24 + .76 * u) * (1 - .55 * progress(age, .26, .75))
        mesh.scale.set(size, size * 1.72, size * .66)
      }

      flash.begin(); jets.begin()
      flash.add(0, centerY, 0, .31, C[6], pinch)
      flash.add(0, centerY, 0, .72, C[4], pinch * .47)
      flash.add(0, centerY, .016, 1.76 + .34 * wave, C[6], flare)
      flash.add(0, centerY, .016, 3.32 + .42 * wave, C[4], flare * .92)
      for (const m of expelled) {
        const age = sinceBurst - m.delay
        if (age <= 0 || age >= m.life) continue
        const at = (s: number): V3 => {
          const u = outCubic(progress(s, 0, m.life)), r = .045 + m.reach * u
          return [Math.cos(m.angle) * r, Math.max(.06, centerY + m.lift * u - s * s * 1.21), Math.sin(m.angle) * r]
        }
        const head = at(age), heat = age / m.life, opacity = (1 - heat) ** 1.3
        jets.add(head, at(Math.max(0, age - .12)), m.size, C[heat < .23 ? 6 : heat < .5 ? 5 : 4], opacity)
        flash.add(...head, m.size * 2.5, C[heat < .32 ? 5 : 4], opacity * .8)
      }
      flash.end(); jets.end()
    } }
  },
}

const STORM_CLOUD = /* glsl */`
uniform vec3 uShade, uLight;
uniform float uTime, uAlpha, uSeed;
void main() {
  vec2 p = vUv * 2. - 1.;
  float radius = length(p), angle = atan(p.y, p.x) - uTime * 2.4;
  float twist = angle + 2.8 * radius;
  float cloud = fbm3(vec3(vec2(cos(twist), sin(twist)) * (1.6 + 2.5 * radius), 6. * radius + uSeed));
  float streak = .5 + .5 * cos(16. * radius + 2. * angle + 2.8 * cloud);
  float edge = 1. - smoothstep(.52, .99, radius + .29 * (cloud - .52));
  float volume = edge * smoothstep(.17, .68, cloud);
  float threads = smoothstep(.68, .94, streak) * volume;
  gl_FragColor = vec4(mix(uShade, uLight, .27 * cloud + .68 * threads), uAlpha * min(1., volume + .45 * threads));
}`

export const tornado: Effect3DModule = {
  meta: frame(3, ['#1d283b', '#35435a', '#52627b', '#71829c', '#9faec2', '#cad6e2', '#f1f7fb'], 'ground',
    { hits: [{ at: .76, power: .45 }, { at: 1.28, power: .45 }, { at: 1.8, power: .5 }], unit: 36 }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const funnel = galeTornado.build({ palette, seed }), gravel = new THREE.Group()
    const cloud = new THREE.Mesh(ground(2.67), shader(STORM_CLOUD, {
      uShade: tint(C[1]), uLight: tint(C[5]), uTime: 0, uAlpha: 0, uSeed: seedOffset(seed),
    }, { side: THREE.DoubleSide, blend: 'alpha' }))
    cloud.position.y = 3.77
    cloud.rotation.x = .24
    funnel.root.add(cloud)
    const dust = new Glows(48, { blend: 'alpha', shape: 'puff' })
    dust.points.renderOrder = 5
    const spirals = Array.from({ length: 48 }, () => ({ angle: rng.range(0, TAU), start: rng.next(), radius: rng.range(.6, 1.3), size: rng.range(.31, .66) }))
    const rock = new THREE.DodecahedronGeometry(1), mat = surface(C, seedOffset(seed))
    const stones = Array.from({ length: 15 }, () => {
      const mesh = new THREE.Mesh(rock, mat); gravel.add(mesh)
      return { mesh, start: rng.next(), a: rng.range(0, TAU), radius: rng.range(.45, 1.1), size: rng.range(.045, .12) }
    })
    const floor = new THREE.Mesh(ground(2.27), shader(`
      uniform vec3 uSilt, uLight; uniform float uTime, uAlpha, uSeed;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p), a = atan(p.y,p.x) + r * 8. - uTime * 6.;
        float n = fbm3(vec3(cos(a)*2.8, sin(a)*2.8, r*10. + uSeed));
        float rim = smoothstep(.16, .43, r) * (1. - smoothstep(.48, .95, r + .35 * (n - .5)));
        gl_FragColor = vec4(mix(uSilt, uLight, .76 * n), rim * smoothstep(.19, .76, n) * uAlpha);
      }`, { uSilt: tint(C[1]), uLight: tint(C[4]), uTime: 0, uAlpha: 0, uSeed: seedOffset(seed) }, { blend: 'alpha' }))
    root.add(floor, funnel.root, gravel, dust.points)
    return { root, update(t) {
      root.visible = t < tornado.meta.duration
      const drop = outCubic(progress(t, 0, .72)), lift = progress(t, 2.15, 3)
      const h = (.14 + .86 * drop) * (1 - .92 * lift), w = .33 + .67 * drop - lift * .59
      funnel.root.position.set(-.55 + t * .26, 3.42 * (1 - drop) + 2.9 * lift, .06 * Math.sin(t * 3))
      funnel.root.rotation.z = .16 * Math.sin(t * 2.2)
      funnel.root.scale.set(w, h, w); funnel.update(t)
      const cloudAlpha = envelope(t, .13, .66, 2.05, 2.81)
      cloud.visible = cloudAlpha > .002
      cloud.material.uniforms.uTime.value = t
      cloud.material.uniforms.uAlpha.value = cloudAlpha * .86
      gravel.position.copy(funnel.root.position)
      const closeToGround = drop ** 3 * (1 - progress(t, 2.1, 2.93))
      floor.position.set(gravel.position.x, .023, gravel.position.z)
      floor.material.uniforms.uAlpha.value = closeToGround * .84
      floor.material.uniforms.uTime.value = t
      floor.visible = closeToGround > .002
      for (const s of stones) {
        const u = (t * .65 + s.start) % 1, a = s.a + t * 6.2 + u
        const r = w * (.5 + 1.4 * u) * s.radius, size = s.size * Math.sin(Math.PI * u) * drop * (1 - lift)
        s.mesh.visible = size > .001
        s.mesh.position.set(Math.cos(a) * r, u * 2.8 * h, Math.sin(a) * r)
        s.mesh.scale.set(size, size * .7, size * .8); s.mesh.rotation.set(a, u * 5, t * 4)
      }
      dust.begin()
      for (const p of spirals) {
        const u = (t * .82 + p.start) % 1
        const angle = p.angle + t * 5 + u * 2.4, r = p.radius * (1.61 - u * .92)
        dust.add(gravel.position.x + Math.cos(angle) * r, .09 + 1.29 * u ** 2, gravel.position.z + Math.sin(angle) * r,
          p.size * (.75 + .72 * u), C[u < .45 ? 3 : 5], .35 * Math.sin(Math.PI * u) * closeToGround)
      }
      dust.end()
    } }
  },
}

const CLOCK_FACE = /* glsl */`
uniform vec3 uShade, uSteel, uAmber, uGold, uHot;
uniform float uWritten, uAlpha, uHand, uRewind, uRipple;

float clockLine(float distance, float width) {
  return 1. - smoothstep(width, width + max(.002, fwidth(distance)), abs(distance));
}

float hand(vec2 p, float angle, float reach, float width) {
  vec2 forward = vec2(cos(angle), sin(angle));
  float along = dot(p, forward), across = dot(p, vec2(-forward.y, forward.x));
  float tapered = width * mix(1., .27, clamp(along / reach, 0., 1.));
  float shaft = clockLine(across, tapered) * smoothstep(-.11, -.06, along) * (1. - smoothstep(reach - .026, reach, along));
  float pointer = clockLine(abs(along - reach) + abs(across) - width * 1.5, .008);
  return max(shaft, pointer);
}

void main() {
  vec2 p = vUv * 2. - 1.;
  float radius = length(p), angle = atan(p.y, p.x), around = fract(angle / TAU + .75);
  float gap = smoothstep(.06, .18, abs(sin(2. * angle)));
  float outer = gap * clockLine(radius - .89, .013);
  float inner = clockLine(radius - .676, .009);
  float tick = clockLine(sin(24. * angle), .13) * smoothstep(.75, .77, radius) * (1. - smoothstep(.843, .856, radius));
  float major = clockLine(sin(4. * angle), .068) * smoothstep(.68, .72, radius) * (1. - smoothstep(.89, .92, radius));
  float marks = max(max(outer, inner * .75), max(tick * .66, major));
  float dialInk = marks * smoothstep(-.035, .06, uWritten * 1.11 - around);
  vec2 center = abs(p);
  float pivot = clockLine(center.x + center.y - .085, .016);
  float pointers = max(hand(p, uHand, .58, .031), .79 * hand(p, .37 * uHand + 1.55, .38, .033));
  float hands = max(pivot, pointers) * smoothstep(.56, .9, uWritten);
  float incoming = fract(radius * 2.7 + uRipple * 2.4);
  float ripples = (1. - smoothstep(.04, .19, abs(incoming - .5))) * (1. - smoothstep(.67, .92, radius)) * uRewind;
  float ink = max(max(dialInk, hands), .6 * ripples);
  float fill = (1. - smoothstep(.46, .93, radius)) * (.16 + .18 * uRewind) * uWritten;
  float warmth = .27 + .73 * uRewind;
  vec3 etched = mix(uSteel, mix(uAmber, uGold, ink), warmth);
  vec3 color = mix(uShade, etched, clamp(ink + fill, 0., 1.));
  gl_FragColor = vec4(mix(color, uHot, .58 * max(hands, outer * dialInk)), (ink * .87 + fill) * uAlpha);
}`

export const time: Effect3DModule = {
  meta: frame(2.8, ['#251c2a', '#313b56', '#607caa', '#b27f52', '#aabae0', '#f8d99a', '#fff4d7']),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const clock = new THREE.Mesh(ground(2.26), shader(CLOCK_FACE, {
      uShade: tint(C[1]), uSteel: tint(C[2]), uAmber: tint(C[3]), uGold: tint(C[5]), uHot: tint(C[6]),
      uWritten: 0, uAlpha: 0, uHand: 0, uRewind: 0, uRipple: 0,
    }, { blend: 'alpha' }))
    clock.position.y = .037
    const wave = shockwave(C), flecks = new Glows(46, { shape: 'star' }), trails = new Streaks(46)
    wave.mesh.position.y = .024
    root.add(wave.mesh, clock, flecks.points, trails.mesh)
    const motes = Array.from({ length: 46 }, () => ({
      angle: rng.range(0, TAU), radius: rng.range(1.03, 2.01), lift: rng.range(.44, 1.41),
      delay: rng.range(0, .37), size: rng.range(.033, .10),
    }))
    return { root, update(t) {
      root.visible = t < time.meta.duration
      const forward = progress(t, .14, .9), reverse = progress(t, 1.40, 2.50)
      const clockTime = forward * (1 - reverse ** 1.36)
      const strike = envelope(t, .78, .91, .98, 1.32), rewind = envelope(t, 1.40, 1.56, 2.28, 2.58)
      const alpha = envelope(t, -.07, .38, 2.34, 2.8), uniforms = clock.material.uniforms
      uniforms.uWritten.value = progress(t, -.06, .81) * (1 - .66 * progress(t, 2.29, 2.8))
      uniforms.uAlpha.value = alpha * (.85 + .15 * strike)
      uniforms.uHand.value = .68 - 4.46 * clockTime
      uniforms.uRewind.value = rewind
      uniforms.uRipple.value = reverse
      wave.set(.28 + 2.14 * outCubic(progress(t, .78, 1.36)), strike * .69)

      flecks.begin(); trails.begin()
      for (const m of motes) {
        const age = progress(clockTime, m.delay, 1.18), visible = progress(age, 0, .13) * alpha
        const at = (u: number): V3 => {
          const a = m.angle - u * 1.2, r = m.radius * (.59 + .44 * u)
          return [r * Math.cos(a), .07 + m.lift * u, r * Math.sin(a)]
        }
        const head = at(age), color = C[m.lift > .9 ? 6 : rewind > .25 ? 5 : 4]
        flecks.add(...head, m.size * 2.4, color, (.54 + .34 * strike) * visible)
        trails.add(head, at(Math.min(1, age + .15 * rewind)), m.size * .66, color, visible * rewind * .8)
      }
      flecks.end(); trails.end()
    } }
  },
}
