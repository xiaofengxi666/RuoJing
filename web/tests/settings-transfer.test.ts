import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Settings } from '../src/types.ts'
import { changedSettings, makeSettingsBackup, readSettingsBackup } from '../src/components/settings/settings-transfer.ts'

const fixture = (): Settings => ({
  llm: { base_url: 'https://example.com/v1', api_key: 'saved-test-key', model: 'test-model', vision_model: 'vision', temperature: 0.4, max_tokens: 8192, max_retries: 3, max_stream_retries: 2, max_rate_limit_retries: 6, truncation_max_tokens: 32768, explicit_cache: false, reasoning_effort: 'auto', role_models: { producer: '', engineer: '', qa: '', summary: '', canvas: '' }, task_models: { routing: '', focused: '', complex: '' }, model_limits: [], model_prices: [] },
  image: { default: 'openai', openai: { base_url: 'https://example.com/v1', api_key: 'image-key', model: 'image' }, dashscope: { base_url: 'https://example.com', api_key: 'dash-key', model: 'test' }, comfyui: { base_url: 'http://localhost:8188', checkpoint: 'test', workflow_path: '' } },
  model3d: { default: 'parametric', tripo: { api_key: 'tripo-key' }, meshy: { api_key: 'meshy-key' }, hunyuan3d_local: { base_url: 'http://localhost:8081' } },
  engines: { godot_path: '', blender_path: '', cocos_creator_path: '', unity_path: '', unreal_path: '', browser_path: '', node_path: '', godot_source: '', cocos_source: '' },
  creation: { engine: 'web', dimension: '2d', mode: 'team', quality: 'high', project_directory: '' }, appearance: { theme: 'light', reduce_motion: false },
  agent: { web_art_direction: true, web_game_mind: false, web_game_mind_draft: false, web_game_mind_handoff: true, web_game_mind_motion: true, web_player_observer: false, web_game_mind_art_guidance: false, web_game_mind_preview_guidance: true, web_free_creation: false, web_playtest_polish: true, web_delivery_polish: true, web_decision_probe: true, web_level_transfer: true, web_decision_recheck: true, max_steps: 24, max_fix_rounds: 2, max_replans: 1, context_budget: 160000, auto_compact_token_limit: 320000, max_parallel_tools: 4, llm_compaction: true, max_context_retries: 3, max_continuations: 1, max_task_output_tokens: 262144, max_task_seconds: 1800, max_run_tokens: 0, max_session_resumes: 0, session_resume_escalate_model: false, directed_team_notes: false, staged_run_workspace: false, auto_direct_web: false, producer_handoff_review: false, auto_permission_reviewer: false, status_line: false, native_image_input: true, window_scaled_limits: false, quality_report_preview: true, tool_output_synopsis: true, task_continuity: false, inspect_run_status: false, memory_hybrid: false, memory_shadow: false, deferred_mcp_tools: false, agent_goal_loop: false, max_subagents: 4, max_subagent_steps: 8, max_subagent_output_tokens: 8192, max_subagent_seconds: 300 }, concurrency: { tasks: 4, subagents: 2, llm: 4, image: 2, model3d: 2, blender: 1, engine: 1 },
  memory: { enabled: true, items: [{ id: 'sample', text: '中文界面', enabled: true }] },
})

test('old backups discard retired DSL switches without accepting unknown settings', () => {
  const current = fixture()
  const retired = { dsl_check_source_context: true, dsl_check_full_source: false, dsl_deduplicate_source: true, dsl_headless_bots: true }
  const backup = { format: 'ruojing-settings', version: 1, settings: { agent: { ...retired, max_steps: 12 } } }
  const { next, sections } = readSettingsBackup(JSON.stringify(backup), current)
  assert.deepEqual(sections, ['agent'])
  assert.deepEqual(changedSettings(current, next), { agent: { max_steps: 12 } })
  assert.deepEqual(readSettingsBackup(JSON.stringify({ agent: retired }), current).sections, [])
  for (const patch of [{ agent: { ...retired, dsl_unknown_setting: true } }, { llm: retired }, { 'agent.dsl_headless_bots': true }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify(patch), current), /未知设置/)
  }
})

