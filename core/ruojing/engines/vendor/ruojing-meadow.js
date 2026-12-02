// 若境 · 开阔草甸场景模块（three.js r180，原创实现，可按题材改写）。
//
//   import { createMeadow } from '../vendor/ruojing-meadow.js';
//   const meadow = createMeadow(scene, { size: 240, seed: 7 });
//   renderer.shadowMap.enabled = true;            // 日光阴影由 meadow.sun 投射
//   每帧：meadow.update(dt, camera, focus);       // focus 一般取玩家位置，草与阴影跟随它
//
// 提供：起伏地形与土路、跟随 focus 的实例化草与花（顶点着色器里随风摆动）、树与石块、远山、
// 程序化天空与云、大气雾、纹素对齐的跟随阴影。世界状态存在一张贴图里，地面与草一起读取：
//   meadow.burn(x, z, radius)    点燃草地，火会顺风蔓延并留下焦痕
//   meadow.regrow(x, z, radius)  让焦土重新长出草
//   meadow.shock(x, z, strength) 一圈向外推开草的冲击波
//   meadow.press(x, z, radius)   压倒一片草，随后慢慢立起
//   meadow.pushers               最多 4 个 { x, z, radius, strength }，角色走过时把草拨开
//   meadow.reset()               全部复原
//   meadow.heightAt(x, z) / meadow.surfaceAt(x, z) / meadow.obstacles / meadow.setDensity(0..1)
import * as THREE from './three/three.module.js';
import { firBoughs, foliageTexture, groundGrain, leafCrown, ridgeline } from './ruojing-meadow-flora.js';

const TAU = Math.PI * 2;
const clamp01 = v => Math.min(1, Math.max(0, v));
const smooth = (a, b, v) => { const t = clamp01((v - a) / (b - a)); return t * t * (3 - 2 * t); };

function seeded(seed) {
  let s = (seed >>> 0) || 1;
  return () => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function lattice(seed) {
  const hash = (x, y) => {
    let n = (Math.imul(x, 374761393) + Math.imul(y, 668265263) + seed) | 0;
    n = Math.imul(n ^ (n >>> 13), 1274126177);
    return ((n ^ (n >>> 16)) >>> 0) / 4294967295;
  };
  const noise = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y), fx = x - xi, fy = y - yi;
    const u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
    const a = hash(xi, yi), b = hash(xi + 1, yi), c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
  };
  const fbm = (x, y, octaves = 4) => {
    let sum = 0, amp = 0.5, norm = 0;
    for (let i = 0; i < octaves; i++) {
      sum += noise(x, y) * amp; norm += amp; amp *= 0.5;
      x = x * 2.03 + 17.1; y = y * 2.03 - 9.7;
    }
    return sum / norm;
  };
  return { noise, fbm };
}

const SURFACE_GLSL = /* glsl */`
uniform float uSize; uniform vec2 uGrid;
uniform sampler2D tKind; uniform sampler2D tState;
float mHash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float mNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mHash(i), mHash(i + vec2(1.0, 0.0)), f.x), mix(mHash(i + vec2(0.0, 1.0)), mHash(i + vec2(1.0, 1.0)), f.x), f.y);
}
vec2 mGridUv(vec2 w) { return (w / uSize + 0.5) * uGrid.x + uGrid.y; }
`;

const FOLIAGE_GLSL = /* glsl */`
${SURFACE_GLSL}
uniform float uTime; uniform vec3 uFocus; uniform float uPatch;
uniform vec4 uWind; uniform vec4 uPush[4]; uniform vec4 uShock; uniform vec2 uBlade;
uniform sampler2D tHeight;
// 风、角色拨草、冲击波与压倒合成的水平弯折量。
vec2 mBend(vec2 w, float seed, float press) {
  float phase = dot(w, uWind.xy) * 0.2 - uTime * uWind.w;
  float gust = mNoise(w * 0.045 - uWind.xy * uTime * 0.55);
  vec2 bend = uWind.xy * (sin(phase + seed * 1.4) * 0.42 + gust * 1.45 + 0.12) * uWind.z;
  #ifdef DETAILED_MEADOW
  float bank = dot(w, vec2(-uWind.y, uWind.x));
  float swell = smoothstep(-0.35, 0.92, sin(phase * 0.61 + sin(bank * 0.16 + uTime * 0.21)));
  bend += uWind.xy * swell * 0.51 + vec2(-uWind.y, uWind.x) * sin(phase * 1.67 + bank * 0.36) * 0.10;
  #endif
  for (int i = 0; i < 4; i++) {
    if (uPush[i].w == 0.0) continue;
    vec2 d = w - uPush[i].xy;
    bend += normalize(d + 1e-4) * (1.0 - smoothstep(0.0, uPush[i].z, length(d))) * uPush[i].w;
  }
  if (uShock.w > 0.0) {
    vec2 sd = w - uShock.xy;
    float ring = (length(sd) - uShock.z) / 1.7;
    bend += normalize(sd + 1e-4) * exp(-ring * ring) * uShock.w * 1.7;
  }
  bend += (uWind.xy + vec2(cos(seed * 40.0), sin(seed * 40.0)) * 0.5) * press * 1.5;
  return bend / (1.0 + 0.3 * length(bend));
}
`;

// 把跟随 focus 的环绕铺设、地形贴合、弯折和状态着色注入 MeshLambertMaterial，保留引擎的光照、阴影与雾。
function meadowMaterial(shared, variant, detailed) {
  const material = new THREE.MeshLambertMaterial({ side: THREE.DoubleSide });
  const grass = variant === 'grass';
  if (detailed) material.defines = { ...material.defines, DETAILED_MEADOW: 1 };
  material.customProgramCacheKey = () => `ruojing-meadow-${variant}-${detailed}`;
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, shared);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
attribute vec4 aSeed;
${grass ? 'attribute vec4 aBlade;' : ''}
varying vec3 vMeadowColor; varying vec2 vMeadowGlow;
#if defined(DETAILED_MEADOW)
varying float vBladeHeight;
#endif
uniform vec3 uGrassBase; uniform vec3 uGrassTip; uniform vec3 uDryTip;
${FOLIAGE_GLSL}`)
      .replace('#include <beginnormal_vertex>', grass
        ? `float edgeNormal = aSeed.w * 6.2831 + aBlade.x;
           float sideSlope = ${detailed ? 'mix(0.29, 0.62, position.y)' : '0.36'};
           vec3 objectNormal = normalize(vec3(-sin(edgeNormal) * sideSlope, 0.94, cos(edgeNormal) * sideSlope));`
        : 'vec3 objectNormal = vec3(0.0, 1.0, 0.0);')
      .replace('#include <begin_vertex>', `
