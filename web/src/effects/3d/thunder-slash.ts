// 紫电斩 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（1.9 秒单次）：0s 刀尖闪出一点寒光，四道弯月刀光每隔 0.17 秒交错斩过受击点，方向与倾角各不相同，
// 刀头拖着光团、甩出火花，每刀扫过一半弧长时命中：闪光、一道正对镜头的冲击环与顺着刀势溅出的火花；
// 0.78s 三道雷霆自高处劈向受击点作预兆；0.9s 两道更宽的刀光交叉成 X 形斩下，0.94s 命中：白光炸开，
// 冲击环贴地扩开、在空中荡开，四道落雷与五道电弧自受击点迸出，火花四射，余烬上浮闪烁后散尽，最后一帧为空。
// 刀光与雷电朝着固定相机摆放；镜头可以转动的场合（特效训练场）在释放时用 face 把整组特效转向镜头。
// 锚点在受击点下方的地面，受击点在它上方 1.1 个单位。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, HIT, PITCH, RING, Streaks, TAU, drift, ground, lerp, scatter, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'

// D 总时长；GAP 快斩的间隔；SWING 一记快斩挥过的时间；OMEN 雷霆预兆；FINISH 交叉终结斩起手；CROSS 终结斩挥过的时间
const D = 1.9, GAP = .17, SWING = .16, OMEN = .78, FINISH = .9, CROSS = .2
// 挥动按 outCubic 缓动，STRIKE 为刀光扫过一半弧长时所用时间的比例
const STRIKE = 1 - .5 ** (1 / 3), FINAL = FINISH + CROSS * STRIKE
// SWEEP 半道刀光的弧度；TRAIL 拖尾占整道弧的比例；FADE 收刀后斩痕消散的时间；FLICKER 雷电改换形状的间隔
const SWEEP = 1.25, TRAIL = .76, FADE = .28, FLICKER = .045
// 四记快斩：刀光所在平面的倾角与挥动方向
const CUTS = [[.35, 1], [2.6, -1], [-.15, 1], [1.7, -1]]
// 固定相机的右、上与朝向相机的方向
const PITCHED = PITCH * Math.PI / 180
const RIGHT = new THREE.Vector3(1, 0, 0), UP = new THREE.Vector3(0, Math.cos(PITCHED), -Math.sin(PITCHED)), FACING = new THREE.Vector3(0, Math.sin(PITCHED), Math.cos(PITCHED))
const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]]

// 刀光：vUv.x 为沿弧的进度，vUv.y 为相对弧线的径向偏移（以刀宽为 1，向外为正）。
// uTail 到 uHead 之间显出一道中段最宽、两端收尖的弯月：外晕、刀身与偏向内侧的白热刃口三层叠加
const BLADE = /* glsl */`
uniform vec3 uColor, uHot; uniform float uHead, uTail, uThin, uAlpha;
void main() {
  float f = (vUv.x - uTail) / max(uHead - uTail, 1e-4);
  if (f < 0. || f > 1.) discard;
  float wide = sin(3.14159265 * pow(f, 1.5)) * uThin;
  if (wide < .02) discard;
  float d = vUv.y, lo = -.4 * wide, hi = .6 * wide;
  float halo = smoothstep(lo * 1.9, lo * .5, d) * smoothstep(hi * 1.9, hi * .5, d) * .28;
  float body = smoothstep(lo, lo * .75, d) * smoothstep(hi, hi * .75, d) * .7;
  float edge = smoothstep(lo * .38, lo * .2, d) * smoothstep(hi * .38, hi * .2, d) * .95;
  float sum = halo + body + edge;
  gl_FragColor = vec4((uColor * (halo + body) + uHot * edge) / max(sum, 1e-4), min(sum, 1.) * uAlpha);
}`
// 雷电：一条折线带，白热的芯裹着彩色的晕，起点一段淡入
const BOLT = /* glsl */`
uniform vec3 uColor, uHot; uniform float uAlpha;
void main() {
  float across = abs(vUv.y * 2. - 1.), core = smoothstep(.3, .05, across), halo = smoothstep(1., 0., across);
  gl_FragColor = vec4(mix(uColor, uHot, core), (halo * .45 + core) * uAlpha * smoothstep(0., .18, vUv.x));
}`
// 受击点下方的地面被雷光照亮
const POOL = /* glsl */`
uniform vec3 uColor, uHot; uniform float uAlpha;
void main() {
  float pool = pow(max(0., 1. - length(vUv * 2. - 1.)), 2.);
  gl_FragColor = vec4(mix(uColor, uHot, pool * pool), pool * uAlpha);
}`