test('rate limit and truncation settings survive backup, disabling and old imports', () => {
  const current = fixture()
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(current)), current).next, current)
  const old = readSettingsBackup(JSON.stringify({ llm: { max_tokens: 4096 } }), current).next
  assert.equal(old.llm.max_rate_limit_retries, 6)
  assert.equal(old.llm.truncation_max_tokens, 32768)
  for (const llm of [
    { max_rate_limit_retries: 0, truncation_max_tokens: 0 },
    { max_rate_limit_retries: 12, truncation_max_tokens: 131072 },
  ]) {
    const next = readSettingsBackup(JSON.stringify({ llm }), current).next
    assert.equal(next.llm.max_rate_limit_retries, llm.max_rate_limit_retries)
    assert.equal(next.llm.truncation_max_tokens, llm.truncation_max_tokens)
    assert.deepEqual(changedSettings(current, next), { llm })
    assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  }
  for (const llm of [
    { max_rate_limit_retries: -1 }, { max_rate_limit_retries: 13 }, { max_rate_limit_retries: 1.5 },
    { truncation_max_tokens: -1 }, { truncation_max_tokens: 131073 }, { truncation_max_tokens: 0.5 },
  ]) assert.throws(() => readSettingsBackup(JSON.stringify({ llm }), current))
})

test('expert backup omits credentials and restores only matching role and endpoint keys', () => {
  const current = fixture()
  current.llm.expert_connections = [{ role:'qa', model:'audit', base_url:'http://localhost:10401/v1', api_key:'saved-fixture' }]
  const exported = JSON.stringify(makeSettingsBackup(current))
  assert.ok(!exported.includes('saved-fixture'))
  assert.deepEqual(readSettingsBackup(exported, current).next, current)
  const imported = { llm:{ expert_connections:[{ role:'qa', base_url:'http://localhost:10402/v1', model:'same', api_key:'injected' }] } }
  assert.equal(readSettingsBackup(JSON.stringify(imported), current).next.llm.expert_connections?.[0].api_key, '')
})

test('team fusion choices survive backup and old imports and reject incomplete configurations', () => {
  const current = fixture()
  current.llm.team_fusion = { enabled: false, lead_model: '', executor_model: '' }
  const fusion = { enabled: true, lead_model: 'leader', executor_model: 'economy' }
  const next = readSettingsBackup(JSON.stringify({ llm: { team_fusion: fusion } }), current).next
  assert.deepEqual(next.llm.team_fusion, fusion)
  assert.deepEqual(changedSettings(current, next), { llm: { team_fusion: fusion } })
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  assert.deepEqual(readSettingsBackup(JSON.stringify({ llm: { max_tokens: 4096 } }), next).next.llm.team_fusion, fusion)
  assert.deepEqual(readSettingsBackup(JSON.stringify({ llm: { team_fusion: { enabled: false } } }), next).next.llm.team_fusion,
    { ...fusion, enabled: false })
  for (const invalid of [{ enabled: true }, { lead_model: 'bad\nname' }, { executor_model: 'x'.repeat(201) }, { enabled: 'yes' }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { team_fusion: invalid } }), current))
  }
})

test('subagent settings import with bounds and old backups retain defaults', () => {
  const current = fixture()
  const old = readSettingsBackup(JSON.stringify({ agent: { max_steps: 12 } }), current).next
  assert.equal(old.agent.max_subagents, 4)
  assert.equal(old.concurrency.subagents, 2)
  const next = readSettingsBackup(JSON.stringify({ agent: { max_subagents: 0, max_subagent_steps: 24,
    max_subagent_output_tokens: 65536, max_subagent_seconds: 600 }, concurrency: { subagents: 1 } }), current).next
  assert.equal(next.agent.max_subagents, 0)
  assert.equal(next.agent.max_subagent_steps, 24)
  assert.equal(next.concurrency.subagents, 1)
  for (const agent of [{ max_subagents: 9 }, { max_subagent_steps: 25 }, { max_subagent_seconds: 601 },
    { max_subagent_output_tokens: 65537 }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify({ agent }), current))
  }
})

