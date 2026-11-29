// 用基础几何体搭出的程序化巫师，动作由代码驱动；换成带骨骼的 GLB 时保留 update 与 staffTip 的约定即可。
import * as THREE from 'three';

function wovenCloak() {
  const canvas = document.createElement('canvas');
  canvas.width = 256; canvas.height = 256;
  const ctx = canvas.getContext('2d');
  const dye = ctx.createLinearGradient(0, 0, 0, 256);
  dye.addColorStop(0, '#608888'); dye.addColorStop(0.44, '#466d73'); dye.addColorStop(1, '#284755');
  ctx.fillStyle = dye; ctx.fillRect(0, 0, 256, 256);
  for (let x = 0; x < 256; x += 2) {
    ctx.fillStyle = 'rgba(12,37,48,' + (0.06 + 0.09 * Math.cos(x * Math.PI / 16)) + ')';
    ctx.fillRect(x, 0, 2, 256);
  }
  ctx.strokeStyle = '#c6ae70'; ctx.lineWidth = 2;
  for (const y of [209, 232, 237]) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(256, y); ctx.stroke(); }
  for (let x = 0; x < 256; x += 16) {
    ctx.beginPath(); ctx.moveTo(x, 218); ctx.lineTo(x + 8, 213); ctx.lineTo(x + 16, 218);
    ctx.lineTo(x + 8, 227); ctx.closePath(); ctx.stroke();
  }
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace;
  return new THREE.MeshStandardMaterial({ map: texture, roughness: 0.91, side: THREE.DoubleSide });
}

