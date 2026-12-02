// 程序化低多边形模型。每个部件带顶点色，合并成一份几何体；妖物交给 InstancedMesh 批量绘制。
// 所有模型面朝 +Z，脚底在 y = 0。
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
const ball = (r, w = 12, h = 9) => new THREE.SphereGeometry(r, w, h)
const cone = (r, h, s = 8) => new THREE.ConeGeometry(r, h, s)
const cyl = (rt, rb, h, s = 10) => new THREE.CylinderGeometry(rt, rb, h, s)

// 雾鬼：圆滚滚的红色小妖，两只短角、一对大眼。
export function impGeometry() {
  return merge([
    part(ball(0.34), '#e0503f', at(0, 0.38, 0, 0, 0, 0, 1, 0.9, 1)),
    part(ball(0.2, 10, 6), '#f7a08a', at(0, 0.3, 0.17, 0, 0, 0, 1, 0.7, 0.6)),
    part(cone(0.07, 0.22, 6), '#fbe3c8', at(-0.17, 0.72, 0, 0, 0, 0.45)),
    part(cone(0.07, 0.22, 6), '#fbe3c8', at(0.17, 0.72, 0, 0, 0, -0.45)),
    part(ball(0.085, 8, 6), '#ffffff', at(-0.12, 0.47, 0.28)),
    part(ball(0.085, 8, 6), '#ffffff', at(0.12, 0.47, 0.28)),
    part(ball(0.045, 6, 4), '#1a1420', at(-0.12, 0.47, 0.35)),
    part(ball(0.045, 6, 4), '#1a1420', at(0.12, 0.47, 0.35)),
    part(box(0.12, 0.1, 0.16), '#8f2a22', at(-0.14, 0.05, 0.04)),
    part(box(0.12, 0.1, 0.16), '#8f2a22', at(0.14, 0.05, 0.04)),
  ])
}

// 岩獠：背生青苔的岩石野猪，獠牙外翻。
export function bruteGeometry() {
  return merge([
    part(box(0.18, 0.32, 0.18), '#4a4038', at(-0.26, 0.16, 0.28)),
    part(box(0.18, 0.32, 0.18), '#4a4038', at(0.26, 0.16, 0.28)),
    part(box(0.18, 0.32, 0.18), '#4a4038', at(-0.26, 0.16, -0.3)),
    part(box(0.18, 0.32, 0.18), '#4a4038', at(0.26, 0.16, -0.3)),
    part(box(0.78, 0.6, 1.0), '#8a7563', at(0, 0.58, 0, 0.06)),
    part(box(0.64, 0.24, 0.8), '#5f8a4a', at(0, 0.94, -0.05, 0.06)),
    part(cone(0.1, 0.3, 5), '#6f9a58', at(-0.15, 1.12, -0.2)),
    part(cone(0.1, 0.34, 5), '#6f9a58', at(0.12, 1.14, 0.08)),
    part(box(0.56, 0.48, 0.42), '#9d8873', at(0, 0.58, 0.62)),
    part(box(0.36, 0.22, 0.14), '#d79a8a', at(0, 0.5, 0.86)),
    part(cone(0.06, 0.3, 5), '#f2ead6', at(-0.2, 0.46, 0.86, -0.4, 0, 0.2)),
    part(cone(0.06, 0.3, 5), '#f2ead6', at(0.2, 0.46, 0.86, -0.4, 0, -0.2)),
    part(box(0.08, 0.08, 0.04), '#ffcf3a', at(-0.15, 0.7, 0.84)),
    part(box(0.08, 0.08, 0.04), '#ffcf3a', at(0.15, 0.7, 0.84)),
  ])
}

// 吐雾菇：紫色菌伞，伞下一张圆嘴，会朝站房吐雾弹。
export function spitterGeometry() {
  return merge([
    part(cyl(0.16, 0.22, 0.5, 10), '#efe2f2', at(0, 0.25, 0)),
    part(new THREE.SphereGeometry(0.42, 14, 8, 0, Math.PI * 2, 0, Math.PI / 2), '#8f4fd0', at(0, 0.48, 0, 0, 0, 0, 1, 0.8, 1)),
    part(cyl(0.42, 0.42, 0.05, 14), '#6a35a3', at(0, 0.48, 0)),
    part(ball(0.07, 8, 6), '#e9c8ff', at(-0.18, 0.72, 0.18)),
    part(ball(0.06, 8, 6), '#e9c8ff', at(0.2, 0.68, -0.12)),
    part(ball(0.05, 8, 6), '#e9c8ff', at(0.02, 0.82, -0.05)),
    part(cyl(0.08, 0.08, 0.06, 10), '#2a1834', at(0, 0.3, 0.17, Math.PI / 2)),
    part(ball(0.05, 6, 4), '#1a1420', at(-0.08, 0.4, 0.17)),
    part(ball(0.05, 6, 4), '#1a1420', at(0.08, 0.4, 0.17)),
  ])
}

