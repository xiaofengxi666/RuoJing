// 用基础几何体搭出的程序化巫师，动作由代码驱动；换成带骨骼的 GLB 时保留 update 与 staffTip 的约定即可。
import * as THREE from 'three';

function wovenCloak(keeper) {
  const canvas = document.createElement('canvas');
  canvas.width = 256; canvas.height = 256;
  const ctx = canvas.getContext('2d');
  const dye = ctx.createLinearGradient(0, 0, 0, 256);
  dye.addColorStop(0, keeper ? '#6d8871' : '#996e85');
  dye.addColorStop(0.44, keeper ? '#476a54' : '#76435f');
  dye.addColorStop(1, keeper ? '#293d35' : '#4e3348');
  ctx.fillStyle = dye; ctx.fillRect(0, 0, 256, 256);
  for (let x = 0; x < 256; x += 2) {
    ctx.fillStyle = `rgba(${keeper ? '30,43,33' : '55,19,43'},${0.09 + 0.07 * Math.cos(x * Math.PI / 16)})`;
    ctx.fillRect(x, 0, 2, 256);
  }
  ctx.strokeStyle = '#c6ae70'; ctx.lineWidth = 2;
  for (const y of [209, 232, 237]) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(256, y); ctx.stroke(); }
  for (let x = 0; x < 256; x += 16) {
    ctx.beginPath(); ctx.moveTo(x, 218); ctx.lineTo(x + 8, 213); ctx.lineTo(x + 16, 218);
    ctx.lineTo(x + 8, 227); ctx.closePath(); ctx.stroke();
  }
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace;
  return new THREE.MeshStandardMaterial({ map: texture, bumpMap: texture, bumpScale: 0.021, roughness: 0.91, side: THREE.DoubleSide });
}

export function renderPortrait(renderer, wizard, canvas) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#324d43');
  const camera = new THREE.OrthographicCamera(-0.58, 0.58, 0.58, -0.58, 0.1, 10);
  camera.position.set(0.42, 1.94, 3.4);
  camera.lookAt(0, 1.71, 0);
  const key = new THREE.DirectionalLight('#ffe8bf', 2.8);
  key.position.set(-2, 4, 4);
  const portrait = wizard.clone(true);
  portrait.rotation.y = -0.16;
  scene.add(portrait, new THREE.HemisphereLight('#bfd8ff', '#8996ad', 1.65), key);
  renderer.setSize(canvas.width, canvas.height, false);
  renderer.render(scene, camera);
  canvas.getContext('2d').drawImage(renderer.domElement, 0, 0, canvas.width, canvas.height);
}

export function createKeeper() {
  return createWizard(true);
}

// 车床体：轮廓点为 [半径, 高度]，自下而上排列；贴图 v 按高度展开，接缝转到背后。
// deform(v, angle) 就地改顶点位置，用来做布料褶皱、帽檐起伏；改过后重算法线并抹平接缝。
function lathe(points, segments = 32, deform) {
  const geometry = new THREE.LatheGeometry(points.map(([r, y]) => new THREE.Vector2(r, y)), segments).rotateY(Math.PI);
  const position = geometry.getAttribute('position'), uv = geometry.getAttribute('uv'), v = new THREE.Vector3();
  const heights = points.map(point => point[1]), low = Math.min(...heights), span = Math.max(...heights) - low || 1;
  for (let i = 0; i < position.count; i++) {
    v.fromBufferAttribute(position, i);
    uv.setY(i, (v.y - low) / span);
    if (deform) { deform(v, Math.atan2(v.x, v.z)); position.setXYZ(i, v.x, v.y, v.z); }
  }
  if (deform) {
    geometry.computeVertexNormals();
    const normal = geometry.getAttribute('normal'), rows = points.length, last = normal.count - rows;
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    for (let j = 0; j < rows; j++) {
      a.fromBufferAttribute(normal, j).add(b.fromBufferAttribute(normal, last + j)).normalize();
      normal.setXYZ(j, a.x, a.y, a.z); normal.setXYZ(last + j, a.x, a.y, a.z);
    }
  }
  return geometry;
}

