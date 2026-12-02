// 程序化低多边形模型：每个部件带顶点色，合并成一份几何体后交给 InstancedMesh 批量绘制。
import * as THREE from 'three'

const euler = new THREE.Euler()
const quat = new THREE.Quaternion()

export function at(x, y, z, rx = 0, ry = 0, rz = 0, sx = 1, sy = sx, sz = sx) {
  quat.setFromEuler(euler.set(rx, ry, rz))
  return new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), quat, new THREE.Vector3(sx, sy, sz))
}

export function part(geometry, color, matrix) {
  const g = geometry.index ? geometry.toNonIndexed() : geometry
  if (matrix) g.applyMatrix4(matrix)
  const c = new THREE.Color(color)
  const colors = new Float32Array(g.attributes.position.count * 3)
  for (let i = 0; i < colors.length; i += 3) { colors[i] = c.r; colors[i + 1] = c.g; colors[i + 2] = c.b }
  g.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  for (const name of Object.keys(g.attributes)) if (!['position', 'normal', 'color'].includes(name)) g.deleteAttribute(name)
  return g
}

export function merge(parts) {
  const out = new THREE.BufferGeometry()
  for (const name of ['position', 'normal', 'color']) {
    const total = parts.reduce((sum, p) => sum + p.attributes[name].array.length, 0)
    const array = new Float32Array(total)
    let offset = 0
    for (const p of parts) { array.set(p.attributes[name].array, offset); offset += p.attributes[name].array.length }
    out.setAttribute(name, new THREE.BufferAttribute(array, 3))
  }
  out.computeBoundingSphere()
  return out
}

const box = (w, h, d) => new THREE.BoxGeometry(w, h, d)
const ball = (r, w = 10, h = 8) => new THREE.SphereGeometry(r, w, h)

// 巡防队员，面朝 -Z（前进方向）。
export function soldierGeometry() {
  return merge([
    part(box(0.12, 0.34, 0.14), '#1d2a44', at(-0.08, 0.17, 0)),
    part(box(0.12, 0.34, 0.14), '#1d2a44', at(0.08, 0.17, 0)),
    part(new THREE.CapsuleGeometry(0.17, 0.22, 3, 8), '#2f6fe0', at(0, 0.55, 0)),
    part(box(0.36, 0.24, 0.26), '#1f3f86', at(0, 0.6, 0)),
    part(ball(0.14), '#f1c49c', at(0, 0.88, 0)),
    part(new THREE.SphereGeometry(0.165, 10, 6, 0, Math.PI * 2, 0, Math.PI / 2), '#2b5fe0', at(0, 0.9, 0)),
    part(box(0.36, 0.03, 0.36), '#244fb8', at(0, 0.9, 0)),
    part(box(0.07, 0.08, 0.52), '#1b1d22', at(0.13, 0.6, -0.26)),
    part(box(0.05, 0.05, 0.16), '#f7c240', at(0.13, 0.6, -0.56)),
  ])
}

// 雾尸，弓背前探，面朝 +Z（迎向小队）。
export function zombieGeometry() {
  return merge([
    part(box(0.13, 0.4, 0.16), '#3a3d42', at(-0.09, 0.2, 0)),
    part(box(0.13, 0.4, 0.16), '#3a3d42', at(0.09, 0.2, 0)),
    part(box(0.42, 0.48, 0.28), '#62735f', at(0, 0.62, 0.04, 0.38)),
    part(box(0.3, 0.12, 0.3), '#4b3a34', at(0, 0.42, 0.02)),
    part(box(0.27, 0.27, 0.27), '#a3b58c', at(0, 0.96, 0.17, 0.2)),
    part(box(0.06, 0.05, 0.03), '#d63a2c', at(-0.06, 0.98, 0.31)),
    part(box(0.06, 0.05, 0.03), '#d63a2c', at(0.06, 0.98, 0.31)),
    part(box(0.1, 0.1, 0.5), '#93a77f', at(-0.25, 0.78, 0.3, -0.15)),
    part(box(0.1, 0.1, 0.5), '#93a77f', at(0.25, 0.78, 0.3, -0.25)),
  ])
}

// 首领由躯干和两条可动手臂组成，以便做举臂重击。
export function bossParts() {
  const iron = '#5d626b', dark = '#3b3f46', plate = '#8f2c24', skin = '#7c8a72'
  const body = merge([
    part(box(0.55, 1.2, 0.6), dark, at(-0.42, 0.6, 0)),
    part(box(0.55, 1.2, 0.6), dark, at(0.42, 0.6, 0)),
    part(box(1.5, 0.5, 0.9), plate, at(0, 1.35, 0)),
    part(box(1.9, 1.5, 1.1), skin, at(0, 2.3, 0.05, 0.12)),
    part(box(1.3, 0.9, 0.3), plate, at(0, 2.2, 0.6, 0.12)),
    part(box(0.9, 0.75, 0.8), skin, at(0, 3.35, 0.35, 0.2)),
    part(box(1.0, 0.32, 0.72), iron, at(0, 3.0, 0.5, 0.2)),
    part(box(0.12, 0.14, 0.1), '#e8e1c8', at(-0.3, 3.08, 0.9)),
    part(box(0.12, 0.14, 0.1), '#e8e1c8', at(0, 3.08, 0.92)),
    part(box(0.12, 0.14, 0.1), '#e8e1c8', at(0.3, 3.08, 0.9)),
    part(box(0.8, 0.5, 0.9), plate, at(-1.15, 3.0, 0, 0, 0, 0.3)),
    part(box(0.8, 0.5, 0.9), plate, at(1.15, 3.0, 0, 0, 0, -0.3)),
    part(new THREE.ConeGeometry(0.16, 0.6, 6), iron, at(-1.3, 3.45, -0.1, 0, 0, 0.4)),
    part(new THREE.ConeGeometry(0.16, 0.6, 6), iron, at(1.3, 3.45, -0.1, 0, 0, -0.4)),
    part(new THREE.ConeGeometry(0.14, 0.5, 6), iron, at(0, 2.9, -0.55, -0.6)),
  ])
  // 手臂几何体以肩为原点向下垂。
  const arm = merge([
    part(box(0.5, 1.0, 0.5), skin, at(0, -0.5, 0)),
    part(box(0.44, 0.9, 0.44), skin, at(0, -1.35, 0.05)),
    part(box(0.85, 0.75, 0.85), iron, at(0, -2.05, 0.08)),
    part(box(0.9, 0.18, 0.9), plate, at(0, -1.7, 0.08)),
  ])
  return { body, arm }
}
