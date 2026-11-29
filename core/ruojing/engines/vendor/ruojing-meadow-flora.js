// Original meshes for the meadow. A whole crown or fir tier shares one instance transform.
import * as THREE from './three/three.module.js';

const TAU = 2 * Math.PI;

// Paint small translucent leaflets onto each spray. Mipmaps keep the silhouette
// quiet beyond the nearest trees without per-leaf geometry.
export function foliageTexture(random, needle = false) {
  const canvas = document.createElement('canvas');
  canvas.width = 128; canvas.height = 192;
  const ctx = canvas.getContext('2d');
  if (needle) {
    ctx.strokeStyle = '#988b63';
    ctx.lineWidth = 3.5;
    ctx.beginPath(); ctx.moveTo(64, 192); ctx.quadraticCurveTo(58, 96, 67, 7); ctx.stroke();
    for (let j = 0; j < 36; j++) {
      for (const side of [-1, 1]) {
        const t = (j + 0.4 + random() * 0.5) / 36;
        const y = 185 - t * 169;
        const stem = 64 + 3 * Math.sin(t * 4);
        const dx = side * (14 + 38 * Math.sin(t * Math.PI)) * (0.79 + 0.21 * random());
        const shade = Math.floor(167 + random() * 82);
        ctx.fillStyle = `rgb(${shade}, ${Math.min(255, shade + 9)}, ${Math.floor(shade * 0.84)})`;
        ctx.beginPath(); ctx.moveTo(stem, y);
        ctx.quadraticCurveTo(stem + dx * 0.48, y - 4.8, stem + dx, y - 17 - 10 * t);
        ctx.quadraticCurveTo(stem + dx * 0.65, y + 1.36, stem, y); ctx.fill();
      }
    }
  } else {
    // A small, matte leaf cluster. Leave gaps so the nearer crown breaks up at the edge.
    for (let i = 0; i < 15; i++) {
      const t = i / 14;
      const side = i % 2 ? 1 : -1;
      const x = 64 + side * (8 + 32 * Math.sin(t * Math.PI)) + (random() - 0.5) * 11;
      const y = 172 - t * 149 + (random() - 0.5) * 13;
      const radius = 9 + random() * 14;
      const shade = Math.floor(172 + random() * 81);
      ctx.fillStyle = `rgb(${shade}, ${Math.min(255, shade + 8)}, ${Math.floor(shade * 0.91)})`;
      ctx.beginPath();
      ctx.ellipse(x, y, radius, radius * (0.54 + random() * 0.18), side * -0.57 + random() * 0.48, 0, TAU);
      ctx.fill();
    }
  }
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 4;
  return map;
}

export function groundGrain(random) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 256;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#d5d3c9'; ctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 7800; i++) {
    const x = random() * 256, y = random() * 256, r = 0.25 + random() ** 4 * 2.1;
    ctx.fillStyle = i % 3 ? '#554e4138' : '#fffff98c';
    ctx.beginPath(); ctx.ellipse(x, y, r * 1.6, r, random() * Math.PI, 0, TAU); ctx.fill();
  }
  const map = new THREE.CanvasTexture(canvas);
  map.wrapS = map.wrapT = THREE.RepeatWrapping; map.anisotropy = 8;
  return map;
}

function surface(positions, colors, indices, normals) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setIndex(indices);
  if (normals) geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  else geometry.computeVertexNormals();
  return geometry;
}