export function createWizard() {
  const group = new THREE.Group();
  const body = new THREE.Group();
  group.add(body);
  const lambert = color => new THREE.MeshLambertMaterial({ color });
  const robeColor = wovenCloak(), trim = lambert('#d4a65c'), skin = lambert('#d2aa87'), wood = lambert('#714c38');
  const leather = lambert('#684031'), scarf = lambert('#ab5139'), hair = lambert('#d3cdc0');
  const add = (parent, geometry, material, x = 0, y = 0, z = 0) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };

  const profile = [[0.37, 0.3], [0.35, 0.36], [0.27, 0.62], [0.2, 0.82], [0.25, 1.02], [0.27, 1.16], [0.11, 1.3], [0, 1.32]];
  const robe = add(body, new THREE.LatheGeometry(profile.map(([r, y]) => new THREE.Vector2(r, y)), 14), robeColor);
  add(body, new THREE.TorusGeometry(0.215, 0.035, 6, 16).rotateX(Math.PI / 2), trim, 0, 0.82, 0);
  const mantle = add(body, new THREE.LatheGeometry([[0.33, 0.98], [0.37, 1.04], [0.34, 1.18], [0.17, 1.32]]
    .map(([r, y]) => new THREE.Vector2(r, y)), 20), robeColor);
  mantle.scale.z = 0.87;
  add(body, new THREE.TorusGeometry(0.15, 0.067, 8, 18).rotateX(Math.PI / 2), scarf, 0, 1.31, 0);
  const ribbon = add(body, new THREE.BoxGeometry(0.135, 0.46, 0.033), scarf, 0.085, 1.08, -0.255);
  ribbon.rotation.z = -0.31; ribbon.rotation.x = 0.28;
  const satchel = add(body, new THREE.SphereGeometry(1, 10, 8), leather, -0.225, 0.73, -0.12);
  satchel.scale.set(0.15, 0.15, 0.11);
  add(body, new THREE.SphereGeometry(0.027, 8, 6), trim, -0.245, 0.73, -0.225);
  const legs = [-1, 1].map(side => {
    const leg = new THREE.Group(); leg.position.set(side * 0.13, 0.58, 0); group.add(leg);
    add(leg, new THREE.CylinderGeometry(0.075, 0.066, 0.31, 10), lambert('#384653'), 0, -0.15);
    add(leg, new THREE.CylinderGeometry(0.084, 0.068, 0.23, 10), leather, 0, -0.40);
    const boot = add(leg, new THREE.SphereGeometry(1, 12, 8), leather, 0, -0.50, 0.04);
    boot.scale.set(0.09, 0.07, 0.15);
    return leg;
  });

  const head = new THREE.Group();
  head.position.y = 1.46;
  body.add(head);
  add(head, new THREE.SphereGeometry(0.17, 14, 10), skin);
  const hairCap = add(head, new THREE.SphereGeometry(0.175, 14, 10), hair, 0, 0.015, -0.042);
  hairCap.scale.set(1.02, 1.04, 0.89);
  for (let i = 0; i < 5; i++) {
    const lock = add(head, new THREE.SphereGeometry(1, 8, 6), hair, (i - 2) * 0.058, -0.06, -0.13 + Math.abs(i - 2) * 0.035);
    lock.scale.set(0.053, 0.12 + 0.025 * Math.cos(i), 0.07);
  }
  add(head, new THREE.ConeGeometry(0.13, 0.36, 8).rotateX(Math.PI), lambert('#f3f1ea'), 0, -0.2, 0.09);
  add(head, new THREE.CylinderGeometry(0.4, 0.42, 0.035, 18), robeColor, 0, 0.11, 0);
  const crown = new THREE.LatheGeometry([[0.25, 0], [0.205, 0.14], [0.13, 0.34], [0.062, 0.46], [0.014, 0.55], [0, 0.56]]
    .map(([r, y]) => new THREE.Vector2(r, y)), 18);
  const vertices = crown.getAttribute('position');
  for (let i = 0; i < vertices.count; i++) {
    const t = vertices.getY(i) / 0.56;
    vertices.setXYZ(i, vertices.getX(i) + t * t * 0.21, vertices.getY(i) - t ** 5 * 0.15, vertices.getZ(i) - 0.12 * t * t);
  }
  crown.computeVertexNormals(); add(head, crown, robeColor, 0, 0.13);
  add(head, new THREE.TorusGeometry(0.245, 0.03, 6, 16).rotateX(Math.PI / 2), trim, 0, 0.15, 0);

  const arm = side => {
    const pivot = new THREE.Group();
    pivot.position.set(side * 0.27, 1.13, 0);
    body.add(pivot);
    add(pivot, new THREE.ConeGeometry(0.12, 0.56, 8), robeColor, 0, -0.26, 0).rotation.z = Math.PI;
    add(pivot, new THREE.SphereGeometry(0.065, 8, 6), skin, 0, -0.56, 0);
    return pivot;
  };
  const leftArm = arm(-1), rightArm = arm(1);
  const staff = new THREE.Group();
  staff.position.set(0, -0.56, 0);
  rightArm.add(staff);
  add(staff, new THREE.CylinderGeometry(0.028, 0.036, 1.75, 7), wood, 0, 0.35, 0);
  for (const y of [0.23, 0.32, 1.02, 1.08]) add(staff, new THREE.CylinderGeometry(0.043, 0.043, 0.035, 9), trim, 0, y);
  const crownRing = add(staff, new THREE.TorusGeometry(0.16, 0.022, 6, 22), trim, 0, 1.27);
  crownRing.scale.y = 1.3; crownRing.rotation.z = -0.18;
  const orbMaterial = new THREE.MeshBasicMaterial({ color: '#ffb347' });
  const orb = add(staff, new THREE.OctahedronGeometry(0.081), orbMaterial, 0, 1.28, 0);
  orb.castShadow = false;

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
      const swing = Math.sin(stride) * moving;
      legs[0].rotation.x = swing * 0.62; legs[1].rotation.x = -swing * 0.62;
      ribbon.rotation.z = -0.34 - Math.sin(breath * 2.4 + stride * 0.2) * 0.09 - moving * 0.19;
      body.position.y = Math.abs(Math.cos(stride)) * 0.05 * moving + Math.sin(breath * 1.6) * 0.008;
      body.rotation.x = moving * 0.13 - cast * 0.08;
      body.rotation.z = swing * 0.035;
      robe.scale.set(1 + swing * 0.03, 1, 1 - swing * 0.03);
      head.rotation.x = -moving * 0.08 - cast * 0.12;
      leftArm.rotation.x = swing * 0.6 - (airborne ? 0.7 : 0);
      leftArm.rotation.z = -0.12 - (airborne ? 0.5 : 0);
      rightArm.rotation.x = -0.35 - swing * 0.25 * (1 - cast) - cast * (1.45 + charge * 0.35);
      rightArm.rotation.z = 0.1 + cast * 0.15;
      // 手臂抬起时法杖保持指向前上方：杖身相对竖直方向的倾角 = 期望倾角 - 手臂转角。
      staff.rotation.x = 0.22 + cast * 0.85 - rightArm.rotation.x;
      staff.rotation.z = -0.41 - cast * 0.12;
      orbMaterial.color.copy(glow).multiplyScalar(1.2 + cast * 1.2 + charge * 3 + Math.sin(breath * 5) * 0.12);
      orb.scale.setScalar(1 + charge * 0.9);
    },
  };
}
