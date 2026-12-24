import type { Settings } from './types.ts'

export type ReasoningEffort = Settings['llm']['reasoning_effort']
export const REASONING_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: 'auto', label: '自动' }, { value: 'off', label: '关闭' },
  { value: 'low', label: '低' }, { value: 'medium', label: '中' }, { value: 'high', label: '高' }, { value: 'max', label: '最高' },
  { value: 'ultra', label: 'Ultra' }, { value: 'persistent', label: '持续推理' },
]

const families = [
  { pattern: /qwen|qwq/i, id: 'qwen', mark: 'Q', name: '通义千问' },
  { pattern: /deepseek/i, id: 'deepseek', mark: 'D', name: 'DeepSeek' },
  { pattern: /glm|chatglm/i, id: 'glm', mark: 'Z', name: '智谱 GLM' },
  { pattern: /openpangu/i, id: 'pangu', mark: 'P', name: '华为盘古' },
  { pattern: /kimi|moonshot/i, id: 'kimi', mark: 'K', name: 'Kimi' },
  { pattern: /minimax|abab/i, id: 'minimax', mark: 'M', name: 'MiniMax' },
  { pattern: /claude/i, id: 'claude', mark: 'C', name: 'Claude' },
  { pattern: /gemini/i, id: 'gemini', mark: 'G', name: 'Gemini' },
  { pattern: /(?:^|\/)(?:gpt|o[134](?:-|$))/i, id: 'openai', mark: 'O', name: 'OpenAI' },
]

/** Family marks describe model IDs, not availability or provider-verified capabilities. */
export function modelFamily(model: string) {
  return families.find(family => family.pattern.test(model)) ?? { id: 'other', mark: '', name: '自定义模型' }
}

export function modelDetails(model: string, config: Settings['llm']) {
  const lower = model.trim().toLowerCase()
  const limit = config.model_limits?.find(row => row.pattern.trim() && lower.includes(row.pattern.trim().toLowerCase()))
  const price = config.model_prices?.find(row => row.model === model && row.base_url.replace(/\/+$/, '') === config.base_url.replace(/\/+$/, ''))
  let endpoint: URL | undefined
  try { endpoint = new URL(config.base_url) } catch { /* Unconfigured service. */ }
  const host = endpoint?.hostname ?? ''
  const chat = (config.protocol ?? 'openai') === 'openai'
  const responses = config.protocol === 'openai_responses'
  const relay = ['8888.name', 'api.orange30.top'].includes(host)
  const astra63 = lower === 'gpt-6.3-astra'
  const astra = astra63 || lower === 'gpt-6.2-astra'
  const sol = lower === 'gpt-6.1-sol' || lower === 'gpt-6.2-sol'
  const gpt = (relay || host === 'api.openai.com') && (astra || sol)
  const maasFlash = lower === 'deepseek-v4.1-flash-1017'
    && endpoint?.origin === 'https://api.modelarts-maas.com' && endpoint.pathname.replace(/\/+$/, '') === '/v2'
    && !endpoint.username && !endpoint.password && !endpoint.search && !endpoint.hash
  const deepseek = chat && ((host === 'api.deepseek.com' && lower === 'deepseek-flash') || maasFlash)
  const reasoning = limit?.reasoning !== false && (deepseek || (gpt && (responses || (chat && astra))))
  const advanced = gpt && limit?.reasoning !== false && limit?.tools !== false
  const settingsEfforts = REASONING_OPTIONS.filter(({ value }) => {
    if (value === 'ultra') return advanced && responses
    if (value === 'persistent') return advanced && responses && astra63
    if (value === 'off') return !gpt || (relay && lower === 'gpt-6.2-astra')
    return true
  })
  // Keep the global preference available even when an individual model remaps it.
  const preference = config.reasoning_effort
  const settingsEffort = settingsEfforts.some(item => item.value === preference) ? preference : preference === 'off' ? 'low' : 'auto'
  const efforts = deepseek ? settingsEfforts.filter(option => option.value !== 'medium') : settingsEfforts
  const effort = deepseek && settingsEffort === 'medium' ? 'high' : settingsEffort
  let reasoningHint = ''
  if (advanced && chat) {
    reasoningHint = `将模型协议切换到 OpenAI Responses 即可选择 Ultra${astra63 ? ' 或持续推理' : ''}。`
  } else if (advanced && responses) {
    reasoningHint = 'Ultra 使用最高推理强度，模型可按需并行调用子智能体，可能增加用量。'
    if (astra63) reasoningHint += '持续推理与 Ultra 二选一。托管时钟上限为 24 小时，实际时长受「Agent 运行」的单任务预算限制。'
    if (relay) reasoningHint += '中转服务可能不支持托管功能。拒绝模式参数时，若境会尝试最高强度并提示。可在设置中测试当前档位。'
  } else if (deepseek && reasoning) {
    reasoningHint = 'DeepSeek Flash 支持低、高、最高三档，全局选择「中」时按高档发送。'
  }
  return { family: modelFamily(model), limit, price, reasoning, efforts, effort, settingsEfforts, settingsEffort, reasoningHint }
}

export function formatModelPrice(value: number | null | undefined, currency: string) {
  if (value == null) return '未配置'
  const symbol = currency === 'CNY' ? '¥' : currency === 'USD' ? '$' : `${currency} `
  return symbol + value.toLocaleString('zh-CN', { maximumFractionDigits: 8 })
}
