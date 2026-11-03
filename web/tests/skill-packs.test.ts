import assert from 'node:assert/strict'
import test from 'node:test'
import { inSkillCategory, skillGalleryCategories, visibleSkillPacks } from '../src/skill-packs.ts'
import type { Skill, SkillPack } from '../src/types.ts'

// Isolated catalog fixtures: categories deliberately overlap between publishers.
const gamedev: SkillPack = { id: 'gamedev', name: 'Game Dev', label: '游戏开发精选', license: 'Apache-2.0', homepage: 'https://example.com/gamedev' }
const studio: SkillPack = { id: 'studio', name: 'Studio', label: '游戏工作室', license: 'MIT', homepage: 'https://example.com/studio' }
const skill = (id: string, pack?: SkillPack, patch: Partial<Skill> = {}): Skill => ({
  id, name: id, description: 'isolated catalog fixture', instructions: 'fixture', builtin: true, version: 1,
  roles: [], engines: [], enabled: false, activation: 'on_demand',
  ...(pack ? { pack, category: 'production', category_label: '制作流程' } : {}), ...patch,
})
const items = [skill('builtin'), skill('game-a', gamedev), skill('game-b', gamedev, { enabled: true }),
  skill('studio-a', studio), skill('studio-b', studio, { category: 'quality', category_label: '质量' }),
  skill('plugin-a', undefined, { plugin_id: 'fixture-plugin' })]

test('publisher and category filters do not mix equal category names across packs', () => {
  const categories = skillGalleryCategories(items)
  assert.equal(new Set(categories.map(([key]) => key)).size, categories.length)
  const studioKey = categories.find(([, label]) => label === '游戏工作室')![0]
  assert.deepEqual(items.filter(item => inSkillCategory(item, studioKey)).map(item => item.id), ['studio-a', 'studio-b'])
  const productionKeys = categories.filter(([, label]) => label === '制作流程').map(([key]) => key)
  assert.equal(productionKeys.length, 2)
  assert.deepEqual(productionKeys.map(key => items.filter(item => inSkillCategory(item, key)).map(item => item.id)),
    [['game-a', 'game-b'], ['studio-a']])
  assert.deepEqual(items.filter(item => inSkillCategory(item, 'ruojing')).map(item => item.id), ['builtin'])
  assert.deepEqual(items.filter(item => inSkillCategory(item, 'plugin')).map(item => item.id), ['plugin-a'])
})

test('each banner keeps its own total and restricts bulk actions to visible skills of that pack', () => {
  const groups = visibleSkillPacks(items, [items[2], items[3], items[5]])
  assert.deepEqual(groups.map(group => ({ pack: group.pack.id, total: group.total, ids: group.shown.map(item => item.id) })), [
    { pack: 'gamedev', total: 2, ids: ['game-b'] },
    { pack: 'studio', total: 2, ids: ['studio-a'] },
  ])
  assert.deepEqual(groups[1].shown.filter(item => !item.enabled).map(item => item.id), ['studio-a'])
  assert.deepEqual(visibleSkillPacks(items, []), [])
  assert.deepEqual(visibleSkillPacks(items, [items[0], items[5]]), [])
})
