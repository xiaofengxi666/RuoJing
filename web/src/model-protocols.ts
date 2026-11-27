import type { ModelProtocol } from './types'

export const protocolOptions: [ModelProtocol, string][] = [
  ['openai', 'OpenAI Chat Completions'], ['openai_responses', 'OpenAI Responses'],
  ['anthropic', 'Anthropic Messages'], ['google', 'Google Gemini'],
]

export const protocolHints: Record<ModelProtocol, string> = {
  openai: '填写含版本号的基础地址，系统会追加 /chat/completions。',
  openai_responses: '填写含 /v1 的基础地址，系统会追加 /responses。',
  anthropic: '填写基础地址，系统会追加 /messages；末尾没有 /v1 时会自动补上。',
  google: '填写 Gemini API 基础地址（通常以 /v1beta 结尾），系统会按模型调用 streamGenerateContent。',
}

type Preset = { name: string; protocol: ModelProtocol; base_url: string; model: string; vision_model: string }
export const modelPresets: Preset[] = [
  { name: 'OpenAI', protocol: 'openai_responses', base_url: 'https://api.openai.com/v1', model: 'gpt-4.1', vision_model: '' },
  { name: 'Anthropic', protocol: 'anthropic', base_url: 'https://api.anthropic.com/v1', model: 'claude-sonnet-4-6', vision_model: '' },
  { name: 'Google Gemini', protocol: 'google', base_url: 'https://generativelanguage.googleapis.com/v1beta', model: 'gemini-2.5-flash', vision_model: '' },
  { name: '通义千问', protocol: 'openai', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus', vision_model: 'qwen-vl-max' },
  { name: 'DeepSeek', protocol: 'openai', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat', vision_model: '' },
  { name: '智谱 GLM', protocol: 'openai', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-plus', vision_model: '' },
  { name: 'Kimi', protocol: 'openai', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-128k', vision_model: '' },
  { name: 'Ollama 本地', protocol: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen3:8b', vision_model: '' },
]
