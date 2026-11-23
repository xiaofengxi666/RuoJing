import assert from 'node:assert/strict'
import { test } from 'node:test'
import { availablePluginTemplates, pluginTemplateDoc } from '../src/canvas-plugin-templates.ts'
import type { Plugin } from '../src/types.ts'

const plugin: Plugin = { id: 'plug_fixture', name: '合成模板包', description: '独立夹具', enabled: true, version: 1, manifest_version: '1.0.0',
  skills: [{ name: '合成检查', description: '交付检查', instructions: '检查重开', roles: ['qa'], engines: ['web'], enabled: true }],
  canvas: [{ name: '合成检查节点', description: '执行交付检查', kind: 'rule', role: 'qa', skill_ids: ['plug_fixture-0'], tools: [],
    data: { when: '交付时', then: '检查重开', enabled: true } }] }

test('plugin templates carry installed skill IDs and role settings into a fresh canvas document', () => {
  const first = pluginTemplateDoc(plugin, plugin.canvas![0])
  const second = pluginTemplateDoc(plugin, plugin.canvas![0])
  assert.notEqual(first.nodes[0].id, second.nodes[0].id)
  assert.equal(first.nodes[0].exec?.role, 'qa')
  assert.deepEqual(first.nodes[0].exec?.skill_ids, ['plug_fixture-0'])
  assert.equal(first.nodes[0].layout_group, plugin.name)
  assert.deepEqual(first.nodes[0].data, plugin.canvas![0].data)
  first.nodes[0].exec!.skill_ids!.push('unrelated')
  assert.deepEqual(plugin.canvas![0].skill_ids, ['plug_fixture-0'])
})

test('disabled packages disappear and templates with disabled dependencies cannot be inserted', () => {
  assert.equal(availablePluginTemplates([{ ...plugin, enabled: false }]).length, 0)
  assert.equal(availablePluginTemplates([plugin])[0].ready, true)
  assert.equal(availablePluginTemplates([{ ...plugin, skills: [{ ...plugin.skills[0], enabled: false }] }])[0].ready, false)
  assert.equal(availablePluginTemplates([{ ...plugin, skills: [] }])[0].ready, false)
  assert.equal(availablePluginTemplates([plugin], [{ id: 'plug_fixture-0', enabled: false }])[0].ready, false)
})

test('legacy templates that reference local skills follow the skill library state', () => {
  const legacy: Plugin = { ...plugin, canvas: [{ ...plugin.canvas![0], skill_ids: ['skl_local', 'plug_fixture-0'] }] }
  assert.equal(availablePluginTemplates([legacy], [{ id: 'skl_local', enabled: true }])[0].ready, true)
  assert.equal(availablePluginTemplates([legacy], [{ id: 'skl_local', enabled: false }])[0].ready, false)
  assert.equal(availablePluginTemplates([legacy], [])[0].ready, false)
  assert.equal(availablePluginTemplates([legacy])[0].ready, false)
})

test('missing optional node data gets normal canvas defaults before server validation', () => {
  const doc = pluginTemplateDoc(plugin, { name: '参数', description: '', kind: 'params', data: {} })
  assert.deepEqual(doc.nodes[0].data, { items: [] })
  assert.deepEqual(doc.nodes[0].exec?.skill_ids, [])
  assert.equal(doc.nodes[0].synced, null)
})
