/**
 * 首页星灵的 2.5D 渲染：一张插画 + 手工深度图、动作权重图和闭眼底色图（public/mascot-depth.png、mascot-rig.png、mascot-lids.png，由 web/scripts/mascot-depth.py 生成）。
 * - 视差：按深度错位采样，近处（脸、水晶球、膝盖）朝指针方向移动、远处（星空窗、月牙）反向，像在转身看你。
 * - 光照：指针位置即光源方向——深度法线漫反射、轮廓边缘光、角色在月牙和云朵上的投影、水晶球高光。
 * - 落座：画布本身静止，落座线以上画整张图，以下只画小腿和它投在输入框上的影子；呼吸/跳跃/转晕都在着色器里做，
 *   所以无论怎么动，裁切线始终对齐输入框上边框。
 * - 角色动作：按权重图做局部形变——头部绕下巴歪头、点头，两侧发梢绕发根摆动（弹簧带出滞后与回弹，微风沿头发传开）；
 *   眨眼把上睫毛带沿脸部向下平移、下眼睑上抬，盖住的部分取闭眼底色图（mascot-lids.png），同一套参数还能闭成笑眼（^^）。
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
uniform sampler2D uRig;     // R 头部权重 / G 发梢权重
uniform sampler2D uLids;    // 闭眼时眼皮的底色（眼睛用四周皮肤插值填平），只覆盖 LIDS_ORIGIN 起 LIDS_SIZE 这一块
uniform vec2 uImgTexel, uDataTexel;
uniform float uPx;          // 1 个 CSS 像素在图片坐标中的长度
uniform float uPad, uSeat, uRot, uHover, uDark;
uniform float uGlow;        // 水晶球发光（施法、等待时）
uniform vec2 uLook, uLift, uScale;
uniform vec2 uHead;         // x 歪头角度（弧度，正值顺时针）；y 点头：头部朝下巴压低的比例
uniform vec4 uHair;         // x 两侧长发同向的摆角；y 上下弹的摆角（左右相反，正值发梢向下）；z 微风相位；w 微风摆角
uniform vec2 uLid;          // x 闭眼程度；y 闭眼形状：0 眨眼闭在下方（‿），1 笑眼闭在上方（^^）
uniform vec3 uLight;

const float K = .08;    // 视差强度
const float SHARP = .3;  // 轻度锐化，抵消呼吸缩放和视差错位采样的残余模糊
const float D0 = .62;   // 零视差平面：坐姿所在深度，落座处不随视角漂移
const vec2 BALL = vec2(.545, .455);
const vec2 CHIN = vec2(.475, .405);    // 歪头、点头的转轴：下巴下方
const vec2 ROOT_L = vec2(.35, .36);    // 两侧长发的发根，与 mascot-depth.py 的发梢权重一致
const vec2 ROOT_R = vec2(.59, .34);
// 眼睛在脸部坐标系里描述（脸向左倾约 15°）：EX 沿两眼连线，EY 是脸的"向下"。眼睛几何与 mascot-depth.py 的 EYES 一致
const vec2 EX = vec2(.9659, -.2588);
const vec2 EY = vec2(.2588, .9659);
const vec2 LIDS_ORIGIN = vec2(.34, .21);
const vec2 LIDS_SIZE = vec2(.3, .22);
const float TIP = .0035;   // 睫毛尖高出睫毛带上沿的距离（两端收窄），闭眼时随睫毛一起下移
const float RIM = .003;    // 眼睛下沿那条细线，闭眼时淡入皮肤，不留空眼眶的轮廓

float depthAt(vec2 p) { return texture2D(uData, p).r; }

mat2 rotate(float a) { float s = sin(a), c = cos(a); return mat2(c, s, -s, c); }

// 头部和头发的形变（逆向：输出位置 → 原图位置），权重平滑，所以不会撕裂
vec2 pose(vec2 q) {
  vec2 w = texture2D(uRig, q).rg;
  // 歪头：绕下巴转；点头：头顶朝下巴压扁（俯视时的透视缩短），整颗头再略微下沉
  vec2 d = q - CHIN;
  d.y *= 1. + w.r * uHead.y;
  vec2 r = CHIN + rotate(-w.r * uHead.x) * d;
  r.y -= w.r * uHead.y * .15;
  // 发梢：绕各自一侧的发根转一个小角度，离发根越远权重越大；左右分界处两侧权重都是 0，不会出现接缝
  float left = step(r.x, .47);
  vec2 root = mix(ROOT_R, ROOT_L, left);
  vec2 h = r - root;
  float a = uHair.x + (1. - 2. * left) * uHair.y + uHair.w * sin(uHair.z - length(h) * 18.);
  return root + rotate(-w.g * a) * h;
}

// 眨眼：上睫毛带（连同睫毛尖）沿脸部向下平移、下眼睑上抬，眼皮盖住的部分取闭眼底色贴图——
// 它由四周皮肤插值而来，刘海阴影、眼下腮红都和周围连续，不会发白也不会混进睫毛的灰色。
// 眼睛开口是上下半高不同的超椭圆。c 中心；box = (u 起点, u 终点, 中线偏移, 中线斜率)；size = (上半高, 下半高, 睫毛带厚)，均为图片比例
vec2 eyelid(vec2 r, vec2 c, vec4 box, vec3 size, inout vec4 fill, inout float cover) {
  vec2 d = r - c;
  if (uLid.x <= 0. || dot(d, d) > .0025) return r;
  float u = dot(d, EX), v = dot(d, EY);
  float uc = (box.x + box.y) * .5;
  float x = min(abs(u - uc) / ((box.y - box.x) * .5), 1.);
  float mid = box.z + box.w * (u - uc);
  float top = mid - size.x * pow(1. - pow(x, 2.4), 1. / 2.4);
  float bottom = mid + size.y * pow(1. - pow(x, 3.2), 1. / 3.2);
  float tip = top - TIP * (1. - pow(x, 4.));
  float open = max(bottom - top - size.z, 0.) * uLid.x;
  float rise = open * mix(.2, .85, uLid.y);   // 下眼睑分担的部分：眨眼时闭在下方，笑眼时闭在上方
  float drop = open - rise;
  float aa = uImgTexel.y;   // 眼皮刚动、不足一个像素时淡入，避免细线闪烁
  float lid = step(tip, v) * (1. - step(tip + drop, v)) * min(drop / aa, 1.)
            + smoothstep(bottom - rise - aa, bottom - rise + aa, v) * step(v, bottom) * min(rise / aa, 1.)
            + step(bottom, v) * (1. - step(bottom + RIM, v)) * step(x, .999) * uLid.x;
  if (lid > 0.) {
    fill = vec4(texture2D(uLids, (r - LIDS_ORIGIN) / LIDS_SIZE).rgb, 1.);
    cover = min(lid, 1.);
  }
  return r - EY * drop * step(tip + drop, v) * (1. - step(top + drop + size.z, v));
}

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

  // 角色动作：歪头、发梢摆动，再眨眼（两只眼的形状按原图标定）。
  // r 是这个像素在原图中的位置，以下的深度、遮罩、光照都按它查；src 只多了眼皮，用来取颜色
  vec2 r = pose(q);
  vec4 lidFill = vec4(0.);
  float lidCover = 0.;
  vec2 src = eyelid(r, vec2(.4235, .3365), vec4(-.0362, .0298, .0003, -.07), vec3(.0262, .0255, .0085), lidFill, lidCover);
  src = eyelid(src, vec2(.545, .299), vec4(-.0348, .0305, -.002, .045), vec3(.0255, .0252, .008), lidFill, lidCover);

  float inside = step(0., src.x) * step(src.x, 1.) * step(0., src.y) * step(src.y, 1.);
  vec4 col = sharpSample(src);
  // 轻度锐化：在非预乘颜色上做，透明边缘不会出现亮边
  vec2 t = uImgTexel;
  vec4 around = (texture2D(uImage, src + vec2(t.x, 0.)) + texture2D(uImage, src - vec2(t.x, 0.))
               + texture2D(uImage, src + vec2(0., t.y)) + texture2D(uImage, src - vec2(0., t.y))) * .25;
  vec3 c0 = col.rgb / max(col.a, 1e-3);
  col.rgb = clamp(c0 + (c0 - around.rgb / max(around.a, 1e-3)) * SHARP, 0., 1.) * col.a;
  col = mix(col * inside, lidFill, lidCover);
  vec3 data = texture2D(uData, r).rgb;
  vec2 ld = normalize(vec2(uLight.x, -uLight.y) + 1e-4);   // 屏幕坐标（y 向下）中指向光源的方向

  // 深度法线漫反射：只改变明暗起伏，平面保持原画色
  vec2 e = uDataTexel * 3.;
  float gx = depthAt(r + vec2(e.x, 0.)) - depthAt(r - vec2(e.x, 0.));
  float gy = depthAt(r + vec2(0., e.y)) - depthAt(r - vec2(0., e.y));
  vec3 n = normalize(vec3(-gx * 5., gy * 5., 1.));
  col.rgb *= 1. + .45 * (dot(n, uLight) - uLight.z);

  // 投影：朝光源方向不远处有角色（深度 > .5），月牙和云朵就落在影子里；光越偏侧面影子越长
  float reach = .016 * clamp(length(uLight.xy) / uLight.z, .3, 1.2);
  float occ = 0.;
  for (int i = 1; i <= 4; i++) {
    float t = float(i);
    occ = max(occ, smoothstep(.5, .6, depthAt(r + ld * reach * t)) * (1.15 - .2 * t));
  }
  col.rgb *= 1. - .3 * occ * data.b;

  // 轮廓边缘光：朝向光源的边缘提亮
  vec2 a = vec2(uPx);
  vec2 ag = vec2(texture2D(uImage, r + vec2(a.x, 0.)).a - texture2D(uImage, r - vec2(a.x, 0.)).a,
                 texture2D(uImage, r + vec2(0., a.y)).a - texture2D(uImage, r - vec2(0., a.y)).a);
  float rim = clamp(dot(-ag, ld), 0., 1.) * col.a;
  // 悬停时只加强轮廓光，不整体提亮：脸部本来就接近白色，整体乘亮会截断成纯白、冲掉腮红
  col.rgb += rim * (.32 + .3 * uHover + .25 * uDark) * vec3(1., .97, 1.);

  // 水晶球：解析球面的高光与菲涅耳反光，避开压在球上的手（偏暖色）；发光时球心亮起，并照亮抱着它的手
  vec2 bq = (r - BALL) / .068;
  float br2 = dot(bq, bq);
  if (br2 < 1.) {
    vec3 bn = vec3(bq.x, -bq.y, sqrt(1. - br2));
    float spec = pow(max(dot(bn, normalize(uLight + vec3(0., 0., 1.))), 0.), 36.);
    float fres = pow(1. - bn.z, 2.5) * max(dot(normalize(bn.xy + 1e-4), uLight.xy), 0.);
    float cool = 1. - smoothstep(0., .08, (col.r - col.b) / max(col.a, .01));
    col.rgb += (spec * .7 + fres * .25) * (1. - smoothstep(.8, 1., br2)) * cool * col.a;
    col.rgb += uGlow * (1. - br2) * cool * col.a * vec3(.5, .45, .78);
  }
  col.rgb += uGlow * exp(-br2 * .6) * .16 * col.a * vec3(.8, .7, 1.);

  // 落座线以下：只保留小腿，并在输入框上投影（影子偏离光源方向）
  float below = smoothstep(uSeat - .002, uSeat + .002, box.y);
  vec2 sq = r - (-ld * .014 + vec2(0., .03));
  float sh = texture2D(uData, sq, 3.5).g * step(0., sq.y) * step(sq.y, 1.);   // 小腿遮罩的模糊 mipmap 即柔和投影
  vec4 shadow = mix(vec4(.16, .12, .42, 1.) * .26, vec4(0., 0., 0., 1.) * .5, uDark) * sh;
  vec4 legs = col * data.g;
  vec4 front = legs + shadow * (1. - legs.a);
  gl_FragColor = mix(col, front, below);
}`

/** 持续的神态：平静 / 看着输入框听你说 / 盯着水晶球施法 / 失落 */
export type MascotMood = 'calm' | 'listen' | 'think' | 'sad'

