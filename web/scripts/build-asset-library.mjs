// Procedurally builds the built-in blockout replacement asset library.
//
// Every model here is generated from primitive geometry with three.js and
// exported to GLB, so the library ships with no third-party meshes, has clean
// licensing, and is fully reproducible: run `npm run build:assets`.
//
// Each catalog entry records the real-world bounding-box size (metres), the
// ground footprint and an anchor, which the blockout scene uses to match a
// grey-box slot to a replacement and to fit it into the slot's bounding box.

import { mkdir, writeFile, rm } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import * as THREE from 'three'
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js'

// three's GLTFExporter reaches for the browser's FileReader to turn buffers
// into data URLs. Provide the minimal slice it uses so the exporter runs in node.
if (typeof globalThis.FileReader === 'undefined') {
  globalThis.FileReader = class {
    readAsDataURL(blob) {
      blob.arrayBuffer().then(buf => {
        this.result = `data:${blob.type || 'application/octet-stream'};base64,${Buffer.from(buf).toString('base64')}`
        this.onloadend?.()
      })
    }
    readAsArrayBuffer(blob) { blob.arrayBuffer().then(buf => { this.result = buf; this.onloadend?.() }) }
  }
}

const here = path.dirname(fileURLToPath(import.meta.url))
const outDir = path.join(here, '..', 'public', 'asset-library')
const modelsDir = path.join(outDir, 'models')

// A small palette of flat, matte materials. Shared by reference so the exporter
// deduplicates them across every model.
const PAL = {
  wood: new THREE.MeshStandardMaterial({ color: 0x9c6b3f, roughness: 0.85, metalness: 0 }),
  woodDark: new THREE.MeshStandardMaterial({ color: 0x6f4a2a, roughness: 0.85, metalness: 0 }),
  leaf: new THREE.MeshStandardMaterial({ color: 0x5c8a4a, roughness: 0.9, metalness: 0 }),
  metal: new THREE.MeshStandardMaterial({ color: 0x8d9299, roughness: 0.4, metalness: 0.8 }),
  metalDark: new THREE.MeshStandardMaterial({ color: 0x3c4046, roughness: 0.5, metalness: 0.7 }),
  fabric: new THREE.MeshStandardMaterial({ color: 0xb45a4a, roughness: 0.95, metalness: 0 }),
  stone: new THREE.MeshStandardMaterial({ color: 0x8a8d90, roughness: 0.95, metalness: 0 }),
  glass: new THREE.MeshStandardMaterial({ color: 0xcfe6ef, roughness: 0.1, metalness: 0, transparent: true, opacity: 0.6 }),
  crate: new THREE.MeshStandardMaterial({ color: 0xc19a5b, roughness: 0.8, metalness: 0 }),
  dark: new THREE.MeshStandardMaterial({ color: 0x2c2f34, roughness: 0.7, metalness: 0.2 }),
}

// Helper: a box part placed by its CENTRE at (x, y, z) with size (w, h, d).
function box(w, h, d, x, y, z, material) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material)
  mesh.position.set(x, y, z)
  return mesh
}
function cyl(rTop, rBot, h, x, y, z, material, seg = 16) {
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(rTop, rBot, h, seg), material)
  mesh.position.set(x, y, z)
  return mesh
}

