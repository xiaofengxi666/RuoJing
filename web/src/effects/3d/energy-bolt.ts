// 能量弹 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（2.2 秒单次）：0s 施法点亮起能量球与脚下的法阵，光点绕着球旋入，三道细环先后向球心收束，球越聚越亮；
// 0.85s 出手：枪口两道光环顺着弹道荡开，火花向前喷出，能量弹沿一道向上拱起的弧线飞向受击点，
// 身后拖着渐细的光尾，两颗白色光点绕着弹体螺旋前进，沿途留下光团；落点的地面随着逼近越照越亮；
// 1.27s 命中：白光炸开，两道冲击环贴地扩开、三道在空中荡开，火花顺着来势溅出，余烬上浮闪烁后散尽，最后一帧为空。
// 锚点在受击点下方的地面，施法点在它左侧 3.6 个单位；攻击者在右侧时打开水平镜像。弹道长度已烘进画面，不随游戏里的距离变化。
import * as THREE from 'three'
import { clamp, outCubic, ramp, random, type RGB } from '../../effects-2d.ts'
import { CASTER, Glows, HIT, PITCH, RING, Streaks, TAU, drift, ground, lerp, scatter, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'

// D 总时长；LAUNCH 出手的时刻；FLIGHT 飞行时间；IMPACT 命中的时刻
const D = 2.2, LAUNCH = .85, FLIGHT = .42, IMPACT = LAUNCH + FLIGHT
// 弹道是一条二次贝塞尔曲线：自施法点出发，向上并朝镜头一侧拱起，落在受击点
const BEND: V3 = [(CASTER[0] + HIT[0]) / 2, HIT[1] + 1.1, 1]
const path = (f: number): V3 => {
  const a = (1 - f) ** 2, b = 2 * f * (1 - f), c = f * f
  return [a * CASTER[0] + b * BEND[0] + c * HIT[0], a * CASTER[1] + b * BEND[1] + c * HIT[1], a * CASTER[2] + b * BEND[2] + c * HIT[2]]
}
const unit = (a: V3, b: V3) => new THREE.Vector3(b[0] - a[0], b[1] - a[1], b[2] - a[2]).normalize()
// AIM 出手方向；INTO 命中时的来势
const AIM = unit(CASTER, BEND), INTO = unit(BEND, HIT)
const FACING = new THREE.Vector3(0, Math.sin(PITCH * Math.PI / 180), Math.cos(PITCH * Math.PI / 180))
const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]

// 光环：时刻、持续时间、起止半径、环宽、配色序号、位置、朝向（缺省为平铺在地面）。起始半径大于终止半径的是向内收束的蓄力环
type RingSpec = { at: number; life: number; from: number; to: number; width: number; color: number; position: V3; normal?: THREE.Vector3 }
const RINGS: RingSpec[] = [
  ...[0, .28, .56].map((at, i) => ({ at, life: .5 - i * .06, from: 1.15 - i * .12, to: .14, width: .05, color: 4, position: CASTER, normal: FACING })),
  { at: LAUNCH, life: .35, from: .09, to: .72, width: .09, color: 4, position: add(CASTER, AIM.clone().multiplyScalar(.27).toArray()), normal: AIM },
  { at: LAUNCH + .03, life: .3, from: .05, to: .45, width: .055, color: 6, position: add(CASTER, AIM.clone().multiplyScalar(.54).toArray()), normal: AIM },
  { at: IMPACT, life: .75, from: .1, to: 2.05, width: .14, color: 4, position: [HIT[0], 0, HIT[2]] },
  { at: IMPACT, life: .5, from: .05, to: 1.15, width: .07, color: 6, position: [HIT[0], 0, HIT[2]] },
  { at: IMPACT, life: .32, from: .05, to: .95, width: .13, color: 6, position: HIT, normal: FACING },
]

