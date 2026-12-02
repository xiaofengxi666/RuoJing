// 若境自制 3D 特效的运行时：用 three.js 实时渲染立体场景（网格、着色器材质与粒子），未使用 pixelfx 代码。
// 透视相机固定俯角，每帧先画到一块共享的离屏 WebGL 画布，再贴进 2D 画布，
// 因此与 pixelfx、2D 特效的播放器同形（t / update / draw(ctx, x, y)），预览、导出精灵图与保存项目共用一套流程。
//
// 约定：
// - 世界坐标 Y 向上，原点是特效的锚点（通常为地面中心），渲染后落在画幅的 origin 像素；meta.unit 为锚点处每个世界单位的像素数。
// - build 返回的 update(t) 是 t 的纯函数，可任意跳转；完全透明的对象须置 visible = false，单次特效播完后场景为空。
// - 循环特效传给着色器的是未取余的 uPhase = t / 时长，所有周期项在一个循环内走整数圈，t = 时长时与 t = 0 完全一致。
// - 颜色直接以 sRGB 数值送进着色器并原样输出，叠加方式与 2D 特效的 lighter 相同；发光部分只用配色里偏亮的颜色。
import * as THREE from 'three'
import type { RGB } from './effects-2d.ts'

export type Effect3DOptions = { palette: string[]; seed: number }
export type Effect3DStage = {
  root: THREE.Object3D; update(t: number): void
  /** 朝着固定相机摆放的特效（如刀光）可提供：把整组特效绕竖轴转到 yaw（弧度，0 为固定相机的方位）。训练场在释放时调用，烘焙精灵图时不用。 */
  face?(yaw: number): void
}
export type V3 = [number, number, number]
/** 一次命中：at 为命中时刻（秒），power 为力度（1 约为一记重击，0.4 以下是连击里的轻击），crit 为暴击。 */
export type EffectHit = { at: number; power: number; crit?: boolean }
export type Effect3DModule = {
  meta: {
    size: [number, number]; origin: [number, number]; duration: number; loop: boolean; fps: number; palette: string[]; unit: number
    /** 攻击特效的命中时刻，按时间先后排列；训练场据此触发震动、顿帧与伤害数字，游戏接入时可照此安排受击反馈。循环特效为每个循环内的时刻。 */
    hits?: EffectHit[]
  }
  build(o: Effect3DOptions): Effect3DStage
}

/** 攻击特效的站位约定：受击点在锚点正上方的 HIT；需要施法者的特效从 CASTER 出手（在受击点左侧，镜像后在右侧）。训练场按同一约定摆放靶子与施法者。 */
export const HIT: V3 = [0, 1.1, 0], CASTER: V3 = [-3.6, 1.1, 0]

/** 全部 3D 特效共用的相机：俯角（度）与垂直视场角（度）。同一俯角下，各款特效的贴地部分在游戏里互相对得上。 */
export const PITCH = 20, FOV = 30
// 离屏画布按 2 倍分辨率渲染后缩小，配合 MSAA 让细环与粒子边缘平滑
const SUPERSAMPLE = 2

export function stageCamera({ size: [w, h], origin: [ox, oy], unit }: Pick<Effect3DModule['meta'], 'size' | 'origin' | 'unit'>) {
  const camera = new THREE.PerspectiveCamera(FOV, w / h, .1, 100)
  const distance = h / 2 / (unit * Math.tan(FOV * Math.PI / 360)), pitch = PITCH * Math.PI / 180
  camera.position.set(0, Math.sin(pitch) * distance, Math.cos(pitch) * distance)
  camera.lookAt(0, 0, 0)
  // 相机对准世界原点，再平移视窗，让原点从画幅中心移到锚点像素
  camera.setViewOffset(w, h, w / 2 - ox, h / 2 - oy, w, h)
  camera.updateMatrixWorld()
  return camera
}

// 所有特效共用一个 WebGL 上下文（浏览器对上下文数量有限制）；Node 测试或 WebGL 不可用时为 null，画面留空。
let shared: THREE.WebGLRenderer | null | undefined
function stageRenderer() {
  if (shared === undefined) {
    shared = null
    if (typeof document !== 'undefined') try {
      shared = new THREE.WebGLRenderer({ alpha: true, antialias: true, premultipliedAlpha: true })
      shared.setPixelRatio(1); shared.setClearColor(0x000000, 0); shared.setScissorTest(true)
    } catch { /* 无法创建 WebGL 上下文：3D 特效不显示，其余页面照常使用 */ }
  }
  return shared
}
/** 当前环境能否渲染 3D 特效。 */
export const canRender3D = () => stageRenderer() !== null