// Each builder returns an array of meshes in a Y-up, metre-scaled local space
// with the object resting on the ground plane (y = 0) and centred on (x, z).
// The exporter reads the real bounding box back out, so builders don't need to
// declare their own size — the catalog size is measured, not asserted.
const BUILDERS = {
  'chair-wood': () => {
    const seatY = 0.46, legY = seatY / 2
    const parts = [box(0.44, 0.05, 0.44, 0, seatY, 0, PAL.wood)]
    for (const [dx, dz] of [[-0.18, -0.18], [0.18, -0.18], [-0.18, 0.18], [0.18, 0.18]])
      parts.push(box(0.05, seatY, 0.05, dx, legY, dz, PAL.woodDark))
    parts.push(box(0.44, 0.44, 0.05, 0, seatY + 0.24, -0.195, PAL.wood))
    return parts
  },
  'table-dining': () => {
    const topY = 0.74
    const parts = [box(1.4, 0.06, 0.8, 0, topY, 0, PAL.wood)]
    for (const [dx, dz] of [[-0.62, -0.32], [0.62, -0.32], [-0.62, 0.32], [0.62, 0.32]])
      parts.push(box(0.07, topY, 0.07, dx, topY / 2, dz, PAL.woodDark))
    return parts
  },
  'crate-wood': () => {
    const s = 0.6
    const parts = [box(s, s, s, 0, s / 2, 0, PAL.crate)]
    // Edge frame, slightly proud of the faces.
    for (const y of [0.02, s - 0.02]) for (const [ax, az] of [[s, 0.06], [0.06, s]])
      parts.push(box(ax, 0.05, az, 0, y, 0, PAL.woodDark))
    return parts
  },
  'barrel': () => {
    const h = 0.88, r = 0.3
    const parts = [cyl(r, r, h, 0, h / 2, 0, PAL.wood, 20)]
    for (const y of [0.18, h - 0.18]) parts.push(cyl(r + 0.02, r + 0.02, 0.06, 0, y, 0, PAL.metalDark, 20))
    return parts
  },
  'tree-pine': () => {
    const trunkH = 0.9
    const parts = [cyl(0.1, 0.13, trunkH, 0, trunkH / 2, 0, PAL.woodDark, 10)]
    let y = trunkH
    for (const [r, hh] of [[0.7, 0.8], [0.52, 0.7], [0.34, 0.55]]) {
      parts.push(cyl(0.001, r, hh, 0, y + hh / 2, 0, PAL.leaf, 12)); y += hh * 0.62
    }
    return parts
  },
  'rock-boulder': () => {
    const geo = new THREE.IcosahedronGeometry(0.5, 1)
    const pos = geo.attributes.position
    for (let i = 0; i < pos.count; i++) {
      const f = 0.82 + ((Math.sin(i * 12.9898) * 43758.5453) % 1 + 1) % 1 * 0.36
      pos.setXYZ(i, pos.getX(i) * f, pos.getY(i) * f * 0.7, pos.getZ(i) * f)
    }
    geo.computeVertexNormals()
    const mesh = new THREE.Mesh(geo, PAL.stone); mesh.position.set(0, 0.34, 0)
    return [mesh]
  },
  'streetlamp': () => {
    const h = 3.2
    return [
      cyl(0.08, 0.1, h, 0, h / 2, 0, PAL.metalDark, 12),
      box(0.7, 0.06, 0.12, 0.3, h - 0.05, 0, PAL.metalDark),
      box(0.26, 0.16, 0.26, 0.6, h - 0.16, 0, PAL.glass),
    ]
  },
  'bench-park': () => {
    const seatY = 0.44
    const parts = [box(1.6, 0.06, 0.42, 0, seatY, 0, PAL.wood), box(1.6, 0.4, 0.06, 0, seatY + 0.2, -0.18, PAL.wood)]
    for (const dx of [-0.7, 0.7]) parts.push(box(0.06, seatY, 0.42, dx, seatY / 2, 0, PAL.metalDark))
    return parts
  },
  'bed-single': () => {
    const frameY = 0.3, mattressY = 0.22
    return [
      box(1.0, frameY, 2.0, 0, frameY / 2, 0, PAL.woodDark),
      box(0.96, mattressY, 1.96, 0, frameY + mattressY / 2, 0, PAL.fabric),
      box(0.6, 0.12, 0.3, 0, frameY + mattressY + 0.06, -0.78, PAL.glass),
      box(1.0, 0.5, 0.06, 0, frameY + 0.25, -0.97, PAL.woodDark),
    ]
  },
  'cabinet': () => {
    const w = 0.9, h = 1.8, d = 0.45
    const parts = [box(w, h, d, 0, h / 2, 0, PAL.wood)]
    for (const dy of [0.45, 1.35]) for (const dx of [-0.22, 0.22])
      parts.push(box(0.04, 0.1, 0.03, dx, dy, d / 2, PAL.metal))
    return parts
  },
  'door-single': () => {
    const w = 0.9, h = 2.1
    return [
      box(w, h, 0.06, 0, h / 2, 0, PAL.wood),
      cyl(0.03, 0.03, 0.12, w / 2 - 0.1, h / 2, 0.05, PAL.metal, 10),
    ]
  },
  'bush-round': () => {
    const geo = new THREE.IcosahedronGeometry(0.45, 1)
    const pos = geo.attributes.position
    for (let i = 0; i < pos.count; i++) {
      const f = 0.85 + ((Math.sin(i * 78.233) * 43758.5453) % 1 + 1) % 1 * 0.3
      pos.setXYZ(i, pos.getX(i) * f, pos.getY(i) * f, pos.getZ(i) * f)
    }
    geo.computeVertexNormals()
    const mesh = new THREE.Mesh(geo, PAL.leaf); mesh.position.set(0, 0.42, 0)
    return [mesh]
  },
  'planter': () => {
    const h = 0.5
    return [
      cyl(0.32, 0.26, h, 0, h / 2, 0, PAL.stone, 18),
      cyl(0.28, 0.28, 0.04, 0, h - 0.02, 0, PAL.woodDark, 18),
    ]
  },
  'pillar-stone': () => {
    const h = 3.0
    return [
      box(0.6, 0.2, 0.6, 0, 0.1, 0, PAL.stone),
      cyl(0.22, 0.26, h - 0.4, 0, h / 2, 0, PAL.stone, 16),
      box(0.6, 0.2, 0.6, 0, h - 0.1, 0, PAL.stone),
    ]
  },
}

