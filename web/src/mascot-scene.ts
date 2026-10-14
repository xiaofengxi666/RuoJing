/**
 * 首页星灵的 2.5D 渲染：一张插画 + 手工深度图（public/mascot-depth.png，由 web/scripts/mascot-depth.py 生成）。
 * - 视差：按深度错位采样，近处（脸、水晶球、膝盖）朝指针方向移动、远处（星空窗、月牙）反向，像在转身看你。
 * - 光照：指针位置即光源方向——深度法线漫反射、轮廓边缘光、角色在月牙和云朵上的投影、水晶球高光。
 * - 落座：画布本身静止，落座线以上画整张图，以下只画小腿和它投在输入框上的影子；呼吸/跳跃/转晕都在着色器里做，
 *   所以无论怎么动，裁切线始终对齐输入框上边框。
 * - 清晰度：画布后备尺寸严格等于屏幕设备像素；插画按实际显示的设备像素高质量缩小后上传、不用 mipmap，
 *   采样基本 1:1；视差带来的亚像素错位用 Catmull-Rom 双三次采样，不像双线性那样发糊。显示尺寸或 DPR 变化时重新生成纹理。
 */

/** 落座线在图片中的高度比例，需与 Mascot.css 的 --seat 一致 */
export const MASCOT_SEAT = 0.75

const VERT = `
attribute vec2 aPos;
varying vec2 vUv;
void main() {
  vUv = vec2(aPos.x * .5 + .5, .5 - aPos.y * .5);
  gl_Position = vec4(aPos, 0., 1.);
}`

const FRAG = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;   // 纹理坐标 × 几百像素需要高精度，否则双三次采样会抖动
#else
precision mediump float;
#endif
varying vec2 vUv;
uniform sampler2D uImage;   // 预乘 alpha 的插画，尺寸 = 宠物框的设备像素
uniform sampler2D uData;    // R 深度 / G 小腿遮罩 / B 受影遮罩（月牙、云朵），512×512 带 mipmap
uniform vec2 uImgTexel, uDataTexel;
uniform float uPx;          // 1 个 CSS 像素在图片坐标中的长度
uniform float uPad, uSeat, uRot, uHover, uDark;
uniform vec2 uLook, uLift, uScale;
uniform vec3 uLight;

const float K = .08;    // 视差强度
const float SHARP = .3;  // 轻度锐化，抵消呼吸缩放和视差错位采样的残余模糊
const float D0 = .62;   // 零视差平面：坐姿所在深度，落座处不随视角漂移
const vec2 BALL = vec2(.545, .455);

float depthAt(vec2 p) { return texture2D(uData, p).r; }

// Catmull-Rom 双三次采样：利用硬件双线性把 16 次取样合并成 9 次
vec4 sharpSample(vec2 uv) {
  vec2 size = 1. / uImgTexel;
  vec2 pos = uv * size;
  vec2 p1 = floor(pos - .5) + .5;
  vec2 f = pos - p1;
  vec2 w0 = f * (-.5 + f * (1. - .5 * f));
  vec2 w1 = 1. + f * f * (-2.5 + 1.5 * f);
  vec2 w2 = f * (.5 + f * (2. - 1.5 * f));
  vec2 w3 = f * f * (-.5 + .5 * f);
  vec2 w12 = w1 + w2;
  vec2 t0 = (p1 - 1.) * uImgTexel;
  vec2 t3 = (p1 + 2.) * uImgTexel;
  vec2 t12 = (p1 + w2 / w12) * uImgTexel;
  vec4 c = texture2D(uImage, vec2(t0.x, t0.y)) * w0.x * w0.y
         + texture2D(uImage, vec2(t12.x, t0.y)) * w12.x * w0.y
         + texture2D(uImage, vec2(t3.x, t0.y)) * w3.x * w0.y
         + texture2D(uImage, vec2(t0.x, t12.y)) * w0.x * w12.y
         + texture2D(uImage, vec2(t12.x, t12.y)) * w12.x * w12.y
         + texture2D(uImage, vec2(t3.x, t12.y)) * w3.x * w12.y
         + texture2D(uImage, vec2(t0.x, t3.y)) * w0.x * w3.y
         + texture2D(uImage, vec2(t12.x, t3.y)) * w12.x * w3.y
         + texture2D(uImage, vec2(t3.x, t3.y)) * w3.x * w3.y;
  c.a = clamp(c.a, 0., 1.);
  c.rgb = clamp(c.rgb, 0., c.a);   // 双三次会有轻微过冲，保持预乘颜色合法
  return c;
}