export function create3DFx(module: Effect3DModule, { palette, seed, flip }: { palette?: string[]; seed: number; flip: boolean }) {
  const { size: [w, h], duration, loop } = module.meta
  const stage = module.build({ palette: palette ?? module.meta.palette, seed })
  const scene = new THREE.Scene(), camera = stageCamera(module.meta)
  scene.add(stage.root)
  let t = 0
  /** 把场景摆到指定时刻；缺省为当前播放时间（循环特效取余，单次特效停在末帧）。 */
  const pose = (time = loop ? t % duration : Math.min(t, duration)) => { stage.update(time); scene.updateMatrixWorld() }
  return {
    scene, camera, pose,
    get t() { return t },
    update(dt: number) { t += dt },
    rewind() { t = 0 },
    /** 只清除并绘制 (x, y) 处的一格，导出精灵图时各帧互不叠加。 */
    draw(ctx: CanvasRenderingContext2D, x = 0, y = 0) {
      ctx.clearRect(x, y, w, h)
      const gl = stageRenderer()
      if (!gl) return
      pose()
      // 画布只增不减，各款特效渲染到左下角的视口里，避免画幅不同的特效交替播放时反复重建缓冲
      const W = w * SUPERSAMPLE, H = h * SUPERSAMPLE, canvas = gl.domElement
      if (canvas.width < W || canvas.height < H) gl.setSize(Math.max(canvas.width, W), Math.max(canvas.height, H), false)
      gl.setViewport(0, 0, W, H); gl.setScissor(0, 0, W, H)
      gl.render(scene, camera)
      ctx.save()
      ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high'
      if (flip) { ctx.translate(x + w, y); ctx.scale(-1, 1); ctx.drawImage(canvas, 0, canvas.height - H, W, H, 0, 0, w, h) }
      else ctx.drawImage(canvas, 0, canvas.height - H, W, H, x, y, w, h)
      ctx.restore()
    },
    /** 释放几何体与材质占用的显存；播放器不再使用时调用。 */
    dispose() { disposeTree(scene) },
  }
}
/** 释放一棵场景子树里全部几何体与材质占用的显存。 */
export function disposeTree(root: THREE.Object3D) {
  root.traverse(node => {
    if (node instanceof THREE.InstancedMesh) node.dispose()
    const { geometry, material } = node as THREE.Mesh
    geometry?.dispose()
    for (const item of Array.isArray(material) ? material : material ? [material] : []) item.dispose()
  })
}

export const TAU = Math.PI * 2
export const lerp = (a: number, b: number, k: number) => a + (b - a) * k
/** 冲过头再回弹的缓动，用于破土而出、弹出一类的动作。 */
export const outBack = (x: number, overshoot = 1.7) => 1 + (overshoot + 1) * (x - 1) ** 3 + overshoot * (x - 1) ** 2
/** 配色里的 RGB 转成着色器用的 vec3（0–1 的 sRGB 数值，不做色彩空间转换）。 */
export const tint = ([r, g, b]: RGB) => new THREE.Vector3(r / 255, g / 255, b / 255)
/** 种子折算成噪声偏移，避免大整数在着色器里损失精度。 */
export const seedOffset = (seed: number) => seed % 251 * 1.37
/** 带阻尼的抛射：初速 v、阻尼 k、重力 g（负值为上浮），s 秒后相对出发点的位移。 */
export const drift = (v: V3, k: number, g: number, s: number): V3 => {
  const e = (1 - Math.exp(-k * s)) / k
  return [v[0] * e, v[1] * e - g * (s - e) / k, v[2] * e]
}
/** 单位球面上均匀分布的随机方向。 */
export const scatter = (r: { range(a: number, b: number): number }): V3 => {
  const y = r.range(-1, 1), a = r.range(0, TAU), flat = Math.sqrt(1 - y * y)
  return [Math.cos(a) * flat, y, Math.sin(a) * flat]
}
/** 平铺在地面（XZ 平面）上、朝上的正方形，边长 2 × radius；片元着色器用 vUv 换算极坐标。 */
export const ground = (radius: number) => new THREE.PlaneGeometry(radius * 2, radius * 2).rotateX(-Math.PI / 2)

