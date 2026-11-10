// 天降陨星 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（2.4 秒单次）：0s 落点亮起一点火光，火焰法阵贴地展开并越转越快，火星自阵中升起，金光沿阵边上窜；
// 0.47s 陨星在左上后方现身，拖着火尾加速斜坠，沿途甩落火团与火星，落点的地面越照越亮；
// 0.92s 砸中地面：白光炸开，火柱冲天，三道冲击环贴地扩开、三道冲击环在空中荡开，火花四射，熔岩碎石弹跳着滚开，
// 地面崩开十一道灼热的裂纹；之后火柱收细熄灭，余焰上窜，裂纹由白热冷却成暗红，余烬上浮后散尽，最后一帧为空。
// 陨星与碎石是写入深度的实体，会挡住身后的光；锚点在落点的地面中心，需要自右上方坠落时打开水平镜像。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random, type RGB } from '../../effects-2d.ts'
import { Glows, PITCH, Streaks, TAU, ground, lerp, seedOffset, shader, tint, type Effect3DModule } from '../../effects-3d.ts'

type V3 = [number, number, number]
// D 总时长；FALL 陨星现身的时刻；HIT 落地的时刻；R 法阵半径；G 碎屑的重力；BOUNCE 落地反弹后保留的竖直速度
const D = 2.4, FALL = .47, HIT = .92, R = 1.3, G = 6, BOUNCE = .38
// 陨星自左上后方斜坠到落点上方；IMPACT 为爆点
const FROM: V3 = [-2.3, 4.3, -1.4], TO: V3 = [0, .28, 0], IMPACT: V3 = [0, .38, 0]
const HEADING = new THREE.Vector3(TO[0] - FROM[0], TO[1] - FROM[1], TO[2] - FROM[2]).normalize()
// 贴地的冲击环：相对落地的延迟、最大半径、持续时间、配色序号、环宽（世界单位）
const SHOCKS = [[0, 2.7, .75, 3, .14], [0, 1.5, .5, 6, .07], [0, 3, 1.1, 5, .18], [.14, 2.2, .9, 3, .12], [.3, 1.6, .8, 6, .07]]
// 空中的冲击环，参数同上；第一道正对相机，其余两道斜着
const HALOS = [[0, 1.6, .32, 6, .12], [0, 1.95, .45, 4, .09], [.02, 1.6, .4, 4, .07]]

const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]
const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
/** 陨星在 t 时刻的位置：带着初速加速下坠，HIT 时到达落点。 */
const fall = (t: number): V3 => {
  const f = clamp((t - FALL) / (HIT - FALL)), e = f * (.3 + .7 * f)
  return [lerp(FROM[0], TO[0], e), lerp(FROM[1], TO[1], e), lerp(FROM[2], TO[2], e)]
}
/** 带阻尼的抛射：初速 v、阻尼 k、重力 g（负值为上浮），s 秒后相对出发点的位移。 */
const drift = (v: V3, k: number, g: number, s: number): V3 => {
  const e = (1 - Math.exp(-k * s)) / k
  return [v[0] * e, v[1] * e - g * (s - e) / k, v[2] * e]
}
/** 会在地面弹跳的抛射：每次落地竖直速度按 BOUNCE 反向、水平速度打六折；返回 s 秒时的位置。 */
function hop([x, y, z]: V3, [vx, vy, vz]: V3, s: number): V3 {
  for (let n = 0; n < 6; n++) {
    const land = (vy + Math.sqrt(vy * vy + 2 * G * y)) / G
    if (s < land) return [x + vx * s, y + vy * s - G * s * s / 2, z + vz * s]
    x += vx * land; z += vz * land; s -= land
    y = 0; vy = (G * land - vy) * BOUNCE; vx *= .6; vz *= .6
  }
  return [x, 0, z]
}