// 施法点脚下的法阵：两道圆环夹着一圈转动的刻度，中心的光斑随蓄力变亮
const SIGIL = /* glsl */`
uniform vec3 uColor, uHot; uniform float uSpin, uAlpha, uHeat;
void main() {
  vec2 p = vUv * 2. - 1.;
  float r = length(p), a = atan(p.y, p.x);
  float lines = smoothstep(.03, 0., abs(r - .9)) + smoothstep(.02, 0., abs(r - .6)) * .7;
  lines += step(.5, fract((a + uSpin) / TAU * 16.)) * smoothstep(.07, .03, abs(r - .75)) * .6;
  float pool = pow(max(0., 1. - r), 2.) * (.3 + .7 * uHeat);
  gl_FragColor = vec4(mix(uColor, uHot, min(1., lines * .4 + pool)), (min(1., lines) * .8 + pool) * uAlpha);
}`
// 落点的地面被能量弹照亮
const POOL = /* glsl */`
uniform vec3 uColor, uHot; uniform float uAlpha;
void main() {
  float pool = pow(max(0., 1. - length(vUv * 2. - 1.)), 2.);
  gl_FragColor = vec4(mix(uColor, uHot, pool * pool), pool * uAlpha);
}`
// 弹体：正对相机的一面白热，边缘透出能量的颜色
const BODY = /* glsl */`
uniform vec3 uColor, uHot; uniform float uAlpha;
void main() {
  float face = pow(max(dot(normalize(vNormal), normalize(vView)), 0.), 1.5);
  gl_FragColor = vec4(mix(uColor, uHot, face), (.35 + .65 * face) * uAlpha);
}`

