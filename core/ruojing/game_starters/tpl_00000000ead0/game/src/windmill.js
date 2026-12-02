import * as THREE from 'three';
import { CAMP } from './camp.js';

export function createWindmill(scene, meadow, heightAt) {
  const mill = new THREE.Group();
  const { x, z } = CAMP.mill;
  mill.position.set(x, heightAt(x, z), z);
  mill.rotation.y = -0.25;
  mill.scale.setScalar(0.86);
  scene.add(mill);
  meadow.obstacles.push({ x, z, radius: 2.45 });
  const paint = color => new THREE.MeshStandardMaterial({ color, roughness: 0.9 });
  const plaster = paint('#ddd2b9'), timber = paint('#604638'), stone = paint('#949594');
  const roof = paint('#426d6a'), copper = paint('#baa171'), windowGlass = paint('#385755');
  function add(parent, geometry, material, x, y, z) {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z); mesh.castShadow = mesh.receiveShadow = true; parent.add(mesh);
    return mesh;
  }
  const drum = (base, tip, height, y, material) =>
    add(mill, new THREE.CylinderGeometry(tip, base, height, 18), material, 0, y, 0);
  drum(2.22, 2.10, 1.26, 0.48, stone);
  drum(2.08, 1.41, 4.65, 3.35, plaster);
  for (const [r, y, height] of [[2.09, 1.16, 0.16], [1.77, 3.55, 0.15], [1.49, 5.55, 0.22]]) {
    drum(r + 0.025, r, height, y, timber);
  }
  for (let i = 0; i < 10; i++) {
    const a = i * Math.PI / 5, rib = add(mill, new THREE.BoxGeometry(0.14, 4.55, 0.105), timber,
      Math.sin(a) * 1.76, 3.34, Math.cos(a) * 1.76);
    rib.rotation.order = 'YXZ'; rib.rotation.set(-0.145, a, 0, 'YXZ');
  }
  const door = add(mill, new THREE.BoxGeometry(0.92, 1.81, 0.15), timber, 0.2, 0.96, 2.04);
  add(door, new THREE.BoxGeometry(0.66, 1.46, 0.03), roof, 0, -0.07, 0.09);
  for (const a of [-0.83, 0.84, 2.28, -2.4]) {
    const frame = add(mill, new THREE.BoxGeometry(0.64, 1.02, 0.1), timber, Math.sin(a) * 1.67, 4.14, Math.cos(a) * 1.67);
    frame.rotation.y = a;
    add(frame, new THREE.BoxGeometry(0.47, 0.82, 0.03), windowGlass, 0, 0, 0.061);
    add(frame, new THREE.BoxGeometry(0.045, 0.83, 0.02), plaster, 0, 0, 0.082);
    add(frame, new THREE.BoxGeometry(0.47, 0.05, 0.02), plaster, 0, 0.12, 0.083);
  }
  for (let i = 0; i < 6; i++) {
    const lower = 1.91 * (1 - i / 6), upper = 1.91 * (1 - (i + 1) / 6);
    drum(lower, upper, 0.36, 5.83 + i * 0.32, i % 2 ? roof : paint('#658780'));
  }
  drum(0.075, 0.052, 0.68, 7.72, copper);

  const sails = new THREE.Group();
  sails.position.set(0, 4.72, 1.92); sails.rotation.z = 0.36; mill.add(sails);
  const canvas = document.createElement('canvas'); canvas.width = 96; canvas.height = 256;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#e1cfac'; ctx.fillRect(0, 0, 96, 256);
  ctx.fillStyle = '#638579'; ctx.fillRect(0, 13, 96, 13); ctx.fillRect(0, 29, 96, 4);
  for (let i = 0; i < 256; i += 19) { ctx.fillStyle = '#b8a482'; ctx.fillRect(0, i, 96, 1); }
  const fabric = new THREE.CanvasTexture(canvas); fabric.colorSpace = THREE.SRGBColorSpace;
  const sailcloth = new THREE.MeshStandardMaterial({ map: fabric, side: THREE.DoubleSide, roughness: 1 });
  const cloth = new THREE.PlaneGeometry(0.87, 2.87, 3, 8), pos = cloth.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const u = cloth.attributes.uv.getX(i), v = cloth.attributes.uv.getY(i);
    pos.setXYZ(i, pos.getX(i) * (0.66 + v * 0.34), pos.getY(i) + u * 0.23,
      0.20 * Math.sin(u * Math.PI) * Math.sin(v * Math.PI) - u * 0.16);
  }
  cloth.computeVertexNormals();
  const spar = new THREE.BoxGeometry(0.10, 4.03, 0.12);
  for (let i = 0; i < 4; i++) {
    const arm = new THREE.Group(); arm.rotation.z = i * Math.PI / 2; sails.add(arm);
    add(arm, spar, timber, 0, 2.0, 0);
    add(arm, cloth, sailcloth, 0.45, 2.50, 0.02);
  }
  add(sails, new THREE.SphereGeometry(0.21, 12, 8), copper, 0, 0, 0.085);
  return sails;
}