// 垂下的布条：顶端在原点，向下渐窄、向后弯，末端剪成燕尾。
function scarfTail(length, width, bend) {
  const geometry = new THREE.PlaneGeometry(width, length, 2, 12).translate(0, -length / 2, 0);
  const position = geometry.getAttribute('position');
  for (let i = 0; i < position.count; i++) {
    const t = -position.getY(i) / length, x = position.getX(i);
    position.setX(i, x * (1 - 0.3 * t));
    if (t > 0.999 && Math.abs(x) < 1e-6) position.setY(i, position.getY(i) + width * 0.4);
    position.setZ(i, -bend * t * t + Math.sin(t * 8) * 0.012 + Math.abs(x) * 0.25 * t);
  }
  geometry.computeVertexNormals();
  return geometry;
}

export function createWizard(keeper = false) {
  const group = new THREE.Group();
  const body = new THREE.Group();
  group.add(body);
  const mat = (color, roughness = 0.8, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness, ...extra });
  const robeColor = wovenCloak(keeper), trim = mat('#d6a85c', 0.5), skin = mat('#dcb08e', 0.72), wood = mat('#6e4934', 0.75);
  const leather = mat('#5e4535', 0.7), sole = mat('#3a2c25', 0.9), cloth = mat(keeper ? '#3b4a43' : '#384653', 0.9);
  const scarf = mat(keeper ? '#d2b06a' : '#e9cb9b', 0.88, { side: THREE.DoubleSide }), hair = mat(keeper ? '#a96f45' : '#b88460', 0.62);
  const add = (parent, geometry, material, x = 0, y = 0, z = 0) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };
  const ball = new THREE.SphereGeometry(1, 20, 14);
  const blob = (parent, material, [x, y, z], [sx, sy, sz], [rx = 0, ry = 0, rz = 0] = []) => {
    const mesh = add(parent, ball, material, x, y, z);
    mesh.scale.set(sx, sy, sz); mesh.rotation.set(rx, ry, rz);
    return mesh;
  };
  // 长袍：下摆外翻成一圈厚边，腰线以下按角度起伏出七道褶。
  const robe = add(body, lathe([[0.3, 0.335], [0.372, 0.3], [0.381, 0.336], [0.352, 0.42], [0.302, 0.56], [0.247, 0.71],
    [0.207, 0.83], [0.222, 0.95], [0.254, 1.05], [0.27, 1.14], [0.222, 1.25], [0.12, 1.31], [0, 1.33]], 40, (v, angle) => {
    const t = THREE.MathUtils.clamp((0.86 - v.y) / 0.56, 0, 1), fold = 1 + 0.055 * t * Math.sin(angle * 7);
    v.x *= fold; v.z *= fold; v.y += 0.012 * t * Math.cos(angle * 7);
  }), robeColor);
  // 腰带、方扣与挂在左后腰的皮包。
  add(body, new THREE.TorusGeometry(0.212, 0.03, 10, 32).rotateX(Math.PI / 2), trim, 0, 0.83, 0);
  const buckle = add(body, new THREE.TorusGeometry(0.042, 0.013, 6, 4), trim, 0, 0.83, 0.238);
  buckle.rotation.z = Math.PI / 4;
  const satchel = new THREE.Group();
  satchel.position.set(-0.2, 0.71, -0.2); satchel.rotation.y = -0.82;
  body.add(satchel);
  blob(satchel, leather, [0, 0, 0], [0.12, 0.105, 0.06]);
  blob(satchel, mat('#4f3a2d', 0.75), [0, 0.04, 0.012], [0.125, 0.065, 0.062], [0.12, 0, 0]);
  add(satchel, new THREE.SphereGeometry(0.02, 10, 8), trim, 0, 0.005, 0.07);
  add(satchel, new THREE.TorusGeometry(0.03, 0.008, 6, 12), leather, 0, 0.11, 0);
  // 披肩：盖住肩头，下缘剪成六片圆弧。
  const mantle = add(body, lathe([[0.35, 0.955], [0.376, 0.985], [0.37, 1.04], [0.335, 1.12], [0.255, 1.21], [0.15, 1.285], [0.095, 1.31]], 40,
    (v, angle) => {
      const t = THREE.MathUtils.clamp((1.06 - v.y) / 0.1, 0, 1), wave = Math.cos(angle * 6);
      v.y += t * 0.03 * wave; v.x *= 1 + t * 0.025 * wave; v.z *= 1 + t * 0.025 * wave;
    }), robeColor);
  mantle.scale.z = 0.9;
  // 围巾：一圈厚领、右前方打结，两条燕尾垂在胸前。
  const collar = add(body, new THREE.TorusGeometry(0.13, 0.05, 12, 28).rotateX(Math.PI / 2), scarf, 0, 1.305, 0);
  collar.scale.y = 0.8;
  blob(body, scarf, [0.07, 1.285, 0.165], [0.05, 0.044, 0.04]);
  const ribbon = new THREE.Group();
  ribbon.position.set(0.08, 1.275, 0.2);
  body.add(ribbon);
  add(ribbon, scarfTail(0.33, 0.095, 0.02), scarf, -0.02, 0, 0).rotation.set(0, -0.2, 0.08);
  add(ribbon, scarfTail(0.26, 0.085, 0.02), scarf, 0.035, 0, -0.012).rotation.set(0, -0.35, -0.16);

  const legs = [-1, 1].map(side => {
    const leg = new THREE.Group(); leg.position.set(side * 0.13, 0.58, 0); group.add(leg);
    add(leg, new THREE.CylinderGeometry(0.072, 0.066, 0.32, 14), cloth, 0, -0.16);
    add(leg, new THREE.CylinderGeometry(0.079, 0.071, 0.2, 14), leather, 0, -0.41);
    add(leg, new THREE.CylinderGeometry(0.09, 0.087, 0.045, 14), mat('#73553f', 0.7), 0, -0.31);
    blob(leg, leather, [0, -0.515, 0.04], [0.086, 0.066, 0.135], [-0.12, 0, 0]);
    blob(leg, sole, [0, -0.562, 0.035], [0.09, 0.022, 0.14]);
    return leg;
  });
  const head = new THREE.Group();
  head.position.y = 1.46;
  head.scale.setScalar(1.22);
  body.add(head);
  blob(head, skin, [0, -0.005, 0.012], [0.175, 0.184, 0.167]);
  for (const side of [-1, 1]) blob(head, skin, [side * 0.165, -0.02, 0.01], [0.03, 0.045, 0.034], [0, 0, side * 0.2]);
  // 头发：后脑整块，额前一排刘海，两侧垂到下颌的鬓发，脑后几缕短发。
  blob(head, hair, [0, 0.022, -0.035], [0.183, 0.18, 0.165]);
  blob(head, hair, [0, -0.055, -0.075], [0.168, 0.13, 0.12]);
  for (let i = 0; i < 5; i++) {
    const k = i - 2;
    blob(head, hair, [k * 0.054, 0.104 - Math.abs(k) * 0.014, 0.128 - Math.abs(k) * 0.03], [0.05, 0.068, 0.036], [-0.42, k * 0.18, -k * 0.3]);
  }
  for (const side of [-1, 1]) {
    blob(head, hair, [side * 0.163, -0.04, 0.03], [0.036, 0.105, 0.05], [0.1, 0, side * 0.1]);
    blob(head, hair, [side * 0.158, -0.135, 0.04], [0.03, 0.038, 0.034], [0, 0, side * 0.35]);
  }
  for (let i = 0; i < 4; i++) blob(head, hair, [(i - 1.5) * 0.072, -0.135 + Math.abs(i - 1.5) * 0.02, -0.12], [0.05, 0.07, 0.045], [0.3, 0, (i - 1.5) * 0.3]);
  // 五官：带虹膜和双高光的大眼、眉毛、腮红、小鼻头和一道浅笑。
  const eye = mat('#22323d', 0.35), iris = mat('#557f86', 0.35), shine = new THREE.MeshBasicMaterial({ color: '#fbfff6' });
  const brow = mat(keeper ? '#7d4f33' : '#8a5c40', 0.7), blush = mat('#d88674', 0.8), lip = mat('#8f4f45', 0.6);
  for (const side of [-1, 1]) {
    blob(head, eye, [side * 0.066, -0.005, 0.153], [0.027, 0.039, 0.014]);
    blob(head, iris, [side * 0.066, -0.017, 0.158], [0.019, 0.021, 0.01]);
    blob(head, shine, [side * 0.066 - 0.008, 0.011, 0.165], [0.01, 0.011, 0.005]);
    blob(head, shine, [side * 0.066 + 0.009, -0.024, 0.166], [0.004, 0.004, 0.003]);
    blob(head, brow, [side * 0.07, 0.056, 0.152], [0.026, 0.006, 0.006], [0, 0, side * -0.12]);
    blob(head, blush, [side * 0.104, -0.055, 0.137], [0.026, 0.014, 0.008], [0, side * 0.6, 0]);
  }
  blob(head, skin, [0, -0.042, 0.172], [0.014, 0.011, 0.009]);
  add(head, new THREE.TorusGeometry(0.016, 0.0038, 6, 12, Math.PI).rotateZ(Math.PI), lip, 0, -0.072, 0.162).rotation.x = -0.25;
  // 尖帽：帽檐前低后翘、边缘微微起伏；帽身弯向右后方，末端垂下一颗铃铛。
  const brim = add(head, lathe([[0.215, 0.118], [0.33, 0.112], [0.405, 0.118], [0.428, 0.133], [0.415, 0.146], [0.33, 0.136], [0.215, 0.14]], 48,
    (v, angle) => {
      const reach = Math.max(0, Math.hypot(v.x, v.z) - 0.2);
      v.y += reach * (0.14 - 0.1 * Math.cos(angle)) + 0.008 * Math.sin(angle * 5) * reach / 0.22;
    }), robeColor);
  brim.position.y = 0.005;
  const crown = lathe([[0.252, 0], [0.236, 0.07], [0.205, 0.15], [0.16, 0.26], [0.115, 0.36], [0.072, 0.45], [0.036, 0.52], [0.012, 0.56], [0, 0.57]], 36,
    (v, angle) => {
      const t = v.y / 0.57, dent = 1 + 0.035 * Math.sin(angle * 3 + t * 5) * (1 - t);
      v.x = v.x * dent + t * t * 0.22; v.z = v.z * dent - 0.13 * t * t; v.y -= t ** 4 * 0.17;
    });
  add(head, crown, robeColor, 0, 0.155);
  add(head, lathe([[0.257, 0], [0.252, 0.04], [0.246, 0.058]], 36), scarf, 0, 0.16);
  for (const [y, r] of [[0.166, 0.257], [0.218, 0.249]]) add(head, new THREE.TorusGeometry(r, 0.009, 8, 36).rotateX(Math.PI / 2), trim, 0, y, 0);
  const badge = add(head, new THREE.OctahedronGeometry(0.046), trim, 0.085, 0.193, 0.235);
  badge.scale.set(1, 1.45, 0.42); badge.rotation.y = 0.35;
  const hatBell = new THREE.Group();
  hatBell.position.set(0.22, 0.57, -0.13);
  head.add(hatBell);
  add(hatBell, new THREE.CylinderGeometry(0.003, 0.003, 0.06, 4), leather, 0, -0.03);
  add(hatBell, lathe([[0.03, -0.11], [0.028, -0.095], [0.02, -0.07], [0.006, -0.058], [0, -0.056]], 16), trim);
  add(hatBell, new THREE.SphereGeometry(0.008, 8, 6), leather, 0, -0.112);
  // 手臂：喇叭袖口、金色袖边，手掌带一截拇指。
  const arm = side => {
    const pivot = new THREE.Group();
    pivot.position.set(side * 0.27, 1.13, 0);
    body.add(pivot);
    add(pivot, lathe([[0.122, -0.5], [0.126, -0.47], [0.104, -0.34], [0.084, -0.16], [0.077, -0.02], [0.05, 0.05], [0, 0.07]], 24), robeColor);
    add(pivot, new THREE.TorusGeometry(0.12, 0.016, 8, 24).rotateX(Math.PI / 2), trim, 0, -0.48, 0);
    blob(pivot, skin, [0, -0.555, 0], [0.058, 0.066, 0.052]);
    blob(pivot, skin, [-side * 0.04, -0.54, 0.035], [0.02, 0.032, 0.02], [0.3, 0, side * 0.5]);
    return pivot;
  };
  const leftArm = arm(-1), rightArm = arm(1);
  // 法杖：木杖身带握把缠绳，顶端金环里悬一颗光核，金环下挂一条小布幡。
  const staff = new THREE.Group();
  staff.position.set(0, -0.56, 0);
  rightArm.add(staff);
  add(staff, new THREE.CylinderGeometry(0.026, 0.034, 1.75, 10), wood, 0, 0.35, 0);
  blob(staff, wood, [0, -0.53, 0], [0.036, 0.03, 0.036]);
  for (let i = 0; i < 6; i++) add(staff, new THREE.TorusGeometry(0.035, 0.009, 6, 12).rotateX(Math.PI / 2 - 0.25), leather, 0, -0.06 + i * 0.03, 0);
  for (const y of [0.23, 1.02, 1.08]) add(staff, new THREE.CylinderGeometry(0.04, 0.04, 0.03, 12), trim, 0, y);
  add(staff, lathe([[0.03, 1.1], [0.05, 1.13], [0.028, 1.15]], 14), trim);
  const crownRing = add(staff, new THREE.TorusGeometry(0.16, 0.02, 8, 32), trim, 0, 1.3);
  crownRing.scale.y = 1.25; crownRing.rotation.z = -0.18;
  for (const side of [-1, 1]) {
    const prong = add(staff, new THREE.ConeGeometry(0.016, 0.06, 6), trim, side * 0.12, 1.3 - side * 0.022, 0);
    prong.rotation.z = side * Math.PI / 2 - 0.18;
  }
  const orbMaterial = new THREE.MeshBasicMaterial({ color: '#ffb347' });
  const orb = add(staff, new THREE.OctahedronGeometry(0.075), orbMaterial, 0, 1.3, 0);
  orb.castShadow = false;
  const pennant = new THREE.Group();
  pennant.position.set(0.035, 1.07, 0);
  staff.add(pennant);
  add(pennant, scarfTail(0.2, 0.05, 0.03), scarf).rotation.y = Math.PI / 2;

  let stride = 0, cast = 0, breath = 0;
  const tip = new THREE.Vector3(), glow = new THREE.Color();
  return {
    group,
    staffTip() { return orb.getWorldPosition(tip); },
    setSpellColor(color) { glow.set(color); },
    // speed 水平速度；airborne 是否离地；casting 是否抬杖；charge 0..1 蓄力量。
    update(dt, { speed = 0, airborne = false, casting = false, charge = 0 }) {
      const moving = Math.min(1, speed / 5);
      stride += dt * (3 + speed * 1.15) * (airborne ? 0.3 : 1);
      breath += dt;
      cast += ((casting ? 1 : 0) - cast) * Math.min(1, dt * 12);
      const swing = Math.sin(stride) * moving, flutter = Math.sin(breath * 2.4 + stride * 0.2);
      legs[0].rotation.x = swing * 0.62; legs[1].rotation.x = -swing * 0.62;
      ribbon.rotation.x = -0.08 - flutter * 0.05 - moving * 0.35;
      ribbon.rotation.z = flutter * 0.06;
      pennant.rotation.z = 0.1 + Math.sin(breath * 3.1) * 0.15 + moving * 0.3;
      hatBell.rotation.z = Math.sin(breath * 2.2) * 0.12 + swing * 0.2;
      hatBell.rotation.x = moving * 0.3;
      body.position.y = Math.abs(Math.cos(stride)) * 0.05 * moving + Math.sin(breath * 1.6) * 0.008;
      body.rotation.x = moving * 0.13 - cast * 0.08;
      body.rotation.z = swing * 0.035;
      robe.scale.set(1 + swing * 0.03, 1, 1 - swing * 0.03);
      head.rotation.x = -moving * 0.08 - cast * 0.12;
      head.rotation.y = Math.sin(breath * 0.5) * 0.06 * (1 - moving);
      leftArm.rotation.x = swing * 0.6 - (airborne ? 0.7 : 0);
      leftArm.rotation.z = -0.12 - (airborne ? 0.5 : 0);
      rightArm.rotation.x = -0.35 - swing * 0.25 * (1 - cast) - cast * (1.45 + charge * 0.35);
      rightArm.rotation.z = 0.1 + cast * 0.15;
      // 手臂抬起时法杖保持指向前上方：杖身相对竖直方向的倾角 = 期望倾角 - 手臂转角。
      staff.rotation.x = 0.22 + cast * 0.85 - rightArm.rotation.x;
      staff.rotation.z = -0.41 - cast * 0.12;
      orbMaterial.color.copy(glow).multiplyScalar(1.2 + cast * 1.2 + charge * 3 + Math.sin(breath * 5) * 0.12);
      orb.scale.setScalar(1 + charge * 0.9);
      orb.rotation.y = breath * 0.8;
    },
  };
}