/** VERTEX 与片元着色器共用的变量声明。 */
export const VARYINGS = /* glsl */`
varying vec2 vUv; varying vec3 vNormal; varying vec3 vView; varying vec3 vPos;
`
/** 网格的默认顶点着色器：vUv、物体空间位置 vPos、视空间法线 vNormal 与指向相机的 vView。 */
export const VERTEX = VARYINGS + /* glsl */`
void main() {
  vUv = uv; vPos = position;
  vec4 mv = modelViewMatrix * vec4(position, 1.);
  vNormal = normalMatrix * normal; vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`
/** 顶点与片元着色器都可用的公用函数：可平铺的二维噪声（周期为整数时首尾相接）与三维噪声。 */
export const NOISE = /* glsl */`
const float TAU = 6.2831853;
float hash21(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float tnoise(vec2 p, vec2 period) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  float a = hash21(mod(i, period)), b = hash21(mod(i + vec2(1., 0.), period));
  float c = hash21(mod(i + vec2(0., 1.), period)), d = hash21(mod(i + vec2(1., 1.), period));
  return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
float tfbm(vec2 p, vec2 period) {
  float v = 0., a = .5;
  for (int k = 0; k < 4; k++) { v += a * tnoise(p, period); p *= 2.; period *= 2.; a *= .5; }
  return v / .9375;
}
float hash31(vec3 p) { p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yxz + 33.33); return fract((p.x + p.y) * p.z); }
float noise3(vec3 p) {
  vec3 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(mix(hash31(i), hash31(i + vec3(1., 0., 0.)), f.x), mix(hash31(i + vec3(0., 1., 0.)), hash31(i + vec3(1., 1., 0.)), f.x), f.y),
    mix(mix(hash31(i + vec3(0., 0., 1.)), hash31(i + vec3(1., 0., 1.)), f.x), mix(hash31(i + vec3(0., 1., 1.)), hash31(i + vec3(1., 1., 1.)), f.x), f.y), f.z);
}
float fbm3(vec3 p) {
  float v = 0., a = .5;
  for (int k = 0; k < 4; k++) { v += a * noise3(p); p = p * 2.03 + 7.1; a *= .5; }
  return v / .9375;
}
`
/** 冲击环的片元着色器：彩色的外晕裹着一道白热的芯。画在正方形平面上，uGrow（环的半径）与 uWidth（环宽）以平面的半边长为 1。 */
export const RING = /* glsl */`
uniform vec3 uColor, uHot; uniform float uGrow, uWidth, uAlpha;
void main() {
  float d = abs(length(vUv * 2. - 1.) - uGrow);
  float halo = smoothstep(uWidth, 0., d), core = smoothstep(uWidth * .3, 0., d);
  gl_FragColor = vec4(mix(uColor, uHot, core), (halo * .5 + core * .8) * uAlpha);
}`
// 片元着色器专用：平面着色的法线、实体表面的分段光照与远近提示
const SURFACE = /* glsl */`
// 平面着色的法线：由视空间位置的屏幕导数求出，每个三角面一个朝向
vec3 flatNormal(vec3 view) { return normalize(cross(dFdx(view), dFdy(view))); }
// 实体表面的光照：左上方主光把颜色分成暗、中、亮三段，再叠轮廓光与高光。n 为视空间法线，v 指向相机
vec3 facet(vec3 n, vec3 v, vec3 dark, vec3 mid, vec3 light, vec3 rim, float gloss) {
  vec3 l = normalize(vec3(-.5, .75, .45));
  float d = dot(n, l) * .5 + .5;
  vec3 c = mix(dark, mid, smoothstep(.18, .52, d));
  c = mix(c, light, smoothstep(.58, .92, d));
  c += rim * pow(1. - max(dot(n, v), 0.), 2.5) * .75;
  return c + pow(max(dot(n, normalize(l + v)), 0.), gloss) * .85;
}
// 远近提示：片元比物体中心离相机近时趋于 1，远时趋于 0，radius 为物体半径。让透明的环转到近处更亮
uniform mat4 modelViewMatrix;
float nearness(float radius) { return smoothstep(-radius, radius, -modelViewMatrix[3].z - vView.z); }
`

