// 若境 · 法术与爆炸特效模块（three.js r180，原创实现，可按题材改写）。
//
//   import { createSpellFx } from '../vendor/ruojing-spellfx.js';
//   const fx = createSpellFx(scene, { heightAt: meadow.heightAt });
//   每帧：fx.update(dt, camera, renderer.domElement.height);
//
// 一个粒子池同时画发光粒子与烟（预乘 Alpha，一次绘制），外加火球、爆炸、落雷、阵风和生长五种成品效果。
// 特效只负责画面，命中后的规则由回调交还给游戏：
//   fx.fireball({ from, velocity, power, hit: p => bool, onHit: (p, power) => {} })
//   fx.explosion(p, power)   fx.lightning(p)   fx.bloom(p, radius)
//   fx.gust({ from, direction, range, onStep: p => {} })
//   fx.charge(p, amount, color)   fx.flame(p, intensity)   蓄力与持续燃烧，按帧调用
//   fx.emit({...})               自定义粒子，字段见 emit
//   fx.trauma                    0..1 的震动量，自行衰减；相机抖动取它的平方
//   fx.sigil(p, amount, color)   脚下的施法法阵，每帧调用，amount 为 0 时淡出
//   fx.setHdr(k)                 场景先渲染到 HDR 再做泛光时设为 1，发光部分会超过白色并被泛光捕捉；直接出图时保持 0
import * as THREE from './three/three.module.js';

const STRIDE = 22;   // 位置3 速度3 寿命2 起色3 终色3 大小2 发光 重力 阻力 不透明度 形状 旋转
const SHAPES = { soft: 0, flame: 1, smoke: 2, spark: 3, leaf: 4 };
const rand = (a = 1, b) => b === undefined ? Math.random() * a : a + Math.random() * (b - a);

