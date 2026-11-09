import { createNode, defaultData } from './canvas.ts'
import type { CanvasDoc, CanvasNodeData, Plugin, PluginCanvasPreset } from './types.ts'

/** The existing import preview validates this document before any node is inserted. */
export function pluginTemplateDoc(plugin: Plugin, preset: PluginCanvasPreset): CanvasDoc {
  const node = createNode(preset.kind, 0, 0, preset.name,
    { ...defaultData(preset.kind), ...structuredClone(preset.data) } as CanvasNodeData[PluginCanvasPreset['kind']])
  node.exec = { role: preset.role ?? null, skill_ids: [...(preset.skill_ids ?? [])], tools: [...(preset.tools ?? [])],
    model: preset.model ?? null, group: preset.group ?? null }
  node.layout_group = plugin.name.slice(0, 60)
  return { version: 1, nodes: [node], edges: [], removed: [], viewport: null }
}

export function availablePluginTemplates(plugins: Plugin[]) {
  return plugins.filter(plugin => plugin.enabled).flatMap(plugin => (plugin.canvas ?? []).map((preset, index) => ({
    id: `${plugin.id}:${index}`, plugin, preset,
    ready: (preset.skill_ids ?? []).every(identity => {
      if (!identity.startsWith(plugin.id + '-')) return true
      const skill = plugin.skills[Number(identity.slice(plugin.id.length + 1))]
      return !!skill?.enabled
    }),
  })))
}
