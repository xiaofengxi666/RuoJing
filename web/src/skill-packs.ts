import type { Skill, SkillPack } from './types'

const packKey = (id: string) => `pack:${id}`
const categoryKey = (item: Skill) => `category:${item.pack?.id}:${item.category}`

export function inSkillCategory(item: Skill, category: string): boolean {
  if (category === 'all') return true
  if (category === 'ruojing') return item.builtin && !item.pack && !item.plugin_id
  if (category === 'plugin') return !!item.plugin_id
  return !!item.pack && (category === packKey(item.pack.id) || category === categoryKey(item))
}

export function skillGalleryCategories(items: Skill[]): [string, string][] {
  const categories = new Map<string, string>([['all', '全部'], ['ruojing', '若境内置']])
  for (const item of items) {
    if (!item.pack) continue
    categories.set(packKey(item.pack.id), item.pack.label)
    if (item.category) categories.set(categoryKey(item), item.category_label ?? item.category)
  }
  if (items.some(item => item.plugin_id)) categories.set('plugin', '插件')
  return [...categories]
}

export function visibleSkillPacks(items: Skill[], visible: Skill[]) {
  const groups = new Map<string, { pack: SkillPack; total: number; shown: Skill[] }>()
  for (const item of items) {
    if (!item.pack) continue
    const group = groups.get(item.pack.id) ?? { pack: item.pack, total: 0, shown: [] }
    group.total++
    groups.set(item.pack.id, group)
  }
  for (const item of visible) {
    if (item.pack) groups.get(item.pack.id)?.shown.push(item)
  }
  return [...groups.values()].filter(group => group.shown.length)
}
