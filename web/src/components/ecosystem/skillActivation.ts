import { api } from '../../api'
import type { Skill } from '../../types'

export async function enableSkill(skill: Skill, confirm: (message: string) => Promise<boolean>, refresh: () => Promise<void>) {
  if (skill.plugin_id) {
    const parent = (await api.plugins()).find(plugin => plugin.id === skill.plugin_id)
    if (!parent) throw new Error('所属插件已移除，请刷新列表。')
    if (!parent.enabled) {
      if (!await confirm(`「${skill.name}」属于已停用的插件「${parent.name}」。启用插件也会恢复包内其他已开启的技能和工具。确认一并启用？`)) return
      await api.togglePlugin(parent, true)
    }
  }
  try {
    return await api.toggleSkill(skill.id, true)
  } finally {
    await refresh()
  }
}
