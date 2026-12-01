import * as THREE from 'three'
import { partColor } from './model-viewer-state'
import type { PartInspection } from './model-viewer-state'
import type { CharacterPart } from './types'

export class ModelPartInspection {
  private nodes = new Map<string, { object: THREE.Object3D; rest: THREE.Matrix4 }>()
  private meshes: { id: string; mesh: THREE.Mesh; visible: boolean; material: THREE.Mesh['material'] }[] = []
  private colors = new Map<number, THREE.MeshBasicMaterial>()
  private edited = new Set<string>()

  constructor(root: THREE.Object3D, parts: CharacterPart[], indexOf: (object: THREE.Object3D) => number | undefined) {
    const ids = new Map(parts.map(part => [part.node, part.id]))
    const objects = new Map<THREE.Object3D, string>()
    root.traverse(object => {
      const index = indexOf(object)
      const id = index === undefined ? undefined : ids.get(index)
      if (id) {
        objects.set(object, id)
        this.nodes.set(id, { object, rest: object.matrix.clone() })
      }
    })
    root.traverse(object => {
      const mesh = object as THREE.Mesh
      if (!mesh.isMesh) return
      let parent: THREE.Object3D | null = mesh
      while (parent && !objects.has(parent)) parent = parent.parent
      const id = parent && objects.get(parent)
      if (id) this.meshes.push({ id, mesh, visible: mesh.visible, material: mesh.material })
    })
  }

  apply(options?: PartInspection, wireframe = false) {
    const next = new Set(Object.keys(options?.transforms ?? {}))
    const rotation = new THREE.Quaternion()
    for (const id of new Set([...this.edited, ...next])) {
      const entry = this.nodes.get(id)
      if (!entry) continue
      const { object, rest } = entry
      rest.decompose(object.position, object.quaternion, object.scale)
      const edit = options?.transforms[id]
      if (edit) {
        object.position.add(new THREE.Vector3(...edit.offset))
        const angles = edit.rotation.map(THREE.MathUtils.degToRad)
        rotation.setFromEuler(new THREE.Euler(angles[0], angles[1], angles[2], 'XYZ'))
        object.quaternion.premultiply(rotation)
        object.scale.multiplyScalar(edit.scale)
      }
      object.updateMatrix()
    }
    this.edited = next
    const hidden = new Set(options?.hidden)
    const selected = new Set(options?.selected)
    for (const { id, mesh, visible, material } of this.meshes) {
      mesh.visible = visible && !hidden.has(id) && (!options?.solo || options.solo === id)
      if (options?.colors || selected.has(id)) {
        const color = !options?.colors && selected.size === 1 ? 0xffe5a0 : partColor(id)
        let tint = this.colors.get(color)
        if (!tint) {
          tint = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide, toneMapped: false })
          this.colors.set(color, tint)
        }
        tint.wireframe = wireframe
        mesh.material = tint
      } else {
        for (const item of Array.isArray(material) ? material : [material]) {
          if ('wireframe' in item) item.wireframe = wireframe
        }
        mesh.material = material
      }
    }
  }

  dispose() {
    this.apply()
    for (const tint of this.colors.values()) tint.dispose()
  }
}