export type MascotScene = {
  /** 指针相对宠物的方向（约 -1..1） */
  look(x: number, y: number): void
  /** 指针离开页面：缓缓环顾 */
  idle(): void
  hover(on: boolean): void
  hop(): void
  dizzy(): void
  /** 点头：收到、认可 */
  nod(): void
  /** 眯眼笑（^^），持续 ms 毫秒 */
  smile(ms?: number): void
  mood(mood: MascotMood): void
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
const NOD_MS = 560
const TILT_MS = 3200   // 好奇歪头一次：慢慢歪过去、停一下、慢慢回正
// [进度, x 缩放, y 缩放, y 位移（宠物框比例）]
const HOP: [number, number, number, number][] = [[0, 1, 1, 0], [.2, 1.08, .9, .024], [.45, .95, 1.07, -.08], [.7, 1.03, .97, 0], [1, 1, 1, 0]]
const DIZZY: [number, number][] = [[0, 0], [.6, 380], [.75, 350], [.88, 364], [1, 360]]
// [进度, 点头幅度]：低头、抬起时略过头一点再回正
const NOD: [number, number][] = [[0, 0], [.3, 1], [.62, -.2], [1, 0]]

// 各神态的目标：歪头（弧度，正值顺时针）、低头、闭眼程度与形状、发梢下垂（负值上飘）、微风强度、水晶球发光、视线（null 时跟随指针或环顾）
type Pose = { tilt: number; nod: number; lid: number; shape: number; droop: number; breeze: number; glow: number; gaze: [number, number] | null }
const MOODS: Record<MascotMood, Pose> = {
  calm: { tilt: 0, nod: 0, lid: 0, shape: 0, droop: 0, breeze: 1, glow: 0, gaze: null },
  listen: { tilt: -.025, nod: .03, lid: 0, shape: 0, droop: 0, breeze: 1, glow: 0, gaze: [-.55, .4] },   // 输入框在左下方
  think: { tilt: .015, nod: .05, lid: .42, shape: .2, droop: -.03, breeze: 2.2, glow: 1, gaze: [.05, .7] },
  sad: { tilt: .03, nod: .08, lid: .36, shape: 0, droop: .05, breeze: .4, glow: 0, gaze: [-.25, .65] },
}

type Spring = { x: number; v: number }

/** 阻尼弹簧，按 1/120 秒细分步进保证稳定：freq 固有频率（Hz），damping 阻尼比（小于 1 会回弹） */
function spring(s: Spring, target: number, freq: number, damping: number, dt: number) {
  const w = Math.PI * 2 * freq
  for (let left = dt; left > 1e-6; left -= 1 / 120) {
    const h = Math.min(left, 1 / 120)
    s.v += (w * w * (target - s.x) - 2 * damping * w * s.v) * h
    s.x += s.v * h
  }
}

/** 眨眼曲线：70ms 闭上，停 30ms，130ms 睁开 */
function blinkCurve(e: number) {
  if (e < 0 || e > 230) return 0
  if (e < 70) return (e / 70) ** 2
  if (e < 100) return 1
  const k = (e - 100) / 130
  return 1 - k * k * (3 - 2 * k)
}

const clamp = (v: number, max: number) => Math.max(-max, Math.min(max, v))

export async function createMascotScene(canvas: HTMLCanvasElement, { reduced, onLost }: Options): Promise<MascotScene | null> {
  const gl = canvas.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: false })
  if (!gl) return null
  const [image, data, rig, lids] = await Promise.all(['/mascot.webp', '/mascot-depth.png', '/mascot-rig.png', '/mascot-lids.png'].map(loadImage))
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
  createTexture(gl, 2, rig, false, false)
  createTexture(gl, 3, lids, false, false)
  const u = (name: string) => gl.getUniformLocation(program, name)
  gl.uniform1i(u('uImage'), 0)
  gl.uniform1i(u('uData'), 1)
  gl.uniform1i(u('uRig'), 2)
  gl.uniform1i(u('uLids'), 3)
  gl.uniform2f(u('uDataTexel'), 1 / data.naturalWidth, 1 / data.naturalHeight)
  gl.uniform1f(u('uSeat'), MASCOT_SEAT)
  const uni = { look: u('uLook'), lift: u('uLift'), scale: u('uScale'), rot: u('uRot'), light: u('uLight'), hover: u('uHover'), dark: u('uDark'),
    pad: u('uPad'), px: u('uPx'), imgTexel: u('uImgTexel'), head: u('uHead'), hair: u('uHair'), lid: u('uLid'), glow: u('uGlow') }
  let imageTex: WebGLTexture | null = null
  let imageSize = 0

  // 默认视角略偏左上，静止时也能看出光影层次
  const start = performance.now()
  const state = { lx: -.25, ly: -.15, tx: -.25, ty: -.15, hover: 0, hoverTarget: 0, pointerAt: 0, hopAt: -1e9, dizzyAt: -1e9,
    mood: 'calm' as MascotMood, nodAt: -1e9, smileUntil: 0, blinkAt: -1e9, nextBlink: start + 1200 + Math.random() * 1500,
    tiltDir: 1, tiltAt: -1e9, nextTilt: start + 5000 + Math.random() * 4000 }
  // 角色动作的连续量：弹簧（歪头、发梢）和缓动值，以及上一帧的身体位移/转角，用来求加速度把发梢甩开
  const motion = { tilt: { x: 0, v: 0 }, swing: { x: 0, v: 0 }, bounce: { x: 0, v: 0 }, nod: 0, lid: 0, shape: 0, smile: 0, squeeze: 0,
    breeze: 1, phase: 0, glow: 0, lift: 0, liftV: 0, spin: 0, spinV: 0 }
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

  /** 角色动作：眨眼、歪头、点头、发梢摆动和水晶球发光，算出本帧的着色器参数 */
  const act = (now: number, dt: number, lift: number, spin: number) => {
    const pose = MOODS[state.mood]
    const m = motion
    const ease = (rate: number) => 1 - Math.exp(-dt * rate)

    // 眼睛：神态决定基础眼皮，再叠加眨眼（偶尔连眨两下）；笑眼、转圈时闭紧，这期间不眨
    m.lid += (pose.lid - m.lid) * ease(8)
    m.shape += (pose.shape - m.shape) * ease(8)
    m.smile += ((now < state.smileUntil ? 1 : 0) - m.smile) * ease(18)
    m.squeeze += ((now - state.dizzyAt < DIZZY_MS * .7 ? 1 : 0) - m.squeeze) * ease(25)
    if (now >= state.nextBlink) {
      state.blinkAt = now
      state.nextBlink = now + (Math.random() < .18 ? 260 : 2200 + Math.random() * 4200)
    }
    const blink = m.smile > .05 || m.squeeze > .05 ? 0 : blinkCurve(now - state.blinkAt)
    const lid = Math.max(m.lid + (1 - m.lid) * blink, m.smile, m.squeeze)
    const shape = m.shape + (1 - m.shape) * m.smile

    // 歪头：神态 + 平静时隔一阵好奇地歪一下 + 朝指针方向轻轻偏头；转晕后再晃几下。
    // 幅度都很小（1～2°），好奇歪头按正弦起落、慢慢歪过去再慢慢回正，再经临界阻尼弹簧平滑，不回弹
    if (state.mood === 'calm' && now >= state.nextTilt) {
      state.tiltDir = Math.random() < .5 ? -1 : 1
      state.tiltAt = now
      state.nextTilt = now + TILT_MS + 6000 + Math.random() * 6000
    }
    const tp = (now - state.tiltAt) / TILT_MS
    const curious = state.mood === 'calm' && tp < 1 ? .05 * state.tiltDir * Math.sin(Math.PI * tp) ** 2 : 0
    spring(m.tilt, pose.tilt + curious + state.lx * .012, .55, 1, dt)
    const dazed = now - state.dizzyAt - DIZZY_MS * .6
    const wobble = dazed > 0 ? .035 * Math.sin(dazed * .008) * Math.exp(-dazed / 600) : 0
    m.nod += (pose.nod - m.nod) * ease(6)
    const nod = m.nod + .09 * keyframes(Math.min(1, (now - state.nodAt) / NOD_MS), NOD)[0]

    // 发梢：跟着歪头慢半拍甩过去，平时随风轻摇；身体上下加速（跳跃）、转圈时被甩开再弹回
    if (dt > 0) {
      const liftV = (lift - m.lift) / dt
      const spinV = (spin - m.spin) / dt
      m.bounce.v -= clamp(liftV - m.liftV, 3) * .5
      m.swing.v -= clamp(spinV - m.spinV, 30) * .06
      m.liftV = liftV
      m.spinV = spinV
    }
    m.lift = lift
    m.spin = spin
    spring(m.swing, m.tilt.x * .65 + .012 * Math.sin(now / 1250), 1.1, .2, dt)
    spring(m.bounce, pose.droop, 1.3, .22, dt)
    m.breeze += (pose.breeze - m.breeze) * ease(3)
    m.phase += dt * (2 + m.breeze)
    m.glow += (pose.glow - m.glow) * ease(4)

    gl.uniform2f(uni.head, m.tilt.x + wobble, nod)
    gl.uniform4f(uni.hair, clamp(m.swing.x, .14), clamp(m.bounce.x, .12), m.phase, .016 * m.breeze)
    gl.uniform2f(uni.lid, lid, shape)
    gl.uniform1f(uni.glow, m.glow * (.8 + .2 * Math.sin(now / 180)))
  }

  const draw = (now: number) => {
    const dt = Math.min(.1, (now - last) / 1000)
    last = now
    const t = now / 1000
    const gaze = reduced ? null : MOODS[state.mood].gaze
    if (gaze) [state.tx, state.ty] = gaze
    else if (!reduced && now - state.pointerAt > 3000) {
      // 指针静止一会儿后缓缓环顾，让立体感一直可见
      state.tx = .55 * Math.sin(t * .55)
      state.ty = -.12 + .22 * Math.sin(t * .83 + 1)
    }
    // 减少动态效果时不做过渡，直接到位（只在需要时绘制一帧）
    const ease = reduced ? 1 : 1 - Math.exp(-dt * (gaze ? 4 : now - state.pointerAt > 3000 ? 2.5 : 6))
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
    // 减少动态效果时角色保持静止（着色器参数默认全为 0）
    if (!reduced) act(now, dt, lift, spin * Math.PI / 180)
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
    nod() { if (!reduced) { state.nodAt = performance.now(); kick() } },
    smile(ms = 900) { if (!reduced) { state.smileUntil = performance.now() + ms; kick() } },
    mood(mood) { state.mood = mood; kick() },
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