export function createSpellFx(scene, options = {}) {
  const { heightAt = () => 0, maxParticles = 3200 } = options;
  const hdr = { value: options.hdr ?? 0 };   // 所有发光材质共用，见 setHdr
  const root = new THREE.Group();
  root.name = 'ruojing-spellfx';
  scene.add(root);
  const owned = [];
  const keep = item => { owned.push(item); return item; };

  // ---- 粒子池 ----
  const data = new Float32Array(maxParticles * STRIDE);
  let alive = 0;
  const geometry = keep(new THREE.BufferGeometry());
  const aPosition = new THREE.BufferAttribute(new Float32Array(maxParticles * 3), 3).setUsage(THREE.DynamicDrawUsage);
  const aColor = new THREE.BufferAttribute(new Float32Array(maxParticles * 4), 4).setUsage(THREE.DynamicDrawUsage);
  const aShape = new THREE.BufferAttribute(new Float32Array(maxParticles * 4), 4).setUsage(THREE.DynamicDrawUsage);
  geometry.setAttribute('position', aPosition).setAttribute('aColor', aColor).setAttribute('aShape', aShape);
  const material = keep(new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, toneMapped: false,
    blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, uniforms: { uScale: { value: 600 }, uHdr: hdr },
    vertexShader: /* glsl */`
attribute vec4 aColor; attribute vec4 aShape; uniform float uScale;
varying vec4 vColor; varying vec2 vAxis; varying float vGlow; varying float vStyle;
void main() {
  vColor = aColor; vGlow = aShape.y; vStyle = aShape.z;
  vAxis = vec2(cos(aShape.w), sin(aShape.w));
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = max(1.0, aShape.x * uScale / max(0.2, -mv.z));
}`,
    fragmentShader: /* glsl */`
varying vec4 vColor; varying vec2 vAxis; varying float vGlow; varying float vStyle;
uniform float uHdr;
void main() {
  vec2 p = vec2(gl_PointCoord.x * 2.0 - 1.0, 1.0 - gl_PointCoord.y * 2.0);
  vec2 turn = vec2(dot(p, vAxis), dot(p, vec2(-vAxis.y, vAxis.x)));
  vec3 tint = vColor.rgb;
  float falloff = 1.0 - smoothstep(0.08, 1.0, length(p));
  if (vStyle == 1.0) {
    p.x += sin(p.y * 6.7 + vAxis.x * 2.5) * (0.08 + p.y * 0.09);
    p.x /= mix(0.85, 0.22, smoothstep(-0.6, 0.86, p.y));
    float d = length(vec2(p.x, p.y + 0.10));
    falloff = 1.0 - smoothstep(0.42, 1.0, d);
    float core = (1.0 - smoothstep(0.04, 0.75, d)) * (1.0 - smoothstep(-0.28, 0.80, p.y));
    tint = mix(tint, vec3(1.0, 0.53, 0.095), core * 0.75);
  } else if (vStyle == 2.0) {
    float lobes = sin(turn.x * 7.4 + turn.y * 4.0) * sin(turn.y * 7.2 - turn.x * 1.2);
    falloff = (1.0 - smoothstep(0.16, 0.94, length(p) + lobes * 0.14)) * (0.79 + lobes * 0.21);
  } else if (vStyle == 3.0) {
    falloff = 1.0 - smoothstep(0.07, 0.94, length(turn * vec2(1.05, 3.2)));
  } else if (vStyle == 4.0) {
    falloff = 1.0 - smoothstep(0.66, 0.99, abs(turn.x) + abs(turn.y - turn.x * 0.24) * 2.1);
    tint *= mix(0.69, 1.16, smoothstep(-0.35, 0.35, turn.y));
  }
  float alpha = vColor.a * falloff;
  // 发光粒子的亮核在 HDR 下超过 1，交给泛光；烟（glow 0）保持原色。
  tint *= 1.0 + uHdr * vGlow * (0.6 + 1.8 * falloff * falloff);
  gl_FragColor = vec4(tint, alpha * (1.0 - vGlow * 0.32));
  #include <colorspace_fragment>
  gl_FragColor.rgb *= alpha;
}` }));
  const points = new THREE.Points(geometry, material);
  points.frustumCulled = false;
  points.renderOrder = 5;
  root.add(points);

  const c0 = new THREE.Color(), c1 = new THREE.Color(), v = new THREE.Vector3(), w = new THREE.Vector3();
  // emit：position 起点；count 数量；velocity 基础速度；speed 随机速度（标量或 [最小, 最大]）；up 向上偏置；
  // radius 起点散布半径；color/colorEnd 起止色；size/sizeEnd 起止大小（米）；life 寿命（标量或区间）；
  // glow 0..1 调整发光混合比例；style 为 soft、flame、smoke、spark 或 leaf。
  // gravity 向下加速度；drag 阻力；alpha 不透明度。
  function emit(spec) {
    const { position, count = 1, velocity, speed = 1, up = 0, radius = 0, color = '#ffffff', colorEnd, size = 0.3, sizeEnd,
      life = 1, glow = 1, gravity = 0, drag = 0, alpha = 1, style = 'soft' } = spec;
    c0.set(color); c1.set(colorEnd ?? color);
    const pick = range => Array.isArray(range) ? rand(range[0], range[1]) : range;
    const px = position.x, py = position.y, pz = position.z, vx = velocity?.x ?? 0, vy = velocity?.y ?? 0, vz = velocity?.z ?? 0;
    for (let n = 0; n < count && alive < maxParticles; n++) {
      // 球面均匀方向。
      const cos = rand(-1, 1), sin = Math.sqrt(1 - cos * cos), turn = rand(Math.PI * 2);
      const dx = sin * Math.cos(turn), dy = cos, dz = sin * Math.sin(turn);
      const o = alive++ * STRIDE, s = pick(speed), duration = pick(life), start = pick(size), offset = radius * Math.sqrt(Math.random());
      data[o] = px + dx * offset; data[o + 1] = py + dy * offset * 0.5; data[o + 2] = pz + dz * offset;
      data[o + 3] = vx + dx * s; data[o + 4] = vy + dy * s + up; data[o + 5] = vz + dz * s;
      data[o + 6] = duration; data[o + 7] = duration;
      data[o + 8] = c0.r; data[o + 9] = c0.g; data[o + 10] = c0.b; data[o + 11] = c1.r; data[o + 12] = c1.g; data[o + 13] = c1.b;
      data[o + 14] = start; data[o + 15] = sizeEnd === undefined ? start : pick(sizeEnd);
      data[o + 16] = glow; data[o + 17] = gravity; data[o + 18] = drag; data[o + 19] = alpha;
      data[o + 20] = SHAPES[style] ?? SHAPES.soft;
      data[o + 21] = turn;
    }
  }

  // ---- 光源池：常驻场景、强度归零，避免着色器因灯数变化重新编译 ----
  const lights = Array.from({ length: 3 }, () => {
    const light = new THREE.PointLight('#ffffff', 0, 28, 2);
    root.add(light);
    return { light, life: 0, span: 1, peak: 0, held: false };
  });
  function flash(position, color, intensity, life = 0.4) {
    const slot = lights.reduce((soonest, item) => {
      if (item.held || (soonest && soonest.life <= item.life)) return soonest;
      return item;
    }, null);
    if (!slot) return null;
    slot.light.position.copy(position);
    slot.light.color.set(color);
    Object.assign(slot, { life, span: life, peak: intensity });
    return slot;
  }

  // ---- 冲击环 ----
  const ringGeometry = keep(new THREE.RingGeometry(0.70, 1, 64).rotateX(-Math.PI / 2));
  const rings = Array.from({ length: 4 }, () => {
    const geometry = keep(ringGeometry.clone());
    geometry.getAttribute('position').setUsage(THREE.DynamicDrawUsage);
    const mesh = new THREE.Mesh(geometry, keep(new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, toneMapped: false, side: THREE.DoubleSide,
      uniforms: { hue: { value: new THREE.Color() }, strength: { value: 0 }, boost: hdr },
      vertexShader: `
varying vec2 vRing;
void main() {
  vRing = position.xz;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`,
      fragmentShader: `
varying vec2 vRing;
uniform vec3 hue;
uniform float strength;
uniform float boost;
void main() {
  float radius = length(vRing);
  float ripple = 0.65 + 0.35 * sin(11.0 * atan(vRing.y, vRing.x) + radius * 29.0);
  float front = (radius - 0.948) * 43.0;
  float echo = (radius - 0.828) * 31.0;
  gl_FragColor = vec4(hue * (1.0 + boost * 1.4), strength * (exp(-front * front) + exp(-echo * echo) * ripple * 0.30));
  #include <colorspace_fragment>
}` })));
    mesh.visible = false;
    mesh.frustumCulled = false;
    root.add(mesh);
    return { mesh, life: 0, span: 1, reach: 1 };
  });
  function ring(position, color, reach, span = 0.55) {
    const slot = rings.find(item => item.life <= 0) ?? rings[0];
    slot.mesh.position.set(position.x, heightAt(position.x, position.z) + 0.32, position.z);
    slot.mesh.material.uniforms.hue.value.set(color);
    slot.mesh.visible = true;
    Object.assign(slot, { life: span, span, reach });
  }

  // ---- 火球 ----
  const orbGeometry = keep(new THREE.IcosahedronGeometry(1, 2));
  const orbMaterial = keep(new THREE.ShaderMaterial({
    toneMapped: false,
    uniforms: { outer: { value: new THREE.Color('#e83e15') }, inner: { value: new THREE.Color('#ffc264') }, boost: hdr },
    vertexShader: /* glsl */`
varying vec3 vCoord; varying vec3 vNormal; varying vec3 vView;
void main() {
  vCoord = position;
  vNormal = normalMatrix * normal;
  vec4 view = modelViewMatrix * vec4(position, 1.0);
  vView = -view.xyz;
  gl_Position = projectionMatrix * view;
}`,
    fragmentShader: /* glsl */`
varying vec3 vCoord; varying vec3 vNormal; varying vec3 vView;
uniform vec3 outer; uniform vec3 inner; uniform float boost;
void main() {
  float front = max(0.0, dot(normalize(vNormal), normalize(vView)));
  float bands = sin(vCoord.y * 14.0 + sin(vCoord.z * 7.0) * 2.2 + vCoord.x * 6.0) * 0.5 + 0.5;
  vec3 color = mix(outer, inner, front * (0.32 + 0.68 * bands));
  // 白热的核心：正对视线的部分最亮。
  color = mix(color, vec3(1.0, 0.95, 0.82), pow(front, 4.0) * 0.6) * (1.0 + boost * (0.8 + 2.6 * pow(front, 3.0)));
  gl_FragColor = vec4(color, 1.0);
  #include <colorspace_fragment>
}`,
  }));
  const orbs = [];
  // Each wake has a closed silhouette from any view. Geometry and materials
  // are shared across casts; only its transform follows the projectile.
  function helicalWake(color, turns, width, strands) {
    const positions = [], colors = [], indices = [], tint = new THREE.Color(color);
    const steps = 40;
    for (let s = 0; s < strands; s++) {
      for (let j = 0; j <= steps; j++) {
        const t = j / steps, a = Math.PI * 2 * (s / strands + t * turns);
        const radius = 0.12 + 0.7 * Math.sin(Math.PI * t) ** 0.78;
        const half = width * Math.sin(Math.PI * t) ** 0.65, b = positions.length / 3;
        for (const edge of [-1, 0, 1]) {
          const r = radius + edge * half;
          positions.push(Math.cos(a) * r, Math.sin(a) * r, -t);
          const light = edge === 0 ? 1.0 : 0.72;
          const alpha = edge === 0 ? Math.sin(Math.PI * t ** 0.44) ** 0.66 : 0;
          colors.push(tint.r * light, tint.g * light, tint.b * light, alpha);
        }
        if (j) {
          indices.push(b - 3, b - 2, b, b, b - 2, b + 1,
            b - 2, b - 1, b + 1, b + 1, b - 1, b + 2);
        }
      }
    }
    const g = keep(new THREE.BufferGeometry());
    g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(colors, 4)); g.setIndex(indices);
    return new THREE.Mesh(g, keep(new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide,
      transparent: true, opacity: 0.89, depthWrite: false, toneMapped: false })));
  }
  const fireWake = helicalWake('#ff841f', 1.25, 0.30, 3);
  const windWake = helicalWake('#def7f2', 0.66, 0.055, 6);
  const growthWake = helicalWake('#6cec92', 0.64, 0.12, 4);
  const shoots = [], localZ = new THREE.Vector3(0, 0, 1);
  function fireball({ from, velocity, power = 0.5, gravity = 9, hit, onHit }) {
    const mesh = new THREE.Mesh(orbGeometry, orbMaterial);
    mesh.scale.setScalar(0.19 + power * 0.34);
    mesh.position.copy(from);
    root.add(mesh);
    const wake = fireWake.clone();
    wake.scale.set(0.28 + power * 0.4, 0.28 + power * 0.4, 1);
    wake.position.copy(from); root.add(wake);
    const slot = flash(from, '#ff862a', 22 + power * 53, 9);
    if (slot) slot.held = true;
    orbs.push({ mesh, wake, velocity: velocity.clone(), power, gravity, hit, onHit, slot, age: 0 });
    emit({ position: from, count: 17, speed: [1, 4], color: '#ffcb76', colorEnd: '#ee4f14',
      size: [0.22, 0.37], sizeEnd: 0.04, life: [0.18, 0.40], style: 'spark' });
  }
  function explosion(position, power = 0.5) {
    const p = v.copy(position).setY(Math.max(position.y, heightAt(position.x, position.z) + 0.3)).clone();
    const reach = 2 + power * 4;
    emit({ position: p, count: 3, speed: 0.2, up: 0.6, color: '#fff6dc', colorEnd: '#ff9a3c', size: 1.6 + power * 2.2, sizeEnd: [3.6, 4.8 + power * 2.4],
      life: [0.12, 0.2], alpha: 0.9, glow: 1 });
    emit({ position: p, count: 8 + power * 12, speed: [1, 3.5], up: 3.2, radius: 0.6, color: '#ffcf70', colorEnd: '#ff4a12', size: [0.07, 0.13],
      sizeEnd: 0.02, life: [1.4, 2.6], gravity: -0.6, drag: 0.5, glow: 1, style: 'spark' });
    emit({ position: p, count: 6 + power * 10, speed: [3, 7], up: 6, color: '#3a2e28', colorEnd: '#1e1914', size: [0.09, 0.16], sizeEnd: 0.08,
      life: [0.7, 1.2], gravity: 20, drag: 0.3, glow: 0, alpha: 0.9, style: 'leaf' });
    emit({ position: p, count: 27 + power * 38, speed: [5, 12 + power * 7], up: 5, color: '#ffd17d', colorEnd: '#ff5419', size: [0.14, 0.32],
      sizeEnd: 0.03, life: [0.5, 1.3], gravity: 15, drag: 0.6, style: 'spark' });
    emit({ position: p, count: 14 + power * 18, speed: [0.5, reach * 0.72], up: 2.7, radius: 0.50, color: '#ff8c24', colorEnd: '#df3017',
      size: [1.0, 1.8 + power], sizeEnd: [2, 3.8 + power * 1.4], life: [0.48, 0.95], drag: 1.8, alpha: 0.70, glow: 0.56, style: 'flame' });
    emit({ position: p, count: 12 + power * 13, speed: [0.5, 1.9], up: 1.8, radius: reach * 0.19, color: '#322b39', colorEnd: '#7d7784',
      size: [0.9, 1.8], sizeEnd: [3, 4.8], life: [1.5, 3.25], glow: 0, gravity: -1.0, drag: 0.9, alpha: 0.48, style: 'smoke' });
    const light = p.clone().setY(p.y + 1.2);
    flash(light, '#ff8129', 125 + power * 290, 0.38);
    ring(p, '#ef823c', reach * 1.5, 0.43);
    fx.trauma = Math.min(1, fx.trauma + 0.35 + power * 0.5);
  }

  // ---- 落雷 ----
  const boltGeometry = keep(new THREE.CylinderGeometry(1, 1, 1, 5, 1, true));
  const boltMaterial = keep(new THREE.MeshBasicMaterial({ color: '#dceaff', transparent: true, depthWrite: false, toneMapped: false }));
  const bolt = new THREE.InstancedMesh(boltGeometry, boltMaterial, 40);
  const corona = new THREE.InstancedMesh(boltGeometry, keep(new THREE.MeshBasicMaterial({
    color: '#5277ff', transparent: true, depthWrite: false, toneMapped: false })), 40);
  corona.frustumCulled = false; corona.visible = false; root.add(corona);
  bolt.frustumCulled = false;
  bolt.visible = false;
  root.add(bolt);
  const boltDuration = 0.34;
  let boltLife = 0;
  const dummy = new THREE.Object3D(), axis = new THREE.Vector3(0, 1, 0);
  function strand(index, a, b, thickness) {
    dummy.position.copy(a).add(b).multiplyScalar(0.5);
    dummy.quaternion.setFromUnitVectors(axis, w.copy(b).sub(a).normalize());
    dummy.scale.set(thickness, a.distanceTo(b), thickness);
    dummy.updateMatrix();
    bolt.setMatrixAt(index, dummy.matrix);
    dummy.scale.x *= 2.6; dummy.scale.z *= 2.6; dummy.updateMatrix(); corona.setMatrixAt(index, dummy.matrix);
  }
  function lightning(position) {
    const ground = new THREE.Vector3(position.x, heightAt(position.x, position.z), position.z);
    let used = 0, from = ground.clone().add(new THREE.Vector3(rand(-7, 7), 46, rand(-7, 7)));
    const steps = 13;
    for (let i = 1; i <= steps; i++) {
      const to = from.clone().lerp(ground, 1 / (steps - i + 1));
      if (i < steps) to.add(new THREE.Vector3(rand(-1.7, 1.7), 0, rand(-1.7, 1.7)));
      strand(used++, from, to, 0.061 + (i / steps) * 0.026);
      if (i % 4 === 2) {
        let branch = to.clone();
        for (let k = 0; k < 3 && used < 39; k++) {
          const next = branch.clone().add(new THREE.Vector3(rand(-3, 3), rand(-4, -1.5), rand(-3, 3)));
          strand(used++, branch, next, 0.043 - k * 0.009);
          branch = next;
        }
      }
      from = to;
    }
    for (let j = 0; j < 4; j++) {
      const angle = j * Math.PI / 2 + rand(-0.4, 0.4);
      let start = ground.clone().add(new THREE.Vector3(0, 0.21, 0));
      for (let k = 0; k < 3; k++) {
        const reach = (k + 1) * rand(0.65, 0.95);
        const x = ground.x + reach * Math.cos(angle) + rand(-0.24, 0.24);
        const z = ground.z + reach * Math.sin(angle) + rand(-0.24, 0.24);
        const end = new THREE.Vector3(x, heightAt(x, z) + rand(0.16, 0.61), z);
        strand(used++, start, end, 0.044 - k * 0.009);
        start = end;
      }
    }
    bolt.count = corona.count = used;
    bolt.instanceMatrix.needsUpdate = corona.instanceMatrix.needsUpdate = true;
    bolt.visible = corona.visible = true;
    boltLife = boltDuration;
    ground.y += 0.3;
    emit({ position: ground, count: 53, speed: [4, 13], up: 6, color: '#d5edff', colorEnd: '#657cff', size: [0.14, 0.29],
      sizeEnd: 0.03, life: [0.36, 0.86], gravity: 18, drag: 0.8, style: 'spark' });
    emit({ position: ground, count: 10, speed: [0.5, 2.2], up: 1, radius: 0.8, color: '#9ecbff', colorEnd: '#5260ec', size: [1.2, 2],
      sizeEnd: [2.6, 3.6], life: [0.16, 0.39], alpha: 0.59 });
    emit({ position: ground, count: 7, speed: [0.4, 1.4], up: 1.6, radius: 1, color: '#4a495c', colorEnd: '#9293a5', size: 1.1,
      sizeEnd: [2.4, 3.4], life: [0.85, 1.6], glow: 0, gravity: -0.9, drag: 1, alpha: 0.38, style: 'smoke' });
    emit({ position: ground, count: 3, speed: 0.2, up: 0.4, color: '#f4f8ff', colorEnd: '#7fa6ff', size: 2.4, sizeEnd: [4.5, 5.5],
      life: [0.1, 0.18], alpha: 0.95, glow: 1 });
    emit({ position: ground, count: 14, speed: [0.6, 2], up: 2.4, radius: 0.9, color: '#e8f2ff', colorEnd: '#6d8cff', size: [0.06, 0.11],
      sizeEnd: 0.02, life: [0.9, 1.7], gravity: -0.4, drag: 0.6, glow: 1, style: 'spark' });
    flash(ground.clone().setY(ground.y + 0.95), '#719dff', 480, 0.28);
    ring(ground, '#9dbaff', 7, 0.42);
    fx.trauma = Math.min(1, fx.trauma + 0.45);
  }

  // ---- 阵风与生长 ----
  const gusts = [];
  function gust({ from, direction, range = 24, speed = 30, onStep }) {
    const heading = direction.clone().setY(0).normalize(), wake = windWake.clone();
    wake.quaternion.setFromUnitVectors(localZ, heading); wake.position.copy(from); root.add(wake);
    gusts.push({ position: from.clone(), direction: heading, wake, range, left: range, speed, onStep, stride: 0 });
  }
  function bloom(position, radius = 5) {
    const p = v.set(position.x, heightAt(position.x, position.z) + 0.2, position.z).clone();
    const wake = growthWake.clone();
    wake.position.copy(p); wake.rotation.x = Math.PI / 2; root.add(wake);
    shoots.push({ wake, age: 0, radius });
    emit({ position: p, count: 74, radius, speed: [0.4, 1.6], up: 1.4, color: '#b8f576', colorEnd: '#27c986',
      size: [0.19, 0.39], sizeEnd: 0.04, life: [0.85, 2.2], gravity: -0.9, drag: 0.9, glow: 0.53, style: 'leaf' });
    emit({ position: p, count: 22, radius: radius * 0.77, speed: [0.4, 1.4], up: 2.3, color: '#ffc9df', colorEnd: '#fff1b8',
      size: [0.11, 0.22], sizeEnd: 0.04, life: [1.2, 2.35], glow: 0.15, gravity: 1.2, drag: 1.2, style: 'leaf' });
    flash(p.clone().setY(p.y + 1.25), '#7effa2', 105, 0.82);
  }
  function charge(position, amount, color = '#ffb347') {
    const count = Math.random() < 0.35 + amount * 0.9 ? 1 + Math.floor(amount * 2) : 0;
    for (let i = 0; i < count; i++) {
      w.set(rand(-1, 1), rand(-0.4, 1), rand(-1, 1)).normalize().multiplyScalar(0.5 + amount * 0.9);
      emit({ position: v.copy(position).add(w), velocity: w.multiplyScalar(-3.2), speed: 0.2, color: '#ffd491', colorEnd: color,
        size: [0.10, 0.17], sizeEnd: 0.025, life: [0.18, 0.3], style: 'spark' });
    }
    emit({ position, count: 1, speed: 0.15, up: 0.35, color, colorEnd: color,
      size: 0.30 + amount * 0.6, sizeEnd: 0.3, life: 0.13, alpha: 0.57, style: 'flame' });
  }
  function flame(position, intensity = 1) {
    const p = v.set(position.x + rand(-0.9, 0.9), 0, position.z + rand(-0.9, 0.9));
    p.y = heightAt(p.x, p.z) + 0.25;
    emit({ position: p, count: 1, speed: [0.1, 0.46], up: 1.35 + intensity, color: '#ff8723', colorEnd: '#d63d19', size: [0.62, 1.17],
      sizeEnd: 0.14, life: [0.34, 0.77], drag: 0.85, alpha: 0.84, glow: 0.53, style: 'flame' });
    if (Math.random() < 0.18) emit({ position: p, count: 1, speed: 0.3, up: 1.5, color: '#443742', colorEnd: '#787682', size: 0.7,
      sizeEnd: [1.9, 2.9], life: [1.4, 2.6], glow: 0, gravity: -0.65, drag: 0.75, alpha: 0.33, style: 'smoke' });
    if (Math.random() < 0.09) emit({ position: p, count: 1, speed: [1, 3], up: 3.5, color: '#ffd178', colorEnd: '#ff6a1a',
      size: 0.16, sizeEnd: 0.03, life: [0.6, 1.3], gravity: 2, style: 'spark' });
  }

  // ---- 施法法阵 ----
  const sigilMaterial = keep(new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, toneMapped: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    uniforms: { hue: { value: new THREE.Color('#ffb347') }, amount: { value: 0 }, spin: { value: 0 }, boost: hdr },
    vertexShader: /* glsl */`
varying vec2 vDisc;
void main() { vDisc = position.xz; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: /* glsl */`
varying vec2 vDisc;
uniform vec3 hue; uniform float amount; uniform float spin; uniform float boost;
float band(float r, float at, float width) { return exp(-pow((r - at) / width, 2.0)); }
void main() {
  float r = length(vDisc), a = atan(vDisc.y, vDisc.x);
  float outer = band(r, 0.95, 0.018) + band(r, 0.86, 0.01) * 0.7;
  // 外圈之间的符文刻度，随 spin 转动；内圈反向转动的六芒星。
  float ticks = step(0.55, fract((a + spin) * 24.0 / 6.2831853)) * step(0.865, r) * step(r, 0.945);
  float runes = step(0.72, fract((a + spin) * 12.0 / 6.2831853 + 0.3 * sin(r * 40.0))) * band(r, 0.905, 0.02);
  float inner = band(r, 0.52, 0.012);
  float star = 0.0;
  for (int k = 0; k < 6; k++) {
    float t = float(k) * 1.0471976 - spin * 1.6;
    vec2 d = vec2(cos(t), sin(t));
    star += exp(-pow(abs(dot(vDisc, vec2(-d.y, d.x))) / 0.012, 2.0)) * step(abs(dot(vDisc, d)), 0.45) * step(r, 0.52);
  }
  float core = exp(-r * r / 0.03) * 0.5;
  float glow = (outer + ticks * 0.55 + runes * 0.8 + inner + star * 0.6 + core) * smoothstep(1.0, 0.97, r);
  gl_FragColor = vec4(hue * glow * amount * (1.0 + boost * 1.5), 1.0);
  #include <colorspace_fragment>
}` }));
  const sigilMesh = new THREE.Mesh(keep(new THREE.PlaneGeometry(2, 2).rotateX(-Math.PI / 2)), sigilMaterial);
  sigilMesh.visible = false; sigilMesh.frustumCulled = false; sigilMesh.renderOrder = 3;
  root.add(sigilMesh);
  let sigilAmount = 0, sigilTarget = 0;
  function sigil(position, amount, color) {
    sigilTarget = amount;
    if (amount > 0) {
      sigilMesh.position.set(position.x, heightAt(position.x, position.z) + 0.06, position.z);
      if (color) sigilMaterial.uniforms.hue.value.set(color);
    }
  }

  const fx = {
    root, trauma: 0, emit, flash, ring, fireball, explosion, lightning, gust, bloom, charge, flame, sigil,
    // k：0 直接出图，1 场景经 HDR 泛光。同时调亮雷电与气流的纯色材质。
    setHdr(k) {
      hdr.value = k;
      boltMaterial.color.set('#dceaff').multiplyScalar(1 + k * 3);
      corona.material.color.set('#5277ff').multiplyScalar(1 + k * 1.6);
      for (const [wake, tint] of [[fireWake, 1.6], [windWake, 0.5], [growthWake, 0.9]]) wake.material.color.setScalar(1 + k * tint);
    },
    get particles() { return alive; },
    clear() {
      alive = 0;
      geometry.setDrawRange(0, 0);
      for (const orb of orbs) root.remove(orb.mesh, orb.wake);
      for (const item of [...gusts, ...shoots]) root.remove(item.wake);
      orbs.length = gusts.length = shoots.length = 0;
      bolt.visible = corona.visible = false; boltLife = 0; fx.trauma = 0;
      sigilAmount = sigilTarget = 0; sigilMesh.visible = false;
      for (const item of rings) { item.life = 0; item.mesh.visible = false; }
      for (const item of lights) { item.life = 0; item.held = false; item.light.intensity = 0; }
    },
    update(dt, camera, viewportHeight = 900) {
      material.uniforms.uScale.value = viewportHeight / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
      if (dt <= 0) return;
      fx.trauma = Math.max(0, fx.trauma - dt * 1.5);
      sigilAmount += (sigilTarget - sigilAmount) * Math.min(1, dt * (sigilTarget > sigilAmount ? 10 : 5));
      sigilMesh.visible = sigilAmount > 0.01;
      if (sigilMesh.visible) {
        sigilMaterial.uniforms.amount.value = sigilAmount;
        sigilMaterial.uniforms.spin.value += dt * (0.6 + sigilTarget * 1.8);
        sigilMesh.scale.setScalar(1.1 + sigilAmount * 0.9);
      }
      sigilTarget = 0;
      for (let i = orbs.length - 1; i >= 0; i--) {
        const orb = orbs[i], p = orb.mesh.position;
        orb.age += dt;
        orb.velocity.y -= orb.gravity * dt;
        p.addScaledVector(orb.velocity, dt);
        orb.mesh.rotation.y = orb.age * 9;
        orb.wake.position.copy(p);
        orb.wake.quaternion.setFromUnitVectors(localZ, v.copy(orb.velocity).normalize());
        orb.wake.rotateZ(orb.age * 8); orb.wake.scale.z = Math.min(0.16 + orb.age * 17, 2.1 + orb.power * 2);
        if (orb.slot) orb.slot.light.position.copy(p);
        emit({ position: p, count: 2 + Math.round(orb.power * 3), speed: [0.2, 1.2], up: 0.35, radius: 0.12, color: '#ffb844', colorEnd: '#f04717',
          size: [0.44, 0.65 + orb.power * 0.56], sizeEnd: 0.04, life: [0.20, 0.43], drag: 1.6, glow: 0.55, style: 'flame' });
        if (Math.random() < 0.42) emit({ position: p, count: 1, speed: 0.4, color: '#443940', colorEnd: '#87818b', size: 0.39,
          sizeEnd: [0.9, 1.35], life: [0.64, 1.15], glow: 0, gravity: -0.6, alpha: 0.32, style: 'smoke' });
        if (p.y <= heightAt(p.x, p.z) + 0.15 || orb.age > 6 || orb.hit?.(p)) {
          root.remove(orb.mesh, orb.wake);
          if (orb.slot) { orb.slot.held = false; orb.slot.life = 0; }
          orbs.splice(i, 1);
          explosion(p, orb.power);
          orb.onHit?.(p.clone(), orb.power);
        }
      }
      for (let i = gusts.length - 1; i >= 0; i--) {
        const item = gusts[i], step = item.speed * dt;
        item.position.addScaledVector(item.direction, step);
        item.position.y = heightAt(item.position.x, item.position.z) + 0.95;
        item.left -= step; item.stride += step;
        const travel = 1 - Math.max(0, item.left / item.range);
        const spread = Math.sin(Math.PI * travel);
        item.wake.scale.set(0.8 + 4.8 * spread, 0.45 + 0.94 * spread, 1.4 + 8.8 * spread);
        item.wake.position.copy(item.position);
        item.wake.quaternion.setFromUnitVectors(localZ, item.direction);
        item.wake.rotateZ(Math.sin(travel * 6) * 0.28);
        emit({ position: item.position, count: 4, radius: 2.2, velocity: w.copy(item.direction).multiplyScalar(item.speed * 0.56), speed: [0.5, 2.5], up: 0.6,
          color: '#effcf8', colorEnd: '#78bfc7', size: [0.14, 0.31], sizeEnd: 0.04, life: [0.22, 0.61], glow: 0.45, drag: 1.4, alpha: 0.75, style: 'spark' });
        if (Math.random() < 0.78) emit({ position: item.position, count: 2, radius: 2.35, velocity: w.copy(item.direction).multiplyScalar(item.speed * 0.4),
          speed: [1, 3], up: 2.4, color: '#8fbd45', colorEnd: '#c1dd62', size: [0.19, 0.34], sizeEnd: 0.1,
          life: [0.62, 1.25], glow: 0, gravity: 4, drag: 1, style: 'leaf' });
        if (item.stride >= 1.6) { item.stride -= 1.6; item.onStep?.(item.position); }
        if (item.left <= 0) { root.remove(item.wake); gusts.splice(i, 1); }
      }
      for (let i = shoots.length - 1; i >= 0; i--) {
        const shoot = shoots[i]; shoot.age += dt;
        const t = Math.min(1, shoot.age / 1.1);
        const envelope = Math.sin(t * Math.PI);
        const span = shoot.radius * envelope;
        shoot.wake.scale.set(span, span, envelope * 4.1);
        shoot.wake.rotateZ(dt * 2.2);
        if (t === 1) { root.remove(shoot.wake); shoots.splice(i, 1); }
      }
      if (boltLife > 0) {
        boltLife -= dt;
        const decay = Math.max(0, boltLife / boltDuration);
        boltMaterial.opacity = Math.sqrt(decay) * (0.64 + 0.36 * Math.abs(Math.sin(decay * 16)));
        corona.material.opacity = Math.sqrt(decay) * 0.49;
        bolt.visible = corona.visible = boltLife > 0;
      }
      for (const item of lights) {
        if (item.life <= 0) { item.light.intensity = 0; continue; }
        if (!item.held) item.life -= dt;
        item.light.intensity = item.held ? item.peak * (0.85 + Math.random() * 0.3) : item.peak * Math.max(0, item.life / item.span) ** 2;
      }
      for (const item of rings) {
        if (item.life <= 0) continue;
        item.life -= dt;
        const t = 1 - Math.max(0, item.life) / item.span;
        const radius = 0.4 + item.reach * (1 - (1 - t) ** 3);
        item.mesh.scale.set(radius, 1, radius);
        const center = item.mesh.position;
        const vertices = item.mesh.geometry.getAttribute('position');
        for (let j = 0; j < vertices.count; j++) {
          const ground = heightAt(center.x + vertices.getX(j) * radius, center.z + vertices.getZ(j) * radius);
          vertices.setY(j, ground - center.y + 0.32);
        }
        vertices.needsUpdate = true;
        item.mesh.material.uniforms.strength.value = (1 - t) ** 1.5 * 0.84;
        item.mesh.visible = item.life > 0;
      }
      const position = aPosition.array, color = aColor.array, shape = aShape.array;
      for (let i = 0; i < alive; i++) {
        const o = i * STRIDE;
        data[o + 6] -= dt;
        if (data[o + 6] <= 0) {
          data.copyWithin(o, (alive - 1) * STRIDE, alive * STRIDE);
          alive--; i--;
          continue;
        }
        const damp = Math.max(0, 1 - data[o + 18] * dt);
        data[o + 3] *= damp; data[o + 4] = data[o + 4] * damp - data[o + 17] * dt; data[o + 5] *= damp;
        data[o] += data[o + 3] * dt; data[o + 1] += data[o + 4] * dt; data[o + 2] += data[o + 5] * dt;
        const t = 1 - data[o + 6] / data[o + 7], fade = Math.min(1, t * 12) * (1 - t) ** 0.8;
        position[i * 3] = data[o]; position[i * 3 + 1] = data[o + 1]; position[i * 3 + 2] = data[o + 2];
        color[i * 4] = data[o + 8] + (data[o + 11] - data[o + 8]) * t; color[i * 4 + 1] = data[o + 9] + (data[o + 12] - data[o + 9]) * t;
        color[i * 4 + 2] = data[o + 10] + (data[o + 13] - data[o + 10]) * t; color[i * 4 + 3] = data[o + 19] * fade;
        shape[i * 4] = data[o + 14] + (data[o + 15] - data[o + 14]) * t;
        shape[i * 4 + 1] = data[o + 16];
        shape[i * 4 + 2] = data[o + 20];
        shape[i * 4 + 3] = data[o + 21] + t * 3.7;
      }
      geometry.setDrawRange(0, alive);
      aPosition.needsUpdate = aColor.needsUpdate = aShape.needsUpdate = true;
    },
    dispose() {
      scene.remove(root);
      for (const item of owned) item.dispose();
    },
  };
  return fx;
}
