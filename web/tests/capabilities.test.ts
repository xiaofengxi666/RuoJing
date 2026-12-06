import assert from 'node:assert/strict'
import { test } from 'node:test'
import { capabilityCatalog, capabilitySpec, draftCapabilities, generationOptionsForCapabilities, isMcpCapability, missingRecommendedRoles, normalizeCapabilityId, parseMcpCapability } from '../src/capabilities.ts'
import type { DevelopmentPlugin } from '../src/development.ts'
import type { CapabilityCatalogItem, SkillFields, TeamFields } from '../src/types.ts'

const live: CapabilityCatalogItem[] = [
  { id: 'image', label: 'AI 图像生成', description: '生图', configured: true, provider: 'OpenAI', tools: ['generate_image'], roles: ['artist'], settings_section: 'image', fallback: 'CC0' },
  { id: 'sfx', label: 'AI 音效生成', description: '音效', configured: false, provider: null, tools: ['generate_game_audio'], roles: ['sound_designer'], settings_section: 'game_audio', fallback: 'WebAudio' },
]

test('capabilityCatalog merges live readiness with static fallback specs', () => {
  const merged = capabilityCatalog(live)
  assert.equal(merged.length, 7)
  assert.equal(merged.find(item => item.id === 'image')?.configured, true)
  assert.equal(merged.find(item => item.id === 'image')?.provider, 'OpenAI')
  assert.equal(merged.find(item => item.id === 'sfx')?.configured, false)
  assert.equal(merged.find(item => item.id === 'model3d')?.configured, false)
})

test('draftCapabilities merges capability declarations across skill, expert, and plugin drafts', () => {
  const skill: SkillFields = {
    name: '原画生图', description: '生图', instructions: '调 generate_image', roles: ['artist'], engines: ['web'], enabled: true, activation: 'on_demand',
    capabilities: [{ id: 'image', required: false, fallback: 'CC0' }],
  }
  assert.deepEqual(draftCapabilities('skill', skill), [{ id: 'image', required: false, fallback: 'CC0' }])

  const team: TeamFields = {
    name: '全能组', description: '资产组', engine: 'web', instructions: '协作',
    members: [{ role: 'producer', instructions: '' }, { role: 'web_engineer', instructions: '' }, { role: 'qa', instructions: '' }],
    skill_ids: [], capabilities: ['image', 'sfx'], enabled: true,
  }
  assert.deepEqual(draftCapabilities('expert', team).map(entry => entry.id), ['image', 'sfx'])

  const plugin: DevelopmentPlugin = {
    name: '资产插件', description: '包', version: '1.0.0',
    skills: [skill, { ...skill, name: '强依赖生图', capabilities: [{ id: 'image', required: true, fallback: '' }, { id: 'sfx', required: false, fallback: 'WebAudio' }] }],
    canvas: [],
  }
  const merged = draftCapabilities('plugin', plugin)
  assert.deepEqual(merged, [
    { id: 'image', required: true, fallback: 'CC0' },
    { id: 'sfx', required: false, fallback: 'WebAudio' },
  ])
})

test('missingRecommendedRoles flags missing specialists for selected external APIs', () => {
  const available = ['producer', 'artist', 'modeler', 'sound_designer', 'web_engineer', 'qa']
  assert.deepEqual(missingRecommendedRoles(['image', 'sfx'], ['web_engineer', 'qa'], available), ['artist', 'sound_designer'])
  assert.deepEqual(missingRecommendedRoles(['image', 'sfx'], ['artist', 'sound_designer', 'qa'], available), [])
  assert.deepEqual(missingRecommendedRoles(['video'], ['motion_designer'], [...available, 'motion_designer']), [])
})

test('generationOptionsForCapabilities enables declared capabilities without clobbering others', () => {
  const updated = generationOptionsForCapabilities({ image: false, model3d: false }, ['image', 'sfx', 'tts'])
  assert.deepEqual(updated, { image: true, model3d: false, sfx: true, tts: true })
  const unchanged = generationOptionsForCapabilities({ image: false, model3d: true }, ['blender'])
  assert.deepEqual(unchanged, { image: false, model3d: true })
})

test('MCP capabilities normalize, merge into catalog, resolve tool-scoped specs, and recommend allowed roles', () => {
  assert.equal(normalizeCapabilityId(' mcp:suno-api '), 'mcp:suno-api')
  assert.equal(normalizeCapabilityId('mcp:suno-api/*'), 'mcp:suno-api')
  assert.equal(normalizeCapabilityId('mcp:suno-api/compose_bgm'), 'mcp:suno-api/compose_bgm')
  assert.equal(normalizeCapabilityId('mcp:../bad'), null)
  assert.equal(normalizeCapabilityId('mcp:'), null)
  assert.equal(isMcpCapability('mcp:suno-api/compose_bgm'), true)
  assert.deepEqual(parseMcpCapability('mcp:suno-api/compose_bgm'), { serverId: 'suno-api', tool: 'compose_bgm' })

  const liveWithMcp: CapabilityCatalogItem[] = [
    ...live,
    {
      id: 'mcp:suno-api', label: 'MCP · Suno 音乐桥', description: '生成配乐', configured: true,
      provider: 'MCP (HTTP)', tools: ['mcp_list_tools', 'mcp_call_tool'], roles: ['sound_designer'],
      settings_section: 'extensions', fallback: '改用内置工具', source: 'mcp', server_id: 'suno-api', trusted: false,
    },
  ]
  const catalog = capabilityCatalog(liveWithMcp)
  assert.equal(catalog.length, 8)
  assert.equal(catalog[7].id, 'mcp:suno-api')

  const toolSpec = capabilitySpec('mcp:suno-api/compose_bgm', liveWithMcp)
  assert.equal(toolSpec.label, 'MCP · Suno 音乐桥/compose_bgm')
  assert.equal(toolSpec.configured, true)
  assert.deepEqual(toolSpec.roles, ['sound_designer'])

  const missing = missingRecommendedRoles(
    ['mcp:suno-api/compose_bgm'],
    ['web_engineer', 'qa'],
    ['producer', 'sound_designer', 'web_engineer', 'qa'],
    liveWithMcp,
  )
  assert.deepEqual(missing, ['sound_designer'])
})