vec2 mRel = mod(aSeed.xy - uFocus.xz + 0.5 * uPatch, uPatch) - 0.5 * uPatch;
vec2 mW = uFocus.xz + mRel;
vec2 mUv = mGridUv(mW);
float mGround = texture2D(tHeight, mUv).r;
vec4 mKind = texture2D(tKind, mUv);
float mDist = length(mRel);
float mAlive = mKind.r * (1.0 - smoothstep(0.30 * uPatch, 0.48 * uPatch, mDist))
  * step(abs(mW.x), 0.5 * uSize) * step(abs(mW.y), 0.5 * uSize);
if (mAlive < 0.007) {
  gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
  return;
}
vec4 mState = texture2D(tState, mW / uSize + 0.5);
float mTall = uBlade.x * mix(0.67, 1.30, mNoise(mW * 0.13));
vec2 mLean = mBend(mW, aSeed.z, mState.g);
float mDrop = 1.0 / (1.0 + dot(mLean, mLean) * 0.6);
float mAngle = aSeed.w * 6.2831;
vec2 mFace = vec2(cos(mAngle), sin(mAngle));
${grass ? `
float mT = position.y;
float mH = mTall * mix(0.54, 1.22, aSeed.z) * mAlive * (1.0 - 0.86 * mState.r);
float mTwist = mAngle + aBlade.x;
mFace = vec2(cos(mTwist), sin(mTwist));
mH *= aBlade.w;
float mWidth = uBlade.y * mix(0.65, 1.38, aSeed.w) * (1.0 + mDist * 0.012) * mAlive;
#ifdef DETAILED_MEADOW
  mH *= mix(0.76, 1.18, mNoise(mW * 0.35 + 11.0));
  mWidth *= mix(0.86, 1.26, aSeed.z);
#endif
vec3 transformed = vec3(0.0);
transformed.xz = mW + vec2(aBlade.y * cos(mAngle) - aBlade.z * sin(mAngle), aBlade.y * sin(mAngle) + aBlade.z * cos(mAngle))
  + mFace * position.x * mWidth + (mLean + mFace * (0.17 + aSeed.z * 0.31)) * mT * mT * mH;
transformed.y = mGround + mT * mH * mDrop;
float mPatchTone = mNoise(mW * 0.11);
vec3 mTip = mix(uGrassTip, uDryTip, smoothstep(0.62, 0.92, mNoise(mW * 0.031 + 7.0)));
vec3 mColor = mix(uGrassBase, mTip, mT * (0.84 + 0.16 * mT)) * mix(0.80, 1.18, mPatchTone) * (0.86 + 0.24 * aSeed.z);
mColor += mTip * 0.20 * mT * mNoise(mW * 0.045 - uWind.xy * uTime * 0.55);
#ifdef DETAILED_MEADOW
  float rootOcclusion = mix(0.47, 1.0, smoothstep(0.02, 0.63, mT));
  vec3 leafColor = mix(mColor * vec3(0.75, 0.91, 1.14), mColor * vec3(1.12, 1.07, 0.79), smoothstep(0.17, 0.88, aSeed.z));
  mColor = leafColor * rootOcclusion;
  vBladeHeight = mT;
#endif
vMeadowColor = mix(mColor, vec3(0.05, 0.042, 0.035), mState.r * 0.94);
vMeadowGlow = vec2(mState.b * (0.35 + mT), mState.a * mT);
` : `
float mShow = step(${detailed ? '0.30' : '0.43'}, mKind.g) * step(aSeed.z, 0.22 + 0.78 * mKind.g) * mAlive * (1.0 - mState.r) * (1.0 - 0.7 * mState.g);
float mScale = mix(${detailed ? '0.047, 0.123' : '0.038, 0.099'}, aSeed.w) * mShow;
float mStem = mTall * mix(0.66, 1.02, aSeed.z) * mDrop;
vec3 transformed = vec3(0.0);
transformed.xz = mW + (mFace * position.x + vec2(-mFace.y, mFace.x) * position.z) * mScale + mLean * mStem * 0.8;
transformed.y = mGround + mStem + (position.x * 0.42 + position.y) * mScale;
float mHue = fract(mKind.b + (aSeed.w - 0.5) * 0.16);
vec3 mPetal = mHue < 0.30 ? vec3(0.25, 0.14, 0.79) : (mHue < 0.52 ? vec3(0.93, 0.85, 0.68) : (mHue < 0.69 ? vec3(0.92, 0.55, 0.17) : vec3(0.88, 0.23, 0.46)));
vMeadowColor = mix(mPetal, vec3(1.0, 0.72, 0.08), step(length(position.xz), 0.2));
#ifdef DETAILED_MEADOW
  vMeadowColor = mix(vMeadowColor, vec3(0.048, 0.135, 0.046), step(position.y, -0.02));
  vBladeHeight = 0.0;
#endif
vMeadowGlow = vec2(0.0, mState.a * 0.35);
`}`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec3 vMeadowColor; varying vec2 vMeadowGlow;
${detailed && grass ? 'varying float vBladeHeight;' : ''}`)
      .replace('#include <color_fragment>', 'diffuseColor.rgb = vMeadowColor;')
      .replace('#include <normal_fragment_begin>', 'float faceDirection = 1.0; vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;')
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
 totalEmissiveRadiance += vec3(0.83, 0.095, 0.011) * vMeadowGlow.x * 0.25;
 totalEmissiveRadiance += vec3(0.035, 0.34, 0.12) * vMeadowGlow.y * 0.44;`);
    if (grass) {
      shader.fragmentShader = shader.fragmentShader.replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
 float grassInShade = 1.0 - smoothstep(0.025, 0.14, reflectedLight.directDiffuse.g);
 reflectedLight.directDiffuse *= vec3(0.91, 1.17, 0.77);
 reflectedLight.indirectDiffuse += diffuseColor.g * vec3(0.053, 0.045, 0.129) * grassInShade;
 #ifdef DETAILED_MEADOW
  reflectedLight.indirectDiffuse *= mix(vec3(1.0), vec3(0.73, 0.94, 1.42), grassInShade);
  float warmTips = smoothstep(0.44, 1.0, vBladeHeight) * (1.0 - grassInShade);
  reflectedLight.directDiffuse += diffuseColor.rgb * vec3(0.34, 0.25, 0.072) * warmTips;
 #endif`);
    }
  };
  return material;
}

