import * as THREE from 'three'
import { outCubic, ramp, random, type RGB } from '../../../effects-2d.ts'
import { Glows, HIT, PITCH, Streaks, TAU, ground, lerp, seedOffset, shader, tint, type Effect3DModule, type V3 } from '../../../effects-3d.ts'
import { envelope, frame, progress } from './materials.ts'

const duration = 3
const firstSlashAt = .49
const hitAt = .58
const volleyAt = .90
const returnAt = 1.60
const finishAt = 2.23
const counterAt = finishAt + .074
const burstAt = finishAt + .157

const BLADE = /* glsl */`
  uniform vec3 uBlue, uTint, uHot;
  uniform float uTip, uTrail, uAlpha, uTime, uSeed;

  void main() {
    float x = vUv.x, y = vUv.y;
    float lag = uTip - x;
    float front = smoothstep(-.021, .030, lag);
    float trail = front * (1. - smoothstep(.25 * uTrail, uTrail, lag));
    float ends = smoothstep(.0, .115, x) * (1. - smoothstep(.88, 1., x));
    float tip = 1. - smoothstep(.026, .19, abs(lag - .056));

    float edgeY = .69 + .055 * tip;
    float aa = clamp(fwidth(y) * .50, .011, .060);
    float distanceToEdge = abs(y - edgeY);
    float core = 1. - smoothstep(.011, .045 + aa, distanceToEdge);
    float glow = 1. - smoothstep(.012, .24, distanceToEdge);
    float inside = smoothstep(.018, .49, y) * (1. - smoothstep(.63, edgeY + .02, y));
    float streaks = tnoise(vec2(x * 19. - uTime * 10., y * 70.) + uSeed, vec2(128.));
    float fold = y - (.39 + .025 * sin(x * 29. - uTime * 17.));
    float threads = (1. - smoothstep(.011, .078 + aa, abs(fold))) * streaks;

    vec3 shade = mix(uBlue, uTint, .36 + glow * .38 + tip * .23);
    vec3 color = mix(shade, uHot, min(1., core * .89 + threads * .65 + tip * glow * .28));
    float alpha = (core * .86 + glow * (.28 + .38 * tip) + inside * (.34 + .52 * streaks) + threads * .41);
    gl_FragColor = vec4(color, min(1., alpha) * trail * ends * uAlpha);
  }
`

const HAZE = /* glsl */`
  uniform vec3 uBlue, uIce;
  uniform float uTravel, uAlpha, uTime, uSeed;
  void main() {
    vec2 p = vUv * 2. - 1.;
    vec2 wind = vec2(p.x * 4.1 - uTime * 1.34 + p.y * 1.4, p.y * 7.8 + uTime * .46);
    float cloud = tfbm(wind + uSeed, vec2(128.));
    float veins = tnoise(vec2(p.x * 6. - uTime * 2.1, p.y * 39. + cloud * 1.8) - uSeed, vec2(128.));
    float range = length(p * vec2(.79, 1.08));
    float front = (1. - smoothstep(.031, .27, abs(range - uTravel + (cloud - .5) * .25)));
    float mist = (1. - smoothstep(.11, uTravel + .27, range)) * smoothstep(.22, .82, cloud);
    float ripples = front * smoothstep(.40, .82, veins) * smoothstep(.47, .76, cloud);
    float taper = 1. - smoothstep(.55, .995, max(abs(p.x), abs(p.y)));
    float alpha = (.76 * mist + .32 * front * cloud + .85 * ripples) * taper * uAlpha;
    gl_FragColor = vec4(mix(uBlue, uIce, .18 + ripples * .82), alpha);
  }
`

