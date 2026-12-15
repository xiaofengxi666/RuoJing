import * as THREE from 'three'
import { ramp, random } from '../../effects-2d.ts'
import { Glows, TAU, ground, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

const duration = 4
const paper = /* glsl */`
  uniform vec3 uRed, uPaper, uGold, uLight;
  uniform float uPhase;
  void main() {
    float h = vUv.y, rib = abs(fract(vUv.x * 12. + .50) - .50);
    float core = sin(h * 3.14159);
    float heat = (.50 + .19 * cos(TAU * uPhase * 2. + .4)) * core;
    float facing = abs(dot(normalize(vNormal), normalize(vView)));
    vec3 color = mix(uRed, uPaper, .22 + .47 * facing + .18 * core);
    color = mix(color, uGold, heat * (.18 + .82 * facing));
    color *= .87 + .13 * smoothstep(.0, .09, rib) + .046 * sin(h * 133.);
    // Each broad paper face has a gilded four-petalled window, plus narrow bands by the caps.
    vec2 p = vec2(fract(vUv.x * 4. + .5) - .5, (h - .5) * .8);
    float r = length(p), flower = .141 + .043 * cos(4. * atan(p.y, p.x + .0001));
    float border = 1. - smoothstep(.004, .013, abs(r - flower));
    float star = 1. - smoothstep(.28, .35, sqrt(abs(p.x)) + sqrt(abs(p.y)));
    float hem = 1. - smoothstep(.004, .018, abs(abs(h - .50) - .386));
    color = mix(color, uGold, max(border, hem));
    color = mix(color, uLight, star + .28 * exp(-r * 11.) * core);
    gl_FragColor = vec4(color, 1.);
  }`

const harborLights: Effect3DModule = {
  meta: { size: [256, 256], origin: [128, 207], unit: 48, duration, loop: true, fps: 30,
    palette: ['#341933', '#8a2040', '#d33937', '#ff6840', '#ffad54', '#ffe093', '#fffbd6'] },
  build({ palette, seed }) {
    const root = new THREE.Group(), c = ramp(palette), rand = random(seed)
    const shade = new THREE.LatheGeometry([
      [.31, -.7], [.48, -.62], [.63, -.45], [.71, -.24], [.73, 0],
      [.71, .24], [.63, .45], [.48, .62], [.31, .7],
    ].map(([x, y]) => new THREE.Vector2(x, y)), 48)
    const silk = shader(paper, { uRed: tint(c[1]), uPaper: tint(c[3]), uGold: tint(c[5]), uLight: tint(c[6]), uPhase: 0 }, { blend: 'solid' })
    const metal = shader(`
      uniform vec3 uDark, uGold, uLight;
      void main() {
        vec3 n = normalize(vNormal), v = normalize(vView);
        vec3 base = facet(n, v, uDark, uGold * .65, uGold, uLight * .2, 35.);
        gl_FragColor = vec4(mix(base, uLight, .45 * smoothstep(.68, .96, vUv.y)), 1.);
      }`, { uDark: tint(c[0]), uGold: tint(c[4]), uLight: tint(c[6]) }, { blend: 'solid' })
    const lid = new THREE.CylinderGeometry(.34, .34, .115, 24)
    const hook = new THREE.TorusGeometry(.138, .033, 8, 24)
    const knot = new THREE.OctahedronGeometry(.126)
    const cords = new THREE.CylinderGeometry(.043, .112, .53, 12)
    const tassel = shader(`
      uniform vec3 uBase, uLight;
      void main() {
        float thread = .5 + .5 * cos(TAU * vUv.x * 16.);
        gl_FragColor = vec4(mix(uBase, uLight, thread * .42 + .33 * vUv.y), 1.);
      }`, { uBase: tint(c[1]), uLight: tint(c[4]) }, { blend: 'solid' })
    const lanterns = [-1, 0, 1].map(side => {
      const lamp = new THREE.Group(), tail = new THREE.Group()
      const top = new THREE.Mesh(lid, metal), bottom = new THREE.Mesh(lid, metal), handle = new THREE.Mesh(hook, metal)
      const strands = new THREE.Mesh(cords, tassel)
      top.position.y = .7; bottom.position.y = -.7; handle.position.y = .84
      strands.position.y = -.34; tail.position.y = -.83
      tail.add(new THREE.Mesh(knot, metal), strands)
      lamp.add(new THREE.Mesh(shade, silk), top, bottom, handle, tail)
      lamp.scale.setScalar(side ? .55 : 1)
      root.add(lamp)
      return { lamp, tail, side, offset: rand.range(0, TAU) }
    })
    const glows = new Glows(3), motes = new Glows(40, { shape: 'star' })
    const reflection = new THREE.Mesh(ground(2.16), shader(`
      uniform vec3 uGold; uniform float uPhase;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p);
        float wave = cos(p.y * 64. + p.x * 5. + TAU * uPhase * 2.) * .5 + .5;
        float pool = exp(-abs(p.x + .025 * wave) * 6.) * (1. - smoothstep(.08, .88, r));
        float a = pool * (.27 + .71 * pow(wave, 6.));
        a += pow(.5 + .5 * cos(r * 34. - TAU * uPhase * 2.), 13.) * .28 * (1. - smoothstep(.4, .97, r));
        gl_FragColor = vec4(uGold, a);
      }`, { uGold: tint(c[4]), uPhase: 0 }))
    const lights = Array.from({ length: 40 }, () => ({
      x: rand.range(-1.95, 1.95), z: rand.range(-.9, 1), offset: rand.next(), size: rand.range(.11, .35),
    }))
    root.add(glows.points, motes.points, reflection)
    return { root, update(t) {
      const phase = t / duration, a = phase * TAU
      silk.uniforms.uPhase.value = phase; reflection.material.uniforms.uPhase.value = phase
      glows.begin(); motes.begin()
      for (const { lamp, tail, side, offset } of lanterns) {
        const f = a + offset
        const x = side * 1.38 + .13 * Math.sin(f), y = (side ? 2.07 + side * .7 : 1.94) + .21 * Math.cos(f)
        const z = (side ? -.56 : .27) + .23 * Math.sin(f)
        lamp.position.set(x, y, z)
        lamp.rotation.set(.09 * Math.cos(f), .23 * Math.sin(f) + side * .24, .13 * Math.sin(f * 2))
        tail.rotation.z = .26 * Math.sin(f * 2 - .65) - lamp.rotation.z
        glows.add(x, y, z, side ? 1.9 : 3.52, c[3], .88 + .09 * Math.cos(a * 2))
      }
      for (const l of lights) {
        const u = (phase + l.offset) % 1
        motes.add(l.x + .12 * Math.sin(u * 12), 3.54 * u, l.z, l.size, c[5], Math.sin(u * Math.PI))
      }
      glows.end(); motes.end()
    } }
  },
}
export default harborLights