// 雾岭山魈：石面具、苔藓肩甲、两条可动的长臂。返回躯干和手臂（手臂以肩为原点向下垂）。
export function bossParts() {
  const fur = '#4b5b6b', dark = '#33404c', mask = '#e8dcc0', moss = '#6c9a4f', red = '#c8402e'
  const body = merge([
    part(box(0.5, 1.0, 0.55), dark, at(-0.42, 0.5, 0)),
    part(box(0.5, 1.0, 0.55), dark, at(0.42, 0.5, 0)),
    part(ball(1.0, 14, 10), fur, at(0, 1.7, 0, 0.15, 0, 0, 1.05, 0.95, 0.85)),
    part(ball(0.7, 12, 8), '#5f7183', at(0, 1.6, 0.5, 0, 0, 0, 0.9, 0.8, 0.5)),
    part(box(0.9, 0.85, 0.3), mask, at(0, 2.35, 0.78, 0.1)),
    part(box(0.22, 0.14, 0.05), '#1b1717', at(-0.2, 2.45, 0.95)),
    part(box(0.22, 0.14, 0.05), '#1b1717', at(0.2, 2.45, 0.95)),
    part(box(0.08, 0.1, 0.03), '#ffd84a', at(-0.2, 2.45, 0.98)),
    part(box(0.08, 0.1, 0.03), '#ffd84a', at(0.2, 2.45, 0.98)),
    part(box(0.5, 0.08, 0.05), red, at(0, 2.12, 0.94)),
    part(box(0.08, 0.5, 0.05), red, at(0, 2.62, 0.95)),
    part(cone(0.14, 0.7, 6), mask, at(-0.42, 2.9, 0.55, 0.2, 0, 0.35)),
    part(cone(0.14, 0.7, 6), mask, at(0.42, 2.9, 0.55, 0.2, 0, -0.35)),
    part(box(0.9, 0.36, 0.9), moss, at(-0.95, 2.3, 0, 0, 0, 0.35)),
    part(box(0.9, 0.36, 0.9), moss, at(0.95, 2.3, 0, 0, 0, -0.35)),
    part(cone(0.12, 0.4, 5), '#86b765', at(-1.05, 2.6, 0.1)),
    part(cone(0.12, 0.4, 5), '#86b765', at(1.0, 2.62, -0.2)),
  ])
  const arm = merge([
    part(box(0.42, 0.9, 0.42), fur, at(0, -0.45, 0)),
    part(box(0.38, 0.9, 0.38), '#5f7183', at(0, -1.25, 0.06)),
    part(box(0.62, 0.5, 0.62), dark, at(0, -1.85, 0.1)),
    part(cone(0.07, 0.24, 4), mask, at(-0.18, -2.15, 0.3, Math.PI)),
    part(cone(0.07, 0.24, 4), mask, at(0.18, -2.15, 0.3, Math.PI)),
  ])
  return { body, arm }
}

// 守站人：戴斗笠、系青色围巾、穿橙色短褂。武器是一把阔刀（单独返回，挥砍时转动）。
export function guardParts() {
  const body = merge([
    part(box(0.14, 0.3, 0.16), '#2c2a36', at(-0.1, 0.15, 0)),
    part(box(0.14, 0.3, 0.16), '#2c2a36', at(0.1, 0.15, 0)),
    part(cyl(0.2, 0.27, 0.42, 10), '#e8733a', at(0, 0.5, 0)),
    part(box(0.44, 0.08, 0.3), '#5a3b2a', at(0, 0.36, 0)),
    part(cyl(0.2, 0.2, 0.1, 10), '#2fb59c', at(0, 0.74, 0)),
    part(box(0.12, 0.3, 0.06), '#2fb59c', at(0.12, 0.6, -0.2, 0.3)),
    part(ball(0.3, 14, 10), '#f6d0a8', at(0, 1.0, 0)),
    part(ball(0.06, 8, 6), '#1d1820', at(-0.1, 1.02, 0.27)),
    part(ball(0.06, 8, 6), '#1d1820', at(0.1, 1.02, 0.27)),
    part(ball(0.05, 6, 4), '#f29a8a', at(-0.17, 0.92, 0.24)),
    part(ball(0.05, 6, 4), '#f29a8a', at(0.17, 0.92, 0.24)),
    part(cone(0.62, 0.32, 16), '#d9b56a', at(0, 1.36, 0)),
    part(cyl(0.62, 0.62, 0.03, 16), '#b08a45', at(0, 1.21, 0)),
    part(ball(0.05, 6, 4), '#c44a2f', at(0, 1.53, 0)),
  ])
  const blade = merge([
    part(box(0.06, 0.06, 0.2), '#5a3b2a', at(0, 0, 0.1)),
    part(box(0.18, 0.04, 0.06), '#c9a24b', at(0, 0, 0.22)),
    part(box(0.05, 0.14, 0.78), '#dfe8f0', at(0, 0.03, 0.64)),
    part(box(0.02, 0.06, 0.74), '#ffffff', at(0, 0.1, 0.64)),
  ])
  return { body, blade }
}