// Catalog metadata keyed by id: human name, search tags, category, anchor.
// Size and footprint are measured from the exported geometry, not written here.
const META = {
  'chair-wood': { name: '木椅', tags: ['chair', 'seat', 'furniture', '椅子', '座椅'], category: 'furniture', anchor: 'floor' },
  'table-dining': { name: '餐桌', tags: ['table', 'desk', 'furniture', '桌子', '餐桌'], category: 'furniture', anchor: 'floor' },
  'crate-wood': { name: '木箱', tags: ['crate', 'box', 'container', 'prop', '箱子', '木箱'], category: 'prop', anchor: 'floor' },
  'barrel': { name: '木桶', tags: ['barrel', 'container', 'prop', '桶', '木桶'], category: 'prop', anchor: 'floor' },
  'tree-pine': { name: '松树', tags: ['tree', 'pine', 'plant', 'nature', '树', '松树'], category: 'nature', anchor: 'floor' },
  'rock-boulder': { name: '巨石', tags: ['rock', 'boulder', 'stone', 'nature', '石头', '岩石'], category: 'nature', anchor: 'floor' },
  'streetlamp': { name: '路灯', tags: ['lamp', 'light', 'streetlight', 'prop', '路灯', '灯'], category: 'prop', anchor: 'floor' },
  'bench-park': { name: '公园长椅', tags: ['bench', 'seat', 'furniture', '长椅', '椅子'], category: 'furniture', anchor: 'floor' },
  'bed-single': { name: '单人床', tags: ['bed', 'furniture', '床', '单人床'], category: 'furniture', anchor: 'floor' },
  'cabinet': { name: '柜子', tags: ['cabinet', 'cupboard', 'furniture', '柜子', '储物柜'], category: 'furniture', anchor: 'floor' },
  'door-single': { name: '单扇门', tags: ['door', 'structure', '门'], category: 'structure', anchor: 'wall' },
  'bush-round': { name: '灌木', tags: ['bush', 'shrub', 'plant', 'nature', '灌木', '植物'], category: 'nature', anchor: 'floor' },
  'planter': { name: '花盆', tags: ['planter', 'pot', 'plant', 'prop', '花盆'], category: 'prop', anchor: 'floor' },
  'pillar-stone': { name: '石柱', tags: ['pillar', 'column', 'structure', '柱子', '石柱'], category: 'structure', anchor: 'floor' },
}

function measure(group) {
  const boxBounds = new THREE.Box3().setFromObject(group)
  const size = new THREE.Vector3(); boxBounds.getSize(size)
  const round3 = v => Math.round(v * 1000) / 1000
  return {
    bbox_size: [round3(size.x), round3(size.y), round3(size.z)],
    footprint: [round3(size.x), round3(size.z)],
    floor_gap: round3(boxBounds.min.y),
  }
}

function exportGLB(group) {
  return new Promise((resolve, reject) => {
    new GLTFExporter().parse(group, result => resolve(Buffer.from(result)),
      err => reject(err instanceof Error ? err : new Error(String(err))), { binary: true })
  })
}

async function main() {
  await rm(outDir, { recursive: true, force: true })
  await mkdir(modelsDir, { recursive: true })
  const catalog = []
  for (const [id, build] of Object.entries(BUILDERS)) {
    const meta = META[id]
    if (!meta) throw new Error(`Missing META for ${id}`)
    const group = new THREE.Group()
    for (const mesh of build()) group.add(mesh)
    const measured = measure(group)
    const glb = await exportGLB(group)
    await writeFile(path.join(modelsDir, `${id}.glb`), glb)
    catalog.push({ id, name: meta.name, tags: meta.tags, category: meta.category, anchor: meta.anchor,
      bbox_size: measured.bbox_size, footprint: measured.footprint,
      model: `models/${id}.glb`, thumb: `thumbs/${id}.webp` })
    console.log(`${id.padEnd(16)} ${measured.bbox_size.map(v => v.toFixed(2)).join(' × ')} m  ${(glb.length / 1024).toFixed(1)} KB`)
  }
  catalog.sort((a, b) => a.category.localeCompare(b.category) || a.id.localeCompare(b.id))
  await writeFile(path.join(outDir, 'catalog.json'),
    JSON.stringify({ version: 1, generated: new Date().toISOString().slice(0, 10), assets: catalog }, null, 2) + '\n')
  console.log(`\n${catalog.length} assets → ${path.relative(process.cwd(), outDir)}`)
}

main().catch(err => { console.error(err); process.exit(1) })