test('runtime recovery settings import with bounds and old backups retain new defaults', () => {
  const current = fixture()
  const old = readSettingsBackup(JSON.stringify({ agent: { max_steps: 12, max_fix_rounds: 1 } }), current).next
  assert.equal(old.agent.context_budget, 160000)
  assert.equal(old.agent.max_parallel_tools, 4)
  assert.equal(old.agent.llm_compaction, true)
  assert.equal(old.agent.max_context_retries, 3)
  const next = readSettingsBackup(JSON.stringify({ agent: { context_budget: 48000, max_parallel_tools: 2 }, llm: { max_retries: 0 } }), current).next
  assert.equal(next.agent.context_budget, 48000)
  assert.equal(next.agent.auto_compact_token_limit, 0)
  assert.equal(old.agent.auto_compact_token_limit, 320000)
  const custom = { agent: { auto_compact_token_limit: 250000, context_budget: 48000 } }
  assert.equal(readSettingsBackup(JSON.stringify(custom), current).next.agent.auto_compact_token_limit, 250000)
  for (const value of [-1, 2000001, 0.5]) {
    assert.throws(() => readSettingsBackup(JSON.stringify({ agent: { auto_compact_token_limit: value } }), current))
  }
  assert.equal(next.llm.max_retries, 0)
  const recovery = readSettingsBackup(JSON.stringify({ agent: { llm_compaction: false, max_context_retries: 0 } }), current).next
  assert.equal(recovery.agent.llm_compaction, false)
  assert.equal(recovery.agent.max_context_retries, 0)
  for (const patch of [{ agent: { context_budget: 15999 } }, { agent: { max_parallel_tools: 17 } }, { llm: { max_retries: 9 } }, { agent: { max_context_retries: 6 } }, { agent: { max_context_retries: -1 } }, { agent: { llm_compaction: 'yes' } }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify(patch), current))
  }
})

test('reasoning and task budgets survive backup with strict bounds', () => {
  const current = fixture()
  const next = readSettingsBackup(JSON.stringify({ llm: { reasoning_effort: 'low' }, agent: { max_continuations: 0, max_task_seconds: 120, max_task_output_tokens: 16384 } }), current).next
  assert.equal(next.llm.reasoning_effort, 'low')
  assert.equal(next.agent.max_continuations, 0)
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  for (const patch of [{ llm: { reasoning_effort: 'unknown' } }, { agent: { max_continuations: 4 } },
    { agent: { max_task_seconds: 0 } }, { agent: { max_task_seconds: 86401 } }, { agent: { max_task_output_tokens: 0 } }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify(patch), current))
  }
  const old = readSettingsBackup(JSON.stringify({ llm: { max_tokens: 8192 } }), current).next
  assert.equal(old.llm.reasoning_effort, 'auto')
  assert.equal(old.agent.max_continuations, 1)
})

test('Responses reasoning modes round trip through settings backups', () => {
  const current = fixture()
  current.llm.protocol = 'openai_responses'
  current.llm.base_url = 'https://api.openai.com/v1'
  current.llm.model = 'gpt-6.3-astra'
  for (const reasoning_effort of ['ultra', 'persistent']) {
    const patch = { llm: { reasoning_effort }, agent: { max_task_seconds: 86400 } }
    const next = readSettingsBackup(JSON.stringify(patch), current).next
    assert.deepEqual(changedSettings(current, next), patch)
    assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  }
})

test('switching protocol before saving a new reasoning mode sends the automatic fallback shown in the form', () => {
  const current = fixture()
  current.llm.protocol = 'openai_responses'
  current.llm.base_url = 'https://api.orange30.top/v1'
  current.llm.model = 'gpt-6.3-astra'
  const next = structuredClone(current)
  next.llm.reasoning_effort = 'persistent'
  next.llm.protocol = 'openai'
  assert.deepEqual(changedSettings(current, next), { llm: { protocol: 'openai', reasoning_effort: 'auto' } })
  assert.equal(next.llm.reasoning_effort, 'persistent')
})

test('role model settings round trip and old backups preserve route defaults', () => {
  const current = fixture()
  const old = readSettingsBackup(JSON.stringify({ llm: { model: 'legacy' } }), current).next
  assert.deepEqual(old.llm.role_models, current.llm.role_models)
  const next = readSettingsBackup(JSON.stringify({ llm: { role_models: { qa: 'small', summary: 'compact' } } }), current).next
  assert.deepEqual(changedSettings(current, next), { llm: { role_models: { qa: 'small', summary: 'compact' } } })
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { role_models: { qa: 1 } } }), current))
  assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { role_models: { unknown: 'x' } } }), current))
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
    '{"creation":{"engine":"unknown"}}', '{"creation":{"quality":"invalid"}}', '{"appearance":{"reduce_motion":"yes"}}',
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

test('older settings backups keep the default quality and valid quality choices round trip', () => {
  const current = fixture()
  assert.equal(readSettingsBackup('{"creation":{"engine":"web"}}', current).next.creation.quality, 'high')
  for (const quality of ['medium', 'high', 'very_high', 'maximum', 'ultra', 'low']) {
    const { next } = readSettingsBackup(JSON.stringify({ creation: { quality } }), current)
    assert.equal(next.creation.quality, quality)
    assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  }
})