// 缆车站房：石台、木墙、两层飞檐，顶上有缆绳轮。
export function stationGeometry() {
  // 四坡屋顶，四角各有一个向外上翘的飞檐尖。
  const roof = (y, r, h, color) => [
    part(cone(r, h, 4), color, at(0, y, 0, 0, Math.PI / 4)),
    ...[[-1, -1], [1, -1], [-1, 1], [1, 1]].map(([sx, sz]) => part(cone(0.1, 0.42, 4), '#f2c14e',
      at(sx * r * 0.7, y - h * 0.42, sz * r * 0.7, sz * 0.9, 0, -sx * 0.9))),
  ]
  return merge([
    part(cyl(1.85, 2.0, 0.5, 8), '#8d8f8c', at(0, 0.25, 0)),
    part(cyl(1.9, 1.9, 0.06, 8), '#a7a9a3', at(0, 0.52, 0)),
    part(box(2.2, 1.3, 2.2), '#b9845a', at(0, 1.2, 0)),
    part(box(2.28, 0.12, 2.28), '#6e4a32', at(0, 1.82, 0)),
    part(box(0.16, 1.3, 0.16), '#6e4a32', at(-1.08, 1.2, 1.08)),
    part(box(0.16, 1.3, 0.16), '#6e4a32', at(1.08, 1.2, 1.08)),
    part(box(0.16, 1.3, 0.16), '#6e4a32', at(-1.08, 1.2, -1.08)),
    part(box(0.16, 1.3, 0.16), '#6e4a32', at(1.08, 1.2, -1.08)),
    part(box(0.7, 0.95, 0.06), '#4a3022', at(0, 1.0, 1.11)),
    part(box(0.5, 0.36, 0.06), '#ffd98a', at(-0.68, 1.35, 1.11)),
    part(box(0.5, 0.36, 0.06), '#ffd98a', at(0.68, 1.35, 1.11)),
    part(box(0.9, 0.3, 0.06), '#2f6b5a', at(0, 1.66, 1.13)),
    ...roof(2.3, 2.15, 0.85, '#2f7a62'),
    part(box(1.3, 0.7, 1.3), '#b9845a', at(0, 2.85, 0)),
    ...roof(3.45, 1.35, 0.7, '#2f7a62'),
    part(cyl(0.05, 0.05, 0.6, 6), '#c9a24b', at(0, 3.95, 0)),
    part(ball(0.12, 8, 6), '#ffcf3a', at(0, 4.28, 0)),
    part(new THREE.TorusGeometry(0.5, 0.07, 6, 18), '#3e4650', at(1.45, 2.4, -0.4, 0, Math.PI / 2)),
    part(cyl(0.08, 0.08, 0.5, 8), '#3e4650', at(1.3, 2.4, -0.4, 0, 0, Math.PI / 2)),
  ])
}

// 缆车车厢：挂在吊臂下。
export function cabinGeometry() {
  return merge([
    part(cyl(0.05, 0.05, 1.0, 6), '#3e4650', at(0, 0.5, 0)),
    part(box(1.3, 0.12, 0.9), '#c8402e', at(0, -0.02, 0)),
    part(box(1.2, 0.9, 0.84), '#e8dcc0', at(0, -0.5, 0)),
    part(box(1.24, 0.34, 0.88), '#7fc8e8', at(0, -0.36, 0)),
    part(box(1.3, 0.12, 0.9), '#c8402e', at(0, -0.98, 0)),
  ])
}

export function pineGeometry() {
  return merge([
    part(cyl(0.12, 0.16, 0.8, 6), '#6b4a34', at(0, 0.4, 0)),
    part(cone(0.95, 1.4, 7), '#2f6b4f', at(0, 1.3, 0)),
    part(cone(0.75, 1.2, 7), '#3a7d5a', at(0, 2.0, 0)),
    part(cone(0.5, 1.0, 7), '#46906a', at(0, 2.6, 0)),
  ])
}

export function rockGeometry() {
  return merge([
    part(new THREE.DodecahedronGeometry(0.6, 0), '#8e959c', at(0, 0.3, 0, 0, 0, 0, 1.3, 0.7, 1)),
    part(new THREE.DodecahedronGeometry(0.35, 0), '#a2a9af', at(0.5, 0.2, 0.2, 0.4, 0.3, 0, 1, 0.8, 1)),
  ])
}

// 灵石：青色八面体。
export function stoneGeometry() {
  return merge([part(new THREE.OctahedronGeometry(0.16, 0), '#6ff3ff', at(0, 0, 0, 0, 0, 0, 1, 1.5, 1))])
}
