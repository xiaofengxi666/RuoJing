import { NODE_SPECS, createNode, estimateHeight } from './canvas.ts'
import type { Asset, CanvasDoc, CanvasNode, ComponentParamValues, GameComponent, InstalledGameComponent } from './types'
import type { PixelEffectSheet } from './pixel-effects'

/** Server-side limit on components per project (see install_game_component in core). */
export const MAX_PROJECT_COMPONENTS = 12

export const COMPONENT_SERIES = ['灯港', '潮痕防线'] as const

export function hasSeriesTag(component: GameComponent) {
  return COMPONENT_SERIES.some(tag => component.tags.includes(tag))
}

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

// Keep the frame layout only. A full editable composition can exceed the canvas parameter limit.
export function effectPlayerParams(asset: Pick<Asset, 'id' | 'meta'> | undefined): ComponentParamValues {
  const meta = asset?.meta.pixel_effect as PixelEffectSheet | undefined
  if (!asset || !meta) return {}
  const { name, frame_width, frame_height, frames, columns, fps, loop, origin, style, preview_frame } = meta
  return { image: asset.id, sheet: { name, frame_width, frame_height, frames, columns, fps, loop, origin, style, preview_frame } }
}

export function initialComponentParams(component: InstalledGameComponent | undefined, assets: readonly Asset[] = []): ComponentParamValues {
  if (component?.id !== 'effect-player') return {}
  return effectPlayerParams(assets.find(asset => asset.id === component.effect_asset_ids[0]))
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

/**
 * The canvas node for an installed component: a live component node when the component can mount on its own
 * (it has a preview definition), otherwise a reference note with its interface and source files.
 */
export function componentReferenceNode(component: InstalledGameComponent, assets: readonly Asset[] = []): CanvasNode {
  const params = initialComponentParams(component, assets)
  const node = component.preview
    ? createNode('component', 0, 0, component.name, { component_id: component.id, params })
    : createNode('note', 0, 0, `组件 · ${component.name}`, { text: componentReferenceText(component) })
  node.layout_group = '游戏组件'
  return node
}

export function hasComponentReference(doc: CanvasDoc, component: Pick<InstalledGameComponent, 'id' | 'version'> & { preview?: unknown }) {
  if (component.preview) return doc.nodes.some(node => node.type === 'component' && node.data.component_id === component.id)
  const marker = componentReferenceMarker(component)
  return doc.nodes.some(node => node.type === 'note' && node.data.text.includes(marker))
}

const REFERENCE_GAP = 80
const REFERENCE_STEP = 280

/**
 * Put an installed component on the canvas: a component node when it has a preview, otherwise a reference note.
 * A reference note left by an earlier version is refreshed. New nodes go in a column to the right of the
 * existing nodes, under earlier component nodes. Returns null when nothing changes.
 */
export function withComponentReference(doc: CanvasDoc, component: InstalledGameComponent, assets: readonly Asset[] = []): CanvasDoc | null {
  const prefix = `ruojing-component://${component.id}@`
  const text = componentReferenceText(component)
  const existing = doc.nodes.find(node => node.type === 'note' && node.data.text.startsWith(prefix))
  const refreshed = existing?.type === 'note' && existing.data.text !== text
    ? { ...doc, nodes: doc.nodes.map(node => node === existing ? { ...node, data: { ...node.data, text } } as CanvasNode : node) } : null
  // A note is enough for a component without a preview; one with a preview also gets its live node.
  if ((existing && !component.preview) || hasComponentReference(doc, component) || doc.nodes.length >= 400) return refreshed
  doc = refreshed ?? doc
  const node = componentReferenceNode(component, assets)
  const refs = doc.nodes.filter(n => n.layout_group === '游戏组件' && (n.type === 'note' || n.type === 'component'))
  if (refs.length) {
    const last = refs.reduce((a, b) => b.y > a.y ? b : a)
    node.x = Math.min(...refs.map(n => n.x))
    node.y = last.y + Math.max(REFERENCE_STEP, estimateHeight(last) + 40)
  } else if (doc.nodes.length) {
    node.x = Math.max(...doc.nodes.map(n => n.x + NODE_SPECS[n.type].width)) + REFERENCE_GAP
    node.y = Math.min(...doc.nodes.map(n => n.y))
  }
  return { ...doc, nodes: [...doc.nodes, node] }
}