test('automatic execution and model tiers survive backup without overriding manual preferences', () => {
  const current = fixture()
  const next = readSettingsBackup(JSON.stringify({ creation: { mode: 'auto' }, llm: { task_models: { focused: 'small-code' } } }), current).next
  assert.equal(next.creation.mode, 'auto')
  assert.equal(next.llm.task_models.focused, 'small-code')
  assert.equal(next.llm.task_models.complex, '')
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  assert.equal(readSettingsBackup(JSON.stringify({ llm: { model: 'new' } }), current).next.creation.mode, 'team')
  assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { task_models: { arbitrary: 'model' } } }), current))
})

test('model limits round trip with strict bounds', () => {
  const current = fixture()
  const limits = [{ pattern: 'qwen', context_window: 32000, max_output: 4096, tool_output_tokens: 512, vision: true }]
  const next = readSettingsBackup(JSON.stringify({ llm: { model_limits: limits } }), current).next
  assert.deepEqual(next.llm.model_limits, limits)
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  for (const patch of [
    { llm: { model_limits: [{ pattern: '', context_window: 32000, max_output: 4096, vision: false }] } },
    { llm: { model_limits: [{ pattern: 'qwen', context_window: 1000, max_output: 4096, vision: false }] } },
    { llm: { model_limits: [{ pattern: 'qwen', context_window: 32000, max_output: 1, vision: false }] } },
    { llm: { model_limits: [{ ...limits[0], tool_output_tokens: 12001 }] } },
    { llm: { model_limits: [{ ...limits[0], tool_output_tokens: 255 }] } },
    { llm: { model_limits: [{ pattern: 'qwen', context_window: 32000, max_output: 4096, tools: 'false' }] } },
  ]) assert.throws(() => readSettingsBackup(JSON.stringify(patch), current))
})

test('model capabilities preserve unknown, supported and unsupported across backups', () => {
  const current = fixture()
  const limits = [{ pattern: 'example', context_window: 32000, max_output: 4096, vision: null, tools: false, reasoning: true }]
  const next = readSettingsBackup(JSON.stringify({ llm: { model_limits: limits } }), current).next
  assert.deepEqual(next.llm.model_limits, limits)
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  const missing = [{ pattern: 'legacy', context_window: 32000, max_output: 4096 }]
  assert.deepEqual(readSettingsBackup(JSON.stringify({ llm: { model_limits: missing } }), current).next.llm.model_limits, missing)
})

test('prices round trip with separate currencies and zero distinct from missing', () => {
  const current = fixture()
  const price = { model: 'example', base_url: 'https://example.com/v1', currency: 'CNY', input: 2, output: 0, cache_read: 0, cache_write: null, source: 'account quote' }
  const prices = [price, { ...price, model: 'another', currency: 'USD' }]
  const next = readSettingsBackup(JSON.stringify({ llm: { model_prices: prices } }), current).next
  assert.deepEqual(next.llm.model_prices, prices)
  assert.deepEqual(changedSettings(current, next), { llm: { model_prices: prices } })
  assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
  assert.deepEqual(readSettingsBackup('{"llm":{"model":"legacy"}}', current).next.llm.model_prices, [])
  for (const patch of [{ input: null }, { output: '2' }, { cache_read: -1 }, { cache_write: true }, { currency: 'usd' },
    { base_url: 'https://user:secret@example.com/v1' }, { base_url: 'https://example.com/v1?key=secret' }, { extra: 1 }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { model_prices: [{ ...price, ...patch }] } }), current))
  }
  assert.throws(() => readSettingsBackup(JSON.stringify({ llm: { model_prices: [price, { ...price, base_url: price.base_url + '/' }] } }), current))
})


test('web design settings survive old backups, independent toggles and export', () => {
  const current = fixture()
  for (const name of ['web_art_direction', 'web_game_mind', 'web_game_mind_draft', 'web_game_mind_handoff', 'web_game_mind_motion', 'web_player_observer', 'web_game_mind_art_guidance', 'web_game_mind_preview_guidance', 'web_free_creation', 'web_playtest_polish', 'web_delivery_polish', 'web_decision_probe', 'web_level_transfer', 'web_decision_recheck'] as const) {
    const value = !current.agent[name]
    const change = { agent: { [name]: value } }
    const { next } = readSettingsBackup(JSON.stringify(change), current)
    assert.deepEqual(changedSettings(current, next), change)
    assert.deepEqual(readSettingsBackup(JSON.stringify(makeSettingsBackup(next)), current).next, next)
    assert.equal(readSettingsBackup('{"agent":{"max_steps":10}}', next).next.agent[name], value)
    assert.throws(() => readSettingsBackup(JSON.stringify({ agent: { [name]: 'false' } }), current))
  }
})