const FLARE = /* glsl */`
  uniform vec3 uBlue, uIce, uHot;
  uniform float uReach, uAlpha;
  void main() {
    vec2 p = abs(vUv * 2. - 1.);
    float spread = max(uReach, .08);
    float lens = (1. - smoothstep(.005, mix(.036, .16, spread), p.y))
      * (1. - smoothstep(.012, spread, p.x));
    float ray = (1. - smoothstep(.002, .035, p.x)) * (1. - smoothstep(.04, .49, p.y));
    float bloom = exp(-6.5 * length(p * vec2(3.6, 1.)));
    float rim = (1. - smoothstep(.006, .042, p.y)) * (1. - smoothstep(.012, spread, p.x));
    vec3 color = mix(uBlue, uIce, lens) + uHot * min(1., ray + rim * .53 + bloom);
    gl_FragColor = vec4(min(vec3(1.), color), min(1., lens * .60 + ray * .66 + bloom + rim * .63) * uAlpha);
  }
`

const FINISHING_BLADE = /* glsl */`
  uniform vec3 uShadow, uTint, uHot;
  uniform float uHead, uBody, uAlpha, uSeed;

  void main() {
    vec2 p = vUv * 2. - 1.;
    float x = vUv.x;
    float lag = uHead - x;
    float ends = smoothstep(0., .15, x) * (1. - smoothstep(.79, 1., x));
    float tip = 1. - smoothstep(.021, .21, abs(lag - .056));
    float taper = pow(max(0., 1. - p.x * p.x), .71);
    float curve = .24 * p.x * p.x + .16 * p.x * p.x * p.x;
    float grain = tnoise(vec2(31. * x, 13. * p.y) + uSeed, vec2(128.));
    float strands = tnoise(vec2(x * 8. - .5 * uHead, p.y * 39. + grain * .58) - uSeed, vec2(128.));
    float d = p.y - curve;
    float revealed = smoothstep(-.022, .052, lag - .083 * abs(d));
    float erosion = smoothstep(.17, .50, strands + uBody);
    float aa = max(.014, fwidth(d) * .70);
    float width = (.10 + .57 * taper) * uBody * (.85 + tip * .15);
    float spine = 1. - smoothstep(.014 + .074 * uBody, .014 + .074 * uBody + aa, abs(d));
    float glow = (1. - smoothstep(.035, .14 + width * .28, abs(d))) * (.61 + tip * .39);
    float bevel = smoothstep(-.025, .074, -d) * (1. - smoothstep(.19, .99, -d / width));
    float threads = (1. - smoothstep(.016, .060 + aa, abs(d + width * (.54 + .15 * grain)))) * smoothstep(.24, .72, strands);
    float fringe = (1. - smoothstep(.03, .24, abs(d + width * .86))) * pow(strands, 2.) * uBody;
    vec3 color = mix(uShadow, uTint, min(1., .21 + .68 * glow + .33 * threads + .51 * fringe));
    color = mix(color, uHot, min(1., .93 * spine + .46 * threads + .36 * tip * glow));
    float alpha = .96 * spine + .66 * glow + bevel * (.36 + .48 * strands) + .55 * threads + .39 * fringe;
    gl_FragColor = vec4(color, min(1., alpha) * ends * revealed * erosion * uAlpha);
  }
`

const SHOCK_FRONT = /* glsl */`
  uniform vec3 uBlue, uViolet, uHot;
  uniform float uRadius, uAlpha, uSeed;

  void main() {
    vec2 p = vUv * 2. - 1.;
    float r = length(p);
    vec2 direction = p / max(r, .001);
    float ripple = tnoise(direction * 19. + 7. * uRadius + uSeed, vec2(128.));
    float gust = tnoise(direction * 5. + 2. * uRadius - uSeed, vec2(128.));
    float distanceToFront = r - uRadius + .058 * (ripple - .5) + .042 * (gust - .5);
    float aa = max(.008, fwidth(distanceToFront));
    float crest = 1. - smoothstep(.014, .017 + aa, abs(distanceToFront));
    float halo = 1. - smoothstep(.022, .108, abs(distanceToFront));
    float foam = smoothstep(-.24, -.035, distanceToFront) * (1. - smoothstep(-.024, .039, distanceToFront));
    float splinters = pow(tnoise(direction * 76. + p * 13. - uSeed, vec2(128.)), 2.4);
    float echo = (1. - smoothstep(.013, .078, abs(distanceToFront + .124))) * smoothstep(.30, .72, gust);
    float density = 1. - smoothstep(.80, .995, r);
    vec3 color = mix(uBlue, uViolet, .76 * echo + .19 * ripple);
    color = mix(color, uHot, min(1., crest * .83 + halo * ripple * .39));
    float alpha = crest * (.29 + ripple * .71) + halo * .46 + foam * (.21 + splinters * .95) + .44 * echo;
    alpha *= .49 + .51 * smoothstep(.19, .69, gust);
    gl_FragColor = vec4(color, min(1., alpha) * density * uAlpha);
  }
`

