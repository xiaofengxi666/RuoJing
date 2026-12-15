import * as THREE from 'three'
import { ramp, random } from '../../effects-2d.ts'
import { Glows, TAU, ground, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'
import { surface } from './small-magic/materials.ts'

const duration = 3.6, center = 1.66, pieces = 16

// 扭曲采样坐标沿圆周运行一周。避免在极角处直接取非周期噪声，水幕整圈没有接缝。
const threshold = /* glsl */`
  uniform vec3 uDeep, uPool, uSurf, uFoam;
  uniform float uPhase, uOffset;
  void main() {
    vec2 p = 2. * vUv - 1.;
    float r = length(p), a = atan(p.y, p.x + .00001);
    if (r > 1.) discard;
    float time = TAU * uPhase;
    float spin = a - time - 3. * r + .32 * sin(a * 3. - time * 2.);
    vec2 curl = vec2(cos(spin), sin(spin)) * r;
    float n = fbm3(vec3(3. * curl, uOffset + .31 * cos(time)));
    float wake = .5 + .5 * sin(23. * r + 12. * n + time * 2.);
    float ripple = pow(wake, 5.);
    float rim = smoothstep(.83, 1., r + .19 * (n - .5));
    float crest = smoothstep(.53, .96, r) * (.30 + .70 * ripple);
    float current = smoothstep(.38, .82, n) * (.4 + .6 * wake);
    vec3 water = mix(uDeep, uPool, .14 + .47 * n + .38 * ripple);
    water = mix(water, uSurf, clamp(.62 * current + crest + rim * .75, 0., 1.));
    water = mix(water, uFoam, rim * .87 + .12 * ripple);
    gl_FragColor = vec4(water, .88 + .12 * rim);
  }`

function keystone() {
  const half = Math.PI / pieces * .8
  const arc = new THREE.Shape()
  arc.absarc(0, 0, 1.73, -half, half, false)
  arc.absarc(0, 0, 1.49, half, -half, true)
  arc.closePath()
  return new THREE.ExtrudeGeometry(arc, {
    depth: .22, curveSegments: 6, bevelThickness: .034, bevelSize: .034, bevelSegments: 1,
  }).translate(0, 0, -.11)
}

const tideGate: Effect3DModule = {
  meta: { size: [256, 256], origin: [128, 207], unit: 48, duration, loop: true, fps: 30,
    palette: ['#101739', '#1c3060', '#2e5bb8', '#398ee2', '#44e9db', '#ffd88c', '#e3fffb'] },
  build({ palette, seed }) {
    const root = new THREE.Group(), gate = new THREE.Group(), frame = new THREE.Group()
    const c = ramp(palette), r = random(seed)
    const colors = { uDeep: tint(c[0]), uPool: tint(c[2]), uSurf: tint(c[4]), uFoam: tint(c[6]) }
    const water = new THREE.Mesh(new THREE.PlaneGeometry(2.76, 2.76), shader(threshold,
      { ...colors, uPhase: 0, uOffset: seedOffset(seed) }, { blend: 'alpha', side: THREE.DoubleSide }))
    const inner = new THREE.Mesh(new THREE.TorusGeometry(1.383, .046, 10, 80), shader(`
      uniform vec3 uSurf, uFoam; uniform float uPhase;
      void main() {
        float rush = .5 + .49 * sin(TAU * (vUv.x * 5. + uPhase * 3.));
        gl_FragColor = vec4(mix(uSurf, uFoam, rush), 1.);
      }`, { ...colors, uPhase: 0 }, { blend: 'solid' }))
    const wedge = keystone(), stone = surface(c, seedOffset(seed))
    const gem = new THREE.OctahedronGeometry(1)
    const gold = surface([c[0], c[2], c[2], c[5], c[6], c[5]], 1)
    const segments = Array.from({ length: pieces }, (_, i) => {
      const node = new THREE.Group(), tile = new THREE.Mesh(wedge, stone), jewel = new THREE.Mesh(gem, gold)
      const large = i % 4 === 0
      jewel.scale.set(large ? .31 : .107, large ? .158 : .077, large ? .18 : .084)
      jewel.position.set(large ? 1.67 : 1.61, 0, .17)
      node.add(tile, jewel)
      const a = i / pieces * TAU
      node.rotation.z = a; frame.add(node)
      return { node, a }
    })
    const groundLight = new THREE.Mesh(ground(2.27), shader(`
      uniform vec3 uPool, uSurf, uFoam; uniform float uPhase;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p), time = uPhase * TAU;
        float ripple = pow(.5 + .5 * cos(32. * r - 2. * time), 14.);
        float border = 1. - smoothstep(.001, .017, abs(r - .78));
        float spokes = step(.52, fract(atan(p.y, p.x + .0001) * 40. / TAU + uPhase * 2.));
        float dashes = spokes * (1. - smoothstep(.01, .036, abs(r - .854)));
        gl_FragColor = vec4(mix(uPool, uFoam, .52 * ripple + .73 * border + .4 * dashes),
          (1. - smoothstep(.4, .92, r)) * (.22 + .45 * ripple) + .74 * border + .55 * dashes);
      }`, { ...colors, uPhase: 0 }, { side: THREE.DoubleSide }))
    const spray = new Glows(55), sparks = new Glows(55, { shape: 'star' })
    const drops = Array.from({ length: 55 }, () => ({ a: r.range(0, TAU), time: r.next(), z: r.range(.3, 1.21), size: r.range(.08, .28) }))
    gate.position.y = center
    gate.add(frame, inner, water, spray.points, sparks.points)
    root.add(gate, groundLight)
    return { root, update(t) {
      const u = t / duration, phase = u * TAU
      gate.position.y = center + .085 * Math.cos(phase)
      gate.rotation.y = .22 * Math.sin(phase)
      frame.rotation.z = phase
      for (const { node, a } of segments) {
        const d = .06 * (1 + Math.cos(phase * 3 - 4 * a))
        node.position.set(Math.cos(a) * d, Math.sin(a) * d, .058 * Math.sin(phase * 2 + a * 3))
      }
      for (const mesh of [water, inner, groundLight]) mesh.material.uniforms.uPhase.value = u
      spray.begin(); sparks.begin()
      for (const drop of drops) {
        const q = (u * 2 + drop.time) % 1, a = drop.a + q * 2.3
        const radius = 1.46 * (1 - q * q), x = radius * Math.cos(a), y = radius * Math.sin(a)
        const z = .045 + drop.z * Math.sin(Math.PI * q), alpha = Math.sin(Math.PI * q)
        spray.add(x, y, z, drop.size * 1.6, c[3], alpha * .64)
        sparks.add(x, y, z, drop.size, c[6], alpha)
      }
      spray.end(); sparks.end()
    } }
  },
}
export default tideGate