type Blend = 'add' | 'alpha' | 'solid'
const blending = (blend: Blend) => ({
  transparent: blend !== 'solid', depthWrite: blend === 'solid',
  blending: blend === 'add' ? THREE.AdditiveBlending : THREE.NormalBlending,
})
const wrap = (uniforms: Record<string, unknown>) => Object.fromEntries(Object.entries(uniforms).map(([key, value]) => [key, { value }]))

/** 网格材质：fragment 可使用 VERTEX 输出的变量、NOISE 噪声与 flatNormal / facet / nearness。
 *  add 为叠加发光，alpha 为普通透明，solid 为写入深度的实体。自定义 vertex 须输出同一组变量（可用 VARYINGS + NOISE 起头）。 */
export function shader(fragment: string, uniforms: Record<string, unknown>, { blend = 'add' as Blend, side = THREE.FrontSide as THREE.Side, depthTest = true, vertex = VERTEX } = {}) {
  return new THREE.ShaderMaterial({ vertexShader: vertex, fragmentShader: VARYINGS + NOISE + SURFACE + fragment, uniforms: wrap(uniforms), side, depthTest, ...blending(blend) })
}

const viewport = new THREE.Vector4()

/** 一组朝向相机的光点，大小按世界单位随透视缩放。每帧 begin → 多次 add → end，只提交仍可见的光点。 */
export class Glows {
  readonly points: THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>
  private readonly position: Float32Array
  private readonly color: Float32Array
  private readonly size: Float32Array
  private readonly capacity: number
  private used = 0
  /** shape：soft 为柔光圆斑，star 为四角星芒，puff 为边缘更实的烟团。 */
  constructor(capacity: number, { blend = 'add' as Blend, shape = 'soft' as 'soft' | 'star' | 'puff', depthTest = true } = {}) {
    this.capacity = capacity
    this.position = new Float32Array(capacity * 3); this.color = new Float32Array(capacity * 4); this.size = new Float32Array(capacity)
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.BufferAttribute(this.position, 3))
    geometry.setAttribute('aColor', new THREE.BufferAttribute(this.color, 4))
    geometry.setAttribute('aSize', new THREE.BufferAttribute(this.size, 1))
    const material = new THREE.ShaderMaterial({
      uniforms: { uScale: { value: 1 } }, depthTest, ...blending(blend),
      vertexShader: /* glsl */`
        attribute float aSize; attribute vec4 aColor; uniform float uScale; varying vec4 vColor;
        void main() {
          vec4 mv = modelViewMatrix * vec4(position, 1.);
          gl_Position = projectionMatrix * mv; gl_PointSize = aSize * uScale / -mv.z; vColor = aColor;
        }`,
      fragmentShader: /* glsl */`
        varying vec4 vColor;
        void main() {
          vec2 p = gl_PointCoord * 2. - 1.;
          float d = length(p);
          ${shape === 'star' ? 'float a = pow(max(0., 1. - sqrt(abs(p.x)) - sqrt(abs(p.y))), 1.3) * 2.6 + pow(max(0., 1. - d * 2.4), 2.);'
            : shape === 'puff' ? 'float a = smoothstep(1., .35, d);'
            : 'float a = pow(max(0., 1. - d), 2.2) + pow(max(0., 1. - d * 3.), 2.) * .6;'}
          gl_FragColor = vec4(vColor.rgb, vColor.a * min(a, 1.));
        }`,
    })
    this.points = new THREE.Points(geometry, material)
    this.points.frustumCulled = false; this.points.visible = false
    // 点的像素大小取决于当前视口高度与相机投影
    this.points.onBeforeRender = (renderer, _scene, camera) => {
      material.uniforms.uScale.value = renderer.getCurrentViewport(viewport).w * camera.projectionMatrix.elements[5] / 2
    }
  }
  begin() { this.used = 0; return this }
  /** size 为光点直径（世界单位）。 */
  add(x: number, y: number, z: number, size: number, [r, g, b]: RGB, alpha: number) {
    if (alpha <= .002 || size <= 0 || this.used >= this.capacity) return
    // 直接写入缓冲，不为每个光点临时分配数组：粒子多的特效每帧要调用上百次
    const i = this.used++, p = i * 3, c = i * 4, { position, color } = this
    position[p] = x; position[p + 1] = y; position[p + 2] = z
    color[c] = r / 255; color[c + 1] = g / 255; color[c + 2] = b / 255; color[c + 3] = Math.min(alpha, 1)
    this.size[i] = size
  }
  end() {
    const { geometry } = this.points
    geometry.setDrawRange(0, this.used)
    for (const name of ['position', 'aColor', 'aSize']) geometry.attributes[name].needsUpdate = true
    this.points.visible = this.used > 0
  }
}

