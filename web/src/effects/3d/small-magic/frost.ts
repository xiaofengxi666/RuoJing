import * as THREE from 'three'
import { outCubic, ramp, random } from '../../../effects-2d.ts'
import { Glows, ground, lerp, seedOffset, shader, Streaks, TAU, tint, VARYINGS, type Effect3DModule, type V3 } from '../../../effects-3d.ts'
import { envelope, frame, progress, shockwave } from './materials.ts'

const ice = ['#111d3b', '#174581', '#236ecc', '#359feb', '#64d8ff', '#a5edff', '#f0fbff']
const burstAt = .56, sweepAt = .73, shatterAt = 1.04

const SEAL = /* glsl */`
uniform vec3 uBlue, uWhite;
uniform float uBear, uGather, uLock, uOpacity, uPhase;

float stroke(float d, float width) {
  return 1. - smoothstep(width, width + max(.002, fwidth(d)), abs(d));
}

void main() {
  vec2 p = 2. * vUv - 1.;
  float r = length(p);
  float a = atan(p.y, p.x) + uBear + (1. - uGather) * .79;
  float sector = abs(sin(3. * a));
  float rim = r - mix(.12 + .035 * cos(6. * a), 0., uGather);
  float pieces = smoothstep(mix(.68, .17, uGather), mix(.88, .33, uGather), sector);
  float outer = stroke(rim - .83, .014) * pieces;
  float inner = stroke(r - mix(.43, .69, uGather), .011) * smoothstep(.24, .94, uGather);
  float rune = stroke(abs(rim - .775) + .3 * sector - .049, .009);
  float ticks = stroke(sin(18. * a), .15) * smoothstep(.85, .87, rim) * (1. - smoothstep(.896, .918, rim));

  float turn = uPhase * TAU / 6.;
  float fold = mod(a + turn + TAU / 12., TAU / 6.) - TAU / 12.;
  vec2 spoke = r * vec2(cos(fold), abs(sin(fold)));
  float branches = stroke(spoke.y - .76 * (spoke.x - .282), .008)
    * smoothstep(.277, .301, spoke.x) * (1. - smoothstep(.413, .437, spoke.x));
  float flake = max(stroke(spoke.y, .009), branches);
  flake *= (1. - smoothstep(.53, .57, r)) * smoothstep(.15, .87, uGather);
  float ink = max(max(outer, inner), max(rune, max(flake, ticks * .57)));
  float glow = (1. - smoothstep(.009, .10, abs(rim - .815))) * (.19 + .39 * uLock);
  float center = .60 * (1. - smoothstep(.013, .045, r));
  float brightness = min(1., ink * (.68 + .23 * cos(a - uPhase * TAU)) + .27 * uLock);
  gl_FragColor = vec4(mix(uBlue, uWhite, max(brightness, center)), max(center, min(1., (ink + glow) * uOpacity)));
}`

const ICE_SWEEP = /* glsl */`
uniform vec3 uDeep, uBlue, uWhite;
uniform float uHeading, uDirection, uLength, uRadius, uWidth, uOpacity, uSeed;

void main() {
  vec2 p = 2. * vUv - 1.;
  float r = length(p);
  float a = atan(p.y, p.x);
  float turn = mod((uHeading - a) * uDirection + TAU, TAU) / uLength;
  float taper = pow(max(0., sin(clamp(turn, 0., 1.) * (TAU * .5))), .78);
  float ends = smoothstep(.0, .046, turn) * (1. - smoothstep(.80, 1., turn));
  float cuts = noise3(vec3(turn * 19., uSeed, 4.7));
  float ridge = uRadius - .094 * turn + (cuts - .5) * .048 * taper;
  float side = r - ridge;
  float width = (.017 + .166 * taper) * uWidth;
  float aa = max(fwidth(r), .004);
  float body = 1. - smoothstep(width, width + aa, abs(side));
  float edge = 1. - smoothstep(.007, .013 + aa, abs(side - width * .86));
  float inner = 1. - smoothstep(.006, .012 + aa, abs(side + width * (.44 + .21 * cuts)));
  float veil = 1. - smoothstep(width * .72, width + .072, abs(side));
  float facets = noise3(vec3(p * 27., uSeed + 1.));
  vec3 color = mix(uDeep, uBlue, smoothstep(-width, width, side) * .65 + .30 * facets);
  color = mix(color, uWhite, max(edge, inner * .49) * (.77 + .23 * cuts));
  float opacity = (body * (.52 + .24 * facets) + edge * .45 + inner * .18 + veil * .13) * ends;
  gl_FragColor = vec4(color, min(1., opacity) * uOpacity);
}`

