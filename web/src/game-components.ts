import { createNode } from './canvas.ts'
import type { CanvasDoc, CanvasNode, GameComponent, InstalledGameComponent } from './types'

/** Server-side limit on components per project (see install_game_component in core). */
export const MAX_PROJECT_COMPONENTS = 12

function parseVersion(version: string) {
  const [core, prerelease = ''] = version.split('+')[0].split(/-(.*)/s)
  return { parts: core.split('.').map(part => Number.parseInt(part, 10) || 0), prerelease }
}

/** Compare `major.minor.patch[-prerelease][+build]` versions: negative if a < b, 0 if equal, positive if a > b. */
export function compareVersions(a: string, b: string) {
  const left = parseVersion(a)
  const right = parseVersion(b)
  for (let index = 0; index < 3; index++) {
    const diff = (left.parts[index] ?? 0) - (right.parts[index] ?? 0)
    if (diff) return Math.sign(diff)
  }
  if (left.prerelease === right.prerelease) return 0
  if (!left.prerelease) return 1
  if (!right.prerelease) return -1
  return left.prerelease.localeCompare(right.prerelease, 'en', { numeric: true })
}

export function sameSelection(a: readonly string[], b: readonly string[]) {
  if (a.length !== b.length) return false
  const values = new Set(a)
  return b.every(value => values.has(value))
}

export function matchesComponentQuery(component: GameComponent, query: string) {
  const needle = query.trim().toLocaleLowerCase()
  if (!needle) return true
  return [component.name, component.id, component.description, ...component.tags, ...component.features]
    .some(text => text.toLocaleLowerCase().includes(needle))
}

/** Merge project manifests into the catalog, keeping whichever copy of each component has the higher version. */
export function mergeCatalog(current: GameComponent[], incoming: GameComponent[]) {
  const byId = new Map(current.map(component => [component.id, component]))
  let changed = false
  for (const component of incoming) {
    const known = byId.get(component.id)
    if (!known || compareVersions(component.version, known.version) > 0) {
      byId.set(component.id, component)
      changed = true
    }
  }
  // Return the same array when nothing changed so React state updates (and effects keyed on it) settle.
  return changed ? [...byId.values()] : current
}

export function componentReferenceMarker(component: Pick<InstalledGameComponent, 'id' | 'version'>) {
  return `ruojing-component://${component.id}@${component.version}`
}

export function componentReferenceText(component: InstalledGameComponent) {
  const files = component.files.map(file => file.path).join('\n') || component.manifest_path
  const effects = component.effect_asset_ids.length ? component.effect_asset_ids.join(', ') : '无'
  return [
    componentReferenceMarker(component),
    `组件：${component.name} v${component.version}`,
    `组件 ID：${component.id}`,
    `说明：${component.canvas_summary || component.description}`,
    `依赖：${component.dependencies?.length ? component.dependencies.join(', ') : '无'}`,
    `接口：${component.interfaces.join('；') || '查看组件清单'}`,
    `源码文件：\n${files}`,
    `关联特效资产：${effects}`,
  ].join('\n\n')
}

export function componentReferenceNode(component: InstalledGameComponent): CanvasNode {
  const node = createNode('note', 0, 0, `组件 · ${component.name}`, { text: componentReferenceText(component) })
  node.layout_group = '游戏组件'
  return node
}

export function hasComponentReference(doc: CanvasDoc, component: Pick<InstalledGameComponent, 'id' | 'version'>) {
  const marker = componentReferenceMarker(component)
  return doc.nodes.some(node => node.type === 'note' && node.data.text.includes(marker))
}