type Sweep = {
  height: number; axis: V3; depth: V3; angles: [number, number]
  width: number; tint: number; trail: number; strength: number
  start: number; through: number; end: number
}

// The opening pair circles the target and hands off to the volley on the left.
const sweeps: Sweep[] = [
  {
    height: .96, axis: [2.62, .23, -.08], depth: [-.10, .10, 1.78], angles: [3.16, -1.24],
    width: .81, tint: 4, trail: .80, strength: 1.30, start: firstSlashAt, through: .75, end: 1.00,
  },
  {
    height: 1.23, axis: [2.54, -.25, -.22], depth: [.07, .32, 1.68], angles: [-.32, -3.65],
    width: .43, tint: 5, trail: .87, strength: 1.02, start: .68, through: .90, end: 1.15,
  },
  {
    height: 1.19, axis: [2.54, -.20, -.18], depth: [.14, -.25, 1.78], angles: [3.32, -1.32],
    width: .72, tint: 4, trail: .90, strength: 1.31, start: volleyAt, through: 1.12, end: 1.39,
  },
  {
    height: 1.47, axis: [2.18, -.98, .10], depth: [.28, .53, 1.22], angles: [.07, 3.60],
    width: .53, tint: 5, trail: .86, strength: 1.10, start: 1.04, through: 1.26, end: 1.50,
  },
  {
    height: 1.43, axis: [2.10, .83, -.28], depth: [.17, .62, 1.16], angles: [3.24, -.77],
    width: .53, tint: 4, trail: .85, strength: 1.16, start: 1.18, through: 1.40, end: 1.58,
  },
  {
    height: 1.63, axis: [.91, 1.13, -.23], depth: [-1.19, .51, 1.02], angles: [.48, 4.02],
    width: .37, tint: 5, trail: .83, strength: 1.09, start: 1.33, through: 1.55, end: 1.77,
  },
  {
    height: 1.58, axis: [1.68, .74, .34], depth: [-.65, 1.01, -.97], angles: [-.87, 2.95],
    width: .45, tint: 5, trail: .84, strength: 1.05, start: returnAt, through: 1.78, end: 1.96,
  },
  {
    height: 1.32, axis: [2.20, -.62, .04], depth: [-.30, .67, -1.29], angles: [.52, 3.12],
    width: .54, tint: 4, trail: .83, strength: 1.18, start: 1.68, through: 1.86, end: 2.05,
  },
  {
    height: 1.48, axis: [2.52, .61, .07], depth: [-.19, -.72, 1.31], angles: [-.13, 3.35],
    width: .60, tint: 4, trail: .89, strength: 1.26, start: 1.77, through: 1.95, end: 2.14,
  },
  {
    height: .88, axis: [2.30, -.54, .14], depth: [.20, .48, 1.36], angles: [2.99, -.50],
    width: .48, tint: 5, trail: .88, strength: 1.18, start: 1.85, through: 2.03, end: 2.22,
  },
]