/** 一组拖尾光条：每条由尾端到头部渐亮，在屏幕上按运动方向展开成细长的四边形，用于火花、流光与碎屑的动态模糊。 */
export class Streaks {
  readonly mesh: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>
  private readonly head: Float32Array
  private readonly tail: Float32Array
  private readonly color: Float32Array
  private readonly width: Float32Array
  private readonly capacity: number
  private used = 0
  constructor(capacity: number, { blend = 'add' as Blend, depthTest = true } = {}) {
    this.capacity = capacity
    const n = capacity * 4
    this.head = new Float32Array(n * 3); this.tail = new Float32Array(n * 3); this.color = new Float32Array(n * 4); this.width = new Float32Array(n)
    const corner = new Float32Array(n * 2), index: number[] = []
    for (let i = 0; i < capacity; i++) {
      corner.set([0, -1, 0, 1, 1, -1, 1, 1], i * 8)
      index.push(i * 4, i * 4 + 2, i * 4 + 1, i * 4 + 1, i * 4 + 2, i * 4 + 3)
    }
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.BufferAttribute(this.head, 3))
    geometry.setAttribute('aTail', new THREE.BufferAttribute(this.tail, 3))
    geometry.setAttribute('aColor', new THREE.BufferAttribute(this.color, 4))
    geometry.setAttribute('aWidth', new THREE.BufferAttribute(this.width, 1))
    geometry.setAttribute('aCorner', new THREE.BufferAttribute(corner, 2))
    geometry.setIndex(index)
    const material = new THREE.ShaderMaterial({
      side: THREE.DoubleSide, depthTest, ...blending(blend),
      vertexShader: /* glsl */`
        attribute vec3 aTail; attribute vec4 aColor; attribute float aWidth; attribute vec2 aCorner;
        varying vec4 vColor; varying vec2 vCorner;
        void main() {
          vec3 head = (modelViewMatrix * vec4(position, 1.)).xyz, tail = (modelViewMatrix * vec4(aTail, 1.)).xyz;
          vec2 along = head.xy - tail.xy;
          float len = length(along);
          along = len > 1e-5 ? along / len : vec2(1., 0.);
          // 头部多伸出半个宽度，留给圆头的淡出
          vec3 p = mix(tail, head, aCorner.x) + vec3(along * aCorner.x + vec2(-along.y, along.x) * aCorner.y, 0.) * aWidth * .5;
          gl_Position = projectionMatrix * vec4(p, 1.); vColor = aColor; vCorner = aCorner;
        }`,
      fragmentShader: /* glsl */`
        varying vec4 vColor; varying vec2 vCorner;
        void main() {
          float along = vCorner.x < .85 ? pow(vCorner.x / .85, 1.6) : smoothstep(1., .85, vCorner.x);
          gl_FragColor = vec4(vColor.rgb, vColor.a * along * (1. - vCorner.y * vCorner.y));
        }`,
    })
    this.mesh = new THREE.Mesh(geometry, material)
    this.mesh.frustumCulled = false; this.mesh.visible = false
  }
  begin() { this.used = 0; return this }
  /** 由 tail 到 head 的一道光条，width 为头部宽度（世界单位）。 */
  add(head: [number, number, number], tail: [number, number, number], width: number, [r, g, b]: RGB, alpha: number) {
    if (alpha <= .002 || width <= 0 || this.used >= this.capacity) return
    const i = this.used++, a = Math.min(alpha, 1)
    for (let k = 0; k < 4; k++) {
      const v = i * 4 + k, p = v * 3, c = v * 4
      this.head[p] = head[0]; this.head[p + 1] = head[1]; this.head[p + 2] = head[2]
      this.tail[p] = tail[0]; this.tail[p + 1] = tail[1]; this.tail[p + 2] = tail[2]
      this.color[c] = r / 255; this.color[c + 1] = g / 255; this.color[c + 2] = b / 255; this.color[c + 3] = a
      this.width[v] = width
    }
  }
  end() {
    const { geometry } = this.mesh
    geometry.setDrawRange(0, this.used * 6)
    for (const name of ['position', 'aTail', 'aColor', 'aWidth']) geometry.attributes[name].needsUpdate = true
    this.mesh.visible = this.used > 0
  }
}
