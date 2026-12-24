import assert from 'node:assert/strict'
import test from 'node:test'
import { formatModelPrice, modelDetails, modelFamily } from '../src/model-picker.ts'
import type { Settings } from '../src/types.ts'

const config = (patch: Partial<Settings['llm']> = {}) => ({
  base_url: 'https://api.deepseek.com/v1', model_limits: [], model_prices: [], ...patch,
} as Settings['llm'])

test('MaaS Flash thinking controls are specific to the V2 chat endpoint and exact model', () => {
  const name = 'deepseek-v4.1-flash-1017'
  const base_url = 'https://api.modelarts-maas.com/v2/'
  const info = modelDetails(name, config({ base_url, reasoning_effort: 'medium' }))
  assert.equal(info.reasoning, true)
  assert.equal(info.effort, 'high')
  assert.equal(modelDetails(name, config({ base_url, protocol: 'openai_responses' })).reasoning, false)
  assert.equal(modelDetails(name + '-preview', config({ base_url })).reasoning, false)
  assert.equal(modelDetails(name, config({ base_url: 'https://api.modelarts-maas.com:443/v2' })).reasoning, true)
  for (const url of ['https://api.modelarts-maas.com/v1', 'https://api.modelarts-maas.com.example/v2',
    'https://api.modelarts-maas.com/V2', base_url + '?abc', base_url + '#abc', 'http://api.modelarts-maas.com/v2']) {
    assert.equal(modelDetails(name, config({ base_url: url })).reasoning, false)
  }
})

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

test('Responses exposes Ultra for supported models and persistent reasoning only for GPT-6.3 Astra', () => {
  for (const host of ['api.openai.com', '8888.name', 'api.orange30.top']) {
    const settings = config({ base_url: 'https://' + host + '/v1', protocol: 'openai_responses', reasoning_effort: 'persistent' })
    for (const name of ['gpt-6.3-astra', 'gpt-6.2-astra', 'gpt-6.2-sol', 'gpt-6.1-sol']) {
      const info = modelDetails(name.toUpperCase(), settings)
      const persistent = name === 'gpt-6.3-astra'
      const off = name === 'gpt-6.2-astra' && host !== 'api.openai.com'
      assert.equal(info.reasoning, true)
      assert.deepEqual(info.efforts.map(option => option.value), ['auto', ...(off ? ['off'] : []), 'low', 'medium', 'high', 'max', 'ultra', ...(persistent ? ['persistent'] : [])])
      assert.deepEqual(info.settingsEfforts, info.efforts)
      assert.equal(info.settingsEffort, persistent ? 'persistent' : 'auto')
      assert.equal(info.effort, info.settingsEffort)
      assert.equal(modelDetails(name, { ...settings, reasoning_effort: 'off' }).effort, off ? 'off' : 'low')
      const chat = modelDetails(name, { ...settings, protocol: 'openai' })
      assert.equal(chat.reasoning, name.endsWith('-astra'))
      assert.match(chat.reasoningHint, /OpenAI Responses/)
      assert.equal(chat.settingsEffort, 'auto')
      assert.ok(!chat.efforts.some(option => ['ultra', 'persistent'].includes(option.value)))
    }
  }
})

test('unsupported connections and explicit capability overrides hide advanced efforts and show the auto fallback', () => {
  const base = config({ base_url: 'https://api.orange30.top/v1', protocol: 'openai_responses', reasoning_effort: 'ultra' })
  const astra = 'gpt-6.3-astra'
  const limit = { pattern: 'gpt-6.3', context_window: 128000, max_output: 8192 }
  for (const info of [
    modelDetails('gpt-6.3-astra-preview', base),
    modelDetails('gpt-6.2-terra', base),
    modelDetails(astra, { ...base, base_url: 'https://api.openai.com.example/v1' }),
    modelDetails(astra, { ...base, base_url: 'https://api.orange30.top.example/v1' }),
    modelDetails(astra, { ...base, protocol: 'anthropic' }),
    modelDetails(astra, { ...base, protocol: 'google' }),
    modelDetails(astra, { ...base, model_limits: [{ ...limit, reasoning: false }] }),
    modelDetails(astra, { ...base, model_limits: [{ ...limit, tools: false }] }),
  ]) {
    assert.ok(!info.settingsEfforts.some(option => ['ultra', 'persistent'].includes(option.value)))
    assert.equal(info.settingsEffort, 'auto')
    assert.equal(info.effort, 'auto')
  }
  const flash = modelDetails('deepseek-flash', config({ reasoning_effort: 'medium' }))
  assert.deepEqual(flash.efforts.map(option => option.value), ['auto', 'off', 'low', 'high', 'max'])
  assert.equal(flash.settingsEffort, 'medium')
  assert.equal(flash.effort, 'high')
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
