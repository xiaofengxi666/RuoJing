import assert from 'node:assert/strict'
import { test } from 'node:test'
import { formatCosts } from '../src/costs.ts'

test('cost display keeps each currency and discloses missing estimates', () => {
  assert.equal(formatCosts({ currencies: { USD: { amount: 0.0123, calls: 1 }, CNY: { amount: 1, calls: 2 } }, unpriced_calls: 2, reasons: { price_missing: 2 } }), 'CNY 1 · USD 0.0123 · 2 次无法估算')
  assert.equal(formatCosts({ currencies: { USD: { amount: 0, calls: 1 } }, unpriced_calls: 0, reasons: {} }), 'USD 0')
  assert.equal(formatCosts({ currencies: {}, unpriced_calls: 1, reasons: { usage_missing: 1 } }), '1 次无法估算')
  assert.equal(formatCosts({ currencies: {}, unpriced_calls: 0, reasons: {} }), '暂无费用记录')
  assert.equal(formatCosts(), '无单价记录')
})