/** 一道刀光的弧带：圆心在 center，自 (u, v) 平面上的 start 角扫到 end 角，半径 radius、刀宽 width。 */
function blade(radius: number, width: number, start: number, end: number) {
  const position: number[] = [], uv: number[] = [], normal: number[] = [], index: number[] = [], STEPS = 48
  for (let i = 0; i <= STEPS; i++) {
    const angle = lerp(start, end, i / STEPS)
    for (const d of [-1.25, 1.25]) {
      position.push(Math.cos(angle) * (radius + d * width), Math.sin(angle) * (radius + d * width), 0)
      uv.push(i / STEPS, d); normal.push(0, 0, 1)
    }
    if (i) index.push(i * 2 - 2, i * 2, i * 2 - 1, i * 2 - 1, i * 2, i * 2 + 1)
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(position, 3))
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2))
  geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normal, 3))
  geometry.setIndex(index)
  return geometry
}

// 雷电折线的点数：两端之间反复取中点并随机偏移，共细分五次
const JOINTS = 33
/** 自 a 到 b 的一道折线：每次细分把中点沿随机方向推开线段长度的两成。 */
function jag(r: ReturnType<typeof random>, a: V3, b: V3) {
  let points = [a, b]
  for (let pass = 0; pass < 5; pass++) {
    const next = [points[0]]
    for (let i = 1; i < points.length; i++) {
      const p = points[i - 1], q = points[i], length = Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2]) * .2, push = scatter(r)
      next.push([(p[0] + q[0]) / 2 + push[0] * length, (p[1] + q[1]) / 2 + push[1] * length, (p[2] + q[2]) / 2 + push[2] * length], q)
    }
    points = next
  }
  return points
}

