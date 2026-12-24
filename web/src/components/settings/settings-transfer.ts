import { QUALITY_VALUES } from '../../production-quality.ts'
import type { Settings, SettingsPatch } from '../../types'
import { readModelLimits, readModelPrices } from './model-tables.ts'
import { protocolOptions } from '../../model-protocols.ts'
import { modelDetails, REASONING_OPTIONS } from '../../model-picker.ts'

export const SETTING_LABELS: Record<keyof Settings, string> = {
  creation: '创作偏好', appearance: '外观', llm: '大语言模型', image: '图片生成', video: '视频生成', tts: '语音生成', game_audio: '游戏音频', model3d: '3D 生成', engines: '引擎与工具', agent: 'Agent 运行', concurrency: '并发控制', memory: '长期记忆', skill_market: '在线技能市场',
}

// Kept in sync with REMOVED_AGENT_KEYS by test_settings_contract.py.
const RETIRED_AGENT_KEYS = new Set(['dsl_check_source_context', 'dsl_check_full_source', 'dsl_deduplicate_source', 'dsl_headless_bots'])

function object(value: unknown): value is Record<string, unknown> { return !!value && typeof value === 'object' && !Array.isArray(value) }

export function changedSettings(original: Settings, next: Settings): SettingsPatch {
  function diff(before: Record<string, unknown>, after: Record<string, unknown>): Record<string, unknown> {
    return Object.fromEntries(Object.entries(after).filter(([key, value]) => JSON.stringify(before[key]) !== JSON.stringify(value)).map(([key, value]) => {
      const previous = before[key]
      return [key, object(previous) && object(value) ? diff(previous, value) : value]
    }))
  }
  const patch = diff(original as unknown as Record<string, unknown>, next as unknown as Record<string, unknown>) as SettingsPatch
  // A user may choose an advanced mode, then change the connection before saving.
  if (patch.llm?.reasoning_effort && modelDetails(next.llm.model, next.llm).settingsEffort === 'auto') {
    patch.llm.reasoning_effort = 'auto'
  }
  return patch
}

export function withoutSecrets(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(withoutSecrets)
  if (!object(value)) return value
  return Object.fromEntries(Object.entries(value).filter(([key]) => key !== 'api_key').map(([key, item]) => [key, withoutSecrets(item)]))
}

export function makeSettingsBackup(settings: Settings) {
  return { format: 'ruojing-settings', version: 1, exported_at: new Date().toISOString(), settings: withoutSecrets(settings) }
}

const enums: Record<string, string[]> = {
  'llm.protocol': protocolOptions.map(([value]) => value),
  'tts.default': ['fishaudio', 'minimax', 'volcengine', 'qwentts'],
  'llm.reasoning_effort': REASONING_OPTIONS.map(option => option.value),
  'creation.quality': [...QUALITY_VALUES],
  'creation.engine': ['web', 'godot', 'aot', 'wechat', 'android', 'cocos', 'unity', 'unreal'], 'creation.dimension': ['2d', '3d'], 'creation.mode': ['agent', 'auto', 'team', 'expert'],
  'appearance.theme': ['light', 'dark', 'system'], 'image.default': ['dashscope', 'openai', 'comfyui', 'kling', 'qwen_maas'], 'video.default': ['openai', 'kling', 'vidu', 'pixverse'],
  'image.qwen_maas.edit_model': ['qwen-image-edit-2509', 'qwen_image_edit'], 'video.vidu.model': ['turbo', 'pro'],
  'image.kling.model': ['kling-4.0'], 'video.kling.model': ['kling-4.0', 'kling-4.0-flash'], 'model3d.default': ['parametric', 'tripo', 'meshy', 'hunyuan3d_local'],
  'skill_market.oauth_provider': ['gitcode', 'github', 'agentos'],
}