// 法阵：内外各两道圆环、转动的六芒星与反向转动的方阵、一圈长短相间的刻度，中心一团随陨星逼近变亮的火光
const CIRCLE = /* glsl */`
uniform vec3 uColor, uHot; uniform float uSpin, uAlpha, uHeat;
// 细线加一圈淡淡的外晕
float ink(float d, float w) { return smoothstep(w, 0., abs(d)) + smoothstep(w * 4., 0., abs(d)) * .28; }
float polygon(vec2 p, float n, float turn) {
  float a = atan(p.y, p.x) + turn, seg = TAU / n;
  return cos(floor(.5 + a / seg) * seg - a) * length(p);
}
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x);
  float lines = ink(r - .95, .02) + ink(r - .835, .013) + ink(r - .4, .013) + ink(r - .342, .01);
  lines += (ink(polygon(p, 3., uSpin) - .418, .013) + ink(polygon(p, 3., uSpin + TAU / 6.) - .418, .013)) * step(r, .84);
  lines += ink(polygon(p, 4., -uSpin * 1.6) - .283, .011) * step(r, .41);
  float tick = (a + uSpin * .5) / TAU * 48., index = floor(tick + .5);
  lines += smoothstep(.014, .006, abs(tick - index) * TAU / 48. * r) * step(mod(index, 4.) < .5 ? .76 : .87, r) * step(r, .94);
  float pool = pow(max(0., 1. - r), 2.) * (.35 + .65 * uHeat);
  gl_FragColor = vec4(mix(uColor, uHot, min(1., lines * .45 + pool * uHeat)), (min(1., lines) + pool * .5) * uAlpha);
}`
// 地面的火光：落点被陨星照亮，落地后留下渐暗的灼热
const GLOW = /* glsl */`
uniform vec3 uColor, uHot; uniform float uSize, uAlpha;
void main() {
  float pool = pow(max(0., 1. - length(vUv * 2. - 1.) / uSize), 2.);
  gl_FragColor = vec4(mix(uColor, uHot, pool * pool), pool * uAlpha);
}`
// 冲击环：彩色的外晕裹着一道白热的芯，uGrow 与 uWidth 以平面半径为 1
const RING = /* glsl */`
uniform vec3 uColor, uHot; uniform float uGrow, uWidth, uAlpha;
void main() {
  float d = abs(length(vUv * 2. - 1.) - uGrow);
  float halo = smoothstep(uWidth, 0., d), core = smoothstep(uWidth * .3, 0., d);
  gl_FragColor = vec4(mix(uColor, uHot, core), (halo * .5 + core * .8) * uAlpha);
}`
// 火柱：侧面淡出、向上渐隐，火纹向上窜动
const PILLAR = /* glsl */`
uniform vec3 uColor, uHot; uniform float uTime, uSeed, uAlpha;
void main() {
  float face = pow(abs(dot(normalize(vNormal), normalize(vView))), 1.5);
  float flick = .6 + .4 * tnoise(vec2(vUv.x * 9. + uSeed, vUv.y * 5. - uTime * 14.), vec2(9., 64.));
  float fade = pow(1. - vUv.y, 1.4) * smoothstep(0., .05, vUv.y);
  gl_FragColor = vec4(mix(uColor, uHot, face * face), face * fade * flick * uAlpha);
}`
// 地裂：沿裂纹由根部向尖端显出，白热的芯随时间冷却成暗红，靠近落点的一段更热
const CRACK = /* glsl */`
uniform vec3 uCool, uWarm, uHot; uniform float uReveal, uHeat, uAlpha;
void main() {
  if (vUv.x > uReveal) discard;
  float across = abs(vUv.y * 2. - 1.), core = smoothstep(.5, 0., across), halo = smoothstep(1., 0., across);
  float heat = uHeat * (1. - .45 * vUv.x);
  vec3 c = mix(uCool, uWarm, smoothstep(0., .5, heat));
  c = mix(c, uHot, smoothstep(.5, 1., heat) * core);
  gl_FragColor = vec4(c, (core + halo * .5) * smoothstep(1., .75, vUv.x) * uAlpha);
}`
// 陨星与碎石：分面着色的焦黑岩壳，细细的熔痕透出热光；uLead 为物体空间里的前进方向，迎风面烧得白热
const ROCK = /* glsl */`
uniform vec3 uDark, uMid, uLight, uRim, uVein, uHot, uLead; uniform float uHeat, uSeed;
void main() {
  vec3 c = facet(flatNormal(vView), normalize(vView), uDark, uMid, uLight, uRim, 90.);
  float vein = smoothstep(.06, .015, abs(fbm3(vPos * 9. + uSeed) - .5)), front = smoothstep(.15, .95, dot(normalize(vPos), uLead));
  c = mix(c, uVein, vein * uHeat);
  gl_FragColor = vec4(min(mix(c, uHot, front * front * uHeat), 1.), 1.);
}`

