import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../../effects-2d.ts'
import { Glows, lerp, seedOffset, shader, TAU, tint, type Effect3DModule } from '../../../effects-3d.ts'
import { dial, envelope, frame, progress, scorch, shockwave, surface } from './materials.ts'

const slam = 1.37
export const colossus: Effect3DModule = {
  meta: frame(2.65, ['#192732', '#293f4e', '#466068', '#7d8f94', '#a7beb8', '#d9efb7', '#f9fff3'], 'ground',
    { hits: [{ at: slam, power: 1.65, crit: true }], unit: 35 }),
  build({ palette, seed }) {
    const root = new THREE.Group(), apparition = new THREE.Group(), C = ramp(palette), rng = random(seed)
    const rock = surface(C, seedOffset(seed))
    const light = shader('uniform vec3 uGold; uniform float uAlpha; void main() { gl_FragColor = vec4(uGold, uAlpha); }',
      { uGold: tint(C[5]), uAlpha: 0 })
    // Floating slabs frame a luminous prism. The hammer head reaches the anchor at the end of its swing.
    const chunk = new THREE.DodecahedronGeometry(1)
    const chest = new THREE.Mesh(chunk, rock)
    chest.position.set(-.02, 1.45, -.04); chest.scale.set(.63, .53, .39)
    const helm = new THREE.Mesh(new THREE.OctahedronGeometry(1), rock)
    helm.position.set(.03, 2.15, .08); helm.scale.set(.29, .36, .27)
    const chestLight = new THREE.Mesh(new THREE.OctahedronGeometry(1), light)
    chestLight.position.set(.05, 1.43, .38); chestLight.scale.set(.17, .27, .12)
    const floating = [[-.50, .82, .19], [.42, .72, -.11], [-.10, .31, .12], [-.69, 1.44, 0]].map(([x, y, z]) => {
      const slab = new THREE.Mesh(chunk, rock)
      const scale = rng.range(.17, .27)
      slab.scale.set(scale, scale * 1.35, scale * .82)
      apparition.add(slab)
      return { slab, x, y, z }
    })
    const arm = new THREE.Group()
    arm.position.set(.33, 1.6, .12)
    const shoulder = new THREE.Mesh(chunk, rock), head = new THREE.Mesh(chunk, rock)
    shoulder.position.x = .36; shoulder.scale.set(.44, .25, .28)
    head.position.set(2.10, .04, 0); head.scale.set(.25, .47, .33)
    const haft = new THREE.Mesh(new THREE.CylinderGeometry(.038, .052, 1.65, 8), light)
    haft.position.x = 1.29; haft.rotation.z = Math.PI / 2
    const inset = new THREE.Mesh(new THREE.OctahedronGeometry(.15), light)
    inset.position.set(2.10, .04, .31); inset.scale.y = 1.8
    arm.add(shoulder, head, haft, inset); apparition.add(chest, helm, chestLight, arm)
    const sigil = dial(C, 4, rng.next()), shock = shockwave(C), motes = new Glows(58, { shape: 'star' })
    const flecks = Array.from({ length: 56 }, () => ({ a: rng.range(0, TAU), offset: rng.next(), v: rng.range(.65, 2.4), size: rng.range(.09, .22) }))
    // 重锤落地时地面龟裂，碎石沿抛物线向外崩飞后落回地面
    const cracks = scorch(C, seedOffset(seed) + 2.7, 1.9)
    const rubble = new THREE.InstancedMesh(chunk, surface(C, seedOffset(seed), { instanced: true }), 14)
    rubble.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    rubble.frustumCulled = false
    const pose = new THREE.Object3D()
    const stones = Array.from({ length: rubble.count }, (_, i) => ({
      a: i * TAU / 14 + rng.range(-.3, .3), v: rng.range(.9, 2.1), lift: rng.range(2.2, 3.6),
      size: rng.range(.06, .13), spin: rng.range(-9, 9),
    }))
    root.add(cracks.mesh, apparition, sigil.mesh, shock.mesh, motes.points, rubble)
    return { root, update(t) {
      root.visible = t < colossus.meta.duration
      const rise = outCubic(progress(t, 0, .72)), fade = 1 - progress(t, 1.66, 2.42)
      const raise = progress(t, 0, 1.06), swing = progress(t, 1.08, slam)
      apparition.scale.setScalar((.15 + rise * .85) * (.32 + .68 * fade))
      apparition.position.set(-1.32, .96 * (1 - rise) + .36 * (1 - fade), -.12)
      apparition.visible = fade > .001 && rise > .001
      light.uniforms.uAlpha.value = fade * rise
      arm.rotation.z = lerp(.39 + raise * .87, -.90, swing * swing)
      for (const [i, piece] of floating.entries()) {
        piece.slab.position.set(piece.x * (1.4 - rise * .4), piece.y + .07 * Math.sin(t * 5 + i), piece.z)
        piece.slab.rotation.set(.18 * t + i, .3 * Math.sin(t + i), .11 * i)
      }
      const target = .38 + 1.48 * outCubic(progress(t, 0, .83))
      sigil.set(target, (.28 + .72 * rise) * (1 - progress(t, slam, 1.93)), t * .7)
      const wave = progress(t, slam, 2.16)
      shock.set(.12 + outCubic(wave) * 2.82, envelope(t, slam - .02, slam + .03, slam + .13, 2.16))
      const since = t - slam
      cracks.set(outCubic(progress(since, 0, .18)), 1 - progress(since, .1, .9), .8 * envelope(since, 0, .03, .85, 1.25))
      rubble.count = 0
      for (const s of stones) {
        if (since <= 0) break
        const y = .08 + s.lift * since - 6.5 * since * since
        if (y < 0) continue
        const r = .2 + s.v * since
        pose.position.set(r * Math.cos(s.a), y, r * Math.sin(s.a))
        pose.rotation.set(s.spin * since, s.a, s.spin * since * .6)
        pose.scale.set(s.size, s.size * .8, s.size * .9)
        pose.updateMatrix()
        rubble.setMatrixAt(rubble.count++, pose.matrix)
      }
      rubble.visible = rubble.count > 0
      rubble.instanceMatrix.needsUpdate = rubble.visible
      motes.begin()
      for (const p of flecks) {
        const age = (t * .72 + p.offset) % 1
        if (t < slam) motes.add(Math.cos(p.a) * target, .08 + age * 1.7, Math.sin(p.a) * target, p.size, C[5], Math.sin(Math.PI * age) * rise * .73)
        else {
          const s = t - slam, r = s * p.v
          motes.add(r * Math.cos(p.a), .14 + (2 + p.offset) * s - 2.1 * s * s, r * Math.sin(p.a), p.size * (1 - clamp(s / 1.2)), C[5], 1 - progress(t, 1.48, 2.57))
        }
      }
      motes.end()
    } }
  },
}
