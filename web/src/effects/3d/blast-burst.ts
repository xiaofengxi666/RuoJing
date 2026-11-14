// 烈焰爆裂 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（1.4 秒单次）：0s 起爆点闪出白光，冲击环贴着地面扩开；0.03–0.33s 火球翻滚着膨胀，表面随噪声鼓起，
// 凸起处最热，火星拖着长尾向四周抛射，碎石翻滚着飞出；0.33s 后火球缓缓上升，由白黄冷却成橙红再到暗烟，
// 并自薄处烧穿；余烬上浮闪烁，烟团升起后散尽，最后一帧为空。
// 火球与碎石是写入深度的实体，会挡住身后的火星；锚点在起爆点下方的地面。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random, type RGB } from '../../effects-2d.ts'
import { Glows, NOISE, Streaks, TAU, VARYINGS, ground, lerp, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

// D 总时长；G 火星下坠的重力
const D = 1.4, G = 6
// 火球由一大两小三团组成：相对起爆点的偏移、大小、起爆延迟。小团错开鼓出，轮廓不再是一个正圆
const LOBES = [[0, 0, 0, 1, .03], [-.6, .3, .32, .6, .07], [.56, .12, -.22, .68, .1]]
const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]
const outExpo = (x: number) => x >= 1 ? 1 : 1 - 2 ** (-10 * x)

// 火球：单位球沿法线按噪声鼓起，噪声随时间上翻
const BILLOW = VARYINGS + NOISE + /* glsl */`
uniform float uTime, uSeed, uPuff; varying float vNoise;
void main() {
  vec3 dir = normalize(position);
  float n = fbm3(dir * 2.1 + vec3(0., -uTime * 1.1, 0.) + uSeed);
  vUv = uv; vPos = dir; vNoise = n;
  vec4 mv = modelViewMatrix * vec4(dir * (1. + (n - .5) * uPuff), 1.);
  vNormal = normalMatrix * dir; vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`