const ICE_VERTEX = VARYINGS + /* glsl */`
void main() {
  vUv = uv;
  vPos = position;
  vec4 mv = modelViewMatrix * instanceMatrix * vec4(position, 1.);
  vNormal = normalMatrix * normal;
  vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`

const ICE_SURFACE = /* glsl */`
uniform vec3 uDeep, uBlue, uLight, uWhite;
uniform float uFlash, uCrack;

void main() {
  vec3 n = flatNormal(vView), view = normalize(vView);
  float tip = smoothstep(.46, 1., vPos.y);
  float fresnel = pow(1. - max(dot(n, view), 0.), 2.3);
  float graining = noise3(vPos * vec3(5.7, 16., 7.));
  float layer = abs(fract(vPos.y * 4.3 + .38 * vPos.x + .22 * graining) - .5);
  float seam = (1. - smoothstep(.018, .083, layer)) * smoothstep(.24, .73, graining);
  vec3 glass = facet(n, view, uDeep, uBlue, uLight, uLight * .46, 64.);
  float shine = clamp(.21 * tip + .42 * fresnel + (.26 + .57 * uCrack) * seam + .26 * uFlash, 0., 1.);
  gl_FragColor = vec4(mix(glass * (.78 + .22 * graining), uWhite, shine), 1.);
}`

function iceWedge() {
  const wedge = new THREE.BufferGeometry()
  wedge.setAttribute('position', new THREE.Float32BufferAttribute([
    -.51, 0, -.33,  .42, 0, -.35,  .53, 0, .30,  -.34, 0, .41,
    -.96, .27, -.45,  .82, .22, -.41,  .67, .47, .47,  -.58, .53, .44,
    -.31, .78, -.39,  .24, 1, .14,
  ], 3))
  wedge.setIndex([
    0, 1, 2, 0, 2, 3, 0, 4, 5, 0, 5, 1, 1, 5, 6, 1, 6, 2,
    2, 6, 7, 2, 7, 3, 3, 7, 4, 3, 4, 0, 4, 8, 5, 5, 8, 9, 5, 9, 6, 6, 9, 7, 7, 9, 8, 7, 8, 4,
  ])
  wedge.computeVertexNormals()
  return wedge
}