/** 十一道自落点向外的地裂：每道是一条随机折线，铺成由根部向尖端收窄的带子；uv.x 为沿裂纹的进度，uv.y 为横向。 */
function cracks(r: ReturnType<typeof random>) {
  const position: number[] = [], uv: number[] = [], normal: number[] = [], index: number[] = [], STEPS = 10
  for (let i = 0; i < 11; i++) {
    let a = TAU * i / 11 + r.range(-.2, .2), x = 0, z = 0
    const length = r.range(.9, 2), points = [[0, 0]], base = position.length / 3
    for (let k = 0; k < STEPS; k++) { a += r.range(-.45, .45); x += Math.cos(a) * length / STEPS; z += Math.sin(a) * length / STEPS; points.push([x, z]) }
    points.forEach(([px, pz], k) => {
      const [ax, az] = points[Math.max(k - 1, 0)], [bx, bz] = points[Math.min(k + 1, STEPS)]
      const tx = bx - ax, tz = bz - az, l = Math.hypot(tx, tz), w = lerp(.09, .022, k / STEPS)
      position.push(px - tz / l * w, .012, pz + tx / l * w, px + tz / l * w, .012, pz - tx / l * w)
      uv.push(k / STEPS, 1, k / STEPS, 0); normal.push(0, 1, 0, 0, 1, 0)
      if (k) index.push(base + k * 2 - 2, base + k * 2, base + k * 2 - 1, base + k * 2 - 1, base + k * 2, base + k * 2 + 1)
    })
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(position, 3))
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2))
  geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normal, 3))
  geometry.setIndex(index)
  return geometry
}

