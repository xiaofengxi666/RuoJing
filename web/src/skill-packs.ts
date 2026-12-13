import type { HealthCheck, Skill, SkillPack, SkillPreset } from './types'

const packKey = (id: string) => `pack:${id}`
const categoryKey = (item: Skill) => `category:${item.pack?.id}:${item.category}`

export function inSkillCategory(item: Skill, category: string): boolean {
  if (category === 'all') return true
  if (category === 'ruojing') return item.builtin && !item.pack && !item.plugin_id
  if (category === 'plugin') return !!item.plugin_id
  if (category.startsWith('plugin:')) return !!item.plugin_id && category === 'plugin:' + item.plugin_id
  if (category === 'installed') return !item.builtin && !!item.marketplace
  if (category === 'custom') return !item.builtin && !item.marketplace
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
  if (items.some(item => !item.builtin && item.marketplace)) categories.set('installed', '单独安装')
  categories.set('custom', '自定义')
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

export function presetMethods(options: SkillPreset[], selected: string[]) {
  const active = options.filter(item => item.available && selected.includes(item.id))
  return new Set(active.flatMap(item => item.skills.map(skill => skill.id)))
}

const healthPresets = new Map([
  ['human', 'player-research'],
  ['strategy', 'game-polish'], ['rhythm', 'player-research'], ['response', 'effects-audio'], ['style', 'art-direction'],
  ['play_desktop', 'game-polish'], ['play_mobile', 'game-polish'],
  ['visual_desktop', 'art-direction'], ['visual_mobile', 'art-direction'],
  ['criterion_production_design', 'game-polish'], ['criterion_production_tuning', 'game-polish'],
  ['criterion_production_visual', 'art-direction'], ['criterion_production_assets', 'art-direction'],
  ['criterion_production_input', 'interface'], ['criterion_production_mobile_hud', 'interface'],
  ['criterion_production_touch_targets', 'interface'], ['criterion_production_audio', 'effects-audio'],
  ['criterion_production_feedback', 'effects-audio'], ['criterion_production_performance', 'performance'],
])

export function healthPreset(check: Pick<HealthCheck, 'id' | 'status'>, options: SkillPreset[]) {
  if (check.status === 'passed' || check.status === 'not_applicable') return
  const key = check.id.replace(/_pt_[0-9a-f]{32}$/, '')
  const id = key.startsWith('baseline_') ? 'game-polish' : healthPresets.get(key)
  return options.find(item => item.id === id && item.available && item.skills.length)
}

export function filterPresets(options: SkillPreset[], selected: string[], group: string, role: string, query: string) {
  const needle = query.trim().toLowerCase()
  return options.filter(item => {
    if (group === 'selected' ? !selected.includes(item.id) : group && group !== item.group) return false
    const matchesGroup = `${item.id} ${item.title} ${item.group}`.toLowerCase().includes(needle)
    if (!role && matchesGroup) return true
    return item.skills.some(skill => (!role || skill.roles.includes(role))
      && (matchesGroup || `${skill.name} ${skill.id}`.toLowerCase().includes(needle)))
  })
}