const thunderSlash: Effect3DModule = {
  meta: {
    size: [288, 304], origin: [144, 232], duration: D, loop: false, fps: 30, unit: 40,
    // 紫电配色：由深紫经亮紫到粉白，粉色用于终结斩与电弧
    palette: ['#170a33', '#3a1680', '#6a2fd6', '#9350f5', '#b06eff', '#ff7ae0', '#fff3ff'],
    hits: [...CUTS.map((_, i) => ({ at: i * GAP + SWING * STRIKE, power: .38 })), { at: FINAL, power: 1.35, crit: true }],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 83 + 53)
    const root = new THREE.Group()
    const pool = new THREE.Mesh(ground(2.4), shader(POOL, { uColor: tint(C[3]), uHot: tint(C[5]), uAlpha: 0 }))
    root.add(pool)
    // 四记快斩与两道交叉的终结斩；depth 让刀光所在的平面前后略微倾斜，每刀不在同一个面上
    const plan = [
      ...CUTS.map(([tilt, side], i) => ({ at: i * GAP, swing: SWING, tilt, side, radius: 1.17, width: .19, depth: r.range(-.4, .4), color: 4, final: false })),
      { at: FINISH, swing: CROSS, tilt: Math.PI / 4, side: 1, radius: 1.5, width: .28, depth: .1, color: 5, final: true },
      { at: FINISH, swing: CROSS, tilt: -Math.PI / 4, side: -1, radius: 1.5, width: .28, depth: -.1, color: 4, final: true },
    ]
    const cuts = plan.map(cut => {
      const u = RIGHT.clone().multiplyScalar(Math.cos(cut.tilt)).addScaledVector(UP, Math.sin(cut.tilt))
      const v = RIGHT.clone().multiplyScalar(-Math.sin(cut.tilt)).addScaledVector(UP, Math.cos(cut.tilt)).addScaledVector(FACING, -cut.depth).normalize()
      // 弧线的中点正好经过受击点
      const center = new THREE.Vector3(...HIT).addScaledVector(v, -cut.radius), start = Math.PI / 2 + SWEEP * cut.side, end = Math.PI / 2 - SWEEP * cut.side
      const mesh = new THREE.Mesh(blade(cut.radius, cut.width, start, end),
        shader(BLADE, { uColor: tint(C[cut.color]), uHot: tint(C[6]), uHead: 0, uTail: 0, uThin: 1, uAlpha: 0 }, { side: THREE.DoubleSide, depthTest: false }))
      mesh.position.copy(center); mesh.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(u, v, new THREE.Vector3().crossVectors(u, v)))
      mesh.visible = false
      root.add(mesh)
      /** 弧上进度 q 处的位置。 */
      const point = (q: number): V3 => {
        const angle = lerp(start, end, q)
        return center.clone().addScaledVector(u, Math.cos(angle) * cut.radius).addScaledVector(v, Math.sin(angle) * cut.radius).toArray()
      }
      // 刀头沿途甩出的火花
      const shed = Array.from({ length: cut.final ? 14 : 10 }, (_, i) => ({ born: r.range(0, cut.swing), v: scatter(r).map(x => x * r.range(.45, 1.8)) as V3, life: r.range(.2, .45), hot: i % 2 === 0 }))
      // 命中时顺着刀势溅出的火花；终结斩的火花在后面统一安排
      const travel = u.clone().multiplyScalar(cut.side)
      const spray = cut.final ? [] : Array.from({ length: 18 }, (_, i) => {
        const [x, y, z] = scatter(r)
        return { v: new THREE.Vector3(x, y, z).addScaledVector(travel, 1.2).normalize().multiplyScalar(r.range(2.2, 5.8)).toArray() as V3, life: r.range(.25, .6), color: [6, 4, 5][i % 3] }
      })
      return { ...cut, mesh, point, shed, spray, strike: cut.at + cut.swing * STRIKE }
    })
    // 冲击环：时刻、持续时间、最大半径、环宽、配色序号、朝向（缺省为平铺在地面）。快斩各带一道正对镜头的小环
    const tilted = () => { const a = r.range(0, TAU), b = r.range(.6, 1.2); return new THREE.Vector3(Math.cos(a) * Math.sin(b), Math.cos(b), Math.sin(a) * Math.sin(b)) }
    const rings = [
      ...cuts.filter(cut => !cut.final).map(cut => ({ at: cut.strike, life: .25, reach: .6, width: .09, color: 4, normal: FACING })),
      { at: FINAL, life: .75, reach: 2.5, width: .14, color: 4, normal: undefined },
      { at: FINAL, life: .5, reach: 1.5, width: .07, color: 6, normal: undefined },
      { at: FINAL, life: .32, reach: 1.25, width: .13, color: 6, normal: FACING },
      { at: FINAL + .02, life: .45, reach: 1.6, width: .1, color: 4, normal: tilted() },
      { at: FINAL + .02, life: .4, reach: 1.3, width: .08, color: 5, normal: tilted() },
    ].map(spec => {
      const plane = spec.reach + spec.width
      const mesh = new THREE.Mesh(spec.normal ? new THREE.PlaneGeometry(plane * 2, plane * 2) : ground(plane),
        shader(RING, { uColor: tint(C[spec.color]), uHot: tint(C[6]), uGrow: 0, uWidth: 0, uAlpha: 0 }, { side: THREE.DoubleSide }))
      if (spec.normal) { mesh.position.set(...HIT); mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), spec.normal) }
      mesh.visible = false
      root.add(mesh)
      return { ...spec, mesh, plane }
    })
    // 雷电：预兆三道、命中时落雷四道，都自高处劈向受击点；另有五道电弧自受击点向四周迸出。每隔 FLICKER 秒换一个形状
    const strikes = [
      ...Array.from({ length: 3 }, () => ({ at: OMEN, life: .32, from: add(HIT, [r.range(-1.1, 1.1), 3.4, r.range(-.9, .9)]), to: add(HIT, [r.range(-.13, .13), r.range(-.13, .13), 0]), width: .2, color: 4 })),
      ...Array.from({ length: 4 }, (_, i) => ({ at: FINAL, life: .4, from: add(HIT, [r.range(-1.35, 1.35), 3.7, r.range(-.9, .9)]), to: add(HIT, [r.range(-.09, .09), 0, 0]), width: .2, color: i % 2 ? 5 : 4 })),
      ...Array.from({ length: 5 }, () => ({ at: FINAL, life: .25, from: HIT, to: add(HIT, scatter(r).map(x => x * r.range(.9, 1.6)) as V3), width: .14, color: 5 })),
    ].map(spec => {
      const shapes = Array.from({ length: Math.ceil(spec.life / FLICKER) }, () => jag(r, spec.from, spec.to))
      const position = new Float32Array(JOINTS * 6), uv: number[] = [], normal: number[] = [], index: number[] = []
      for (let i = 0; i < JOINTS; i++) {
        uv.push(i / (JOINTS - 1), 0, i / (JOINTS - 1), 1); normal.push(0, 0, 1, 0, 0, 1)
        if (i) index.push(i * 2 - 2, i * 2, i * 2 - 1, i * 2 - 1, i * 2, i * 2 + 1)
      }
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.BufferAttribute(position, 3))
      geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2))
      geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normal, 3))
      geometry.setIndex(index)
      const mesh = new THREE.Mesh(geometry, shader(BOLT, { uColor: tint(C[spec.color]), uHot: tint(C[6]), uAlpha: 0 }, { side: THREE.DoubleSide, depthTest: false }))
      mesh.frustumCulled = false; mesh.visible = false
      root.add(mesh)
      return { ...spec, shapes, position, mesh }
    })
    const heads = new Glows(cuts.length), tips = new Glows(strikes.length), embers = new Glows(36), flash = new Glows(8, { depthTest: false }), glint = new Glows(1, { shape: 'star', depthTest: false })
    const sparks = new Streaks(cuts.reduce((n, cut) => n + cut.shed.length + cut.spray.length, 0) + 64)
    root.add(heads.points, sparks.mesh, embers.points, tips.points, flash.points, glint.points)
    // 终结斩命中：火花向四周迸射，余烬缓缓上浮
    const burst = Array.from({ length: 64 }, (_, i) => ({ v: scatter(r).map(x => x * r.range(2.6, 8.4)) as V3, life: r.range(.3, .85), width: r.range(.04, .07), color: [6, 4, 5, 4][i % 4] }))
    const cinders = Array.from({ length: 36 }, (_, i) => ({ v: scatter(r).map(x => x * r.range(.6, 2.7)) as V3, life: r.range(.5, .9), size: r.range(.1, .22), blink: r.range(5, 9), color: [4, 5, 6][i % 3] }))
    const tangent = new THREE.Vector3(), side = new THREE.Vector3()
    return {
      root,
      face(yaw) { root.rotation.y = yaw },
      update(t) {
        const s = t - FINAL, omen = t - OMEN
        const lit = s < 0 ? (omen > 0 ? .3 * (1 - clamp(omen / .2)) : 0) + .12 * clamp(t / .1) : (1 - clamp(s / .9)) ** 1.6
        pool.visible = lit > .003 && t < D
        pool.material.uniforms.uAlpha.value = lit
        heads.begin(); sparks.begin(); flash.begin()
        for (const cut of cuts) {
          const age = t - cut.at, e = outCubic(clamp(age / cut.swing)), fade = clamp((age - cut.swing) / FADE), { uniforms } = cut.mesh.material
          cut.mesh.visible = age > 0 && fade < 1
          const tail = Math.max(0, e - TRAIL)
          uniforms.uHead.value = e; uniforms.uTail.value = tail + (e - tail) * fade ** .7; uniforms.uThin.value = 1 - .5 * fade; uniforms.uAlpha.value = 1 - fade
          if (age > 0 && age < cut.swing) heads.add(...cut.point(e), cut.final ? .55 : .4, C[cut.color], .9)
          for (const spark of cut.shed) {
            const flown = age - spark.born
            if (flown <= 0 || flown >= spark.life) continue
            const from = cut.point(outCubic(spark.born / cut.swing)), at = (x: number) => add(from, drift(spark.v, 5, 1.35, x))
            sparks.add(at(flown), at(Math.max(0, flown - .04)), .03, spark.hot ? C[6] : C[cut.color], (1 - flown / spark.life) ** 1.2)
          }
          const hit = t - cut.strike
          if (cut.final || hit < 0) continue
          if (hit < .2) flash.add(...HIT, .5 * (1 + hit / .2), C[6], (1 - hit / .2) ** 1.2 * .9)
          for (const spark of cut.spray) {
            if (hit >= spark.life) continue
            const at = (x: number) => add(HIT, drift(spark.v, 6.3, 2.7, x))
            sparks.add(at(hit), at(Math.max(0, hit - .04)), .035, C[spark.color], Math.min(1, (1 - hit / spark.life) * 1.6))
          }
        }
        if (s > 0) for (const spark of burst) {
          if (s >= spark.life) continue
          const at = (x: number) => add(HIT, drift(spark.v, 5.66, 3.15, x)), tip = at(s)
          if (tip[1] > 0) sparks.add(tip, at(Math.max(0, s - .045)), spark.width, C[spark.color], Math.min(1, (1 - s / spark.life) * 1.6))
        }
        heads.end(); sparks.end()
        if (omen >= 0 && omen < .2) flash.add(...HIT, 1.6, C[4], (1 - omen / .2) * .45)
        if (s >= 0 && s < .28) flash.add(...HIT, 1.9 * (1 + 1.4 * s / .28), C[6], Math.min(1, (1 - s / .28) * 1.5))
        if (s >= 0 && s < .45) flash.add(...HIT, 3.2 * (1 + .8 * s / .45), C[4], Math.min(1, (1 - s / .45) * 1.5) * .8)
        flash.end()
        glint.begin()
        if (t < .12) glint.add(...cuts[0].point(0), .7 * (.5 + .5 * t / .12), C[6], 1 - t / .12)
        glint.end()
        for (const ring of rings) {
          const u = (t - ring.at) / ring.life, { uniforms } = ring.mesh.material
          ring.mesh.visible = u >= 0 && u < 1
          uniforms.uGrow.value = lerp(.05, ring.reach, outCubic(clamp(u))) / ring.plane; uniforms.uWidth.value = ring.width / ring.plane * (1 - .6 * clamp(u)); uniforms.uAlpha.value = 1 - clamp(u)
        }
        tips.begin()
        for (const strike of strikes) {
          const age = t - strike.at, alive = age >= 0 && age < strike.life
          strike.mesh.visible = alive
          if (!alive) continue
          const points = strike.shapes[Math.min(Math.floor(age / FLICKER), strike.shapes.length - 1)], fade = 1 - age / strike.life
          // 折线带沿着垂直于走向、平行于镜头平面的方向展开
          for (let i = 0; i < JOINTS; i++) {
            const p = points[i], a = points[Math.max(i - 1, 0)], b = points[Math.min(i + 1, JOINTS - 1)]
            side.crossVectors(tangent.set(b[0] - a[0], b[1] - a[1], b[2] - a[2]), FACING)
            if (side.lengthSq() < 1e-8) side.copy(RIGHT)
            side.setLength(strike.width / 2)
            strike.position.set([p[0] + side.x, p[1] + side.y, p[2] + side.z, p[0] - side.x, p[1] - side.y, p[2] - side.z], i * 6)
          }
          strike.mesh.geometry.attributes.position.needsUpdate = true
          strike.mesh.material.uniforms.uAlpha.value = fade
          tips.add(...strike.to, .54, C[strike.color], fade * .8)
        }
        tips.end()
        embers.begin()
        if (s > 0) for (const cinder of cinders) {
          const u = s / cinder.life
          if (u >= 1) continue
          const [x, y, z] = add(HIT, drift(cinder.v, 2.76, -.22, s))
          embers.add(x, y, z, cinder.size * (.25 + .75 * (1 - u)), C[cinder.color], Math.min(1, (1 - u) * 1.5) * (.65 + .35 * Math.sin(cinder.blink * TAU * s)))
        }
        embers.end()
      },
    }
  },
}
export default thunderSlash