export function leafCrown(random) {
  const positions = [], colors = [], indices = [], normals = [], uvs = [];
  const clusters = 360;
  const normal = new THREE.Vector3();
  for (let i = 0; i < clusters; i++) {
    const h = 1 - (i + 0.5) * 2 / clusters;
    const angle = i * 2.39996 + random() * 0.30;
    const reach = 0.81 + random() * 0.23 + 0.09 * Math.cos(angle * 2.7 + h * 6);
    const radius = Math.sqrt(1 - h * h);
    const x = Math.cos(angle) * radius * reach;
    const y = h * reach * 0.84;
    const z = Math.sin(angle) * radius * reach;
    const yaw = angle + (random() - 0.5) * 1.7;
    const width = 0.10 + random() * 0.08;
    const length = 0.16 + random() * 0.16;
    const tilt = (random() - 0.12) * 0.89;
    const dx = Math.cos(yaw);
    const dz = Math.sin(yaw);
    const tint = 0.42 + (h + 1) * 0.19 + random() * 0.44;
    normal.set(x * 0.89, 0.54 + h * 0.51, z * 0.89).normalize();
    const base = positions.length / 3;
    for (const [side, top] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      positions.push(x + side * -dz * width + top * dx * tilt * length,
        y + top * length * (1 - 0.58 * tilt), z + side * dx * width + top * dz * tilt * length);
      normals.push(normal.x, normal.y, normal.z);
      const tone = tint * (top > 0 ? 1.08 : 0.85);
      colors.push(tone, tone, tone);
    }
    uvs.push(0, 0, 1, 0, 1, 1, 0, 1);
    indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
  }
  return surface(positions, colors, indices, normals).setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
}

export function firBoughs(random) {
  const positions = [], colors = [], indices = [], uvs = [];
  for (let tier = 0; tier < 8; tier++) {
    const y = tier / 8, count = 17 - tier;
    for (let i = 0; i < count; i++) {
      const a = (i / count + tier * 0.12) * TAU, reach = (1 - y) * (0.77 + random() * 0.26);
      const dx = Math.cos(a), dz = Math.sin(a), width = reach * 0.37;
      const bottom = y + random() * 0.08;
      const start = positions.length / 3;
      positions.push(dx * 0.06, y + 0.34, dz * 0.06,
        dx * reach * 0.65 - dz * width, bottom + 0.04, dz * reach * 0.65 + dx * width,
        dx * reach * 0.72, bottom + 0.16, dz * reach * 0.72,
        dx * reach * 0.65 + dz * width, bottom + 0.04, dz * reach * 0.65 - dx * width,
        dx * reach, bottom - 0.04, dz * reach);
      indices.push(start, start + 1, start + 2, start, start + 2, start + 3,
        start + 1, start + 4, start + 2, start + 2, start + 4, start + 3);
      uvs.push(0.5, 0, 0, 0.52, 0.5, 0.47, 1, 0.52, 0.5, 1);
      const shade = 0.63 + y * 0.44 + random() * 0.28;
      for (const k of [0.66, 0.8, 1.02, 0.91, 1.16]) colors.push(shade * k * 0.88, shade * k, shade * k * 0.94);
    }
  }
  return surface(positions, colors, indices).setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
}

// Two continuous mountain ranges. Reuse the first angular sample at the seam.
export function ridgeline(radius, rise, seed, fbm, snow) {
  const segments = 280, rows = 12, positions = [], colors = [], indices = [];
  const rock = new THREE.Color(snow ? '#728fbf' : '#608986');
  const sunlit = new THREE.Color(snow ? '#a4bfe7' : '#96b8b7'), color = new THREE.Color();
  for (let row = 0; row <= rows; row++) {
    const t = row / rows;
    for (let i = 0; i <= segments; i++) {
      const a = (i % segments) / segments * TAU, dx = Math.sin(a), dz = Math.cos(a);
      const peaks = fbm(dx * 4 + seed, dz * 4 - 2, 4);
      const fold = fbm(dx * 15 + seed + t * 0.9, dz * 15 + t, 3);
      const height = (0.18 + peaks * peaks * 1.85 + fold * 0.25) * rise;
      const distance = radius + (t - 0.45) * rise * 1.55 + (fold - 0.5) * 22;
      const y = -6 + t * height + (fold - 0.5) * Math.sin(t * Math.PI) * rise * 0.44;
      positions.push(dx * distance, y, dz * distance);
      const cap = THREE.MathUtils.smoothstep(y / rise + (fold - 0.5) * 0.5, snow ? 0.57 : 0.18, snow ? 0.82 : 0.82);
      color.copy(rock).lerp(sunlit, cap).multiplyScalar(0.68 + fold * 0.64);
      colors.push(color.r, color.g, color.b);
      const n = positions.length / 3 - 1;
      if (row && i) indices.push(n - segments - 2, n - 1, n, n - segments - 2, n, n - segments - 1);
    }
  }
  return surface(positions, colors, indices);
}