function scatter(count, patch, random) {
  // 分层抖动：每格一株，降低 instanceCount 时仍均匀变稀。
  const side = Math.ceil(Math.sqrt(count)), step = patch / side, data = new Float32Array(count * 4);
  const order = Array.from({ length: side * side }, (_, i) => i);
  for (let i = order.length - 1; i > 0; i--) { const j = Math.floor(random() * (i + 1)); [order[i], order[j]] = [order[j], order[i]]; }
  for (let i = 0; i < count; i++) {
    const cell = order[i];
    data.set([(cell % side + random()) * step, (Math.floor(cell / side) + random()) * step, random(), random()], i * 4);
  }
  return new THREE.InstancedBufferAttribute(data, 4);
}

function instancedPatch(base, count, patch, random, material) {
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.index = base.index;
  geometry.setAttribute('position', base.getAttribute('position'));
  if (base.hasAttribute('aBlade')) geometry.setAttribute('aBlade', base.getAttribute('aBlade'));
  geometry.setAttribute('aSeed', scatter(count, patch, random));
  geometry.instanceCount = count;
  const mesh = new THREE.Mesh(geometry, material);
  mesh.frustumCulled = false;
  mesh.receiveShadow = true;
  return mesh;
}

export function createMeadow(scene, options = {}) {
  const { size = 240, seed = 7, blades = 100000, flowers = 16000, patch = 86, trees = 55, pines = 48, rocks = 52,
    bladeHeight = 0.83, bladeWidth = 0.039, shadowExtent = 32, shadowMapSize = 2048, clearingAt, elevationAt, detailedGrass = false,
    treeLandmarks = [[-6.9, 5.9], [8.5, -9.8], [-17, -25], [6, 13]], treeLandmarkTints = ['#83b947', '#aabd3f', '#82ad59'],
    pineLandmarks = [[17, -16], [13, -29], [-13, -24], [-21, -18]] } = options;
  const random = seeded(seed), { noise, fbm } = lattice(seed * 7919);
  const root = new THREE.Group();
  root.name = 'ruojing-meadow';
  scene.add(root);
  const owned = [];
  const keep = item => { owned.push(item); return item; };

  // ---- 高度场与地表类型 ----
  const N = 256, cell = size / (N - 1), half = size / 2;
  const pathCenter = z => 4.5 * Math.sin(z * 0.10 + 0.3) + 3.3 * Math.sin(z * 0.051 - 0.6)
    - 1.55 * Math.exp(-(((z - 8) / 5.7) ** 2));
  const pathDistance = (x, z) => Math.abs(x - pathCenter(z));
  const roadAt = (x, z, clearing = clearingAt?.(x, z) ?? 0) => Math.max(clearing,
    1 - smooth(0.64, 1.96, pathDistance(x, z) + 0.55 * (noise(x * 0.9, z * 0.9) - 0.5)));
  const heights = new Float32Array(N * N), kinds = new Uint8Array(N * N * 4);
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
    const x = -half + i * cell, z = -half + j * cell, r = Math.hypot(x, z);
    const clearing = clearingAt?.(x, z) ?? 0, road = roadAt(x, z, clearing);
    heights[j * N + i] = (fbm(x * 0.011 + 3.1, z * 0.011 - 1.7) - 0.5) * 16 * smooth(10, 60, r)
      + (fbm(x * 0.045, z * 0.045, 3) - 0.5) * 3.3 + smooth(size * 0.36, size * 0.5, r) * 9 - road * 0.16;
    heights[j * N + i] *= 1 - clearing;
    if (elevationAt) heights[j * N + i] = elevationAt(x, z, heights[j * N + i]);
    const verge = (1 - smooth(1.6, 7, pathDistance(x, z))) * 0.22;
    const flowerBelt = detailedGrass ? smooth(0.36, 0.69, noise(x * 0.092 + 5.2, z * 0.076 - 3.5)) * 0.092 : 0;
    kinds.set([Math.round((1 - road) * 255), Math.round(smooth(0.47, 0.70, fbm(x * 0.19 + 40, z * 0.19 + 11, 3) + verge + flowerBelt) * 255),
      Math.round(clamp01((noise(x * 0.08 - 7, z * 0.08 + 23) - 0.15) / 0.72) * 255), 255], (j * N + i) * 4);
  }
  const heightAt = (x, z) => {
    const fx = Math.min(N - 1.001, Math.max(0, (x + half) / cell)), fz = Math.min(N - 1.001, Math.max(0, (z + half) / cell));
    const i = Math.floor(fx), j = Math.floor(fz), u = fx - i, v = fz - j, k = j * N + i;
    return heights[k] * (1 - u) * (1 - v) + heights[k + 1] * u * (1 - v) + heights[k + N] * (1 - u) * v + heights[k + N + 1] * u * v;
  };
  const heightTexture = keep(new THREE.DataTexture(Uint16Array.from(heights, THREE.DataUtils.toHalfFloat), N, N, THREE.RedFormat, THREE.HalfFloatType));
  const kindTexture = keep(new THREE.DataTexture(kinds, N, N, THREE.RGBAFormat));
  for (const texture of [heightTexture, kindTexture]) { texture.magFilter = texture.minFilter = THREE.LinearFilter; texture.needsUpdate = true; }

  // ---- 世界状态：R 焦痕、G 压倒、B 正在燃烧 ----
  const W = 128, stateCell = size / W;
  const scorch = new Float32Array(W * W), press = new Float32Array(W * W), fire = new Float32Array(W * W);
  const energy = new Float32Array(W * W), heal = new Float32Array(W * W), stateBytes = new Uint8Array(W * W * 4);
  const stateTexture = keep(new THREE.DataTexture(stateBytes, W, W, THREE.RGBAFormat));
  stateTexture.magFilter = stateTexture.minFilter = THREE.LinearFilter;
  stateTexture.needsUpdate = true;
  const active = new Set();
  let stateDirty = false;
  const cellIndex = (x, z) => {
    const i = Math.floor((x + half) / stateCell), j = Math.floor((z + half) / stateCell);
    return i < 0 || j < 0 || i >= W || j >= W ? -1 : j * W + i;
  };
  const cellCenter = k => ({ x: -half + (k % W + 0.5) * stateCell, z: -half + (Math.floor(k / W) + 0.5) * stateCell });
  const grassy = k => { const p = cellCenter(k); return roadAt(p.x, p.z) < 0.5; };
  const eachCell = (x, z, radius, visit) => {
    const reach = Math.ceil(radius / stateCell);
    const ci = Math.floor((x + half) / stateCell), cj = Math.floor((z + half) / stateCell);
    for (let j = cj - reach; j <= cj + reach; j++) for (let i = ci - reach; i <= ci + reach; i++) {
      if (i < 0 || j < 0 || i >= W || j >= W) continue;
      const d = Math.hypot(-half + (i + 0.5) * stateCell - x, -half + (j + 0.5) * stateCell - z);
      if (d <= radius + stateCell * 0.5) visit(j * W + i, 1 - d / (radius + stateCell));
    }
  };

  // ---- 共享 uniform ----
  const wind = new THREE.Vector4(0.86, 0.5, 0.46, 1.5);
  const uniforms = {
    uTime: { value: 0 }, uFocus: { value: new THREE.Vector3() }, uPatch: { value: patch }, uSize: { value: size },
    uGrid: { value: new THREE.Vector2((N - 1) / N, 0.5 / N) }, uWind: { value: wind },
    uPush: { value: Array.from({ length: 4 }, () => new THREE.Vector4(0, 0, 1, 0)) }, uShock: { value: new THREE.Vector4(0, 0, 0, 0) },
    uBlade: { value: new THREE.Vector2(bladeHeight, bladeWidth) },
    tHeight: { value: heightTexture }, tKind: { value: kindTexture }, tState: { value: stateTexture },
    uGrassBase: { value: new THREE.Color(options.grassBase ?? '#206c2a') }, uGrassTip: { value: new THREE.Color(options.grassTip ?? '#7bf21f') },
    uDryTip: { value: new THREE.Color(options.dryTip ?? '#badd56') },
  };

  // ---- 地形 ----
  const groundColor = new THREE.Color(options.ground ?? '#4b9732'), pathColor = new THREE.Color(options.path ?? '#e39960');
  const positions = new Float32Array(N * N * 3), colors = new Float32Array(N * N * 3), indices = new Uint32Array((N - 1) * (N - 1) * 6);
  const tone = new THREE.Color();
  for (let j = 0, p = 0; j < N; j++) for (let i = 0; i < N; i++, p += 3) {
    const x = -half + i * cell, z = -half + j * cell;
    positions.set([x, heights[j * N + i], z], p);
    tone.copy(groundColor).multiplyScalar(0.67 + 0.67 * fbm(x * 0.16, z * 0.16, 3));
    if (detailedGrass) tone.multiplyScalar(0.77 + 0.26 * smooth(0.28, 0.81, noise(x * 0.25, z * 0.25)));
    colors.set([tone.r, tone.g, tone.b], p);
  }
  for (let j = 0, p = 0; j < N - 1; j++) for (let i = 0; i < N - 1; i++, p += 6) {
    const a = j * N + i;
    indices.set([a, a + N, a + 1, a + 1, a + N, a + N + 1], p);
  }
  const terrainGeometry = keep(new THREE.BufferGeometry());
  terrainGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  terrainGeometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  terrainGeometry.setIndex(new THREE.BufferAttribute(indices, 1));
  terrainGeometry.computeVertexNormals();
  const terrainMaterial = keep(new THREE.MeshLambertMaterial({ vertexColors: true }));
  const soil = keep(groundGrain(seeded(seed + 41)));
  terrainMaterial.customProgramCacheKey = () => 'ruojing-meadow-terrain';
  terrainMaterial.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, uniforms);
    shader.uniforms.tSoil = { value: soil };
    shader.uniforms.uPathColor = { value: pathColor };
    shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vMeadowXz;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvMeadowXz = position.xz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec2 vMeadowXz;
