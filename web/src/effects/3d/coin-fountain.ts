// 星币喷泉 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（1.6 秒单次）：0s 地面闪出金光，光环贴地扩开，火花向上窜起；0–0.25s 十四枚金币先后喷出，
// 沿抛物线升起再落下，一路翻滚，币面的星徽与边环随朝向明暗变化，正对光时闪出高光，身后拖一道淡淡的金光；
// 半空有星芒闪烁；金币落地即化作一点星光，1.56s 前全部落完，最后一帧为空。
// 金币是写入深度的实体，会互相遮挡；锚点在喷出点的地面。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, Streaks, TAU, ground, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 总时长；G 重力；R、HALF 金币的半径与半厚
const D = 1.6, G = 12, R = .2, HALF = .024

// 金币：两面有四角星徽和一圈凸起的边环，侧面是一圈齿纹
const COIN = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim;
void main() {
  vec3 n = normalize(vNormal), v = normalize(vView);
  vec3 c = facet(n, v, uDark, uMid, uLight, uRim, 30.);
  float r = length(vPos.xz) / ${R};
  if (abs(vPos.y) > ${HALF * .98} && r < .995) {
    vec2 q = sqrt(abs(vPos.xz) / ${R * .66});
    c *= .8 + .32 * smoothstep(1.05, .95, q.x + q.y) + .26 * smoothstep(.07, .03, abs(r - .84));
  } else c *= .76 + .24 * step(.5, fract(atan(vPos.z, vPos.x) / TAU * 32.));
  gl_FragColor = vec4(min(c, 1.), 1.);
}`
const RING = /* glsl */`
uniform vec3 uColor, uHot; uniform float uGrow, uAlpha;
void main() {
  float r = length(vUv * 2. - 1.);
  float ring = smoothstep(.09, 0., abs(r - uGrow)), pool = pow(max(0., 1. - r / max(uGrow, .001)), 1.6) * .45;
  gl_FragColor = vec4(mix(uColor, uHot, ring), (ring + pool) * uAlpha);
}`

const coinFountain: Effect3DModule = {
  meta: {
    size: [224, 240], origin: [112, 188], duration: D, loop: false, fps: 30, unit: 54,
    // 星币配色：由深褐经金黄到乳白
    palette: ['#2a1608', '#6b3a12', '#b06a1c', '#e79a2a', '#ffc94a', '#ffe58f', '#fffbe6'],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 83 + 23)
    const root = new THREE.Group()
    const ring = new THREE.Mesh(ground(1.6), shader(RING, { uColor: tint(C[4]), uHot: tint(C[6]), uGrow: 0, uAlpha: 0 }))
    const flash = new Glows(1), stars = new Glows(40, { shape: 'star', depthTest: false }), trails = new Streaks(40)
    root.add(ring, flash.points, trails.mesh)
    const disc = new THREE.CylinderGeometry(R, R, HALF * 2, 28)
    const coins = Array.from({ length: 14 }, () => {
      const mesh = new THREE.Mesh(disc, shader(COIN, { uDark: tint(C[2]), uMid: tint(C[3]), uLight: tint(C[5]), uRim: tint(C[6]) }, { blend: 'solid' }))
      mesh.rotation.order = 'YXZ'; mesh.visible = false
      root.add(mesh)
      const lift = r.range(5.4, 7.6), flight = 2 * lift / G
      return {
        mesh, lift, flight, start: Math.min(r.range(0, .25), 1.36 - flight), angle: r.range(0, TAU), speed: r.range(.4, 1.25),
        yaw: r.range(0, TAU), spin: r.range(9, 16) * (r.next() < .5 ? -1 : 1), tilt: r.range(0, TAU),
      }
    })
    root.add(stars.points)
    const sparks = Array.from({ length: 18 }, () => ({ start: r.range(0, .1), angle: r.range(0, TAU), speed: r.range(.3, 1.4), lift: r.range(3, 6), life: r.range(.36, .55) }))
    const twinkles = Array.from({ length: 12 }, () => ({ start: r.range(.15, 1.05), x: r.range(-1.2, 1.2), y: r.range(.6, 2.7), z: r.range(-.8, .8), size: r.range(.4, .7) }))
    return {
      root,
      update(t) {
        const wave = clamp(t / .5)
        ring.visible = t < D && wave < 1
        ring.material.uniforms.uGrow.value = outCubic(clamp(t / .45)); ring.material.uniforms.uAlpha.value = Math.min(1, t / .03) * (1 - wave) ** 1.4
        flash.begin()
        if (t < .3) flash.add(0, .25, 0, 2.8 * (.3 + .7 * outCubic(clamp(t / .2))), C[5], (1 - t / .3) ** 1.3 * .85)
        flash.end()
        trails.begin(); stars.begin()
        for (const coin of coins) {
          const s = t - coin.start
          const at = (x: number): [number, number, number] => [Math.cos(coin.angle) * coin.speed * x, .12 + coin.lift * x - .5 * G * x * x, Math.sin(coin.angle) * coin.speed * x]
          coin.mesh.visible = s > 0 && s < coin.flight
          if (coin.mesh.visible) {
            coin.mesh.position.set(...at(s)); coin.mesh.rotation.set(coin.tilt + coin.spin * s, coin.yaw, 0)
            coin.mesh.scale.setScalar(Math.min(1, .35 + s / .1))
            trails.add(at(s), at(Math.max(0, s - .07)), .13, C[4], Math.min(1, s / .1) * .32)
          } else if (s >= coin.flight && s < coin.flight + .2) {
            // 落地：化作一点星光
            const k = (s - coin.flight) / .2, [x, , z] = at(coin.flight)
            stars.add(x, .14, z, .4 + .4 * Math.sin(Math.PI * k), C[5], (1 - k) ** 1.2)
          }
        }
        for (const spark of sparks) {
          const s = t - spark.start
          if (s <= 0 || s >= spark.life) continue
          const at = (x: number): [number, number, number] => [Math.cos(spark.angle) * spark.speed * x, .1 + spark.lift * x - .5 * 9 * x * x, Math.sin(spark.angle) * spark.speed * x]
          trails.add(at(s), at(Math.max(0, s - .06)), .07, C[6], (1 - s / spark.life) ** 1.2)
        }
        for (const twinkle of twinkles) {
          const k = (t - twinkle.start) / .3
          if (k > 0 && k < 1) stars.add(twinkle.x, twinkle.y, twinkle.z, twinkle.size, C[6], Math.sin(Math.PI * k) ** 2)
        }
        trails.end(); stars.end()
      },
    }
  },
}
export default coinFountain