// 火球的颜色由「热度」决定：随 uAge 冷却，鼓起处更热；密度低处先被烧穿
const FIRE = /* glsl */`
uniform vec3 uHot, uWarm, uMid, uDeep, uSmoke; uniform float uAge, uTime, uSeed; varying float vNoise;
void main() {
  float density = fbm3(vPos * 4.3 + vec3(0., -uTime * 1.8, 0.) + uSeed * 1.7) * .55 + vNoise * .45;
  float hole = uAge * 1.15 - .22;
  if (density < hole) discard;
  float heat = clamp(1.25 - uAge * 1.9 + (density - .5) * 1.5, 0., 1.);
  vec3 c = mix(uSmoke, uDeep, smoothstep(0., .25, heat));
  c = mix(c, uMid, smoothstep(.22, .5, heat));
  c = mix(c, uWarm, smoothstep(.48, .78, heat));
  c = mix(c, uHot, smoothstep(.78, 1., heat));
  c = mix(c, uWarm, smoothstep(.07, 0., density - hole) * (1. - uAge));
  float rim = pow(1. - max(dot(normalize(vNormal), normalize(vView)), 0.), 1.5);
  gl_FragColor = vec4(c * (1. - rim * .4 * (1. - heat)), 1.);
}`
const SHOCK = /* glsl */`
uniform vec3 uColor, uHot; uniform float uGrow, uAlpha;
void main() {
  float r = length(vUv * 2. - 1.);
  float ring = smoothstep(.1, 0., abs(r - uGrow)), pool = pow(max(0., 1. - r / max(uGrow, .001)), 1.5) * .4;
  gl_FragColor = vec4(mix(uColor, uHot, ring), (ring + pool) * uAlpha);
}`
const ROCK = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim;
void main() { gl_FragColor = vec4(facet(flatNormal(vView), normalize(vView), uDark, uMid, uLight, uRim, 400.), 1.); }`

const blastBurst: Effect3DModule = {
  meta: {
    size: [256, 256], origin: [128, 200], duration: D, loop: false, fps: 30, unit: 44,
    // 烈焰配色：由焦黑经赤橙到亮黄
    palette: ['#1c0f0c', '#4a1b10', '#8f2c12', '#d9541a', '#ff8f2a', '#ffd166', '#fff7da'],
    hits: [{ at: .03, power: 1.5 }],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 73 + 17), offset = seedOffset(seed)
    const root = new THREE.Group()
    const shock = new THREE.Mesh(ground(2.4), shader(SHOCK, { uColor: tint(C[4]), uHot: tint(C[6]), uGrow: 0, uAlpha: 0 }))
    const sphere = new THREE.IcosahedronGeometry(1, 14)
    const balls = LOBES.map((_, i) => {
      const mesh = new THREE.Mesh(sphere, shader(FIRE, {
        uHot: tint(C[6]), uWarm: tint(C[5]), uMid: tint(C[4]), uDeep: tint(C[2]), uSmoke: tint(C[0]), uAge: 0, uTime: 0, uSeed: offset + i * 5.3, uPuff: .35,
      }, { blend: 'solid', vertex: BILLOW }))
      mesh.frustumCulled = false; mesh.visible = false
      return mesh
    })
    const smoke = new Glows(12, { blend: 'alpha', shape: 'puff' }), halo = new Glows(2), embers = new Glows(28), sparks = new Streaks(48)
    root.add(shock, ...balls, smoke.points, halo.points, sparks.mesh, embers.points)
    // 碎石：小四面体沿抛物线飞出并翻滚，落地即消失
    const rocks = Array.from({ length: 7 }, () => {
      const mesh = new THREE.Mesh(new THREE.TetrahedronGeometry(r.range(.09, .15)), shader(ROCK, { uDark: tint(C[0]), uMid: tint(C[1]), uLight: tint(C[2]), uRim: tint(mix(C[1], C[3], .5)) }, { blend: 'solid' }))
      mesh.visible = false
      root.add(mesh)
      return { mesh, angle: r.range(0, TAU), speed: r.range(1.2, 2.5), lift: r.range(3.4, 5.2), spin: [r.range(-12, 12), r.range(-12, 12)] }
    })
    const flying = Array.from({ length: 48 }, () => {
      const angle = r.range(0, TAU), rise = r.range(.05, 1.3)
      return { heading: [Math.cos(angle) * Math.cos(rise), Math.sin(rise), Math.sin(angle) * Math.cos(rise)], lead: r.range(.8, 1.75), life: r.range(.5, .9), width: r.range(.06, .12), hot: r.next() < .4 }
    })
    const cinders = Array.from({ length: 28 }, (_, i) => ({
      start: .28 + r.range(0, .4), angle: r.range(0, TAU), reach: r.range(.2, 1.5), height: r.range(.5, 2.1), rise: r.range(.5, 1.2), size: r.range(.12, .24), blink: r.range(4, 8), hot: i % 3 === 0,
    }))
    const puffs = Array.from({ length: 12 }, () => ({ start: .3 + r.range(0, .3), angle: r.range(0, TAU), reach: r.range(.2, 1), height: r.range(.9, 1.9), size: r.range(.7, 1.15) }))
    return {
      root,
      update(t) {
        const age = clamp((t - .08) / 1.05), wave = clamp((t - .02) / .55)
        shock.visible = t < D && wave < 1
        shock.material.uniforms.uGrow.value = outCubic(clamp((t - .02) / .5)); shock.material.uniforms.uAlpha.value = Math.min(1, t / .03) * (1 - wave) ** 1.4
        const radius = outExpo(clamp((t - .03) / .3)) + .25 * clamp((t - .33) / .8), height = .8 + .55 * t
        balls.forEach((ball, i) => {
          const [dx, dy, dz, size, delay] = LOBES[i], cool = clamp((t - delay - .05) / 1.02)
          const swell = outExpo(clamp((t - delay) / .3)) + .25 * clamp((t - delay - .3) / .8)
          ball.visible = t > delay && cool < .92
          ball.position.set(dx * swell, height + dy * swell, dz * swell); ball.scale.setScalar(Math.max(size * swell, .001))
          ball.material.uniforms.uAge.value = cool; ball.material.uniforms.uTime.value = t; ball.material.uniforms.uPuff.value = .4 + .3 * cool
        })
        halo.begin()
        if (t < .14) halo.add(0, height, 0, 4.6 * (.3 + .7 * outCubic(clamp(t / .1))), C[6], (1 - t / .14) ** 1.2)
        halo.add(0, height, 0, 3.4 * Math.max(radius, .3), C[4], .5 * (1 - age) ** 2 * Math.min(1, t / .04))
        halo.end()
        for (const rock of rocks) {
          const s = t - .04, y = .7 + rock.lift * s - .5 * 9 * s * s
          rock.mesh.visible = s > 0 && y > 0
          rock.mesh.position.set(Math.cos(rock.angle) * rock.speed * s, y, Math.sin(rock.angle) * rock.speed * s)
          rock.mesh.rotation.set(rock.spin[0] * s, rock.spin[1] * s, 0)
        }
        sparks.begin()
        for (const spark of flying) {
          const s = t - .04
          if (s <= 0 || s >= spark.life) continue
          // 起初贴着火球表面一起冲出，随后领先于火球；尾巴的起点还埋在火球里，被火球挡住
          const at = (x: number): [number, number, number] => {
            const reach = .95 * outExpo(x / .3) + spark.lead * (1 - Math.exp(-4 * x))
            return [spark.heading[0] * reach, .8 + spark.heading[1] * reach - .5 * G * x * x, spark.heading[2] * reach]
          }
          if (at(s)[1] > 0) sparks.add(at(s), at(Math.max(0, s - .06)), spark.width, spark.hot ? C[6] : mix(C[5], C[4], s / spark.life), (1 - s / spark.life) ** 1.2)
        }
        sparks.end()
        embers.begin()
        for (const cinder of cinders) {
          const u = (t - cinder.start) / (1.36 - cinder.start)
          if (u <= 0 || u >= 1) continue
          embers.add(Math.cos(cinder.angle) * cinder.reach, cinder.height + cinder.rise * u, Math.sin(cinder.angle) * cinder.reach,
            cinder.size * (1 - .5 * u), cinder.hot ? C[6] : C[5], Math.sin(Math.PI * u) ** .7 * (.6 + .4 * Math.sin(cinder.blink * TAU * u)))
        }
        embers.end()
        smoke.begin()
        for (const puff of puffs) {
          const u = (t - puff.start) / (1.38 - puff.start)
          if (u <= 0 || u >= 1) continue
          smoke.add(Math.cos(puff.angle) * puff.reach * (1 + .5 * u), puff.height + 1.3 * u, Math.sin(puff.angle) * puff.reach * (1 + .5 * u), puff.size * lerp(.7, 1.5, u), mix(C[1], C[0], u), Math.min(1, u * 5) * (1 - u) * .55)
        }
        smoke.end()
      },
    }
  },
}
export default blastBurst