test('experiment switches import within bounds and old backups keep them off', () => {
  const current = fixture()
  const old = readSettingsBackup(JSON.stringify({ agent: { max_steps: 12 } }), current).next
  assert.equal(old.agent.max_session_resumes, 0)
  assert.equal(old.agent.session_resume_escalate_model, false)
  assert.equal(old.agent.directed_team_notes, false)
  assert.equal(old.agent.staged_run_workspace, false)
  assert.equal(old.agent.auto_direct_web, false)
  assert.equal(old.agent.producer_handoff_review, false)
  assert.equal(old.agent.auto_permission_reviewer, false)
  assert.equal(old.agent.status_line, false)
  assert.equal(old.agent.native_image_input, true)
  assert.equal(old.agent.window_scaled_limits, false)
  assert.equal(old.agent.quality_report_preview, true)
  assert.equal(old.agent.tool_output_synopsis, true)
  assert.equal(old.agent.task_continuity, false)
  for (const name of ['inspect_run_status', 'memory_hybrid', 'memory_shadow'] as const) {
    assert.equal(old.agent[name], false)
    assert.equal(readSettingsBackup(JSON.stringify({ agent: { [name]: true } }), current).next.agent[name], true)
    assert.throws(() => readSettingsBackup(JSON.stringify({ agent: { [name]: 'true' } }), current))
  }
  assert.equal(old.agent.agent_goal_loop, false)
  assert.equal(readSettingsBackup(JSON.stringify({ agent: { agent_goal_loop: true } }), current).next.agent.agent_goal_loop, true)
  assert.throws(() => readSettingsBackup(JSON.stringify({ agent: { agent_goal_loop: 'yes' } }), current))
  assert.equal(old.agent.deferred_mcp_tools, false)
  assert.equal(readSettingsBackup(JSON.stringify({ agent: { deferred_mcp_tools: true } }), current).next.agent.deferred_mcp_tools, true)
  assert.throws(() => readSettingsBackup(JSON.stringify({ agent: { deferred_mcp_tools: 'yes' } }), current))
  assert.equal(readSettingsBackup(JSON.stringify({ agent: { task_continuity: true } }), current).next.agent.task_continuity, true)
  const withoutPreview = readSettingsBackup(JSON.stringify({ agent: { quality_report_preview: false, tool_output_synopsis: false } }), current).next
  assert.equal(withoutPreview.agent.quality_report_preview, false)
  assert.equal(withoutPreview.agent.tool_output_synopsis, false)
  const next = readSettingsBackup(JSON.stringify({ agent: { max_session_resumes: 3, session_resume_escalate_model: true, directed_team_notes: true, staged_run_workspace: true, auto_direct_web: true, producer_handoff_review: true, auto_permission_reviewer: true, status_line: true, native_image_input: false, window_scaled_limits: true } }), current).next
  assert.equal(next.agent.max_session_resumes, 3)
  assert.equal(next.agent.session_resume_escalate_model, true)
  assert.equal(next.agent.directed_team_notes, true)
  assert.equal(next.agent.staged_run_workspace, true)
  assert.equal(next.agent.auto_direct_web, true)
  assert.equal(next.agent.producer_handoff_review, true)
  assert.equal(next.agent.auto_permission_reviewer, true)
  assert.equal(next.agent.status_line, true)
  assert.equal(next.agent.native_image_input, false)
  assert.equal(readSettingsBackup('{"agent":{"max_steps":12}}', next).next.agent.native_image_input, false)
  assert.equal(next.agent.window_scaled_limits, true)
  for (const agent of [{ max_session_resumes: 4 }, { max_session_resumes: -1 }, { auto_direct_web: 1 }, { status_line: 1 }, { native_image_input: 'yes' }, { window_scaled_limits: 'yes' },
    { producer_handoff_review: 1 }, { auto_permission_reviewer: 1 }, { session_resume_escalate_model: 'yes' }, { directed_team_notes: 1 }, { staged_run_workspace: 'true' }]) {
    assert.throws(() => readSettingsBackup(JSON.stringify({ agent }), current))
  }
})