export function readSettingsBackup(text: string, current: Settings): { next: Settings; sections: (keyof Settings)[] } {
  let input: unknown
  try { input = JSON.parse(text.replace(/^\uFEFF/, '')) } catch { throw new Error('无法读取 JSON，请选择若境导出的设置备份。') }
  if (!object(input)) throw new Error('设置备份必须是 JSON 对象。')
  if ('format' in input && (input.format !== 'ruojing-settings' || input.version !== 1)) throw new Error('不支持此备份格式或版本。')
  const patch = 'settings' in input ? input.settings : input
  if (!object(patch) || !Object.keys(patch).length) throw new Error('备份中没有可导入的设置。')
  function merge(base: Record<string, unknown>, changes: Record<string, unknown>, path = ''): Record<string, unknown> {
    const result = structuredClone(base)
    for (const [key, value] of Object.entries(changes)) {
      const name = path ? `${path}.${key}` : key
      if (key === 'api_key' || (path === 'agent' && RETIRED_AGENT_KEYS.has(key))) continue
      if (!Object.hasOwn(base, key) || ['__proto__', 'constructor', 'prototype'].includes(key)) throw new Error(`未知设置：${name}`)
      const original = base[key]
      if (object(original)) {
        if (!object(value)) throw new Error(`${name} 必须为对象。`)
        result[key] = merge(original, value, name)
      } else if (Array.isArray(original)) {
        if (!Array.isArray(value)) throw new Error(`${name} 必须是列表。`)
        if (name === 'llm.expert_connections') {
          const seen = new Set<string>()
          if (value.length > 80) throw new Error('专家连接最多 80 项。')
          result[key] = value.map(item => {
            if (!object(item) || typeof item.role !== 'string' || !/^[a-z][a-z0-9_]{0,79}$/.test(item.role) || seen.has(item.role)
              || typeof item.model !== 'string' || !item.model.trim() || item.model.length > 200 || typeof item.base_url !== 'string') throw new Error('专家连接的岗位、地址或模型名无效。')
            const url = new URL(item.base_url)
            if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error('专家服务地址格式无效。')
            seen.add(item.role)
            const baseUrl = item.base_url.trim().replace(/\/+$/, '')
            const saved = current.llm.expert_connections?.find(row => row.role === item.role && row.base_url === baseUrl)
            const protocol = item.protocol ?? 'openai'
            if (typeof protocol !== 'string' || !enums['llm.protocol'].includes(protocol)) throw new Error('专家模型协议无效。')
            return { role:item.role, base_url:baseUrl, ...(item.protocol === undefined && !current.llm.protocol ? {} : { protocol }),
              model:item.model.trim(), api_key:saved?.api_key ?? '' }
          })
        } else if (name === 'llm.model_limits') {
          result[key] = readModelLimits(value)
        } else if (name === 'llm.model_prices') {
          result[key] = readModelPrices(value)
        } else {
          if (name !== 'memory.items' || value.length > 50) throw new Error('记忆必须为列表，且不超过 50 条。')
          const ids = new Set<string>(), texts = new Set<string>()
          result[key] = value.map(item => {
            if (!object(item) || typeof item.id !== 'string' || !item.id.trim() || item.id.length > 80 || typeof item.text !== 'string' || !item.text.trim() || item.text.trim().length > 500 || typeof item.enabled !== 'boolean') throw new Error('记忆格式无效：每条需要 id、text 与 enabled，内容为 1–500 字。')
            const normalized = item.text.trim().toLocaleLowerCase()
            if (ids.has(item.id) || texts.has(normalized)) throw new Error('备份中包含重复的记忆。')
            ids.add(item.id); texts.add(normalized)
            return { id: item.id, text: item.text.trim(), enabled: item.enabled }
          })
        }
      } else {
        if (typeof value !== typeof original) throw new Error(`${name} 的数据类型不正确。`)
        if (typeof value === 'number') {
          const ranges: Record<string, [number, number]> = { 'llm.temperature': [0, 2], 'llm.max_tokens': [256, 131072], 'llm.max_retries': [0, 8], 'llm.max_stream_retries': [0, 5], 'agent.max_steps': [0, 100], 'agent.max_fix_rounds': [0, 5], 'agent.max_replans': [0, 3], 'agent.context_budget': [16000, 2000000], 'agent.auto_compact_token_limit': [0, 2000000], 'agent.max_context_retries': [0, 5], 'agent.max_continuations': [0, 3], 'agent.max_task_output_tokens': [1024, 2000000], 'agent.max_task_seconds': [60, 86400], 'agent.max_run_tokens': [0, 100000000], 'agent.max_session_resumes': [0, 3] }
          Object.assign(ranges, { 'agent.max_subagents': [0, 8], 'agent.max_subagent_steps': [1, 24],
            'agent.max_subagent_output_tokens': [1024, 65536], 'agent.max_subagent_seconds': [30, 600],
            'agent.verification_reserve': [0, 0.5], 'agent.repair_reserve': [0, 0.5],
            'llm.max_rate_limit_retries': [0, 12], 'llm.truncation_max_tokens': [0, 131072],
            'llm.post_tool_first_event_timeout': [0, 900] })
          const providerConcurrency = path === 'concurrency' && (key.startsWith('image_') || key.startsWith('model3d_'))
          const range = ranges[name] ?? [providerConcurrency ? 0 : 1, 16]
          const allowsFraction = ['llm.temperature', 'agent.verification_reserve', 'agent.repair_reserve'].includes(name)
          if (!Number.isFinite(value) || value < range[0] || value > range[1] || (!allowsFraction && !Number.isInteger(value))) throw new Error(`${name} 必须在 ${range[0]}–${range[1]} 之间。`)
        }
        if (typeof value === 'string') {
          if (name === 'llm.team_fusion.lead_model' || name === 'llm.team_fusion.executor_model') {
            if (value.length > 200 || /[\u0000-\u001f]/.test(value)) throw new Error('混合模式模型名称须为不含控制字符的文本，且不超过 200 字。')
          }
          if (enums[name] && !enums[name].includes(value)) throw new Error(`${name} 的选项无效。`)
          if (name === 'llm.model' && !value.trim()) throw new Error('主模型名称不能为空。')
          if (key === 'base_url' && value) {
            try { const url = new URL(value); if (!['http:', 'https:'].includes(url.protocol)) throw new Error() } catch { throw new Error(`${name} 必须为完整的 HTTP 或 HTTPS 地址。`) }
          }
        }
        result[key] = typeof value === 'string' && name.startsWith('llm.team_fusion.') ? value.trim() : value
      }
    }
    // Legacy backups with a custom character limit should continue to enforce it.
    if (path === 'agent' && Object.hasOwn(changes, 'context_budget') && changes.context_budget !== 160000
      && !Object.hasOwn(changes, 'auto_compact_token_limit')) result.auto_compact_token_limit = 0
    // A key saved for one provider must never be sent to an imported different endpoint.
    if (Object.hasOwn(changes, 'base_url') && result.base_url !== base.base_url && Object.hasOwn(base, 'api_key')) result.api_key = ''
    // Complete connections exported before protocol selection used Chat Completions.
    if (path === 'llm' && Object.hasOwn(base, 'protocol') && !Object.hasOwn(changes, 'protocol')
      && Object.hasOwn(changes, 'base_url') && Object.hasOwn(changes, 'model') && Object.hasOwn(changes, 'role_models')) result.protocol = 'openai'
    return result
  }
  const next = merge(current as unknown as Record<string, unknown>, patch) as unknown as Settings
  if (next.llm.team_fusion?.enabled && (!next.llm.team_fusion.lead_model || !next.llm.team_fusion.executor_model)) {
    throw new Error('启用专家团混合模式前，请填写领导模型和执行模型。')
  }
  const sections = (Object.keys(patch) as (keyof Settings)[]).filter(key => JSON.stringify(next[key]) !== JSON.stringify(current[key]))
  return { next, sections }
}
