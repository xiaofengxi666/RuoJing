import * as THREE from 'three'
import type { ProportionAdjustment } from './model-viewer-state'

export function partName(object: THREE.Object3D) { return String(object.userData.name || object.name) }
export function modelParts(root: THREE.Object3D) {
  const names = new Set<string>()
  root.traverse(object => { if ((object as THREE.Mesh).isMesh && partName(object)) names.add(partName(object)) })
  return [...names].sort()
}

export function glbParts(root: THREE.Object3D, nodeIndex: (object: THREE.Object3D) => number | undefined,
  nodes: readonly { mesh?: number; name?: string; extras?: { ruojing_part?: string } }[]) {
  const ids = new Map<THREE.Object3D, string>(), labels: Record<string, string> = {}
  root.traverse(object => {
    const index = nodeIndex(object)
    if (index === undefined) return
    const node = nodes[index], group = node?.extras?.ruojing_part
    if (node?.mesh === undefined && group !== 'Head' && group !== 'Body') return
    const id = `node:${index}`
    const label = group === 'Head' ? '整个头部' : group === 'Body' ? '整个身体' : node.name || object.name || '部件'
    ids.set(object, id); labels[id] = `${label} · ${index}`
  })
  return { ids, labels }
}

export function rememberTransforms(root: THREE.Object3D) {
  const transforms = new Map<THREE.Object3D, THREE.Matrix4>()
  root.traverse(object => { object.updateMatrix(); transforms.set(object, object.matrix.clone()) })
  return transforms
}

function worldTransform(object: THREE.Object3D, transform: THREE.Matrix4) {
  const matrix = transform.clone().multiply(object.matrixWorld)
  if (object.parent) matrix.premultiply(object.parent.matrixWorld.clone().invert())
  matrix.decompose(object.position, object.quaternion, object.scale)
  object.updateMatrixWorld(true)
}

/** Mirrors character_worker.adjust: selected parts first, then metres and ground-centred height. */
export function applyProportions(root: THREE.Object3D, baseline: ReturnType<typeof rememberTransforms>, edit?: ProportionAdjustment,
  glbIds?: Map<THREE.Object3D, string>) {
  baseline.forEach((matrix, object) => { matrix.decompose(object.position, object.quaternion, object.scale); object.updateMatrix() })
  root.updateMatrixWorld(true)
  if (!edit) return new THREE.Box3().setFromObject(root, true)
  const parts: THREE.Object3D[] = []
  root.traverse(object => {
    const id = glbIds ? glbIds.get(object) : (object as THREE.Mesh).isMesh ? partName(object) : undefined
    if (id && edit.part_names.includes(id)) parts.push(object)
  })
  if (parts.length) {
    const box = new THREE.Box3()
    parts.forEach(part => box.union(new THREE.Box3().setFromObject(part, true)))
    const pivot = box.getCenter(new THREE.Vector3()); pivot.y = box.min.y
    const transform = new THREE.Matrix4().makeTranslation(...edit.offset)
      .multiply(new THREE.Matrix4().makeTranslation(pivot.x, pivot.y, pivot.z))
      .multiply(new THREE.Matrix4().makeScale(edit.scale, edit.scale, edit.scale))
      .multiply(new THREE.Matrix4().makeTranslation(-pivot.x, -pivot.y, -pivot.z))
    const selected = new Set(parts)
    for (const part of parts) {
      let parent = part.parent, nested = false
      while (parent) { if (selected.has(parent)) nested = true; parent = parent.parent }
      if (!nested) worldTransform(part, transform)
    }
  }
  const box = new THREE.Box3().setFromObject(root, true)
  const height = box.max.y - box.min.y
  if (!Number.isFinite(height) || height <= 0) return box
  const factor = edit.height_m / height
  const pivot = box.getCenter(new THREE.Vector3()); pivot.y = box.min.y
  worldTransform(root, new THREE.Matrix4().makeScale(factor, factor, factor)
    .multiply(new THREE.Matrix4().makeTranslation(-pivot.x, -pivot.y, -pivot.z)))
  return new THREE.Box3().setFromObject(root, true)
}