function sweepMesh(sweep: Sweep, colors: RGB[], offset: number) {
  const segments = 60
  const geometry = new THREE.PlaneGeometry(1, 1, segments, 1)
  const position = geometry.attributes.position
  const axis = new THREE.Vector3(...sweep.axis)
  const depth = new THREE.Vector3(...sweep.depth)
  const normal = new THREE.Vector3().crossVectors(depth, axis).normalize()
  if (normal.y < 0) normal.negate()
  const radial = new THREE.Vector3(), across = new THREE.Vector3()
  for (let i = 0; i <= segments; i++) {
    const u = i / segments
    const angle = lerp(...sweep.angles, u)
    radial.copy(axis).multiplyScalar(Math.cos(angle)).addScaledVector(depth, Math.sin(angle))
    const width = sweep.width * (.10 + .90 * Math.sin(Math.PI * u) ** .77)
    across.copy(radial).normalize().multiplyScalar(.56).addScaledVector(normal, .83).multiplyScalar(width)
    position.setXYZ(i, radial.x + across.x * .40, sweep.height + radial.y + across.y * .40, radial.z + across.z * .40)
    position.setXYZ(i + segments + 1, radial.x - across.x * .60, sweep.height + radial.y - across.y * .60, radial.z - across.z * .60)
  }
  return new THREE.Mesh(geometry, shader(BLADE, {
    uBlue: tint(colors[sweep.tint === 4 ? 3 : 2]), uTint: tint(colors[sweep.tint]), uHot: tint(colors[6]),
    uTip: 0, uTrail: sweep.trail, uAlpha: 0, uTime: 0, uSeed: offset,
  }, { side: THREE.DoubleSide }))
}

