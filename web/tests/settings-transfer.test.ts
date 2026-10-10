import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Settings } from '../src/types.ts'
import { changedSettings, makeSettingsBackup, readSettingsBackup } from '../src/components/settings/settings-transfer.ts'

const fixture = (): Settings => ({
  llm: { base_url: 'https://example.com/v1', api_key: 'saved-test-key', model: 'test-model', vision_model: 'vision', temperature: 0.4, max_tokens: 8192 },
  image: { default: 'openai', openai: { base_url: 'https://example.com/v1', api_key: 'image-key', model: 'image' }, dashscope: { base_url: 'https://example.com', api_key: 'dash-key', model: 'test' }, comfyui: { base_url: 'http://localhost:8188', checkpoint: 'test', workflow_path: '' } },
  model3d: { default: 'parametric', tripo: { api_key: 'tripo-key' }, meshy: { api_key: 'meshy-key' }, hunyuan3d_local: { base_url: 'http://localhost:8081' } },
  engines: { godot_path: '', blender_path: '', cocos_creator_path: '', unity_path: '', unreal_path: '', browser_path: '', node_path: '', godot_source: '', cocos_source: '' },
  creation: { engine: 'web', dimension: '2d', mode: 'team' }, appearance: { theme: 'light', reduce_motion: false },
  agent: { max_steps: 24, max_fix_rounds: 2 }, concurrency: { tasks: 4, llm: 4, image: 2, model3d: 2, blender: 1, engine: 1 },
  memory: { enabled: true, items: [{ id: 'sample', text: '中文界面', enabled: true }] },
})

test('backup omits every service credential and a round trip preserves settings', () => {
  const current = fixture(), backup = makeSettingsBackup(current)
  assert.equal(JSON.stringify(backup).includes('api_key'), false)
  assert.deepEqual(readSettingsBackup(JSON.stringify(backup), current), { next: current, sections: [] })
})

test('a different endpoint clears the old credential and ignores imported credentials', () => {
  const current = fixture()
  const result = readSettingsBackup(JSON.stringify({ llm: { base_url: 'https://another.example/v1', api_key: 'untrusted-key' } }), current)
  assert.equal(result.next.llm.api_key, '')
  assert.equal(result.next.image.openai.api_key, 'image-key')
  assert.deepEqual(result.sections, ['llm'])
  assert.equal(current.llm.api_key, 'saved-test-key')
})

test('partial import preserves omitted fields and never mutates the input', () => {
  const current = fixture()
  const { next, sections } = readSettingsBackup(JSON.stringify({ appearance: { theme: 'dark' } }), current)
  assert.equal(next.appearance.theme, 'dark')
  assert.equal(current.appearance.theme, 'light')
  assert.deepEqual(next.memory, current.memory)
  assert.deepEqual(sections, ['appearance'])
})

test('saving independent preferences does not send stale credentials, model selection or memory lists', () => {
  const original = fixture(), next = structuredClone(original)
  next.llm.temperature = 0.8
  next.memory.enabled = false
  assert.deepEqual(changedSettings(original, next), { llm: { temperature: 0.8 }, memory: { enabled: false } })
  assert.deepEqual(changedSettings(original, original), {})
})

test('a changed memory list is sent intact and a changed endpoint includes its cleared credential', () => {
  const original = fixture(), next = structuredClone(original)
  next.memory.items.push({ id: 'second', text: '像素风', enabled: true })
  next.llm.base_url = 'https://different.example/v1'
  next.llm.api_key = ''
  assert.deepEqual(changedSettings(original, next), {
    llm: { base_url: 'https://different.example/v1', api_key: '' },
    memory: { items: next.memory.items },
  })
})

test('invalid preferences, injection keys and unsupported versions are rejected', () => {
  for (const input of [
    '{"__proto__":{"polluted":true}}', '{"constructor":{}}', '{"llm":{"max_tokens":1}}',
    '{"creation":{"engine":"unknown"}}', '{"appearance":{"reduce_motion":"yes"}}',
    '{"llm":{"base_url":"javascript:alert(1)"}}', '{"concurrency":{"llm":1.5}}',
    '{"format":"ruojing-settings","version":2,"settings":{}}',
  ]) assert.throws(() => readSettingsBackup(input, fixture()))
})

test('invalid or duplicated memories cannot replace a valid saved list', () => {
  const current = fixture()
  for (const items of [
    [{ id: 'a', text: '', enabled: true }],
    [{ id: 'a', text: 'one', enabled: true }, { id: 'b', text: ' ONE ', enabled: true }],
    [{ id: 'a', text: 'one', enabled: true }, { id: 'a', text: 'two', enabled: true }],
    Array.from({ length: 51 }, (_, i) => ({ id: String(i), text: String(i), enabled: true })),
  ]) assert.throws(() => readSettingsBackup(JSON.stringify({ memory: { items } }), current))
  assert.equal(current.memory.items[0].text, '中文界面')
})