void main() {
  vec2 box = vUv * (1. + 2. * uPad) - uPad;   // 宠物框坐标（屏幕静止）

  // 逆向套用动画：平移 → 以落座点缩放 → 绕中心旋转
  vec2 pivot = vec2(.5, uSeat);
  vec2 p = pivot + (box - uLift - pivot) / uScale;
  vec2 c = p - .5;
  float s = sin(-uRot), co = cos(-uRot);
  p = .5 + vec2(co * c.x - s * c.y, s * c.x + co * c.y);

  // 视差：不动点迭代求出"哪个源像素会移动到这里"
  vec2 q = p;
  for (int i = 0; i < 4; i++) q = p - uLook * (depthAt(q) - D0) * K;

  float inside = step(0., q.x) * step(q.x, 1.) * step(0., q.y) * step(q.y, 1.);
  vec4 col = sharpSample(q);
  // 轻度锐化：在非预乘颜色上做，透明边缘不会出现亮边
  vec2 t = uImgTexel;
  vec4 around = (texture2D(uImage, q + vec2(t.x, 0.)) + texture2D(uImage, q - vec2(t.x, 0.))
               + texture2D(uImage, q + vec2(0., t.y)) + texture2D(uImage, q - vec2(0., t.y))) * .25;
  vec3 c0 = col.rgb / max(col.a, 1e-3);
  col.rgb = clamp(c0 + (c0 - around.rgb / max(around.a, 1e-3)) * SHARP, 0., 1.) * col.a;
  col *= inside;
  vec3 data = texture2D(uData, q).rgb;
  vec2 ld = normalize(vec2(uLight.x, -uLight.y) + 1e-4);   // 屏幕坐标（y 向下）中指向光源的方向

  // 深度法线漫反射：只改变明暗起伏，平面保持原画色
  vec2 e = uDataTexel * 3.;
  float gx = depthAt(q + vec2(e.x, 0.)) - depthAt(q - vec2(e.x, 0.));
  float gy = depthAt(q + vec2(0., e.y)) - depthAt(q - vec2(0., e.y));
  vec3 n = normalize(vec3(-gx * 5., gy * 5., 1.));
  col.rgb *= 1. + .45 * (dot(n, uLight) - uLight.z);

  // 投影：朝光源方向不远处有角色（深度 > .5），月牙和云朵就落在影子里；光越偏侧面影子越长
  float reach = .016 * clamp(length(uLight.xy) / uLight.z, .3, 1.2);
  float occ = 0.;
  for (int i = 1; i <= 4; i++) {
    float t = float(i);
    occ = max(occ, smoothstep(.5, .6, depthAt(q + ld * reach * t)) * (1.15 - .2 * t));
  }
  col.rgb *= 1. - .3 * occ * data.b;

  // 轮廓边缘光：朝向光源的边缘提亮
  vec2 a = vec2(uPx);
  vec2 ag = vec2(texture2D(uImage, q + vec2(a.x, 0.)).a - texture2D(uImage, q - vec2(a.x, 0.)).a,
                 texture2D(uImage, q + vec2(0., a.y)).a - texture2D(uImage, q - vec2(0., a.y)).a);
  float rim = clamp(dot(-ag, ld), 0., 1.) * col.a;
  col.rgb += rim * (.32 + .3 * uHover + .25 * uDark) * vec3(1., .97, 1.);

  // 水晶球：解析球面的高光与菲涅耳反光，避开压在球上的手（偏暖色）
  vec2 bq = (q - BALL) / .068;
  float br2 = dot(bq, bq);
  if (br2 < 1.) {
    vec3 bn = vec3(bq.x, -bq.y, sqrt(1. - br2));
    float spec = pow(max(dot(bn, normalize(uLight + vec3(0., 0., 1.))), 0.), 36.);
    float fres = pow(1. - bn.z, 2.5) * max(dot(normalize(bn.xy + 1e-4), uLight.xy), 0.);
    float cool = 1. - smoothstep(0., .08, (col.r - col.b) / max(col.a, .01));
    col.rgb += (spec * .7 + fres * .25) * (1. - smoothstep(.8, 1., br2)) * cool * col.a;
  }
  col.rgb *= 1. + .05 * uHover;

  // 落座线以下：只保留小腿，并在输入框上投影（影子偏离光源方向）
  float below = smoothstep(uSeat - .002, uSeat + .002, box.y);
  vec2 sq = q - (-ld * .014 + vec2(0., .03));
  float sh = texture2D(uData, sq, 3.5).g * step(0., sq.y) * step(sq.y, 1.);   // 小腿遮罩的模糊 mipmap 即柔和投影
  vec4 shadow = mix(vec4(.16, .12, .42, 1.) * .26, vec4(0., 0., 0., 1.) * .5, uDark) * sh;
  vec4 legs = col * data.g;
  vec4 front = legs + shadow * (1. - legs.a);
  gl_FragColor = mix(col, front, below);
}`

export type MascotScene = {
  /** 指针相对宠物的方向（约 -1..1）；null 表示指针离开，进入自动环顾 */
  look(x: number, y: number): void
  idle(): void
  hover(on: boolean): void
  hop(): void
  dizzy(): void
  dispose(): void
}

type Options = { reduced: boolean; onLost: () => void }

function loadImage(src: string) {
  return new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image()
    img.decoding = 'async'
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error(`无法加载 ${src}`))
    img.src = src
  })
}

function createTexture(gl: WebGLRenderingContext, unit: number, source: TexImageSource, premultiply: boolean, mipmap: boolean) {
  const tex = gl.createTexture()
  gl.activeTexture(gl.TEXTURE0 + unit)
  gl.bindTexture(gl.TEXTURE_2D, tex)
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, premultiply)
  gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE)
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source)
  if (mipmap) gl.generateMipmap(gl.TEXTURE_2D)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mipmap ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
  return tex
}

/** 把插画高质量缩小到 size×size（逐级减半，避免一次大比例缩小丢细节或出现锯齿） */
function resample(img: HTMLImageElement, size: number) {
  let src: CanvasImageSource = img
  let w = img.naturalWidth
  for (;;) {
    const next = w / 2 >= size ? Math.round(w / 2) : size
    const step = document.createElement('canvas')
    step.width = step.height = next
    const ctx = step.getContext('2d')!
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(src, 0, 0, next, next)
    if (next === size) return step
    src = step
    w = next
  }
}

function compile(gl: WebGLRenderingContext) {
  const program = gl.createProgram()!
  for (const [type, source] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, FRAG]] as const) {
    const shader = gl.createShader(type)!
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) || '着色器编译失败')
    gl.attachShader(program, shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) || '着色器链接失败')
  return program
}

/** 关键帧插值，段内用 smoothstep 缓动 */
function keyframes(p: number, keys: [number, ...number[]][]) {
  let i = 1
  while (i < keys.length - 1 && p > keys[i][0]) i++
  const [t0, ...a] = keys[i - 1]
  const [t1, ...b] = keys[i]
  let k = Math.min(1, Math.max(0, (p - t0) / (t1 - t0)))
  k = k * k * (3 - 2 * k)
  return a.map((v, j) => v + (b[j] - v) * k)
}

const HOP_MS = 600
const DIZZY_MS = 1400
// [进度, x 缩放, y 缩放, y 位移（宠物框比例）]
const HOP: [number, number, number, number][] = [[0, 1, 1, 0], [.2, 1.08, .9, .024], [.45, .95, 1.07, -.08], [.7, 1.03, .97, 0], [1, 1, 1, 0]]
const DIZZY: [number, number][] = [[0, 0], [.6, 380], [.75, 350], [.88, 364], [1, 360]]

export async function createMascotScene(canvas: HTMLCanvasElement, { reduced, onLost }: Options): Promise<MascotScene | null> {
  const gl = canvas.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: false })
  if (!gl) return null
  const [image, data] = await Promise.all([loadImage('/mascot.webp'), loadImage('/mascot-depth.png')])
  if (gl.isContextLost()) return null

  const program = compile(gl)
  gl.useProgram(program)
  const buffer = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
  const aPos = gl.getAttribLocation(program, 'aPos')
  gl.enableVertexAttribArray(aPos)
  gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0)
  createTexture(gl, 1, data, false, true)
  const u = (name: string) => gl.getUniformLocation(program, name)
  gl.uniform1i(u('uImage'), 0)
  gl.uniform1i(u('uData'), 1)
  gl.uniform2f(u('uDataTexel'), 1 / data.naturalWidth, 1 / data.naturalHeight)
  gl.uniform1f(u('uSeat'), MASCOT_SEAT)
  const uni = { look: u('uLook'), lift: u('uLift'), scale: u('uScale'), rot: u('uRot'), light: u('uLight'), hover: u('uHover'), dark: u('uDark'),
    pad: u('uPad'), px: u('uPx'), imgTexel: u('uImgTexel') }
  let imageTex: WebGLTexture | null = null
  let imageSize = 0

  // 默认视角略偏左上，静止时也能看出光影层次
  const state = { lx: -.25, ly: -.15, tx: -.25, ty: -.15, hover: 0, hoverTarget: 0, pointerAt: 0, hopAt: -1e9, dizzyAt: -1e9 }
  let last = performance.now()
  let frame = 0
  let visible = true
  let disposed = false

  // 画布的设备像素尺寸：优先用 device-pixel-content-box，得到浏览器实际栅格化的整数像素，避免合成时再缩放
  let device: { w: number; h: number } | null = null
  /** 返回 false 表示画布当前没有尺寸（如窄屏下 display: none），本帧不绘制 */
  const resize = () => {
    const boxCss = canvas.parentElement?.clientWidth || 0
    if (!canvas.clientWidth || !boxCss) return false
    const dpr = window.devicePixelRatio || 1
    const w = Math.max(1, device?.w ?? Math.round(canvas.clientWidth * dpr))
    const h = Math.max(1, device?.h ?? Math.round(canvas.clientHeight * dpr))
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h }
    gl.viewport(0, 0, w, h)
    // 画布四周留白（CSS 的 --pad）换算成宠物框比例；插画纹理按宠物框的设备像素生成
    const pad = Math.max(0, (canvas.clientWidth / boxCss - 1) / 2)
    gl.uniform1f(uni.pad, pad)
    gl.uniform1f(uni.px, 1 / boxCss)
    const size = Math.max(16, Math.min(image.naturalWidth, Math.round(w / (1 + 2 * pad))))
    if (size !== imageSize) {
      if (imageTex) gl.deleteTexture(imageTex)
      imageTex = createTexture(gl, 0, resample(image, size), true, false)
      imageSize = size
      gl.uniform2f(uni.imgTexel, 1 / size, 1 / size)
    }
    return true
  }

  const draw = (now: number) => {
    const dt = Math.min(.1, (now - last) / 1000)
    last = now
    const t = now / 1000
    if (!reduced && now - state.pointerAt > 3000) {
      // 指针静止一会儿后缓缓环顾，让立体感一直可见
      state.tx = .55 * Math.sin(t * .55)
      state.ty = -.12 + .22 * Math.sin(t * .83 + 1)
    }
    // 减少动态效果时不做过渡，直接到位（只在需要时绘制一帧）
    const ease = reduced ? 1 : 1 - Math.exp(-dt * (now - state.pointerAt > 3000 ? 2.5 : 6))
    state.lx += (state.tx - state.lx) * ease
    state.ly += (state.ty - state.ly) * ease
    state.hover += (state.hoverTarget - state.hover) * (reduced ? 1 : 1 - Math.exp(-dt * 10))

    const breathe = reduced ? 0 : .5 - .5 * Math.cos(t * Math.PI * 2 / 3.6)
    const [hx, hy, lift] = keyframes(Math.min(1, (now - state.hopAt) / HOP_MS), HOP)
    const [spin] = keyframes(Math.min(1, (now - state.dizzyAt) / DIZZY_MS), DIZZY)
    const grow = 1 + .05 * state.hover
    gl.uniform2f(uni.look, state.lx, state.ly * .6)
    gl.uniform2f(uni.lift, 0, lift)
    gl.uniform2f(uni.scale, hx * grow * (1 + .012 * breathe), hy * grow * (1 + .028 * breathe))
    gl.uniform1f(uni.rot, (spin % 360) * Math.PI / 180)
    const light = [state.lx * .8 - .1, -state.ly * .6 + .35, .8]
    const len = Math.hypot(...light)
    gl.uniform3f(uni.light, light[0] / len, light[1] / len, light[2] / len)
    gl.uniform1f(uni.hover, state.hover)
    gl.uniform1f(uni.dark, document.documentElement.dataset.theme === 'dark' ? 1 : 0)
    if (!resize()) return
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
  }

  const loop = (now: number) => {
    frame = 0
    if (disposed || !visible) return
    draw(now)
    if (!reduced) frame = requestAnimationFrame(loop)
  }
  const kick = () => { if (!frame && !disposed) frame = requestAnimationFrame(loop) }

  const observer = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible) kick() })
  observer.observe(canvas)
  const resizer = new ResizeObserver(([entry]) => {
    const box = entry.devicePixelContentBoxSize?.[0]
    if (box) device = { w: box.inlineSize, h: box.blockSize }
    kick()
  })
  try { resizer.observe(canvas, { box: 'device-pixel-content-box' }) } catch { resizer.observe(canvas) }
  const lost = (e: Event) => { e.preventDefault(); onLost() }
  canvas.addEventListener('webglcontextlost', lost)
  // 先同步画好第一帧再交给组件显示，避免画布淡入时出现未绘制的空白/占位色块
  draw(performance.now())
  kick()

  return {
    look(x, y) { state.tx = x; state.ty = y; state.pointerAt = performance.now(); kick() },
    idle() { state.pointerAt = 0; kick() },
    hover(on) { state.hoverTarget = on ? 1 : 0; kick() },
    hop() { if (!reduced) { state.hopAt = performance.now(); kick() } },
    dizzy() { if (!reduced) { state.dizzyAt = performance.now(); kick() } },
    dispose() {
      disposed = true
      cancelAnimationFrame(frame)
      observer.disconnect()
      resizer.disconnect()
      canvas.removeEventListener('webglcontextlost', lost)
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    },
  }
}