const energyBolt: Effect3DModule = {
  meta: {
    size: [304, 224], origin: [204, 168], duration: D, loop: false, fps: 30, unit: 38,
    // 能量配色：由深海蓝经青蓝到近白
    palette: ['#061a2e', '#0c3a66', '#1668b0', '#2f9be8', '#5ac8ff', '#a8e6ff', '#f2fcff'],
    hits: [{ at: IMPACT, power: 1.05 }],
  },
  build({ palette, seed }) {
    const C = ramp(palette), r = random(seed * 97 + 41)
    const root = new THREE.Group()
    const sigil = new THREE.Mesh(ground(1.15), shader(SIGIL, { uColor: tint(C[4]), uHot: tint(C[6]), uSpin: 0, uAlpha: 0, uHeat: 0 }))
    sigil.position.set(CASTER[0], 0, CASTER[2])
    const pool = new THREE.Mesh(ground(2.2), shader(POOL, { uColor: tint(C[3]), uHot: tint(C[5]), uAlpha: 0 }))
    pool.position.set(HIT[0], 0, HIT[2])
    const body = new THREE.Mesh(new THREE.SphereGeometry(.13, 24, 16), shader(BODY, { uColor: tint(C[4]), uHot: tint(C[6]), uAlpha: 1 }))
    root.add(sigil, pool, body)
    // 另有两道斜着荡开的冲击环，法线偏离竖直 0.6–1.2 弧度
    const tilted = [[.45, 1.25, .1], [.4, 1, .08]].map(([life, to, width]): RingSpec => {
      const a = r.range(0, TAU), b = r.range(.6, 1.2)
      return { at: IMPACT + .02, life, from: .1, to, width, color: 4, position: HIT, normal: new THREE.Vector3(Math.cos(a) * Math.sin(b), Math.cos(b), Math.sin(a) * Math.sin(b)) }
    })
    const rings = [...RINGS, ...tilted].map(spec => {
      const plane = Math.max(spec.from, spec.to) + spec.width
      const mesh = new THREE.Mesh(spec.normal ? new THREE.PlaneGeometry(plane * 2, plane * 2) : ground(plane),
        shader(RING, { uColor: tint(C[spec.color]), uHot: tint(C[6]), uGrow: 0, uWidth: 0, uAlpha: 0 }, { side: THREE.DoubleSide }))
      mesh.position.set(...spec.position)
      if (spec.normal) mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), spec.normal)
      mesh.visible = false
      root.add(mesh)
      return { ...spec, mesh, plane }
    })
    const aura = new Glows(3, { depthTest: false }), flash = new Glows(3, { depthTest: false })
    const motes = new Glows(46), wake = new Glows(48), embers = new Glows(36), sparks = new Streaks(98)
    root.add(wake.points, motes.points, aura.points, sparks.mesh, embers.points, flash.points)
    // 蓄力：光点自球外一层壳上出发，绕竖轴旋转着被吸向球心
    const swirl = Array.from({ length: 46 }, (_, i) => {
      const reach = r.range(.65, 1.25), pull = r.range(2.6, 4)
      return { start: r.range(0, .72), from: scatter(r), reach, pull, spin: r.range(2, 5) * (i % 2 ? 1 : -1), life: Math.log(reach / .08) / pull, size: r.range(.07, .15), hot: r.next() < .3 }
    })
    // 出手：火花朝弹道方向喷出
    const muzzle = Array.from({ length: 24 }, () => {
      const [x, y, z] = scatter(r), heading = new THREE.Vector3(x, y, z).addScaledVector(AIM, 1.5).normalize().multiplyScalar(r.range(1.8, 4.5))
      return { v: heading.toArray() as V3, life: r.range(.2, .5) }
    })
    // 飞行：沿途留下的光团与甩落的火花，at 为出发时刻在飞行过程中的比例
    const puffs = Array.from({ length: 18 }, () => ({ at: r.range(0, .95), v: scatter(r).map(x => x * .27) as V3, life: r.range(.3, .55), size: r.range(.16, .3) }))
    const sheds = Array.from({ length: 10 }, () => ({ at: r.range(0, .95), v: scatter(r).map(x => x * r.range(.5, 1.8)) as V3, life: r.range(.2, .35) }))
    // 命中：一半火花顺着来势溅出，其余向四周散开；余烬缓缓上浮
    const burst = Array.from({ length: 64 }, (_, i) => {
      const [x, y, z] = scatter(r), heading = new THREE.Vector3(x, y, z)
      if (i % 2) heading.addScaledVector(INTO, .8).normalize()
      return { v: heading.multiplyScalar(r.range(2.3, 7.2)).toArray() as V3, life: r.range(.3, .85), width: r.range(.04, .07), color: [6, 4, 4, 5][i % 4] }
    })
    const cinders = Array.from({ length: 36 }, () => ({ v: scatter(r).map(x => x * r.range(.45, 2)) as V3, life: r.range(.5, .88), size: r.range(.1, .22), blink: r.range(5, 9), hot: r.next() < .4 }))
    return {
      root,
      update(t) {
        const charge = clamp(t / LAUNCH), f = (t - LAUNCH) / FLIGHT, s = t - IMPACT, flying = f > 0 && f < 1
        const head = flying ? path(f) : CASTER, pulse = 1 + .06 * Math.sin(t * 25)
        // 法阵越转越快，出手后很快淡去
        const sigilAlpha = Math.min(1, .3 + t / .12) * (1 - clamp((t - LAUNCH) / .25))
        sigil.visible = sigilAlpha > .003
        sigil.material.uniforms.uSpin.value = .8 * t + 2.2 * t * t; sigil.material.uniforms.uAlpha.value = sigilAlpha * .85; sigil.material.uniforms.uHeat.value = charge
        const lit = s < 0 ? .55 * clamp(f) ** 2 : (1 - clamp(s / .9)) ** 1.6
        pool.visible = lit > .003
        pool.material.uniforms.uAlpha.value = lit
        body.visible = t < LAUNCH || flying
        body.position.set(...head); body.scale.setScalar(flying ? 1 : .45 + .75 * charge)
        for (const ring of rings) {
          const u = (t - ring.at) / ring.life, { uniforms } = ring.mesh.material, inward = ring.from > ring.to
          ring.mesh.visible = u >= 0 && u < 1
          uniforms.uGrow.value = lerp(ring.from, ring.to, inward ? clamp(u) ** 1.6 : outCubic(clamp(u))) / ring.plane
          uniforms.uWidth.value = ring.width / ring.plane * (1 - .6 * clamp(u))
          uniforms.uAlpha.value = inward ? Math.min(1, u * 3) * (1 - clamp(u) ** 3) * .8 : 1 - clamp(u)
        }
        aura.begin()
        if (t < LAUNCH) {
          const appear = Math.min(1, .3 + t / .12)
          aura.add(...CASTER, (.55 + .8 * charge) * pulse, C[4], .75 * appear); aura.add(...CASTER, (.18 + .3 * charge) * pulse, C[6], appear)
          aura.add(...CASTER, 1.6 * charge, C[4], .25 * charge)
        } else if (flying) { aura.add(...head, .85, C[4], .85); aura.add(...head, .26, C[6], 1) }
        aura.end()
        motes.begin()
        if (t < LAUNCH) for (const mote of swirl) {
          const age = t - mote.start
          if (age <= 0 || age >= mote.life) continue
          const k = Math.exp(-mote.pull * age) * mote.reach, turn = mote.spin * age, cos = Math.cos(turn), sin = Math.sin(turn)
          motes.add(CASTER[0] + (mote.from[0] * cos - mote.from[2] * sin) * k, CASTER[1] + mote.from[1] * k, CASTER[2] + (mote.from[0] * sin + mote.from[2] * cos) * k,
            mote.size, mote.hot ? C[6] : C[4], Math.min(1, age * 8) * Math.min(1, (mote.life - age) * 10))
        }
        motes.end()
        wake.begin()
        // 光尾：弹体身后一串渐小的光点，命中后尾端收向受击点
        if (f > 0 && f < 1.4) for (let k = 0; k < 14; k++) {
          const g = f - k * .028, fade = 1 - k / 14
          if (g > 0 && g < 1) wake.add(...path(g), .5 * fade + .06, k < 3 ? C[5] : C[4], .55 * fade ** 1.5)
        }
        // 两颗白色光点绕着弹体螺旋前进，各拖一小段尾巴
        if (flying) for (const lead of [0, Math.PI]) for (let k = 0; k < 6; k++) {
          const g = f - k * .02
          if (g <= 0) break
          const [x, y, z] = path(g), turn = 24 * g * FLIGHT + lead
          wake.add(x, y + Math.cos(turn) * .18, z + Math.sin(turn) * .18, .1 * (1 - k / 7), C[6], (1 - k / 6) ** 1.4)
        }
        for (const puff of puffs) {
          const age = t - LAUNCH - puff.at * FLIGHT, u = age / puff.life
          if (u <= 0 || u >= 1) continue
          const [x, y, z] = add(path(puff.at), [puff.v[0] * age, puff.v[1] * age, puff.v[2] * age])
          wake.add(x, y, z, puff.size * (1 + .6 * u), mix(C[4], C[3], u), (1 - u) ** 1.3 * .5)
        }
        wake.end()
        sparks.begin()
        const launched = t - LAUNCH
        if (launched > 0) for (const spark of muzzle) {
          if (launched >= spark.life) continue
          const at = (x: number) => add(CASTER, drift(spark.v, 6.3, 1.4, x))
          sparks.add(at(launched), at(Math.max(0, launched - .04)), .04, C[5], (1 - launched / spark.life) ** 1.2)
        }
        for (const shed of sheds) {
          const age = t - LAUNCH - shed.at * FLIGHT
          if (age <= 0 || age >= shed.life) continue
          const at = (x: number) => add(path(shed.at), drift(shed.v, 4.4, .9, x))
          sparks.add(at(age), at(Math.max(0, age - .04)), .03, C[4], (1 - age / shed.life) ** 1.2)
        }
        if (s > 0) for (const spark of burst) {
          if (s >= spark.life) continue
          const at = (x: number) => add(HIT, drift(spark.v, 5.6, 3.2, x)), tip = at(s)
          if (tip[1] > 0) sparks.add(tip, at(Math.max(0, s - .045)), spark.width, C[spark.color], Math.min(1, (1 - s / spark.life) * 1.6))
        }
        sparks.end()
        embers.begin()
        if (s > 0) for (const cinder of cinders) {
          const u = s / cinder.life
          if (u >= 1) continue
          const [x, y, z] = add(HIT, drift(cinder.v, 2.8, -.25, s))
          embers.add(x, y, z, cinder.size * (.25 + .75 * (1 - u)), cinder.hot ? C[6] : C[4], Math.min(1, (1 - u) * 1.5) * (.65 + .35 * Math.sin(cinder.blink * TAU * s)))
        }
        embers.end()
        flash.begin()
        if (launched >= 0 && launched < .14) flash.add(...CASTER, 1.1 * (1 + launched / .14), C[6], (1 - launched / .14) ** 1.3 * .9)
        if (s >= 0 && s < .28) flash.add(...HIT, 1.5 * (1 + 1.4 * s / .28), C[6], Math.min(1, (1 - s / .28) * 1.5))
        if (s >= 0 && s < .45) flash.add(...HIT, 2.6 * (1 + .8 * s / .45), C[4], Math.min(1, (1 - s / .45) * 1.5) * .8)
        flash.end()
      },
    }
  },
}
export default energyBolt