const skyMeteor: Effect3DModule = {
  meta: {
    size: [288, 304], origin: [144, 232], duration: D, loop: false, fps: 30, unit: 40,
    // 陨星配色：由焦黑经赤橙到暖白
    palette: ['#1f0b06', '#4f170a', '#9a2e0e', '#ff6e1e', '#ffa63a', '#ffd27a', '#fff6e0'],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 89 + 29), offset = seedOffset(seed)
    const root = new THREE.Group()
    const circle = new THREE.Mesh(ground(R / .95), shader(CIRCLE, { uColor: tint(C[3]), uHot: tint(C[6]), uSpin: 0, uAlpha: 0, uHeat: 0 }))
    const light = new THREE.Mesh(ground(2.4), shader(GLOW, { uColor: tint(C[3]), uHot: tint(C[5]), uSize: 1, uAlpha: 0 }))
    const crack = new THREE.Mesh(cracks(r), shader(CRACK, { uCool: tint(C[2]), uWarm: tint(C[3]), uHot: tint(C[6]), uReveal: 0, uHeat: 0, uAlpha: 0 }))
    root.add(light, circle, crack)
    const rings = [...SHOCKS.map(spec => ({ spec, air: false })), ...HALOS.map(spec => ({ spec, air: true }))].map(({ spec: [delay, reach, life, color, width], air }, i) => {
      const plane = reach + width
      const mesh = new THREE.Mesh(air ? new THREE.PlaneGeometry(plane * 2, plane * 2) : ground(plane),
        shader(RING, { uColor: tint(C[color]), uHot: tint(C[6]), uGrow: 0, uWidth: 0, uAlpha: 0 }, { side: THREE.DoubleSide }))
      if (air) {
        mesh.position.set(...IMPACT)
        // 正对相机的一道竖在相机的俯角上；斜环的法线偏离竖直 0.6–1.2 弧度
        if (i === SHOCKS.length) mesh.rotation.x = -PITCH * Math.PI / 180
        else {
          const a = r.range(0, TAU), b = r.range(.6, 1.2)
          mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(Math.cos(a) * Math.sin(b), Math.cos(b), Math.sin(a) * Math.sin(b)))
        }
      }
      mesh.visible = false
      root.add(mesh)
      return { mesh, delay, reach, life, width: width / plane, plane }
    })
    // 火柱：外层橙红的光筒裹着一根白热的细芯
    const pillars = [[.3, .62, 4.4, 3, 5], [.06, .22, 3.1, 5, 6]].map(([top, bottom, height, color, hot], i) => {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, height, 40, 1, true).translate(0, height / 2, 0),
        shader(PILLAR, { uColor: tint(C[color]), uHot: tint(C[hot]), uTime: 0, uSeed: offset + i * 4.1, uAlpha: 0 }, { side: THREE.DoubleSide }))
      mesh.visible = false
      root.add(mesh)
      return mesh
    })
    const rockMaterial = (hot: RGB) => shader(ROCK, {
      uDark: tint(C[0]), uMid: tint(C[1]), uLight: tint(C[2]), uRim: tint(C[3]), uVein: tint(C[4]), uHot: tint(hot), uLead: new THREE.Vector3(), uHeat: 1, uSeed: offset,
    }, { blend: 'solid' })
    // 陨星本体：表面按位置起伏的二十面体，同一位置的重复顶点起伏相同，岩块不会裂开
    const body = new THREE.IcosahedronGeometry(.22, 1), vertices = body.attributes.position
    for (let i = 0; i < vertices.count; i++) {
      const x = vertices.getX(i), y = vertices.getY(i), z = vertices.getZ(i)
      const k = 1 + .18 * Math.sin(x * 23 + offset) * Math.cos(z * 19 - offset) + .1 * Math.sin(y * 29 + offset * 2)
      vertices.setXYZ(i, x * k, y * k, z * k)
    }
    const meteor = new THREE.Mesh(body, rockMaterial(C[6]))
    meteor.visible = false
    const chip = new THREE.TetrahedronGeometry(1)
    const rocks = Array.from({ length: 8 }, () => {
      const mesh = new THREE.Mesh(chip, rockMaterial(C[5])), angle = r.range(0, TAU), speed = r.range(1.2, 2.6)
      mesh.visible = false
      root.add(mesh)
      return { mesh, size: r.range(.07, .12), v: [Math.cos(angle) * speed, r.range(2.2, 3.6), Math.sin(angle) * speed] as V3, life: r.range(1.05, 1.35), spin: [r.range(-14, 14), r.range(-14, 14)] }
    })
    const halo = new Glows(2), flash = new Glows(3, { depthTest: false }), fire = new Glows(110), puffs = new Glows(48)
    const trail = new Streaks(3), sparks = new Streaks(124)
    root.add(meteor, halo.points, trail.mesh, puffs.points, fire.points, sparks.mesh, flash.points)
    // 预兆：火星自法阵中升起，金光沿阵边上窜
    const motes = Array.from({ length: 36 }, () => ({ start: r.range(0, .8), angle: r.range(0, TAU), reach: r.range(.15, 1.2), lift: r.range(.7, 1.9), life: r.range(.45, .8), size: r.range(.1, .2), hot: r.next() < .35 }))
    const jets = Array.from({ length: 14 }, () => ({ start: r.range(.06, .8), angle: r.range(0, TAU), lift: r.range(2.4, 4.4), life: r.range(.28, .45), width: r.range(.04, .07) }))
    // 陨星沿途甩落的火团与火星：at 为出发时刻在下坠过程中的比例
    const smoke = Array.from({ length: 48 }, () => ({ at: r.range(0, 1), drift: [r.range(-.5, .5), r.range(.2, .8), r.range(-.5, .5)] as V3, life: r.range(.28, .5), size: r.range(.45, .8), hot: r.next() < .3 }))
    const sheds = Array.from({ length: 14 }, () => ({ at: r.range(0, 1), v: [r.range(-1.4, 1.4), r.range(.4, 2), r.range(-1.4, 1.4)] as V3, life: r.range(.25, .45) }))
    // 落地：火花朝上半球四射，余烬上浮，碎屑弹跳着滚开，余焰自落点上窜
    const burst = Array.from({ length: 70 }, (_, i) => {
      const a = r.range(0, TAU), up = r.range(.08, 1.45), speed = r.range(3, 9)
      return { v: [Math.cos(a) * Math.cos(up) * speed, Math.sin(up) * speed, Math.sin(a) * Math.cos(up) * speed] as V3, life: r.range(.3, .8), width: r.range(.04, .08), color: [6, 4, 4, 5][i % 4] }
    })
    const embers = Array.from({ length: 32 }, () => {
      const a = r.range(0, TAU), up = r.range(.2, 1.4), speed = r.range(.5, 2.2)
      return { v: [Math.cos(a) * Math.cos(up) * speed, Math.sin(up) * speed, Math.sin(a) * Math.cos(up) * speed] as V3, life: r.range(.8, 1.4), size: r.range(.12, .24), blink: r.range(5, 9), hot: r.next() < .4 }
    })
    const debris = Array.from({ length: 26 }, () => {
      const a = r.range(0, TAU), speed = r.range(1.6, 4.2)
      return { v: [Math.cos(a) * speed, r.range(2, 4.6), Math.sin(a) * speed] as V3, life: r.range(.9, 1.35), width: r.range(.04, .06), hot: r.next() < .5 }
    })
    const flames = Array.from({ length: 32 }, (_, i) => {
      const start = HIT + r.range(0, .7)
      return { start, angle: r.range(0, TAU), reach: r.range(0, .5), y: r.range(0, .35), lift: r.range(1.2, 3.4), life: Math.min(r.range(.4, .85), D - .04 - start), size: r.range(.3, .55), color: [3, 5, 3][i % 3] }
    })
    const inverse = new THREE.Quaternion()
    return {
      root,
      update(t) {
        const s = t - HIT, approach = clamp((t - FALL) / (HIT - FALL)) ** 2, spread = .6 + .4 * outCubic(clamp(t / .3))
        // 法阵：展开时由小变大，越转越快，落地后很快淡去
        const show = clamp(t / .22) * (1 - clamp((s - .04) / .3))
        circle.visible = s < .34
        circle.scale.setScalar(spread)
        circle.material.uniforms.uSpin.value = .9 * t + 1.6 * t * t; circle.material.uniforms.uAlpha.value = show; circle.material.uniforms.uHeat.value = approach
        const after = clamp(s / 1.35), glow = s < 0 ? .22 * show + .6 * approach : 1.1 * (1 - after) ** 1.6
        light.visible = glow > .003
        light.material.uniforms.uSize.value = s < 0 ? .5 + .3 * approach : .85 - .3 * after; light.material.uniforms.uAlpha.value = glow
        crack.visible = s >= 0 && s < 1.42
        crack.material.uniforms.uReveal.value = outCubic(clamp(s / .16)); crack.material.uniforms.uHeat.value = 1 - clamp(s / 1.2)
        crack.material.uniforms.uAlpha.value = (1 - clamp(s / 1.42)) ** 1.5
        for (const ring of rings) {
          const u = (s - ring.delay) / ring.life, { uniforms } = ring.mesh.material
          ring.mesh.visible = u >= 0 && u < 1
          uniforms.uGrow.value = lerp(.1, ring.reach, outCubic(clamp(u))) / ring.plane; uniforms.uWidth.value = ring.width * (1 - .6 * clamp(u)); uniforms.uAlpha.value = 1 - clamp(u)
        }
        const beam = s / .85
        for (const pillar of pillars) {
          pillar.visible = beam >= 0 && beam < 1
          const w = Math.max(Math.min(1, beam / .05) * (1 - clamp(beam)) ** .6, .001)
          pillar.scale.set(w, Math.max(outCubic(clamp(beam / .1)), .001), w)
          pillar.material.uniforms.uTime.value = t; pillar.material.uniforms.uAlpha.value = 1 - clamp(beam)
        }
        // 陨星：现身时由小变大，前进方向换算到物体空间，让迎风面始终朝前
        const age = t - FALL, appear = clamp(age / .06), head = fall(t)
        meteor.visible = age > 0 && s < 0
        if (meteor.visible) {
          meteor.position.set(...head); meteor.rotation.set(4.2 * age, 2.6 * age, 1.3 * age); meteor.scale.setScalar(.3 + .7 * appear)
          meteor.material.uniforms.uLead.value.copy(HEADING).applyQuaternion(inverse.copy(meteor.quaternion).invert())
        }
        halo.begin()
        if (meteor.visible) { halo.add(...head, 2, C[3], .55 * appear); halo.add(...head, .95, C[5], .8 * appear) }
        halo.end()
        // 火尾：落地后尾端收向落点
        const gone = clamp(s / .14)
        trail.begin()
        if (age > 0 && gone < 1) {
          const tail = fall(lerp(Math.max(FALL, Math.min(t, HIT) - .17), HIT, gone))
          for (const [width, color, alpha] of [[.95, 3, .5], [.55, 4, .75], [.22, 6, .95]]) trail.add(head, tail, width * (1 - .5 * gone), C[color], alpha * appear * (1 - gone))
        }
        trail.end()
        flash.begin()
        if (t < .3) flash.add(0, .1, 0, .9 * (.4 + .6 * outCubic(t / .3)), C[5], (1 - t / .3) ** 1.5 * .8)
        if (s >= 0 && s < .28) flash.add(...IMPACT, 2.2 * (1 + 1.2 * s / .28), C[6], Math.min(1, (1 - s / .28) * 1.5))
        if (s >= 0 && s < .45) flash.add(...IMPACT, 3.6 * (1 + .8 * s / .45), C[4], Math.min(1, (1 - s / .45) * 1.5) * .75)
        flash.end()
        puffs.begin()
        for (const puff of smoke) {
          const start = FALL + .03 + puff.at * (HIT - FALL - .06), u = (t - start) / puff.life
          if (u <= 0 || u >= 1) continue
          const [x, y, z] = add(fall(start), [puff.drift[0] * (t - start), puff.drift[1] * (t - start), puff.drift[2] * (t - start)])
          puffs.add(x, y, z, puff.size * (1 + .7 * u), puff.hot ? C[5] : mix(C[4], C[3], u), (1 - u) ** 1.3 * .32)
        }
        puffs.end()
        sparks.begin()
        for (const jet of jets) {
          const age = t - jet.start
          if (age <= 0 || age >= jet.life) continue
          const at = (x: number): V3 => [Math.cos(jet.angle) * R * .95 * spread, .03 + jet.lift * (1 - Math.exp(-1.8 * x)) / 1.8, Math.sin(jet.angle) * R * .95 * spread]
          sparks.add(at(age), at(Math.max(0, age - .05)), jet.width, C[5], (1 - age / jet.life) ** 1.2 * show)
        }
        for (const shed of sheds) {
          const start = FALL + .03 + shed.at * (HIT - FALL - .06), age = t - start
          if (age <= 0 || age >= shed.life) continue
          const at = (x: number) => add(fall(start), drift(shed.v, 2, 4, x))
          sparks.add(at(age), at(Math.max(0, age - .05)), .05, C[5], (1 - age / shed.life) ** 1.2)
        }
        if (s > 0) {
          for (const spark of burst) {
            if (s >= spark.life) continue
            const at = (x: number) => add(IMPACT, drift(spark.v, 5.6, 3, x)), tip = at(s)
            if (tip[1] > 0) sparks.add(tip, at(Math.max(0, s - .045)), spark.width, C[spark.color], Math.min(1, (1 - s / spark.life) * 1.6))
          }
          for (const bit of debris) {
            if (s >= bit.life) continue
            sparks.add(hop([0, .2, 0], bit.v, s), hop([0, .2, 0], bit.v, Math.max(0, s - .035)), bit.width, bit.hot ? C[5] : C[4], Math.min(1, (1 - s / bit.life) * 1.5))
          }
        }
        sparks.end()
        fire.begin()
        for (const mote of motes) {
          const age = t - mote.start, u = age / mote.life
          if (u <= 0 || u >= 1) continue
          fire.add(Math.cos(mote.angle) * mote.reach * spread, .04 + mote.lift * (1 - Math.exp(-1.2 * age)) / 1.2, Math.sin(mote.angle) * mote.reach * spread,
            mote.size * (.4 + .6 * (1 - u)), mote.hot ? C[5] : C[4], Math.sin(Math.PI * u) ** .7 * .85)
        }
        for (const flame of flames) {
          const age = t - flame.start, u = age / flame.life
          if (u <= 0 || u >= 1) continue
          fire.add(Math.cos(flame.angle) * flame.reach, flame.y + flame.lift * (1 - Math.exp(-1.8 * age)) / 1.8, Math.sin(flame.angle) * flame.reach,
            flame.size * (.25 + .75 * (1 - u)), C[flame.color], Math.min(1, (1 - u) * 1.5) * .8)
        }
        for (const ember of embers) {
          const u = s / ember.life
          if (u <= 0 || u >= 1) continue
          const [x, y, z] = add(IMPACT, drift(ember.v, 2.8, -.3, s))
          fire.add(x, y, z, ember.size * (.25 + .75 * (1 - u)), ember.hot ? C[5] : C[4], Math.min(1, (1 - u) * 1.5) * (.65 + .35 * Math.sin(ember.blink * TAU * s)))
        }
        // 熔岩碎石：落地后边滚边冷却，最后缩小消失；仍发烫时身上带一点火光
        for (const rock of rocks) {
          const { mesh } = rock
          mesh.visible = s > 0 && s < rock.life
          if (!mesh.visible) continue
          const [x, y, z] = hop([0, .2, 0], rock.v, s), heat = 1 - clamp(s / .9)
          mesh.position.set(x, y + rock.size * .7, z); mesh.scale.setScalar(rock.size * Math.min(1, (rock.life - s) / .15))
          mesh.rotation.set(rock.spin[0] * (1 - Math.exp(-1.6 * s)) / 1.6, rock.spin[1] * (1 - Math.exp(-1.6 * s)) / 1.6, 0)
          mesh.material.uniforms.uHeat.value = .1 + .9 * heat
          fire.add(x, y + rock.size * .7, z, .3, C[4], heat * .45)
        }
        fire.end()
      },
    }
  },
}
export default skyMeteor
