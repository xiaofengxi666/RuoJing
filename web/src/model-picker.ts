import type { Settings } from './types.ts'

export type ReasoningEffort = Settings['llm']['reasoning_effort']
export const REASONING_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: 'auto', label: '自动' }, { value: 'off', label: '关闭' },
  { value: 'low', label: '低' }, { value: 'medium', label: '中' }, { value: 'high', label: '高' }, { value: 'max', label: '最高' },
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
  const lower = model.toLowerCase()
  const limit = config.model_limits?.find(row => row.pattern.trim() && lower.includes(row.pattern.trim().toLowerCase()))
  const price = config.model_prices?.find(row => row.model === model && row.base_url.replace(/\/+$/, '') === config.base_url.replace(/\/+$/, ''))
  let host = ''
  try { host = new URL(config.base_url).hostname } catch { /* Unconfigured service. */ }
  const astra = ['8888.name', 'api.orange30.top'].includes(host) && lower === 'gpt-6.2-astra'
  const deepseek = host === 'api.deepseek.com' && lower === 'deepseek-flash'
  const reasoning = (deepseek || astra) && limit?.reasoning !== false
  const efforts = astra ? REASONING_OPTIONS : REASONING_OPTIONS.filter(option => option.value !== 'medium')
  return { family: modelFamily(model), limit, price, reasoning, efforts }
}

export function formatModelPrice(value: number | null | undefined, currency: string) {
  if (value == null) return '未配置'
  const symbol = currency === 'CNY' ? '¥' : currency === 'USD' ? '$' : `${currency} `
  return symbol + value.toLocaleString('zh-CN', { maximumFractionDigits: 8 })
}