export const cleave: Effect3DModule = {
  meta: frame(duration, ['#081427', '#253f88', '#7555e8', '#4387f5', '#76f3ff', '#f092ec', '#f5fdff'], 'ground',
    { hits: [{ at: hitAt, power: 1.3, crit: true }] }),
  build({ palette, seed }) {
    const root = new THREE.Group()
    const colors = ramp(palette)
    const rng = random(seed)
    const offset = seedOffset(seed)
    const arcs = sweeps.map(sweep => ({ ...sweep, mesh: sweepMesh(sweep, colors, offset) }))
    const mist = [0, 1].map(layer => {
      const mesh = new THREE.Mesh(ground(2.8 - layer * .24), shader(HAZE, {
        uBlue: tint(colors[layer ? 3 : 1]), uIce: tint(colors[4]), uTravel: 0, uAlpha: 0, uTime: 0, uSeed: offset + layer * 9.37,
      }, { side: THREE.DoubleSide }))
      mesh.position.set(0, .055 + layer * .23, -.15 + layer * .17)
      return mesh
    })

    const focus: V3 = [-.92, 1.28, .17]
    const pitch = -THREE.MathUtils.degToRad(PITCH)
    const flash = new THREE.Mesh(new THREE.PlaneGeometry(5.3, 1.58), shader(FLARE, {
      uBlue: tint(colors[3]), uIce: tint(colors[4]), uHot: tint(colors[6]), uReach: 0, uAlpha: 0,
    }, { side: THREE.DoubleSide }))
    flash.rotation.x = pitch

    const finishCenter: V3 = [0, 1.36, .32]
    const finishBlades = [
      { start: finishAt, angle: .58, width: 5.58, height: 1.76, shade: 3, glow: 4 },
      { start: counterAt, angle: Math.PI - .59, width: 5.27, height: 1.54, shade: 2, glow: 5 },
    ].map(({ start, angle, width, height, shade, glow }, i) => {
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), shader(FINISHING_BLADE, {
        uShadow: tint(colors[shade]), uTint: tint(colors[glow]), uHot: tint(colors[6]),
        uHead: 0, uBody: 1, uAlpha: 0, uSeed: offset + 8 * i,
      }, { side: THREE.DoubleSide }))
      mesh.position.set(finishCenter[0], finishCenter[1] - .09 * i, finishCenter[2] + .08 * i)
      mesh.rotation.set(pitch, 0, angle)
      return { start, mesh }
    })
    const shock = new THREE.Mesh(ground(2.69), shader(SHOCK_FRONT, {
      uBlue: tint(colors[4]), uViolet: tint(colors[5]), uHot: tint(colors[6]),
      uRadius: 0, uAlpha: 0, uSeed: offset,
    }, { side: THREE.DoubleSide }))
    shock.position.set(0, .053, -.26)

    const drawnIn = Array.from({ length: 27 }, () => {
      const angle = rng.range(0, TAU), radius = rng.range(.73, 1.72)
      return {
        x: Math.cos(angle) * radius * .92, y: Math.sin(angle) * radius * .60, z: rng.range(-.51, .34),
        born: rng.range(.03, .32), end: rng.range(.38, .52), width: rng.range(.019, .044),
      }
    })
    const fragments = [hitAt, volleyAt, returnAt].flatMap((start, group) => {
      const first = group === 0
      return Array.from({ length: first ? 28 : 34 }, (_, index) => ({
        born: start + rng.range(.015, first ? .23 : .27),
        x: rng.range(-.86, .86), y: rng.range(.61, 1.49), z: rng.range(-.78, .75),
        dx: (index % 2 ? -1 : 1) * rng.range(.51, first ? 2.03 : 2.26),
        dy: rng.range(-.56, first ? .84 : 1.32), dz: rng.range(-.87, .92),
        life: rng.range(.18, first ? .39 : .46), size: rng.range(.015, .044), color: colors[index % 4 ? 4 : 5],
      }))
    })

    const sparkCount = 42
    const sparks = Array.from({ length: sparkCount }, (_, index) => {
      const angle = index * TAU / sparkCount + rng.range(-.15, .15)
      const range = rng.range(.75, 2.6)
      return {
        x: Math.cos(angle) * range, y: Math.sin(angle) * range * .50, z: rng.range(-.44, .40),
        start: burstAt + rng.range(-.014, .108), life: rng.range(.23, .49),
        width: rng.range(.018, .060), color: colors[index % 3 === 0 ? 5 : 4],
      }
    })
    const glints = new Glows(fragments.length + sparks.length + 1, { shape: 'star' })
    const streaks = new Streaks(drawnIn.length + fragments.length + sparks.length)
    root.add(...arcs.map(arc => arc.mesh), ...mist, flash, ...finishBlades.map(blade => blade.mesh), shock, glints.points, streaks.mesh)

    return {
      root,
      face(yaw) { root.rotation.y = yaw },
      update(t) {
        root.visible = t < duration
        if (!root.visible) return
        for (const arc of arcs) {
          const alpha = arc.strength * envelope(t, arc.start, arc.start + .045, arc.through, arc.end)
          const travel = progress(t, arc.start, arc.through)
          const release = progress(t, arc.through, arc.end)
          arc.mesh.visible = alpha > .002
          arc.mesh.material.uniforms.uAlpha.value = alpha
          arc.mesh.material.uniforms.uTip.value = 1.04 * lerp(travel, outCubic(travel), .40) + .18 * release
          arc.mesh.material.uniforms.uTime.value = t
        }

        const firstCloud = envelope(t, hitAt, .80, .93, 1.15)
        const secondCloud = envelope(t, volleyAt - .02, 1.16, 1.41, 1.76)
        const thirdCloud = envelope(t, returnAt - .02, 1.84, 2.04, 2.44)
        const firstTravel = outCubic(progress(t, hitAt, 1.21))
        // Carry the outward mist front across the first two passes.
        const secondTravel = lerp(.67, 1, outCubic(progress(t, volleyAt, 1.75)))
        const thirdTravel = outCubic(progress(t, returnAt, 2.41))
        const firstFront = lerp(firstTravel, secondTravel, progress(t, volleyAt, volleyAt + .22))
        const front = lerp(firstFront, thirdTravel, progress(t, returnAt, returnAt + .14))
        for (const [layer, cloud] of mist.entries()) {
          const alpha = (.79 - layer * .18) * firstCloud + (.91 - layer * .21) * (secondCloud + thirdCloud)
          cloud.visible = alpha > .002
          cloud.material.uniforms.uAlpha.value = alpha
          cloud.material.uniforms.uTravel.value = .17 + .93 * front
          cloud.material.uniforms.uTime.value = t
        }

        const chargeRelease = firstSlashAt - .04
        const chargeEnd = firstSlashAt + .06
        const charge = envelope(t, .07, .38, chargeRelease, chargeEnd)
        const flare = .82 * envelope(t, volleyAt + .015, volleyAt + .075, volleyAt + .102, volleyAt + .25)
          + .72 * envelope(t, returnAt - .012, returnAt + .080, returnAt + .104, returnAt + .27)
        const clash = envelope(t, burstAt - .024, burstAt + .016, burstAt + .051, burstAt + .178)
        flash.visible = charge + flare + clash > .002
        flash.position.set(...(t < hitAt ? focus : t < finishAt ? HIT : finishCenter))
        flash.material.uniforms.uReach.value = t < hitAt ? .24 + charge * .50 : .50 + .50 * flare + .26 * clash
        flash.material.uniforms.uAlpha.value = .76 * charge + .84 * flare + .64 * clash

        for (const { start, mesh } of finishBlades) {
          const travel = progress(t, start, start + .195)
          const fade = progress(t, burstAt + .068, burstAt + .46)
          const alpha = progress(t, start, start + .05) * (1 - fade) ** 1.5
          mesh.visible = alpha > .002
          mesh.material.uniforms.uHead.value = 1.12 * lerp(travel, outCubic(travel), .27)
          mesh.material.uniforms.uBody.value = lerp(1, .15, fade)
          mesh.material.uniforms.uAlpha.value = alpha
        }

        const waveTravel = progress(t, burstAt, duration - .14)
        const wave = lerp(waveTravel, outCubic(waveTravel), .64)
        const waveAlpha = envelope(t, burstAt, burstAt + .13, burstAt + .31, duration - .035)
        shock.visible = waveAlpha > .002
        shock.material.uniforms.uRadius.value = lerp(.16, .97, wave)
        shock.material.uniforms.uAlpha.value = waveAlpha * .91

        glints.begin()
        streaks.begin()
        glints.add(...finishCenter, .33 + .85 * clash, colors[6], clash * .93)
        if (t < hitAt) {
          glints.add(...focus, .19 + charge * .64, colors[6], (.13 + .87 * charge) * (1 - progress(t, chargeRelease, chargeEnd)))
          const [x, y, z] = focus
          for (const mote of drawnIn) {
            const alpha = envelope(t, mote.born, mote.born + .067, mote.end - .033, mote.end)
            if (alpha <= .002) continue
            const near = 1 - progress(t, mote.born, mote.end) ** 1.7
            const far = 1 - progress(t - .092, mote.born, mote.end) ** 1.7
            streaks.add(
              [x + mote.x * near, y + mote.y * near, z + mote.z * near],
              [x + mote.x * far, y + mote.y * far, z + mote.z * far],
              mote.width, colors[4], .83 * alpha,
            )
          }
        }

        for (const shard of fragments) {
          const age = t - shard.born
          if (age <= 0 || age >= shard.life) continue
          const far = outCubic(progress(age, 0, shard.life))
          const near = outCubic(progress(age - .072, 0, shard.life))
          const tip: V3 = [shard.x + shard.dx * far, shard.y + shard.dy * far, shard.z + shard.dz * far]
          const tail: V3 = [shard.x + shard.dx * near, shard.y + shard.dy * near, shard.z + shard.dz * near]
          const alpha = envelope(age, 0, .028, shard.life * .27, shard.life)
          streaks.add(tip, tail, shard.size, shard.color, .75 * alpha)
          glints.add(...tip, shard.size * 4.7, colors[6], .74 * alpha)
        }
        for (const spark of sparks) {
          const age = t - spark.start
          if (age <= 0 || age >= spark.life) continue
          const reach = outCubic(progress(age, 0, spark.life))
          const trail = outCubic(progress(age - .066, 0, spark.life))
          const tip: V3 = [spark.x * reach, finishCenter[1] + spark.y * reach, finishCenter[2] + spark.z * reach]
          const tail: V3 = [spark.x * trail, finishCenter[1] + spark.y * trail, finishCenter[2] + spark.z * trail]
          const alpha = envelope(age, 0, .032, .059, spark.life)
          streaks.add(tip, tail, spark.width, spark.color, .88 * alpha)
          glints.add(...tip, spark.width * 5.6, colors[6], .81 * alpha)
        }
        glints.end()
        streaks.end()
      },
    }
  },
}
