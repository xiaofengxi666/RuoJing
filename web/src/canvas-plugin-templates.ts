import { createNode, defaultData } from './canvas.ts'
import type { CanvasDoc, CanvasNodeData, Plugin, PluginCanvasPreset, Skill } from './types.ts'

/** The existing import preview validates this document before any node is inserted. */
export function pluginTemplateDoc(plugin: Plugin, preset: PluginCanvasPreset): CanvasDoc {
  const node = createNode(preset.kind, 0, 0, preset.name,
    { ...defaultData(preset.kind), ...structuredClone(preset.data) } as CanvasNodeData[PluginCanvasPreset['kind']])
  node.exec = { role: preset.role ?? null, skill_ids: [...(preset.skill_ids ?? [])], tools: [...(preset.tools ?? [])],
    model: preset.model ?? null, group: preset.group ?? null }
  node.layout_group = plugin.name.slice(0, 60)
  return { version: 1, nodes: [node], edges: [], removed: [], viewport: null }
}

/**
 * 与安装时的 PluginInput.normalized_canvas 一致：模板引用的 Skill 必须存在且已启用才算就绪。
 * 本插件自带的 Skill 看插件清单；旧包引用的本机 Skill（及其他插件的 Skill）看技能库列表，
 * 列表未提供或找不到时视为已删除，不能插入画布。
 */
export function availablePluginTemplates(plugins: Plugin[], skills: Pick<Skill, 'id' | 'enabled'>[] = []) {
  const library = new Map(skills.map(skill => [skill.id, skill]))
  return plugins.filter(plugin => plugin.enabled).flatMap(plugin => (plugin.canvas ?? []).map((preset, index) => ({
    id: `${plugin.id}:${index}`, plugin, preset,
    ready: (preset.skill_ids ?? []).every(identity => {
      const listed = library.get(identity)
      if (!identity.startsWith(plugin.id + '-')) return !!listed?.enabled
      const skill = plugin.skills[Number(identity.slice(plugin.id.length + 1))]
      return !!skill?.enabled && (!listed || listed.enabled)
    }),
  })))
}
