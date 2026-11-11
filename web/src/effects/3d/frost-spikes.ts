// 霜晶突刺 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（1.5 秒单次）：0s 落点闪出寒光，霜花贴着地面向外蔓延；0.06–0.4s 一根主刺和两圈斜向外的冰刺破土而出，
// 冲过头再回落，碎冰拖着短尾溅开；0.4–0.95s 冰刺立住，棱面分出明暗，尖端闪烁，寒雾贴地散开；
// 0.95s 起冰刺自薄处消融，边缘亮起后碎成向上飘散的冰屑，霜花同时淡去，最后一帧为空。
// 冰刺是写入深度的实体，会互相遮挡；锚点在冰刺丛脚下的地面中心。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random, type RGB } from '../../effects-2d.ts'
import { Glows, Streaks, TAU, ground, outBack, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 总时长；G 碎冰下落的重力；RISE 一根冰刺长出来的时间；MELT 消融的时间
const D = 1.5, G = 9, RISE = .16, MELT = .42
const UP = new THREE.Vector3(0, 1, 0)
const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]

// 冰刺：按面着色，越往尖端越亮；uDissolve 升高时自噪声的低处镂空，镂空的边缘发亮
const ICE = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim; uniform float uDissolve, uFlash, uSeed;
void main() {
  float grain = fbm3(vPos * vec3(3.2, 2.2, 3.2) + uSeed);
  if (grain < uDissolve) discard;
  vec3 c = facet(flatNormal(vView), normalize(vView), uDark, uMid, uLight, uRim, 26.);
  c = mix(c, uLight, vPos.y * .3);
  c += uRim * smoothstep(uDissolve + .09, uDissolve, grain) * step(.001, uDissolve) + uFlash;
  gl_FragColor = vec4(min(c, 1.), 1.);
}`
// 霜花：自中心向外蔓延到 uGrow，边缘参差并有一道亮边，内部是放射状的霜纹
const FROST = /* glsl */`
uniform vec3 uColor, uHot; uniform float uGrow, uAlpha, uSeed;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x) / TAU;
  float front = uGrow * (.86 + .14 * tnoise(vec2(a * 14. + uSeed, .5), vec2(14., 1.)));
  float veins = smoothstep(.5, .8, tfbm(vec2(a * 22. + uSeed, r * 7.), vec2(22., 64.)));
  float edge = smoothstep(.08, 0., abs(r - front));
  float inside = smoothstep(front, front - .2, r) * (.18 + .55 * veins) * (.35 + .65 * r / max(front, .01));
  gl_FragColor = vec4(mix(uColor, uHot, min(1., edge + veins * .5)), (inside + edge * .85) * uAlpha);
}`

const frostSpikes: Effect3DModule = {
  meta: {
    size: [256, 224], origin: [128, 168], duration: D, loop: false, fps: 30, unit: 50,
    // 霜晶配色：由深海蓝经冰蓝到近白
    palette: ['#0c1a33', '#1c3a6e', '#2f6fb0', '#5aa8e0', '#8fd6f5', '#c8f1ff', '#f6fdff'],
    // 主刺破土与外圈冰刺顶出各算一次
    hits: [{ at: .12, power: 1.1 }, { at: .24, power: .45 }],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 71 + 13), offset = seedOffset(seed)
    const root = new THREE.Group()
    const frost = new THREE.Mesh(ground(1.95), shader(FROST, { uColor: tint(C[4]), uHot: tint(C[6]), uGrow: 0, uAlpha: 0, uSeed: offset }))
    root.add(frost)
    // 六棱冰锥：底部略收，肩部最宽，向上收成尖
    const crystal = new THREE.LatheGeometry([new THREE.Vector2(.55, 0), new THREE.Vector2(1, .2), new THREE.Vector2(0, 1)], 6)
    // 冰刺的布局：一根主刺，内圈六根，外圈九根；越靠外越矮、越向外倾斜、破土越晚
    const plan = [{ angle: 0, distance: 0, height: 2.3, radius: .34, tilt: r.range(0, .08), delay: .06 }]
    for (let i = 0; i < 6; i++) plan.push({ angle: TAU * i / 6 + r.range(-.3, .3), distance: r.range(.5, .72), height: r.range(1.1, 1.6), radius: r.range(.2, .26), tilt: r.range(.38, .6), delay: .1 + r.range(0, .07) })
    for (let i = 0; i < 9; i++) plan.push({ angle: TAU * (i + .5) / 9 + r.range(-.2, .2), distance: r.range(1, 1.3), height: r.range(.5, .85), radius: r.range(.12, .17), tilt: r.range(.6, .9), delay: .17 + r.range(0, .09) })
    const spikes = plan.map((item, i) => {
      const mesh = new THREE.Mesh(crystal, shader(ICE, {
        uDark: tint(mix(C[1], C[2], .6)), uMid: tint(C[3]), uLight: tint(C[5]), uRim: tint(C[6]), uDissolve: 0, uFlash: 0, uSeed: offset + i * 2.3,
      }, { blend: 'solid', side: THREE.DoubleSide }))
      const lean = new THREE.Vector3(Math.cos(item.angle) * Math.sin(item.tilt), Math.cos(item.tilt), Math.sin(item.angle) * Math.sin(item.tilt))
      mesh.position.set(Math.cos(item.angle) * item.distance, 0, Math.sin(item.angle) * item.distance)
      mesh.quaternion.setFromUnitVectors(UP, lean).multiply(new THREE.Quaternion().setFromAxisAngle(UP, r.range(0, TAU)))
      mesh.visible = false
      root.add(mesh)
      // 消融时从刺身飘出的冰屑：出发点在刺身上，向外上方散开
      const shards = Array.from({ length: 3 }, () => ({
        along: r.range(.3, .95), delay: r.range(0, .12), speed: r.range(.8, 2), turn: r.range(0, TAU), lift: r.range(.8, 2.2),
      }))
      return { ...item, mesh, lean, melt: .95 + r.range(0, .1), shards, twinkle: r.range(.36, .62) }
    })
    const flash = new Glows(1), mist = new Glows(12), glints = new Glows(spikes.length, { shape: 'star', depthTest: false })
    const chips = new Streaks(30 + spikes.length * 3)
    root.add(mist.points, flash.points, chips.mesh, glints.points)
    const burst = Array.from({ length: 30 }, () => ({
      start: .07 + r.range(0, .12), angle: r.range(0, TAU), speed: r.range(1.2, 3), lift: r.range(2.6, 5.2), life: r.range(.42, .7), width: r.range(.05, .1),
    }))
    const fog = Array.from({ length: 12 }, (_, i) => ({ angle: TAU * i / 12 + r.range(-.2, .2), reach: r.range(1.1, 1.75), size: r.range(1, 1.7), start: .1 + r.range(0, .25) }))
    return {
      root,
      update(t) {
        const done = t >= D
        const fade = (1 - clamp((t - .95) / .5)) ** 1.5
        frost.visible = !done && fade > 0
        frost.material.uniforms.uGrow.value = outCubic(clamp(t / .3)); frost.material.uniforms.uAlpha.value = Math.min(1, t / .05) * fade
        flash.begin()
        if (t < .25) flash.add(0, .3, 0, 3.2 * (.4 + .6 * outCubic(t / .25)), C[5], (1 - t / .25) ** 1.5 * .85)
        flash.end()
        chips.begin(); glints.begin()
        for (const spike of spikes) {
          const k = clamp((t - spike.delay) / RISE), m = clamp((t - spike.melt) / MELT), { mesh } = spike
          mesh.visible = k > 0 && m < .97
          if (mesh.visible) {
            const grow = outBack(k, 1.5), wide = spike.radius * (.6 + .4 * k) * (1 - .12 * m)
            mesh.scale.set(wide, spike.height * grow * (1 - .08 * m), wide)
            mesh.material.uniforms.uDissolve.value = m; mesh.material.uniforms.uFlash.value = .5 * (1 - k) + .3 * Math.sin(Math.PI * clamp(m * 3))
            // 立住之后尖端闪一下星芒
            const blink = (t - spike.twinkle) / .3
            if (blink > 0 && blink < 1 && spike.height > 1) glints.add(mesh.position.x + spike.lean.x * spike.height, spike.lean.y * spike.height, mesh.position.z + spike.lean.z * spike.height, .62, C[6], Math.sin(Math.PI * blink) ** 2)
          }
          for (const shard of spike.shards) {
            const age = t - spike.melt - shard.delay
            if (age <= 0 || age >= .28) continue
            const at = (s: number): [number, number, number] => [
              mesh.position.x + spike.lean.x * spike.height * shard.along + Math.cos(shard.turn) * shard.speed * s,
              spike.lean.y * spike.height * shard.along + shard.lift * s - 2 * s * s,
              mesh.position.z + spike.lean.z * spike.height * shard.along + Math.sin(shard.turn) * shard.speed * s,
            ]
            chips.add(at(age), at(Math.max(0, age - .06)), .07, C[6], (1 - age / .28) ** 1.2 * .9)
          }
        }
        for (const chip of burst) {
          const age = t - chip.start
          if (age <= 0 || age >= chip.life) continue
          const at = (s: number): [number, number, number] => [Math.cos(chip.angle) * chip.speed * s, chip.lift * s - .5 * G * s * s, Math.sin(chip.angle) * chip.speed * s]
          if (at(age)[1] > 0) chips.add(at(age), at(Math.max(0, age - .05)), chip.width, C[5], (1 - age / chip.life) ** 1.2)
        }
        chips.end(); glints.end()
        mist.begin()
        for (const puff of fog) {
          const u = (t - puff.start) / (1.35 - puff.start)
          if (u <= 0 || u >= 1) continue
          const reach = .3 + puff.reach * outCubic(u)
          mist.add(Math.cos(puff.angle) * reach, .14, Math.sin(puff.angle) * reach, puff.size * (.6 + .6 * u), C[4], Math.sin(Math.PI * u) ** .8 * .16)
        }
        mist.end()
      },
    }
  },
}
export default frostSpikes