uniform sampler2D tSoil;
uniform vec3 uPathColor;
${SURFACE_GLSL}`)
      .replace('#include <color_fragment>', `#include <color_fragment>
 float road = 1.0 - texture2D(tKind, mGridUv(vMeadowXz)).r;
 float edge = (mNoise(vMeadowXz * 4.0) - 0.5) * 0.18;
 float sand = texture2D(tSoil, vMeadowXz * 0.43).r;
 float wear = mNoise(vMeadowXz * 1.17 + 7.0);
 vec3 dirt = uPathColor * mix(0.80, 1.14, wear) * mix(0.65, 1.11, sand);
 float turf = mix(0.76, 1.23, mNoise(vMeadowXz * 0.29 + 11.0)) * mix(0.69, 1.11, sand);
 diffuseColor.rgb = mix(diffuseColor.rgb * turf, dirt, smoothstep(0.26, 0.86, road + edge));
vec4 mState = texture2D(tState, vMeadowXz / uSize + 0.5);
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.06, 0.05, 0.042), mState.r * 0.9);`)
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
 totalEmissiveRadiance += vec3(0.80, 0.085, 0.017) * mState.b * 0.24;
 totalEmissiveRadiance += vec3(0.018, 0.12, 0.057) * mState.a;`);
  };
  const terrain = new THREE.Mesh(terrainGeometry, terrainMaterial);
  terrain.receiveShadow = true;
  root.add(terrain);

  // ---- 草与花 ----
  const bladeGeometry = keep(new THREE.BufferGeometry());
  const bladePositions = [], bladeTraits = [], bladeIndices = [];
  const farBladePositions = [-0.31, 0, 0, 0.31, 0, 0, -0.48, 0.44, 0, 0.40, 0.44, 0, 0.17, 1, 0];
  for (const traits of [[0.1, 0, 0, 1], [2.32, 0.075, -0.04, 0.73], [4.6, -0.07, 0.075, 0.88]]) {
    const n = bladePositions.length / 3;
    if (detailedGrass) {
      bladePositions.push(-0.36, 0, 0, 0.32, 0, 0, -0.46, 0.35, 0, 0.39, 0.35, 0, -0.18, 0.71, 0, 0.32, 0.71, 0, 0.27, 1, 0);
      bladeIndices.push(n, n + 1, n + 2, n + 2, n + 1, n + 3, n + 2, n + 3, n + 4, n + 4, n + 3, n + 5, n + 4, n + 5, n + 6);
    } else {
      bladePositions.push(...farBladePositions);
      bladeIndices.push(n, n + 1, n + 2, n + 2, n + 1, n + 3, n + 2, n + 3, n + 4);
    }
    for (let j = 0; j < (detailedGrass ? 7 : 5); j++) bladeTraits.push(...traits);
  }
  bladeGeometry.setAttribute('position', new THREE.Float32BufferAttribute(bladePositions, 3));
  bladeGeometry.setAttribute('aBlade', new THREE.Float32BufferAttribute(bladeTraits, 4));
  bladeGeometry.setIndex(bladeIndices);
  const farBladeGeometry = keep(new THREE.BufferGeometry());
  farBladeGeometry.setAttribute('position', new THREE.Float32BufferAttribute(farBladePositions, 3));
  farBladeGeometry.setAttribute('aBlade', new THREE.Float32BufferAttribute(bladeTraits.slice(0, 20), 4));
  farBladeGeometry.setIndex([0, 1, 2, 2, 1, 3, 2, 3, 4]);
  const grassMaterial = keep(meadowMaterial(uniforms, 'grass', detailedGrass));
  const closeBlades = Math.floor(blades * 0.36), farBlades = blades - closeBlades;
  const closeUniforms = { ...uniforms, uPatch: { value: patch * (detailedGrass ? 0.53 : 0.34) },
    uBlade: { value: new THREE.Vector2(bladeHeight * 1.04, bladeWidth) } };
  const closeGrassMaterial = keep(meadowMaterial(closeUniforms, 'grass', detailedGrass));
  const grass = instancedPatch(farBladeGeometry, farBlades, patch, seeded(seed + 3), grassMaterial);
  const closeGrass = instancedPatch(bladeGeometry, closeBlades, closeUniforms.uPatch.value, seeded(seed + 5), closeGrassMaterial);
  root.add(grass, closeGrass);
  const petal = [0, 0, 0], petalIndex = [];
  for (let i = 0; i < 6; i++) {
    const angle = i / 6 * TAU;
    for (const [turn, r, h] of [[-0.42, 0.33, 0.07], [-0.32, 0.87, 0.26], [-0.11, 1, 0.30], [0.16, 0.93, 0.27], [0.34, 0.48, 0.12]]) {
      petal.push(Math.cos(angle + turn) * r, h, Math.sin(angle + turn) * r);
    }
    const first = i * 5 + 1;
    for (let k = 0; k < 4; k++) petalIndex.push(0, first + k + 1, first + k);
  }
  if (detailedGrass) {
    const stem = petal.length / 3;
    petal.push(-0.078, -2.45, 0, 0.075, -2.45, 0, -0.020, 0, 0, 0.087, 0, 0);
    petalIndex.push(stem, stem + 1, stem + 2, stem + 2, stem + 1, stem + 3);
  }
  const flowerGeometry = keep(new THREE.BufferGeometry());
  flowerGeometry.setAttribute('position', new THREE.Float32BufferAttribute(petal, 3));
  flowerGeometry.setIndex(petalIndex);
  const flowerMaterial = keep(meadowMaterial(uniforms, 'flower', detailedGrass));
  const flowerMesh = instancedPatch(flowerGeometry, flowers, patch, seeded(seed + 11), flowerMaterial);
  root.add(flowerMesh);

  // ---- 树、松与石块 ----
  const obstacles = [], treeList = [], dummy = new THREE.Object3D();
  const sway = (material, key) => {
    material.customProgramCacheKey = () => 'ruojing-meadow-' + key;
    material.onBeforeCompile = shader => {
      shader.uniforms.uTime = uniforms.uTime; shader.uniforms.uWind = uniforms.uWind;
      shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>\nuniform float uTime; uniform vec4 uWind;')
        .replace('#include <begin_vertex>', `#include <begin_vertex>
transformed.xz += uWind.xy * sin(uTime * 1.25 + instanceMatrix[3].x * 0.31 + instanceMatrix[3].z * 0.27 + position.y * 1.7) * 0.07 * uWind.z;`);
      // Light passing through the thinner leaves lifts the shaded side of the crown.
      shader.fragmentShader = shader.fragmentShader
        .replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
 #ifdef DOUBLE_SIDED
   normal *= faceDirection;
   nonPerturbedNormal = normal;
 #endif`)
        .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
 totalEmissiveRadiance += diffuseColor.rgb * vec3(0.29, 0.23, 0.17) + diffuseColor.g * vec3(0.018, 0.040, 0.16);`);
    };
    return material;
  };
  const place = (count, inner, outer, spacing, landmarks) => {
    const spots = [];
    for (const [x, z] of landmarks.slice(0, count)) {
      spots.push({ x, z, y: heightAt(x, z) });
      obstacles.push({ x, z, radius: 0.75 });
    }
    for (let tries = 0; spots.length < count && tries < count * 60; tries++) {
      const angle = random() * TAU, r = inner + (outer - inner) * Math.sqrt(random()), x = Math.cos(angle) * r, z = Math.sin(angle) * r;
      if (pathDistance(x, z) < 4.5 || clearingAt?.(x, z) > 0.18 || obstacles.some(o => Math.hypot(o.x - x, o.z - z) < spacing)) continue;
      spots.push({ x, z, y: heightAt(x, z) });
      obstacles.push({ x, z, radius: 0.55 });
    }
    return spots;
  };
  const leafShades = ['#6cb746', '#a3c549', '#c7d455', '#71b55a', '#a8c65b'].map(c => new THREE.Color(c));
  const landmarkShades = treeLandmarkTints.map(c => new THREE.Color(c));
  const blobGeometry = keep(new THREE.IcosahedronGeometry(1, 2));
  {
    const at = blobGeometry.getAttribute('position'), tint = new Float32Array(at.count * 3), v = new THREE.Vector3();
    for (let i = 0; i < at.count; i++) {
      v.fromBufferAttribute(at, i);
      const lump = 0.82 + 0.36 * noise(v.x * 2.3 + 5, v.y * 2.3 + v.z * 1.9);
      at.setXYZ(i, v.x * lump, v.y * lump * 0.86, v.z * lump);
      tint.fill(0.58 + 0.5 * clamp01(v.y * 0.5 + 0.5), i * 3, i * 3 + 3);
    }
    blobGeometry.setAttribute('color', new THREE.BufferAttribute(tint, 3));
    blobGeometry.computeVertexNormals();
  }
  const trunkGeometry = keep(new THREE.CylinderGeometry(0.2, 0.36, 1, 7).translate(0, 0.5, 0));
  const roundSpots = place(trees, 15, size * 0.44, 6, treeLandmarks);
  const pineSpots = place(pines, 18, size * 0.45, 4.6, pineLandmarks);
  const trunkMaterial = keep(new THREE.MeshLambertMaterial({ color: '#6b4a34' }));
  const leafMaterial = keep(sway(new THREE.MeshLambertMaterial({ vertexColors: true }), 'canopy'));
  const foliage = keep(sway(new THREE.MeshLambertMaterial({ side: THREE.DoubleSide, vertexColors: true,
    map: keep(foliageTexture(seeded(seed + 26))), alphaTest: 0.29, alphaToCoverage: true }), 'leaves'));
  const pineMaterial = keep(sway(new THREE.MeshLambertMaterial({ side: THREE.DoubleSide, vertexColors: true,
    map: keep(foliageTexture(seeded(seed + 32), true)), alphaTest: 0.24, alphaToCoverage: true }), 'pine'));
  const trunks = new THREE.InstancedMesh(trunkGeometry, trunkMaterial, roundSpots.length + pineSpots.length);
  const canopy = new THREE.InstancedMesh(blobGeometry, leafMaterial, roundSpots.length * 5);
  const leavesPerTree = 5, detailedTrees = 12;
  const leaves = new THREE.InstancedMesh(keep(leafCrown(random)), foliage, detailedTrees * leavesPerTree);
  leaves.count = 0; leaves.frustumCulled = false; leaves.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  const leafColor = new THREE.Color(), detailed = [];
  const branches = new THREE.InstancedMesh(trunkGeometry, trunkMaterial, roundSpots.length * 4);
  const pineTiers = new THREE.InstancedMesh(keep(firBoughs(random)), pineMaterial, pineSpots.length * 3);
  const branchUp = new THREE.Vector3(0, 1, 0), branchDirection = new THREE.Vector3();
  const setInstance = (mesh, index, x, y, z, sx, sy, sz, yaw = 0, color) => {
    dummy.position.set(x, y, z); dummy.scale.set(sx, sy, sz); dummy.rotation.set(0, yaw, 0); dummy.updateMatrix();
    mesh.setMatrixAt(index, dummy.matrix);
    if (color) mesh.setColorAt(index, color);
  };
  roundSpots.forEach((spot, t) => {
    const height = 3.6 + random() * 2.6, spread = 2.1 + random() * 1.3;
    const shade = landmarkShades[t] ?? leafShades[Math.floor(random() * leafShades.length)];
    setInstance(trunks, t, spot.x, spot.y - 0.3, spot.z, 1 + random() * 0.5, height + 0.6, 1 + random() * 0.5, random() * TAU);
    const parts = [], sprays = [];
    for (let b = 0; b < leavesPerTree; b++) {
      const angle = random() * TAU, off = b ? spread * (0.35 + random() * 0.4) : 0, scale = spread * (b ? 0.55 + random() * 0.3 : 0.95);
      const color = shade.clone().offsetHSL((random() - 0.5) * 0.03, 0, (random() - 0.5) * 0.08);
      const x = spot.x + Math.cos(angle) * off, z = spot.z + Math.sin(angle) * off;
      const y = spot.y + height + (b ? (random() - 0.55) * spread * 0.9 : spread * 0.4), yaw = random() * TAU;
      const index = t * leavesPerTree + b, coreColor = color.clone().multiplyScalar(0.76);
      setInstance(canopy, index, x, y, z, scale * 0.73, scale * 0.67, scale * 0.73, yaw, coreColor);
      dummy.position.set(x, y, z); dummy.scale.set(scale, scale * 0.98, scale); dummy.updateMatrix();
      sprays.push({ matrix: dummy.matrix.clone(), color });
      parts.push({ mesh: canopy, index, color: coreColor });
      if (b) {
        dummy.position.set(spot.x, spot.y + height * 0.48, spot.z);
        branchDirection.set(x, y, z).sub(dummy.position);
        dummy.scale.set(0.47, branchDirection.length(), 0.47);
        dummy.quaternion.setFromUnitVectors(branchUp, branchDirection.normalize());
        dummy.updateMatrix();
        branches.setMatrixAt(t * 4 + b - 1, dummy.matrix);
      }
    }
    const tree = { x: spot.x, z: spot.z, burnt: 0, target: 0, parts, sprays };
    treeList.push(tree); detailed.push(tree);
  });
  pineSpots.forEach((spot, t) => {
    const height = 6 + random() * 4, girth = 1.7 + random() * 0.8, color = new THREE.Color('#468646').offsetHSL((random() - 0.5) * 0.04, 0, (random() - 0.5) * 0.06);
    setInstance(trunks, roundSpots.length + t, spot.x, spot.y - 0.3, spot.z, 0.8, height * 0.45, 0.8);
    const parts = [];
    for (let k = 0; k < 3; k++) {
      setInstance(pineTiers, t * 3 + k, spot.x, spot.y + height * (0.2 + k * 0.24), spot.z, girth * (1 - k * 0.26), height * 0.46, girth * (1 - k * 0.26), random() * TAU, color);
      parts.push({ mesh: pineTiers, index: t * 3 + k, color });
    }
    treeList.push({ x: spot.x, z: spot.z, burnt: 0, target: 0, parts });
  });
  const rockGeometry = keep(new THREE.DodecahedronGeometry(1, 0));
  const rockMaterial = keep(new THREE.MeshLambertMaterial({ color: '#8d9198', flatShading: true }));
  const rockMesh = new THREE.InstancedMesh(rockGeometry, rockMaterial, rocks);
  rockMesh.count = 0;
  for (let i = 0, attempts = 0; i < rocks && attempts < rocks * 4; attempts++) {
    const angle = random() * TAU, r = 9 + random() * size * 0.4, x = Math.cos(angle) * r, z = Math.sin(angle) * r, s = 0.35 + random() * random() * 1.5;
    if (clearingAt?.(x, z) > 0.40) continue;
    setInstance(rockMesh, i, x, heightAt(x, z) + s * 0.2, z, s * (0.9 + random() * 0.6), s * (0.55 + random() * 0.4), s, random() * TAU);
    if (s > 0.6) obstacles.push({ x, z, radius: s * 0.9 });
    rockMesh.count = ++i;
  }
  for (const mesh of [trunks, branches, canopy, leaves, pineTiers, rockMesh]) {
    mesh.castShadow = mesh !== leaves; mesh.receiveShadow = true;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    if (mesh !== leaves) mesh.computeBoundingSphere();
    root.add(mesh);
  }
  const charcoal = new THREE.Color('#2a2420');
  let leavesDirty = true, leafTileX, leafTileZ;
  function updateLeafDetail(focus) {
    const tileX = Math.floor(focus.x / 5), tileZ = Math.floor(focus.z / 5);
    if (!leavesDirty && leafTileX === tileX && leafTileZ === tileZ) return;
    leafTileX = tileX; leafTileZ = tileZ; leavesDirty = false;
    const nearby = detailed.map(tree => ({ tree, distance: Math.hypot(tree.x - focus.x, tree.z - focus.z) }))
      .filter(entry => entry.distance < 34).sort((a, b) => a.distance - b.distance).slice(0, detailedTrees);
    let at = 0;
    for (const { tree } of nearby) {
      for (const spray of tree.sprays) {
        leaves.setMatrixAt(at, spray.matrix);
        leaves.setColorAt(at++, leafColor.copy(spray.color).lerp(charcoal, tree.burnt));
      }
    }
    leaves.count = at;
    leaves.instanceMatrix.needsUpdate = true;
    if (leaves.instanceColor) leaves.instanceColor.needsUpdate = true;
  }
  const paintTree = tree => {
    if (tree.sprays) leavesDirty = true;
    for (const part of tree.parts) {
      part.mesh.setColorAt(part.index, tone.copy(part.color).lerp(charcoal, tree.burnt));
      part.mesh.instanceColor.needsUpdate = true;
    }
  };

  // ---- 远山、天空、雾与光 ----
  const haze = new THREE.Color(options.haze ?? '#a5bfe3'), zenith = new THREE.Color(options.zenith ?? '#739de0');
  const peakMaterial = keep(new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, toneMapped: false }));
  for (const [radius, rise, offset, snow] of [[size * 1.24, 77, 14, true], [size * 0.72, 33, 71, false]]) {
    root.add(new THREE.Mesh(keep(ridgeline(radius, rise, offset + seed, fbm, snow)), peakMaterial));
  }
  const sunDirection = new THREE.Vector3(...(options.sunDirection ?? [-0.72, 0.59, 0.37])).normalize();
  const skyMaterial = keep(new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false, toneMapped: false,
    uniforms: { uTime: uniforms.uTime, uZenith: { value: zenith }, uHorizon: { value: haze }, uSunDir: { value: sunDirection },
      uSunColor: { value: new THREE.Color('#fff2d0') }, uCloudLight: { value: new THREE.Color('#fff4e0') },
      uCloudShade: { value: new THREE.Color('#bdb4ce') } },
    vertexShader: 'varying vec3 vDir; void main() { vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: /* glsl */`
varying vec3 vDir; uniform float uTime; uniform vec3 uZenith; uniform vec3 uHorizon; uniform vec3 uSunDir; uniform vec3 uSunColor;
uniform vec3 uCloudLight; uniform vec3 uCloudShade;
float sHash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 45758.5453); }
float sNoise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(sHash(i), sHash(i + vec2(1.0, 0.0)), f.x), mix(sHash(i + vec2(0.0, 1.0)), sHash(i + vec2(1.0, 1.0)), f.x), f.y); }
float sFbm(vec2 p) { float s = 0.0, a = 0.5; for (int i = 0; i < 5; i++) { s += sNoise(p) * a; p = p * 2.02 + 13.7; a *= 0.5; } return s; }
void main() {
  vec3 d = normalize(vDir);
  vec3 color = mix(uHorizon, uZenith, 1.0 - exp(-max(0.0, d.y) * 2.8));
  float sun = max(dot(d, uSunDir), 0.0);
  color += uSunColor * (pow(sun, 420.0) * 4.0 + pow(sun, 10.0) * 0.2);
  if (d.y > 0.01) {
    vec2 uv = d.xz / (d.y + 0.15) * 1.9 + vec2(9.0, 1.4) + vec2(uTime * 0.006, uTime * 0.0025);
    float body = sFbm(uv);
    float cover = smoothstep(0.43, 0.54, body);
    float edge = sFbm(uv + uSunDir.xz * 0.31) - body;
    float lit = smoothstep(-0.13, 0.13, edge + (0.55 - body) * 0.88);
    vec3 cloud = mix(uCloudShade, uCloudLight, lit);
    color = mix(color, cloud, cover * smoothstep(0.005, 0.13, d.y));
  }
  gl_FragColor = vec4(color, 1.0);
  #include <colorspace_fragment>
}` }));
  const sky = new THREE.Mesh(keep(new THREE.SphereGeometry(700, 32, 16)), skyMaterial);
  sky.frustumCulled = false;
  sky.renderOrder = -10;
  root.add(sky);
  const previousFog = scene.fog;
  scene.fog = new THREE.FogExp2(haze, options.fogDensity ?? 0.0057);
  const hemisphere = new THREE.HemisphereLight('#9cc9ff', '#79a9c1', 1.11);
  const sun = new THREE.DirectionalLight('#fff1d4', 3.95);
  sun.castShadow = true;
  sun.shadow.mapSize.set(shadowMapSize, shadowMapSize);
  if (detailedGrass) sun.shadow.radius = Math.max(1.5, shadowMapSize / 900);
  Object.assign(sun.shadow.camera, { left: -shadowExtent, right: shadowExtent, top: shadowExtent, bottom: -shadowExtent, near: 1, far: 170 });
  sun.shadow.bias = -0.0004;
  sun.shadow.normalBias = 0.05;
  sun.shadow.autoUpdate = false;
  sun.shadow.needsUpdate = true;
  root.add(hemisphere, sun, sun.target);
  const lightRight = new THREE.Vector3().crossVectors(new THREE.Vector3(0, 1, 0), sunDirection).normalize();
  const lightUp = new THREE.Vector3().crossVectors(sunDirection, lightRight);
  const shadowCenter = new THREE.Vector3();
  const shadowInterval = 1 / 30;
  let shadowElapsed = shadowInterval, shadowsEnabled = false, shadowResolution = shadowMapSize;
  const followSun = focus => {
    // 阴影相机按一个阴影纹素的步长移动，角色走动时阴影边缘不闪烁。
    const texel = shadowExtent * 2 / shadowResolution;
    shadowCenter.copy(lightRight).multiplyScalar(Math.round(focus.dot(lightRight) / texel) * texel)
      .addScaledVector(lightUp, Math.round(focus.dot(lightUp) / texel) * texel).addScaledVector(sunDirection, focus.dot(sunDirection));
    sun.target.position.copy(shadowCenter);
    sun.position.copy(shadowCenter).addScaledVector(sunDirection, 80);
  };

  // ---- 状态接口 ----
  const ignite = (k, power) => {
    if (k < 0 || fire[k] > 0 || scorch[k] > 0.35 || !grassy(k)) return false;
    fire[k] = 1; energy[k] = power; heal[k] = 0; active.add(k);
    const p = cellCenter(k);
    for (const tree of treeList) if (Math.hypot(tree.x - p.x, tree.z - p.z) < 2.6) tree.target = 1;
    return true;
  };
  const meadow = {
    root, size, sun, hemisphere, sky, wind, obstacles, pushers: [], sunDirection,
    heightAt,
    surfaceAt(x, z) {
      const k = cellIndex(x, z);
      return k >= 0 && scorch[k] > 0.5 ? 'ash' : roadAt(x, z) > 0.5 ? 'dirt' : 'grass';
    },
    burn(x, z, radius = 2.5, power = 1) {
      let lit = 0;
      eachCell(x, z, radius, k => { if (ignite(k, power)) lit++; });
      return lit;
    },
    regrow(x, z, radius = 5) {
      let healed = 0;
      eachCell(x, z, radius, (k, falloff) => {
        if (!grassy(k)) return;
        const damaged = scorch[k] > 0 || fire[k] > 0;
        if (scorch[k] > 0.02 || fire[k] > 0) healed++;
        fire[k] = 0;
        heal[k] = Math.max(heal[k], damaged ? 1 : 0.32 + 0.68 * falloff);
        active.add(k);
      });
      for (const tree of treeList) if (Math.hypot(tree.x - x, tree.z - z) < radius + 1.5) tree.target = 0;
      return healed;
    },
    press(x, z, radius = 3, amount = 1) {
      eachCell(x, z, radius, (k, falloff) => { press[k] = Math.max(press[k], amount * smooth(0, 0.6, falloff)); active.add(k); });
    },
    shock(x, z, strength = 1) { uniforms.uShock.value.set(x, z, 0.5, strength); },
    burningCells() { const cells = []; for (const k of active) if (fire[k] > 0) cells.push(cellCenter(k)); return cells; },
    stats() {
      let burning = 0, scorched = 0, flattened = 0;
      for (const k of active) {
        if (fire[k] > 0) burning++;
        if (press[k] > 0.22) flattened++;
      }
      for (let k = 0; k < scorch.length; k++) if (scorch[k] > 0.5) scorched++;
      return { burning, scorched, flattened };
    },
    reset() {
      scorch.fill(0); press.fill(0); fire.fill(0); energy.fill(0); heal.fill(0); stateBytes.fill(0); active.clear();
      stateTexture.needsUpdate = true;
      uniforms.uShock.value.set(0, 0, 0, 0);
      for (const tree of treeList) { tree.burnt = tree.target = 0; paintTree(tree); }
    },
    setDensity(amount) {
      const value = clamp01(amount);
      grass.geometry.instanceCount = Math.floor(farBlades * value);
      closeGrass.geometry.instanceCount = Math.floor(closeBlades * value);
      flowerMesh.geometry.instanceCount = Math.floor(flowers * Math.sqrt(value));
      const width = bladeWidth / Math.sqrt(Math.max(0.3, value));
      uniforms.uBlade.value.y = width * 1.3;
      closeUniforms.uBlade.value.y = width;
    },
    setShadowMapSize(resolution) {
      if (resolution === (sun.castShadow ? shadowResolution : 0)) return;
      sun.castShadow = resolution > 0;
      sun.shadow.map?.dispose();
      sun.shadow.map = null;
      if (resolution > 0) {
        shadowResolution = resolution;
        sun.shadow.mapSize.set(resolution, resolution);
        sun.shadow.radius = Math.max(1.5, resolution / 900);
        sun.shadow.needsUpdate = true;
      }
      shadowsEnabled = false;
    },
    update(dt, camera, focus) {
      uniforms.uTime.value += dt;
      const center = focus ?? camera.position;
      uniforms.uFocus.value.copy(center);
      sky.position.copy(camera.position);
      shadowElapsed += dt;
      if (sun.castShadow && (!shadowsEnabled || shadowElapsed >= shadowInterval)) {
        followSun(center);
        sun.shadow.needsUpdate = true;
        shadowElapsed = 0;
      }
      shadowsEnabled = sun.castShadow;
      meadow.pushers.slice(0, 4).forEach((p, i) => uniforms.uPush.value[i].set(p.x, p.z, p.radius ?? 1.1, p.strength ?? 0.9));
      for (let i = meadow.pushers.length; i < 4; i++) uniforms.uPush.value[i].w = 0;
      const shock = uniforms.uShock.value;
      if (shock.w > 0) { shock.z += dt * 24; shock.w = Math.max(0, shock.w - dt * 1.15); }
      for (const k of active) {
        if (fire[k] > 0) {
          fire[k] = Math.max(0, fire[k] - dt / 2.4);
          scorch[k] = Math.max(scorch[k], 1 - fire[k] * 0.75);
          if (energy[k] > 0.24 && fire[k] < 0.85) {
            // 顺风一侧更容易被点着；能量逐代衰减，火不会烧完整片草地。
            const i = k % W, j = Math.floor(k / W);
            for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
              const ni = i + di, nj = j + dj;
              if (ni < 0 || nj < 0 || ni >= W || nj >= W) continue;
              const downwind = 0.65 + 0.7 * Math.max(0, di * wind.x + dj * wind.y);
              if (random() < dt * 1.5 * energy[k] * downwind) ignite(nj * W + ni, energy[k] * (0.7 + random() * 0.22));
            }
          }
          stateDirty = true;
        }
        if (heal[k] > 0) {
          scorch[k] = Math.max(0, scorch[k] - dt / 1.6);
          heal[k] = Math.max(0, heal[k] - dt / 1.6);
          stateDirty = true;
        }
        if (press[k] > 0) { press[k] = Math.max(0, press[k] - dt / 7); stateDirty = true; }
        stateBytes[k * 4] = scorch[k] * 255;
        stateBytes[k * 4 + 1] = press[k] * 255;
        stateBytes[k * 4 + 2] = fire[k] * 255;
        stateBytes[k * 4 + 3] = heal[k] * 255;
        if (fire[k] <= 0 && heal[k] <= 0 && press[k] <= 0) active.delete(k);
      }
      if (stateDirty) { stateTexture.needsUpdate = true; stateDirty = false; }
      for (const tree of treeList) {
        if (tree.burnt === tree.target) continue;
        tree.burnt = tree.target > tree.burnt ? Math.min(tree.target, tree.burnt + dt / 2.5) : Math.max(tree.target, tree.burnt - dt / 2);
        paintTree(tree);
      }
      updateLeafDetail(center);
    },
    dispose() {
      scene.remove(root);
      scene.fog = previousFog;
      for (const item of owned) item.dispose();
    },
  };
  followSun(new THREE.Vector3());
  return meadow;
}