export const frost: Effect3DModule = {
  meta: frame(1.8, ice, 'cast', {
    loop: true,
    hits: [{ at: burstAt, power: .3 }, { at: sweepAt, power: .3 }, { at: shatterAt, power: .3 }],
  }),
  build({ palette, seed }) {
    const root = new THREE.Group(), C = ramp(palette), rng = random(seed), grain = seedOffset(seed)
    const seal = new THREE.Mesh(ground(1.67), shader(SEAL, {
      uBlue: tint(C[3]), uWhite: tint(C[6]), uBear: grain * .083, uGather: 0, uLock: 0, uOpacity: 0, uPhase: 0,
    }, { blend: 'alpha' }))
    seal.position.y = .062
    seal.renderOrder = 1

    const rime = new THREE.Mesh(ground(2.14), shader(`
      uniform vec3 uShade, uBlue, uWhite;
      uniform float uSpread, uCrack, uOpacity, uSeed;
      void main() {
        vec2 p = 2. * vUv - 1.;
        float r = length(p);
        float fold = abs(sin(3. * atan(p.y, p.x) + .12 * uSeed));
        float pattern = fbm3(vec3(p * 8., uSeed));
        float splinter = (1. - smoothstep(.016, .092, fold)) * smoothstep(.26, .74, pattern);
        float fault = abs(fract(r * 4. + fold * 1.3 + pattern * .76) - .50);
        float veins = max(splinter, (1. - smoothstep(.018, .098, fault)) * smoothstep(.25, .48, pattern));
        float extent = r + .32 * (pattern - .42);
        float spread = 1. - smoothstep(uSpread - .15, uSpread + .045, extent);
        float thickness = 1. - smoothstep(.16, .94, extent);
        vec3 glaze = mix(uShade, uBlue, pattern);
        vec3 color = mix(glaze, uWhite, veins * (.44 + .47 * uCrack));
        gl_FragColor = vec4(color, spread * thickness * (.34 + .40 * pattern + .52 * veins) * uOpacity);
      }`, { uShade: tint(C[1]), uBlue: tint(C[4]), uWhite: tint(C[6]), uSpread: 0, uCrack: 0, uOpacity: 0, uSeed: grain }, { blend: 'alpha' }))
    rime.position.y = .028
    const sweeps = [
      { time: burstAt, heading: -1.27, direction: 1, tiltX: .26, tiltZ: .20, height: .67, reach: 1.91 },
      { time: sweepAt, heading: -2.14, direction: -1, tiltX: .42, tiltZ: -.30, height: .94, reach: 2.04 },
    ].map((motion, i) => {
      const mesh = new THREE.Mesh(ground(2.46), shader(ICE_SWEEP, {
        uDeep: tint(C[2]), uBlue: tint(C[4]), uWhite: tint(C[6]), uHeading: 0, uDirection: motion.direction,
        uLength: 0, uRadius: 0, uWidth: 0, uOpacity: 0, uSeed: grain + i * 6.37,
      }, { blend: 'alpha', side: THREE.DoubleSide }))
      mesh.rotation.set(motion.tiltX, .12 - i * .36, motion.tiltZ, 'YXZ')
      mesh.renderOrder = 3 + i
      return { ...motion, mesh }
    })

    const wave = shockwave(C)
    wave.mesh.position.y = .079
    const charge = new Streaks(24), splinters = new Streaks(36)
    const mist = new Glows(32, { blend: 'alpha' }), sparks = new Glows(26, { shape: 'star' })
    const flash = new Glows(3)
    mist.points.renderOrder = 2
    splinters.mesh.renderOrder = 5
    sparks.points.renderOrder = 6
    flash.points.renderOrder = 7

    const wedge = iceWedge()
    const glass = shader(ICE_SURFACE, {
      uDeep: tint(C[0]), uBlue: tint(C[3]), uLight: tint(C[4]), uWhite: tint(C[6]), uFlash: 0, uCrack: 0,
    }, { blend: 'solid', side: THREE.DoubleSide, vertex: ICE_VERTEX })
    const blades = Array.from({ length: 18 }, (_, i) => {
      const inner = i < 5
      const angle = (inner ? TAU * i / 5 : TAU * (i - 5) / 13 + .16) + rng.range(-.23, .23)
      const radius = inner ? rng.range(.14, .58) : rng.range(.81, 1.51)
      return { angle, x: Math.cos(angle), z: Math.sin(angle), radius,
        delay: inner ? i * .016 : rng.range(.09, .19), lean: rng.range(.30, .68), tilt: rng.range(-.19, .19),
        height: inner ? rng.range(1.13, 1.85) : rng.range(.45, 1.24),
        width: inner ? rng.range(.17, .31) : rng.range(.12, .24), lag: rng.range(.006, .086) }
    })
    const fragments = Array.from({ length: 36 }, (_, i) => {
      const blade = blades[i % blades.length]
      const angle = blade.angle + rng.range(-.37, .37)
      return { x: Math.cos(angle), z: Math.sin(angle), angle,
        radius: blade.radius + blade.height * Math.sin(blade.lean) * rng.range(.30, .73),
        height: blade.height * Math.cos(blade.lean) * rng.range(.59, .96),
        delay: blade.lag, life: rng.range(.26, .62), velocity: rng.range(1.22, 3.55), lift: rng.range(.55, 2.55),
        width: rng.range(.046, .106), length: rng.range(.16, .37), roll: rng.range(-8., 8.) }
    })
    const crown = new THREE.InstancedMesh(wedge, glass, blades.length)
    const chips = new THREE.InstancedMesh(wedge, glass, fragments.length)
    for (const mesh of [crown, chips]) {
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
      mesh.frustumCulled = false
    }
    const transform = new THREE.Object3D()
    transform.rotation.order = 'YXZ'
    root.add(rime, seal, wave.mesh, crown, chips, charge.mesh, mist.points, splinters.mesh, sparks.points, flash.points,
      ...sweeps.map(({ mesh }) => mesh))

    const currents = Array.from({ length: 24 }, (_, i) => ({
      angle: TAU * i / 24 + rng.range(-.13, .13), radius: rng.range(1.12, 1.66),
      delay: rng.range(-.025, .13), lift: rng.range(.10, .26), life: rng.range(.25, .36),
    }))
    const wisps = Array.from({ length: 32 }, (_, i) => {
      const fromShatter = i >= 16
      return {
        angle: TAU * i / 16 + rng.range(-.23, .23), reach: rng.range(.97, 1.85),
        delay: fromShatter ? shatterAt - burstAt + rng.range(0, .11) : rng.range(.06, .38),
        life: rng.range(.31, .53), size: rng.range(.40, .81),
      }
    })

    return { root, update(t) {
      const age = t % frost.meta.duration, frozen = age - burstAt, broken = age - shatterAt
      const gather = progress(age, 0, .40)
      const lock = envelope(age, .31, .41, .46, .54)
      const opening = envelope(frozen, 0, .029, .053, .17)
      const slicing = envelope(age - sweepAt, 0, .036, .059, .18)
      const breaking = envelope(broken, 0, .036, .065, .18)
      seal.scale.setScalar(lerp(1.13, 1, gather))
      seal.material.uniforms.uPhase.value = t / frost.meta.duration
      seal.material.uniforms.uGather.value = gather
      seal.material.uniforms.uLock.value = Math.max(lock, opening * .77)
      seal.material.uniforms.uOpacity.value = envelope(age, 0, .14, .98, 1.45) * (1 - .38 * progress(frozen, 0, .21))
      const rimeAlpha = envelope(frozen, 0, .09, .74, 1.19)
      rime.visible = rimeAlpha > .002
      rime.material.uniforms.uSpread.value = outCubic(progress(frozen, 0, .43))
      rime.material.uniforms.uOpacity.value = rimeAlpha
      rime.material.uniforms.uCrack.value = breaking

      for (const { time, heading, height, direction, reach, mesh } of sweeps) {
        const local = age - time, travel = outCubic(progress(local, 0, .26))
        const alpha = envelope(local, 0, .052, .098, .27)
        mesh.visible = alpha > .002
        mesh.position.y = height + travel * .17
        mesh.material.uniforms.uHeading.value = heading + direction * (2.66 * travel)
        mesh.material.uniforms.uLength.value = .64 + 3.20 * travel
        mesh.material.uniforms.uRadius.value = lerp(.66, reach, travel) / 2.46
        mesh.material.uniforms.uWidth.value = 1.17 - .55 * travel
        mesh.material.uniforms.uOpacity.value = alpha
      }

      // The ground pulse follows the breaking ice, after both tilted sweeps.
      wave.set(.61 + 1.58 * outCubic(progress(broken, 0, .38)), .57 * envelope(broken, 0, .055, .105, .38))
      glass.uniforms.uFlash.value = Math.max(opening, slicing, breaking)
      glass.uniforms.uCrack.value = envelope(broken, -.10, .028, .12, .31)
      crown.count = 0
      for (const blade of blades) {
        const grow = outCubic(progress(frozen - blade.delay, 0, .145))
        const fall = progress(broken, blade.lag, blade.lag + .14)
        if (grow <= .002 || fall >= 1) continue
        const height = blade.height * grow * (1 - fall)
        const width = blade.width * grow * Math.sqrt(1 - fall)
        transform.position.set(blade.x * blade.radius, .03, blade.z * blade.radius)
        transform.rotation.set(blade.tilt, -blade.angle, -blade.lean - .15 * fall)
        transform.scale.set(width, height, width)
        transform.updateMatrix()
        crown.setMatrixAt(crown.count++, transform.matrix)
      }
      crown.visible = crown.count > 0
      crown.instanceMatrix.needsUpdate = crown.visible

      charge.begin()
      for (const mote of currents) {
        const u = progress(age, mote.delay, mote.delay + mote.life)
        if (u <= 0 || u >= 1) continue
        const at = (phase: number): V3 => {
          const angle = mote.angle + .85 * phase, radius = mote.radius * (1 - .94 * phase ** 1.55)
          return [Math.cos(angle) * radius, .09 + mote.lift * (1 - phase), Math.sin(angle) * radius]
        }
        charge.add(at(u), at(Math.max(0, u - .14)), .053, C[5], Math.sin(Math.PI * u) * progress(age, 0, .069))
      }
      charge.end()

      mist.begin()
      for (const puff of wisps) {
        const u = progress(frozen, puff.delay, puff.delay + puff.life)
        const radius = puff.reach * (.29 + .71 * outCubic(u)), angle = puff.angle + .40 * u
        mist.add(radius * Math.cos(angle), .085 + .17 * u, radius * Math.sin(angle), puff.size * (.68 + .65 * u),
          C[4], (.34 + .26 * breaking) * Math.sin(Math.PI * u))
      }
      mist.end()

      flash.begin(); sparks.begin(); splinters.begin()
      flash.add(0, .61, 0, 1.95, C[4], opening * .88)
      flash.add(.10, .97, .12, 2.36, C[3], slicing * .56)
      flash.add(0, .21, .23, 2.46, C[5], breaking * .70)
      sparks.add(0, .65, .27, 1.46, C[6], opening)
      sparks.add(.10, .97, .21, 1.22, C[6], slicing)
      sparks.add(0, .43, .27, 1.68, C[6], breaking)
      chips.count = 0
      for (const [i, piece] of fragments.entries()) {
        const local = broken - piece.delay
        if (local <= 0 || local >= piece.life) continue
        const at = (s: number): V3 => {
          const radius = Math.min(2.40, piece.radius + .37 * piece.velocity * (1 - Math.exp(-6.0 * s)))
          return [radius * piece.x, Math.max(.056, piece.height + s * (piece.lift - 8.9 * s)), radius * piece.z]
        }
        const head = at(local), u = local / piece.life, fade = 1 - progress(u, .52, 1)
        const scale = outCubic(progress(local, 0, .062)) * fade
        transform.position.set(...head)
        transform.rotation.set(.48 + local * piece.roll, -piece.angle - local * 6.6, piece.roll * .63 + local * 9)
        transform.scale.set(piece.width * scale, piece.length * scale, piece.width * scale * .72)
        transform.updateMatrix()
        chips.setMatrixAt(chips.count++, transform.matrix)
        splinters.add(head, at(Math.max(0, local - .09)), piece.width * .80, C[4], fade * .75 * (1 - u))
        if (i % 2 === 0) sparks.add(...head, .17 + 1.9 * piece.width, C[6], fade * .73)
      }
      chips.visible = chips.count > 0
      chips.instanceMatrix.needsUpdate = chips.visible
      flash.end(); sparks.end(); splinters.end()
    } }
  },
}
