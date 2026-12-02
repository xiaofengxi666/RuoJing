import * as THREE from 'three';

export const CAMP = {
  spawn: { x: 0.25, z: 4.7 },
  mill: { x: 7.15, z: -4.08 },
  rune: { x: -0.35, z: -1.3, radius: 4.05 },
  basin: { x: -8.7, z: 4.9, rx: 5.45, rz: 4.4 },
  bridge: { x: -7.55, z: 2.14, length: 10.1, width: 1.7, angle: -0.48 },
  workshop: { x: -7.9, z: -6.2, width: 5.15, depth: 4.7 },
  lodge: { x: -1.1, z: -13.8, width: 6.5, depth: 4.15 },
  targets: [{ x: 5.6, z: 4.0 }, { x: 8.4, z: 1.8 }],
  trees: [[-13.1, 9.1], [12.4, 7.9], [5.6, 12.0], [-13.3, -3.6], [13.0, -5.4], [-7.0, -12.6], [7.5, -14.2], [-15.4, 3.8]],
  paths: [
    [[2.2, 11.4], [1.8, 8.1], [0.65, 5.35], [-0.25, 2.65]],
    [[-4.1, -0.4], [-5.45, -1.2], [-5.9, -2.55], [-7.55, -3.65]],
    [[2.95, -3.4], [3.86, -4.3], [4.65, -5.25]],
    [[-3.25, 1.6], [-3.62, 2.8], [-3.05, 4.38]],
    [[3.1, 0.45], [4.6, 0.95], [7.8, 0.23], [10.55, -0.1]],
  ],
};

const GRASS_BEDS = [
  [-3.32, 8.76, 2.54, 1.7], [3.48, 8.67, 2.35, 2.65], [11.18, 4.15, 2.64, 3.7],
  [11.61, -5.57, 2.65, 4.48], [-8.8, -10.03, 3.9, 1.44], [-6.2, 9.7, 4.05, 2.4], [2.55, -8.49, 2.32, 1.76],
];

export function campClearing(x, z) {
  const radius = Math.hypot((x - 0.2) / 15.7, (z + 0.85) / 17.8);
  const roughness = (Math.sin(x * 0.60 + z * 0.74) + Math.cos(z * 0.79 - x * 0.43)) * 0.065;
  const clearing = 1 - THREE.MathUtils.smoothstep(radius + roughness, 0.64, 1.04);
  const water = 1 - THREE.MathUtils.smoothstep(basinDistance(x, z), 0.88, 1.19);
  let grass = 0;
  if (clearing > 0.001 && water < 0.99) for (const [cx, cz, rx, rz] of GRASS_BEDS) {
    const distance = Math.hypot((x - cx) / rx, (z - cz) / rz);
    grass = Math.max(grass, 1 - THREE.MathUtils.smoothstep(distance + roughness, 0.49, 1.20));
  }
  return Math.max(clearing * (1 - grass), water);
}

function basinDistance(x, z) {
  const basin = CAMP.basin;
  return Math.hypot((x - basin.x) / basin.rx, (z - basin.z) / basin.rz);
}

export function campElevation(x, z, height) {
  return height - 0.89 * (1 - THREE.MathUtils.smoothstep(basinDistance(x, z), 0.57, 1.13));
}

function randomFrom(seed) {
  return () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
}

function materialTexture(canvas) {
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.anisotropy = 8;
  return texture;
}

function woodGrain() {
  const random = randomFrom(722);
  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ded1b6';
  ctx.fillRect(0, 0, 64, 256);
  for (let i = 0; i < 128; i++) {
    const x = random() * 64, y = random() * 256, length = random() * 210 + 25;
    const wave = Math.sin(x) * (random() * 4 + 1);
    ctx.strokeStyle = i % 3 ? `rgba(66,38,21,${random() * 0.19})` : `rgba(255,253,239,${random() * 0.42})`;
    ctx.lineWidth = 0.4 + random() * 1.6;
    for (const offset of [-256, 0, 256]) {
      ctx.beginPath();
      ctx.moveTo(x, y + offset);
      ctx.bezierCurveTo(x - wave, y + offset + length * 0.30, x + wave, y + offset + length * 0.60, x, y + offset + length);
      ctx.stroke();
    }
  }
  return materialTexture(canvas);
}

function stoneGrain() {
  const random = randomFrom(3641);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 192;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#d1cec3';
  ctx.fillRect(0, 0, 192, 192);
  for (let i = 0; i < 3100; i++) {
    const size = random() ** 3 * 5.2 + 0.6;
    ctx.fillStyle = i % 3 ? `rgba(76,73,61,${random() * 0.19})` : `rgba(249,245,223,${random() * 0.40})`;
    ctx.fillRect(random() * 192, random() * 192, size, size * 0.8);
  }
  for (let i = 0; i < 38; i++) {
    const x = random() * 192, y = random() * 192;
    ctx.strokeStyle = 'rgba(102,96,74,.13)';
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + 8, y + 1);
    ctx.lineTo(x + 15, y + 4);
    ctx.stroke();
  }
  return materialTexture(canvas);
}

