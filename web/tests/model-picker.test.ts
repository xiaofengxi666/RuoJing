import assert from 'node:assert/strict'
import test from 'node:test'
import { formatModelPrice, modelDetails, modelFamily } from '../src/model-picker.ts'
import type { Settings } from '../src/types.ts'

const config = (patch: Partial<Settings['llm']> = {}) => ({
  base_url: 'https://api.deepseek.com/v1', model_limits: [], model_prices: [], ...patch,
} as Settings['llm'])

test('model prices belong to an exact model and service, with trailing slashes normalized', () => {
  const price = { model: 'deepseek-flash', base_url: 'https://api.deepseek.com/v1/', currency: 'CNY', input: 0, output: 2, cache_read: null, cache_write: null, source: 'isolated test fixture' }
  const settings = config({ model_prices: [price] })
  assert.equal(modelDetails('deepseek-flash', settings).price, price)
  assert.equal(modelDetails('deepseek-flash-preview', settings).price, undefined)
  assert.equal(modelDetails('deepseek-flash', { ...settings, base_url: 'https://example.com/v1' }).price, undefined)
  assert.equal(formatModelPrice(0, 'CNY'), '¥0')
  assert.equal(formatModelPrice(null, 'CNY'), '未配置')
  assert.equal(formatModelPrice(0.005, 'USD'), '$0.005')
})

test('reasoning controls are shown only where the backend implements them', () => {
  for (const base_url of ['https://8888.name/v1', 'https://api.orange30.top/v1']) {
    const relay = config({ base_url })
    assert.deepEqual(modelDetails('gpt-6.2-astra', relay).efforts.map(option => option.value), ['auto', 'off', 'low', 'medium', 'high', 'max'])
    assert.equal(modelDetails('gpt-6.2-astra', relay).reasoning, true)
    assert.equal(modelDetails('gpt-6.1-terra', relay).reasoning, false)
  }
  assert.equal(modelDetails('gpt-6.2-astra', config({ base_url: 'https://api.orange30.top.example/v1' })).reasoning, false)
  assert.equal(modelDetails('gpt-6.2-astra', config({ base_url: 'https://8888.name.example/v1' })).reasoning, false)
  assert.equal(modelDetails('DeepSeek-Flash', config()).reasoning, true)
  assert.equal(modelDetails('deepseek-chat', config()).reasoning, false)
  assert.equal(modelDetails('deepseek-flash', config({ base_url: 'https://example.com/v1' })).reasoning, false)
  assert.equal(modelDetails('deepseek-flash', config({ base_url: '' })).reasoning, false)
  assert.equal(modelDetails('deepseek-flash', config({ model_limits: [{ pattern: 'deepseek', context_window: 100000, max_output: 8192, reasoning: false }] })).reasoning, false)
})

test('capabilities use the first configured match and do not infer unsupported metadata', () => {
  const specific = { pattern: ' DEEPSEEK-FLASH ', context_window: 64000, max_output: 4096, tools: false }
  const broad = { pattern: 'deepseek', context_window: 128000, max_output: 8192, tools: true }
  const settings = config({ model_limits: [specific, broad] })
  assert.equal(modelDetails('deepseek-flash', settings).limit, specific)
  assert.equal(modelDetails('deepseek-chat', settings).limit, broad)
  assert.equal(modelDetails('qwen-plus', settings).limit, undefined)
  assert.equal(modelDetails('qwen-plus', settings).price, undefined)
  assert.equal(modelFamily('vendor/unknown-model').id, 'other')
})
