import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, HIT, Streaks, TAU, ground, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress, shockwave } from './small-magic/materials.ts'

const duration = 1.4, tap = .36, downbeat = .70
const diaphragm = /* glsl */`
  uniform vec3 uInk, uPink, uLime, uWhite;
  uniform float uKick, uAlpha;
  void main() {
    vec2 p = vUv * 2. - 1.;
    float a = atan(p.y, p.x + .00001), r = length(p);
    float oct = r * cos(mod(a + TAU / 16., TAU / 8.) - TAU / 16.);
    float edge = 1. - smoothstep(.012, .012 + max(.007, fwidth(oct)), abs(oct - .81));
    float gap = smoothstep(.07, .17, abs(sin(a * 4.)));
    float band = (1. - smoothstep(.044, .055, abs(oct - .69))) * gap;
    float ridges = .5 + .5 * cos((r - uKick * .13) * 53.);
    float cone = (1. - smoothstep(.38, .61, r)) * (.18 + .34 * ridges);
    float cap = 1. - smoothstep(.1, .22 + .10 * uKick, r);
    vec3 color = mix(uInk, uPink, cone + cap * .45);
    color = mix(color, uLime, max(band, cap * uKick));
    color = mix(color, uWhite, edge * (.6 + .4 * uKick));
    gl_FragColor = vec4(color, (1. - smoothstep(.81, .835, oct)) * uAlpha);
  }`

const grille = /* glsl */`
  uniform vec3 uInk, uAccent, uPaper;
  void main() {
    float face = abs(normalize(vNormal).z);
    float column = vPos.x + .46 * vPos.y;
    float stepY = fract(vPos.y * 5. - column * .65);
    float dash = smoothstep(.27, .34, stepY) * (1. - smoothstep(.70, .77, stepY));
    float dots = length(fract(vec2(column * 9., vPos.y * 16.)) - .5);
    float ink = (1. - smoothstep(.12, .24, dots)) * (1. - dash);
    vec3 col = mix(uInk, uAccent, .49 + .45 * dash - .33 * ink);
    col = mix(col, uPaper, .8 * smoothstep(.77, .96, vPos.y));
    gl_FragColor = vec4(col * (.63 + .37 * face), 1.);
  }`

// A short hold on the leading edge gives each beat its own attack and decay.
function kick(t: number, at: number, decay: number) {
  return t < at ? 0 : (1 - progress(t, at + .055, at + decay)) ** 2
}

const bassQuake: Effect3DModule = {
  meta: { size: [256, 208], origin: [128, 153], unit: 43, duration, loop: false, fps: 30,
    palette: ['#191726', '#392742', '#d93876', '#fb658d', '#a5e638', '#e4fa86', '#fff5d2'],
    hits: [{ at: tap, power: .44 }, { at: downbeat, power: 1.23, crit: true }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), c = ramp(palette), rng = random(seed)
    const drum = new THREE.Mesh(ground(1.17), shader(diaphragm, {
      uInk: tint(c[0]), uPink: tint(c[2]), uLime: tint(c[4]), uWhite: tint(c[6]), uKick: 0, uAlpha: 1,
    }, { blend: 'alpha', side: THREE.DoubleSide }))
    const silhouette = new THREE.Shape()
    silhouette.moveTo(-.21, 0); silhouette.lineTo(.16, 0); silhouette.lineTo(.29, .95)
    silhouette.lineTo(.10, .82); silhouette.lineTo(-.13, 1); silhouette.closePath()
    const plate = new THREE.ExtrudeGeometry(silhouette, { depth: .15, bevelEnabled: false })
    plate.translate(0, 0, -.075)
    const inks = [4, 2].map(color => shader(grille, { uInk: tint(c[0]), uAccent: tint(c[color]), uPaper: tint(c[6]) },
      { blend: 'solid' }))
    const panels = Array.from({ length: 14 }, (_, i) => {
      const angle = i / 14 * TAU + rng.range(-.047, .047)
      const mesh = new THREE.Mesh(plate, inks[i % 3 ? 0 : 1])
      root.add(mesh)
      return { mesh, angle, height: rng.range(1.26, 2.08) * (1 - .24 * Math.cos(angle)), radius: rng.range(.70, .86) }
    })
    const waves = [shockwave(c), shockwave(c)]
    waves[1].mesh.material.uniforms.uColor.value = tint(c[4])
    const debris = Array.from({ length: 46 }, (_, i) => {
      const a = rng.range(0, TAU)
      return { at: i < 13 ? tap : downbeat, life: rng.range(.25, .61), a, reach: rng.range(.55, 1.76),
        lift: rng.range(.36, 1.48), color: c[[2, 4, 5, 6][i % 4]] }
    })
    const streaks = new Streaks(debris.length), dots = new Glows(debris.length, { shape: 'puff' })
    const flash = new Glows(1, { shape: 'star' })
    root.add(drum, ...waves.map(wave => wave.mesh), streaks.mesh, dots.points, flash.points)
    return { root, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const first = kick(t, tap, .33), second = kick(t, downbeat, .56)
      const lift = Math.max(first, second), pulse = Math.max(.62 * first, second)
      const charge = outCubic(progress(t, 0, tap)), tail = 1 - progress(t, 1.08, duration)
      const spread = outCubic(progress(t, downbeat, 1.08))
      const drumScale = (.28 + .72 * charge + .22 * pulse) * tail
      drum.position.y = .16 + .94 * lift
      drum.rotation.x = .12 + .61 * lift
      drum.scale.setScalar(drumScale)
      drum.material.uniforms.uKick.value = pulse
      drum.material.uniforms.uAlpha.value = tail
      for (const { mesh, angle, height, radius } of panels) {
        const r = (radius + .29 * first + .64 * spread) * (.55 + .45 * charge)
        const panelHeight = .09 + height * (.12 * charge + pulse)
        mesh.position.set(Math.sin(angle) * r, .045, Math.cos(angle) * r)
        mesh.rotation.set(0, angle, 0, 'YXZ')
        mesh.rotateX(.19 + .59 * pulse + .66 * spread)
        mesh.scale.set((.38 + .62 * charge) * tail, panelHeight * tail, tail)
      }
      for (const [i, at] of [tap, downbeat].entries()) {
        const k = progress(t, at, at + (i ? .53 : .34))
        waves[i].set((i ? 2.78 : 1.85) * outCubic(k), 1 - k)
      }
      streaks.begin(); dots.begin(); flash.begin()
      flash.add(...HIT, 2.6 * pulse, c[6], pulse)
      for (const bit of debris) {
        const k = (t - bit.at) / bit.life
        if (k < 0 || k >= 1) continue
        const at = (u: number): V3 => {
          const d = .23 + bit.reach * outCubic(u)
          return [Math.cos(bit.a) * d, HIT[1] * (1 - u) + bit.lift * 4 * u * (1 - u), Math.sin(bit.a) * d]
        }
        const head = at(k)
        streaks.add(head, at(clamp(k - .17)), .078, bit.color, 1 - k)
        dots.add(...head, .065 + .065 * (1 - k), bit.color, 1 - k * k)
      }
      streaks.end(); dots.end(); flash.end()
    } }
  },
}
export default bassQuake