function stoneSector(inner, outer, angle) {
  const shape = new THREE.Shape();
  shape.moveTo(inner, 0);
  shape.lineTo(outer, 0);
  shape.absarc(0, 0, outer, 0, angle, false);
  shape.lineTo(inner * Math.cos(angle), inner * Math.sin(angle));
  shape.absarc(0, 0, inner, angle, 0, true);
  shape.closePath();
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: 0.075, bevelEnabled: true, bevelSize: 0.024,
    bevelThickness: 0.025, bevelSegments: 1, curveSegments: 4 });
  geometry.rotateX(-Math.PI / 2);
  return geometry;
}

const WATER_LEVEL = -0.16;
function createBasin(group, sunDirection) {
  const { x, z, rx, rz } = CAMP.basin;
  const waves = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: { time: { value: 0 }, sunDirection: { value: sunDirection } },
    vertexShader: `
      varying vec2 vBasin;
      varying vec3 vWorld;
      void main() {
        vBasin = uv * 2.0 - 1.0;
        vWorld = (modelMatrix * vec4(position, 1.0)).xyz;
        gl_Position = projectionMatrix * viewMatrix * vec4(vWorld, 1.0);
      }`,
    fragmentShader: `
      uniform float time;
      uniform vec3 sunDirection;
      varying vec2 vBasin;
      varying vec3 vWorld;
      void main() {
        float shore = length(vBasin);
        float opacity = 1.0 - smoothstep(0.76, 0.995, shore);
        vec2 p = vWorld.xz;
        float a = dot(p, vec2(1.2, 2.7)) + time * 0.9;
        float b = dot(p, vec2(4.8, -2.4)) - time * 1.28;
        float c = dot(p, vec2(-6.1, -2.1)) + time * 0.62;
        vec2 slope = vec2(0.045, 0.066) * cos(a) + vec2(0.045, -0.036) * cos(b) + vec2(-0.041, -0.021) * cos(c);
        vec3 normal = normalize(vec3(slope.x, 1.0, slope.y));
        vec3 view = normalize(cameraPosition - vWorld);
        float fresnel = pow(1.0 - max(dot(normal, view), 0.0), 2.0);
        vec3 halfway = normalize(view + sunDirection);
        float glow = pow(max(dot(normal, halfway), 0.0), 46.0);
        float ripple = pow(0.5 + 0.5 * sin(a * 2.0 + sin(c) * 0.65), 9.0) * (0.25 + 0.75 * pow(0.5 + 0.5 * sin(b), 2.0));
        vec3 color = mix(vec3(0.022, 0.125, 0.145), vec3(0.080, 0.25, 0.175), smoothstep(0.43, 1.0, shore));
        color = mix(color, vec3(0.28, 0.44, 0.45), fresnel * 0.60 + ripple * 0.15);
        color += glow * vec3(0.52, 0.39, 0.20) * (0.55 + 0.45 * sin(b));
        gl_FragColor = vec4(color, opacity * 0.94);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(rx * 2.11, rz * 2.11).rotateX(-Math.PI / 2), waves);
  mesh.position.set(x, WATER_LEVEL, z);
  group.add(mesh);
  return waves.uniforms.time;
}

function contactShade() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 64;
  const ctx = canvas.getContext('2d'), gradient = ctx.createRadialGradient(32, 32, 2, 32, 32, 32);
  gradient.addColorStop(0, 'rgba(23,27,23,.47)');
  gradient.addColorStop(0.51, 'rgba(23,27,23,.28)');
  gradient.addColorStop(1, 'rgba(23,27,23,0)');
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 64, 64);
  return new THREE.MeshBasicMaterial({ map: materialTexture(canvas), transparent: true, depthWrite: false, polygonOffset: true,
    polygonOffsetFactor: -1, polygonOffsetUnits: -1 });
}

export function createCamp(scene, meadow) {
  const wood = woodGrain(), mineral = stoneGrain();
  const matte = (color, grain = false) => new THREE.MeshStandardMaterial({ color, roughness: 0.87, map: grain ? wood : null,
    bumpMap: grain ? wood : null, bumpScale: grain ? 0.019 : 0 });
  const stoneSurface = (color, roughness = 0.89) => new THREE.MeshStandardMaterial({ color, roughness, map: mineral, bumpMap: mineral, bumpScale: 0.035 });
  const boards = ['#b88c5d', '#a88056', '#c39a6b', '#936d4c', '#bc9367'].map(color => matte(color, true));
  const roof = ['#467176', '#597d7c', '#70918c', '#456369'].map(color => stoneSurface(color, 0.73));
  const wall = ['#baac88', '#c5b794', '#aeaa8f'].map(color => stoneSurface(color));
  const timber = matte('#503929', true), dark = matte('#36352f'), iron = matte('#424b55');
  const gold = matte('#c9a45e'), latch = matte('#9b5d34', true), cream = matte('#dfd0b3');
  const cloth = [matte('#bce0d2'), matte('#36817c')], sack = matte('#b69f70');
  const stone = ['#969c8b', '#b5b29b', '#697971', '#a1a391', '#bfb69b'].map(color => stoneSurface(color)), soil = matte('#5b4535');
  const flagstone = ['#a8a089', '#b0a88d', '#b9af92', '#999887'].map(color => stoneSurface(color));
  const herbs = ['#507643', '#738f4c', '#a2aa60'].map(color => matte(color));
  const rune = new THREE.MeshStandardMaterial({ color: '#92d6c8', emissive: '#42847a', emissiveIntensity: 0.38, roughness: 0.42, metalness: 0.16 });
  const inlay = new THREE.MeshStandardMaterial({ color: '#b2a371', roughness: 0.47, metalness: 0.35 });
  const unitBox = new THREE.BoxGeometry(1, 1, 1), unitPost = new THREE.CylinderGeometry(0.47, 0.5, 1, 10);
  const puff = new THREE.IcosahedronGeometry(0.5, 1), crystal = new THREE.OctahedronGeometry(0.5);
  const ring = new THREE.TorusGeometry(0.5, 0.016, 5, 40);
  const group = new THREE.Group(), batches = new Map(), blocks = [], platforms = [];
  group.name = 'Windwhisper Camp';
  scene.add(group);
  const stamp = (geometry, material, x, y, z, width, height, depth, yaw = 0, pitch = 0, roll = 0) => {
    const key = `${geometry.id}/${material.id}`;
    if (!batches.has(key)) batches.set(key, { geometry, material, transforms: [] });
    batches.get(key).transforms.push([x, y, z, width, height, depth, yaw, pitch, roll]);
  };
  const box = (...args) => stamp(unitBox, ...args);
  const block = (x, z, width, depth) => blocks.push({ x, z, width, depth });
  const ground = (x, z) => meadow.heightAt(x, z);
  const contains = (x, z, rect, margin = 0) => Math.abs(x - rect.x) < rect.width / 2 + margin && Math.abs(z - rect.z) < rect.depth / 2 + margin;
  const floor = (x, z, width, depth, y) => platforms.push({ x, z, width, depth, y });

  const random = randomFrom(871), paving = new THREE.CylinderGeometry(0.51, 0.56, 0.24, 7);
  for (const path of CAMP.paths) for (let step = 1; step < path.length; step++) {
    const [ax, az] = path[step - 1], [bx, bz] = path[step];
    const length = Math.hypot(ax - bx, az - bz), count = Math.ceil(length / 0.73);
    for (let i = 0; i < count; i++) for (const side of [-1, 1]) {
      const offset = side * (0.36 + random() * 0.16), t = (i + 0.12 + random() * 0.60) / count;
      const x = THREE.MathUtils.lerp(ax, bx, t) + (az - bz) / length * offset;
      const z = THREE.MathUtils.lerp(az, bz, t) + (bx - ax) / length * offset;
      stamp(paving, flagstone[(i + step + (side === 1 ? 2 : 0)) % flagstone.length], x, ground(x, z) - 0.047, z,
        0.61 + random() * 0.30, 0.70 + random() * 0.12, 0.58 + random() * 0.23, random() * Math.PI);
    }
  }

  const bridge = CAMP.bridge, slant = Math.sin(bridge.angle), span = Math.cos(bridge.angle);
  const deckY = 0.19;
  const bridgePoint = (along, across) => [bridge.x + along * span + across * slant, bridge.z - along * slant + across * span];
  function onBridge(x, z, margin = 0) {
    const px = x - bridge.x, pz = z - bridge.z;
    return Math.abs(px * span - pz * slant) < bridge.length / 2 + margin && Math.abs(px * slant + pz * span) < bridge.width / 2 + margin;
  }
  for (let i = 0; i < 18; i++) {
    const [x, z] = bridgePoint((i - 8.5) * bridge.length / 18, 0);
    box(boards[i % boards.length], x, deckY - 0.072, z, bridge.length / 18 - 0.018, 0.144, bridge.width, bridge.angle);
  }
  for (const side of [-1, 1]) {
    const [x, z] = bridgePoint(0, side * (bridge.width / 2 + 0.065));
    box(timber, x, deckY - 0.16, z, bridge.length + 0.16, 0.22, 0.18, bridge.angle);
    box(boards[3], x, deckY + 0.64, z, bridge.length - 0.16, 0.11, 0.124, bridge.angle);
    for (const along of [-3.65, -1.75, 1.75, 3.65]) {
      const [px, pz] = bridgePoint(along, side * (bridge.width / 2 + 0.065));
      const base = ground(px, pz) - 0.11;
      box(timber, px, (deckY + 0.73 + base) / 2, pz, 0.16, deckY + 0.73 - base, 0.16, bridge.angle);
      box(gold, px, deckY + 0.74, pz, 0.19, 0.065, 0.19, bridge.angle);
    }
  }

  // The deck steps down to the flagstone trail.
  const mx = CAMP.mill.x, mz = CAMP.mill.z + 0.95;
  floor(mx, mz, 5.35, 5.15, 0.53);
  box(timber, mx, 0.17, mz, 5.4, 0.4, 5.2);
  for (let i = 0; i < 12; i++) box(boards[i % boards.length], mx + (i - 5.5) * 0.44, 0.43, mz, 0.42, 0.2, 5.23);
  for (const x of [mx - 2.6, mx + 2.6]) for (const z of [mz - 2.48, mz + 2.48]) {
    box(timber, x, 0.63, z, 0.30, 1.26, 0.30);
    box(stone[1], x, 1.26, z, 0.32, 0.16, 0.32);
  }
  for (const z of [mz - 2.47, mz + 2.47]) box(boards[0], mx, 1.05, z, 5.4, 0.15, 0.17);
  block(mx, mz - 2.47, 5.4, 0.18);
  block(mx, mz + 2.47, 5.4, 0.18);
  box(boards[0], mx - 2.62, 1.05, mz, 0.15, 0.15, 5.0);
  block(mx - 2.62, mz, 0.16, 5.0);
  for (let i = 0; i < 4; i++) {
    const x = mx + 2.85 + i * 0.27, z = mz + 1.18, height = 0.49 - i * 0.105;
    box(boards[(i + 1) % boards.length], x, height / 2, z, 0.30, height, 1.7);
    floor(x, z, 0.30, 1.7, height);
  }

  function cottage({ x, z, width, depth }, alternate) {
    const y = ground(x, z), eave = 2.7, height = 1.85, run = width / 2 + 0.38;
    const slope = Math.atan2(height, run), slant = Math.hypot(height, run);
    const facade = alternate ? [cream, boards[1], cream] : wall;
    box(stone[2], x, y + 0.20, z, width + 0.3, 0.45, depth + 0.32);
    box(facade[0], x, y + 1.48, z, width, 2.4, depth);
    block(x, z, width, depth);
    for (let i = 0; i < 13; i++) {
      const dx = ((i + 0.5) / 13 - 0.5) * width;
      const gable = height * (1 - Math.abs(dx) / run);
      for (const side of [-1, 1]) box(facade[i % 3], x + dx, y + (2.31 + gable) / 2 + 0.38, z + side * (depth / 2 + 0.018), width / 13 - 0.015, 2.31 + gable, 0.07);
    }
    for (const side of [-1, 1]) {
      for (const end of [-1, 1]) {
        box(timber, x + side * width / 2, y + 1.55, z + end * depth / 2, 0.22, 2.49, 0.24);
        box(timber, x + side * run / 2, y + eave + height * 0.51, z + end * (depth / 2 + 0.33), slant + 0.22, 0.22, 0.23, 0, 0, -side * slope);
      }
      box(timber, x + side * width / 2, y + eave - 0.11, z, 0.20, 0.24, depth + 0.36);
      box(timber, x + side * run / 2, y + eave + height * 0.48, z, slant, 0.16, depth + 0.72, 0, 0, -side * slope);
      for (let row = 0; row < 7; row++) for (let tile = 0; tile < 8; tile++) {
        const u = (row + 0.5) / 7;
        const across = (depth + 0.72) / 8;
        const offset = row % 2 ? 0.08 : -0.08;
        box(roof[(row * 3 + tile * 7 + side + 5) % roof.length], x + side * run * u, y + eave + height * (1 - u) + 0.10,
          z + (tile - 3.5) * across + offset, slant / 7 + 0.072, 0.11, across - 0.02, 0, 0, -side * slope);
      }
    }
    box(roof[2], x, y + eave + height + 0.14, z, 0.25, 0.23, depth + 0.82);
    const front = z + depth / 2;
    box(timber, x, y + 2.69, front + 0.12, width + 0.1, 0.23, 0.24);
    box(timber, x, y + 3.44, front + 0.13, 0.19, 1.39, 0.24);
    box(timber, x - 0.55, y + 1.35, front + 0.08, 1.37, 1.92, 0.20);
    box(latch, x - 0.55, y + 1.31, front + 0.20, 1.08, 1.72, 0.08);
    stamp(puff, gold, x - 0.19, y + 1.25, front + 0.29, 0.13, 0.13, 0.13);
    box(stone[0], x - 0.55, y + 0.17, front + 0.43, 2.0, 0.34, 0.71);
    box(iron, x + 1.3, y + 1.66, front + 0.10, 0.94, 0.93, 0.19);
    box(rune, x + 1.3, y + 1.66, front + 0.21, 0.74, 0.70, 0.05);
    box(timber, x + 1.3, y + 1.66, front + 0.25, 0.083, 0.76, 0.06);
    box(timber, x + 1.3, y + 1.66, front + 0.25, 0.82, 0.079, 0.06);
    box(stone[2], x + run * 0.55, y + 3.60, z - 1.1, 0.62, 1.85, 0.61);
    box(stone[0], x + run * 0.55, y + 4.54, z - 1.1, 0.76, 0.17, 0.75);
    box(dark, x + run * 0.55, y + 4.63, z - 1.1, 0.44, 0.027, 0.43);
  }
  cottage(CAMP.workshop, false);
  cottage(CAMP.lodge, true);

  const { x: rx, z: rz, radius } = CAMP.rune, ry = ground(rx, rz);
  stamp(new THREE.CylinderGeometry(radius - 0.04, radius + 0.12, 0.29, 48), stone[2], rx, ry + 0.037, rz, 1, 1, 1);
  const outer = stoneSector(3.19, radius, Math.PI / 12 - 0.016);
  const inner = stoneSector(1.57, 3.14, Math.PI / 9 - 0.021);
  const middle = new THREE.CylinderGeometry(1.51, 1.52, 0.13, 24);
  for (let i = 0; i < 24; i++) stamp(outer, stone[(i + (i % 7)) % stone.length], rx, ry + 0.19, rz, 1, 1, 1, i * Math.PI / 12);
  for (let i = 0; i < 18; i++) stamp(inner, stone[(i * 2 + 1) % stone.length], rx, ry + 0.164, rz, 1, 1, 1, (i + 0.53) * Math.PI / 9);
  stamp(middle, stone[0], rx, ry + 0.19, rz, 1, 1, 1);
  stamp(new THREE.CylinderGeometry(1.22, 1.31, 0.10, 12), stone[2], rx, ry + 0.296, rz, 1, 1, 1);
  for (const [size, material] of [[6.44, inlay], [2.36, rune]]) stamp(ring, material, rx, ry + (size > 3 ? 0.277 : 0.35), rz, size, size, 0.27, 0, Math.PI / 2);
  for (let i = 0; i < 6; i++) {
    const angle = i * Math.PI / 3;
    stamp(crystal, rune, rx + Math.cos(angle) * 3.59, ry + 0.312, rz + Math.sin(angle) * 3.59, 0.43, 0.075, 0.36, -angle);
    const rotation = Math.PI / 3 - angle;
    for (let j = 0; j < 4; j++) {
      const mid = 2.36 + j * 0.18;
      box(inlay, rx + Math.cos(angle) * mid, ry + 0.252, rz + Math.sin(angle) * mid, 0.31 - j * 0.054, 0.026, 0.046, rotation);
    }
  }
  const waterTime = createBasin(group, meadow.sunDirection);

  function barrel(x, z, scale = 1) {
    const y = ground(x, z);
    stamp(unitPost, boards[3], x, y + 0.48 * scale, z, 0.90 * scale, 0.96 * scale, 0.90 * scale);
    for (const dy of [0.16, 0.74]) stamp(unitPost, iron, x, y + dy * scale, z, 0.96 * scale, 0.08 * scale, 0.96 * scale);
    stamp(unitPost, boards[0], x, y + 0.98 * scale, z, 0.78 * scale, 0.075, 0.78 * scale);
  }
  function crate(x, z, scale = 1) {
    const y = ground(x, z);
    box(boards[1], x, y + 0.45 * scale, z, scale, 0.90 * scale, scale);
    for (const sign of [-1, 1]) box(timber, x, y + (0.45 + sign * 0.35) * scale, z + 0.51 * scale, 1.07 * scale, 0.12 * scale, 0.08);
    box(boards[3], x, y + 0.44 * scale, z + 0.54 * scale, 0.13 * scale, 1.09 * scale, 0.09, 0, 0, 0.77);
  }
  for (const [x, z, size] of [[-10.2, -3.62, 0.95], [-5.74, -4.1, 0.82], [8.8, -1.68, 0.87], [9.9, -2.0, 0.78], [1.72, -11.2, 1.12]]) barrel(x, z, size);
  for (const [x, z, size] of [[-10.6, -4.55, 1.12], [8.8, -7.6, 0.90], [-11.9, -8.7, 0.90], [2.7, -9.6, 0.71]]) crate(x, z, size);

  function bench(x, z, width) {
    const y = ground(x, z);
    box(boards[2], x, y + 0.55, z, width, 0.14, 0.56);
    for (const side of [-1, 1]) box(timber, x + side * (width / 2 - 0.28), y + 0.25, z, 0.14, 0.50, 0.57);
    block(x, z, width, 0.56);
  }
  bench(-11.9, -3.37, 2.65);
  bench(-11.9, -1.39, 2.65);
  const tableX = -11.9, tableZ = -2.35, tableY = ground(tableX, tableZ);
  box(boards[2], tableX, tableY + 0.94, tableZ, 2.78, 0.17, 0.82);
  for (const side of [-1, 1]) box(timber, tableX + side * 1.04, tableY + 0.45, tableZ, 0.18, 0.90, 0.73);
  for (let i = 0; i < 3; i++) stamp(unitPost, i === 1 ? gold : cloth[1], tableX - 0.32 + i * 0.45, tableY + 1.14, tableZ, 0.22, 0.24, 0.22);
  block(tableX, tableZ, 2.78, 0.82);

  const fireX = 9.95, fireZ = 3.45, fireY = ground(fireX, fireZ);
  for (let i = 0; i < 8; i++) {
    const angle = i * Math.PI / 4;
    stamp(puff, stone[i % 3], fireX + Math.sin(angle) * 0.72, fireY + 0.15, fireZ + Math.cos(angle) * 0.72,
      0.45, 0.40, 0.56, angle);
  }
  for (const side of [-1, 1]) box(boards[3], fireX, fireY + 0.09, fireZ, 0.20, 0.18, 1.20, side * 0.72);
  stamp(unitPost, iron, fireX, fireY + 0.65, fireZ, 0.70, 0.48, 0.70);
  stamp(unitPost, dark, fireX, fireY + 0.911, fireZ, 0.58, 0.06, 0.58);
  for (let i = 0; i < 3; i++) {
    const angle = i * Math.PI * 2 / 3;
    stamp(unitPost, timber, fireX + Math.sin(angle) * 0.42, fireY + 0.86, fireZ + Math.cos(angle) * 0.42, 0.12, 1.93, 0.12, angle, -0.40);
  }
  block(fireX, fireZ, 1.31, 1.31);

  const tx = -3.2, tz = -8.90, ty = ground(tx, tz);
  for (const x of [-1.30, 1.30]) for (const z of [-0.82, 0.82]) box(timber, tx + x, ty + 1.18, tz + z, 0.16, 2.36, 0.16);
  for (let i = 0; i < 8; i++) {
    const x = tx + (i - 3.5) * 0.38;
    box(cloth[i % 2], x, ty + 2.36, tz, 0.382, 0.07, 2.14, 0, -0.18);
    box(cloth[i % 2], x, ty + 2.04, tz + 1.048, 0.373, 0.30, 0.08);
  }
  box(boards[2], tx, ty + 0.83, tz + 0.53, 2.73, 0.18, 0.92);
  box(timber, tx, ty + 0.44, tz + 0.48, 2.52, 0.78, 0.47);
  for (let i = 0; i < 5; i++) stamp(puff, i % 2 ? sack : herbs[1], tx - 1.04 + i * 0.46, ty + 1.03, tz + 0.48, 0.32, 0.32, 0.36);
  block(tx, tz + 0.48, 2.73, 1.00);

  for (const [x, z, length] of [[3.76, 4.4, 2.34], [11.0, -0.7, 2.4], [-2.9, 6.35, 2.08]]) {
    const y = ground(x, z);
    box(stone[2], x, y + 0.19, z, 0.89, 0.40, length);
    box(soil, x, y + 0.401, z, 0.65, 0.045, length - 0.3);
    for (const side of [-1, 1]) {
      box(stone[0], x + side * 0.43, y + 0.407, z, 0.16, 0.22, length + 0.16);
      box(stone[1], x, y + 0.408, z + side * (length / 2 - 0.03), 0.83, 0.22, 0.17);
    }
    for (let i = 0; i < 17; i++) {
      const dz = (i / 17 - 0.48) * (length - 0.36), jitter = Math.sin(i * 13.1) * 0.26;
      stamp(crystal, herbs[i % 3], x + jitter, y + 0.57 + Math.abs(jitter) * 0.62, z + dz, 0.25, 0.43 + i % 5 * 0.05, 0.23, i * 2, 0.19, Math.sin(i) * 0.35);
    }
    block(x, z, 0.90, length);
  }

  const water = CAMP.basin;
  const rocks = new THREE.DodecahedronGeometry(0.53, 0);
  for (let i = 0; i < 70; i++) {
    const angle = i / 70 * Math.PI * 2, jitter = Math.sin(i * 2.1) * 0.18 + random() * 0.24;
    const x = water.x + Math.cos(angle) * (water.rx + jitter), z = water.z + Math.sin(angle) * (water.rz + jitter);
    if (onBridge(x, z, 0.45)) continue;
    const y = ground(x, z), size = 0.31 + random() ** 2 * 0.56;
    stamp(rocks, stone[i % stone.length], x, y + size * 0.17, z, size * 1.28, size * 0.76, size, random() * Math.PI);
    if (i % 3 === 0) {
      for (let blade = 0; blade < 5; blade++) {
        const h = 0.37 + random() * 0.47;
        stamp(crystal, herbs[blade % 3], x + (random() - 0.5) * 0.51, y + h * 0.32, z + (random() - 0.5) * 0.51,
          0.085, h, 0.065, random() * Math.PI, random() * 0.50 - 0.25, random() * 0.44 - 0.22);
      }
    }
  }
  for (const [x, z] of [[-1.1, 6.9], [-5.5, -2.9], [3.9, -4.95], [9.5, 5.85]]) {
    const y = ground(x, z);
    box(timber, x, y + 0.89, z, 0.15, 1.78, 0.15);
    box(iron, x, y + 1.69, z, 0.34, 0.41, 0.34);
    box(rune, x, y + 1.69, z, 0.36, 0.22, 0.36);
    stamp(unitPost, iron, x, y + 1.94, z, 0.47, 0.17, 0.47);
    block(x, z, 0.22, 0.22);
  }

  const blade = new THREE.BufferGeometry();
  blade.setAttribute('position', new THREE.Float32BufferAttribute([-0.5, 0, 0, 0.5, 0, 0, 0.24, 0.62, 0.16, -0.17, 0.60, 0.18, 0.28, 1, 0.39], 3));
  blade.setIndex([0, 1, 3, 1, 2, 3, 3, 2, 4]);
  blade.computeVertexNormals();
  const cover = ['#4f6838', '#697f42', '#86923f'].map(color => new THREE.MeshLambertMaterial({ color, side: THREE.DoubleSide }));
  const petals = ['#a88cc2', '#d9af65', '#ecdfad'].map(color => matte(color));
  for (const [cx, cz, spread, count] of [[-2.14, 8.15, 1.85, 55], [2.77, 6.4, 1.68, 41], [-10.45, 8.0, 1.57, 53],
    [-5.42, 7.65, 1.3, 44], [10.8, 5.2, 1.7, 44], [4.63, -7.58, 0.88, 20], [-4.98, -0.26, 0.73, 17], [2.55, -7.8, 1.98, 40]]) {
    for (let i = 0; i < count; i++) {
      const angle = random() * Math.PI * 2, offset = Math.sqrt(random()) * spread;
      const x = cx + Math.cos(angle) * offset, z = cz + Math.sin(angle) * offset * 0.75, y = ground(x, z);
      if (y < WATER_LEVEL || onBridge(x, z, 0.12) || Math.hypot(x - rx, z - rz) < radius + 0.1) continue;
      const h = 0.17 + random() * 0.36;
      for (let n = 0; n < 3; n++) stamp(blade, cover[(i + n) % 3], x + n * 0.035, y, z, 0.045 + random() * 0.075,
        h * (0.55 + random() * 0.47), h, angle + n * 1.7);
      if (i % 8 === 0) stamp(puff, petals[i % 3], x + 0.04, y + h * 0.82, z + 0.04, 0.14, 0.084, 0.14);
    }
  }

  const shade = contactShade(), shadeGeometry = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
  for (const [x, y, z, w, d] of [[rx, ry + 0.018, rz, 10.2, 10.2], [rx, ry + 0.263, rz, 4.8, 4.9],
    [mx, ground(mx, mz) + 0.02, mz, 7.8, 6.7], [CAMP.workshop.x, ground(CAMP.workshop.x, CAMP.workshop.z) + 0.028, CAMP.workshop.z, 8.5, 8.1],
    ...CAMP.targets.map(({ x, z }) => [x, ground(x, z) + 0.02, z, 1.8, 1.8])]) {
    const mesh = new THREE.Mesh(shadeGeometry, shade);
    mesh.position.set(x, y, z);
    mesh.scale.set(w, 1, d);
    group.add(mesh);
  }

  const transform = new THREE.Object3D();
  transform.rotation.order = 'YXZ';
  for (const { geometry, material, transforms } of batches.values()) {
    const mesh = new THREE.InstancedMesh(geometry, material, transforms.length);
    transforms.forEach(([x, y, z, w, h, d, yaw, pitch, roll], i) => {
      transform.position.set(x, y, z);
      transform.scale.set(w, h, d);
      transform.rotation.set(pitch, yaw, roll);
      transform.updateMatrix();
      mesh.setMatrixAt(i, transform.matrix);
    });
    mesh.castShadow = geometry !== blade;
    mesh.receiveShadow = true;
    mesh.computeBoundingSphere();
    group.add(mesh);
  }

  const practice = createPracticeTargets(group, meadow, { timber, sack, cream, iron, gold, unitPost, puff });
  function heightAt(x, z) {
    let height = ground(x, z);
    for (const surface of platforms) if (contains(x, z, surface)) height = Math.max(height, surface.y);
    if (onBridge(x, z)) height = Math.max(height, deckY);
    const plaza = Math.hypot(x - rx, z - rz);
    if (plaza < radius) height = Math.max(height, ry + (plaza < 1.30 ? 0.35 : 0.25));
    return height;
  }
  return {
    ...practice,
    heightAt,
    aimHeightAt(x, z) {
      const surface = heightAt(x, z);
      return basinDistance(x, z) < 1 ? Math.max(surface, WATER_LEVEL) : surface;
    },
    slide(before, next) {
      for (const rect of blocks) if (contains(next.x, before.z, rect, 0.32)) next.x = before.x;
      for (const rect of blocks) if (contains(next.x, next.z, rect, 0.32)) next.z = before.z;
    },
    update(dt) { practice.update(dt); waterTime.value += dt; },
  };
}

function createPracticeTargets(group, meadow, { timber, sack, cream, iron, gold, unitPost, puff }) {
  const painted = new THREE.MeshStandardMaterial({ color: '#50796d', roughness: 0.82 });
  const scarf = new THREE.MeshStandardMaterial({ color: '#8a683e', roughness: 0.82 });
  const targets = CAMP.targets.map(({ x, z }, index) => {
    const ground = meadow.heightAt(x, z), stand = new THREE.Group(), body = new THREE.Group();
    stand.position.set(x, ground, z);
    stand.rotation.y = -0.82 + index * 0.29;
    stand.add(body);
    group.add(stand);
    const add = (parent, geometry, material, x, y, z, sx = 1, sy = 1, sz = 1) => {
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.set(x, y, z);
      mesh.scale.set(sx, sy, sz);
      mesh.castShadow = mesh.receiveShadow = true;
      parent.add(mesh);
      return mesh;
    };
    add(stand, unitPost, iron, 0, 0.08, 0, 1.02, 0.16, 1.02);
    add(body, unitPost, timber, 0, 0.76, 0, 0.23, 1.42, 0.23);
    add(body, puff, sack, 0, 1.21, 0, 1, 0.93, 0.70);
    add(body, puff, cream, 0, 1.84, 0, 0.56, 0.57, 0.53);
    add(body, unitPost, scarf, 0, 1.565, 0, 0.64, 0.18, 0.60);
    add(body, new THREE.BoxGeometry(1.11, 0.15, 0.17), timber, 0, 1.47, -0.07);
    const shield = add(body, new THREE.CylinderGeometry(0.43, 0.44, 0.115, 20), iron, -0.23, 1.18, 0.35);
    shield.rotation.x = Math.PI / 2;
    for (const [radius, depth, color] of [[0.355, 0.425, painted], [0.248, 0.45, cream], [0.149, 0.475, painted], [0.058, 0.50, gold]]) {
      const circle = add(body, new THREE.CylinderGeometry(radius, radius, 0.038, 20), color, -0.23, 1.18, depth);
      circle.rotation.x = Math.PI / 2;
    }
    meadow.obstacles.push({ x, z, radius: 0.56 });
    return { x, z, top: new THREE.Vector3(x, ground + 1.40, z), body, hit: 0 };
  });
  return {
    targets,
    strike(point, radius) {
      const target = targets.find(({ x, z }) => Math.hypot(point.x - x, point.z - z) <= radius);
      if (target) target.hit = 0.8;
      return target;
    },
    update(dt) {
      for (const target of targets) {
        target.hit = Math.max(0, target.hit - dt);
        target.body.rotation.x = Math.sin(target.hit * 22) * target.hit * 0.40;
      }
    },
    reset() {
      for (const target of targets) {
        target.hit = 0;
        target.body.rotation.x = 0;
      }
    },
  };
}
