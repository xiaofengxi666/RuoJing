import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isStructuredText, textDiff, tokenize, type DiffSegment } from '../src/text-diff.ts'

const side = (parts: DiffSegment[], drop: DiffSegment['kind']) => parts.filter((p) => p.kind !== drop).map((p) => p.text).join('')

test('a single changed character is highlighted inside the unchanged text', () => {
  assert.deepEqual(textDiff('持有一把钥匙', '持有两把钥匙'), [
    { kind: 'same', text: '持有' }, { kind: 'del', text: '一' }, { kind: 'ins', text: '两' }, { kind: 'same', text: '把钥匙' },
  ])
})

test('both sides of the diff reproduce the original texts exactly', () => {
  const cases = [
    ['玩家点击收信后开放两条支线', '玩家收到来信后开放三条支线，并获得地图'],
    ['Find the key', 'Find both keys quickly'],
    ['', '新内容'],
    ['旧内容', ''],
    ['相同', '相同'],
  ]
  for (const [a, b] of cases) {
    const parts = textDiff(a, b)
    assert.equal(side(parts, 'ins'), a)
    assert.equal(side(parts, 'del'), b)
  }
})

test('english words are compared whole, and full rewrites become one replacement', () => {
  assert.deepEqual(textDiff('open the door', 'open the gate'), [
    { kind: 'same', text: 'open the ' }, { kind: 'del', text: 'door' }, { kind: 'ins', text: 'gate' },
  ])
  assert.deepEqual(tokenize('Lv 10 级'), ['Lv', ' ', '10', ' ', '级'])
  const rewrite = textDiff('清晨出发去港口', '深夜潜入灯塔密室')
  assert.deepEqual(rewrite.map((p) => p.kind), ['del', 'ins'])
})

test('identical text is one unchanged segment and oversized input still yields a valid diff', () => {
  assert.deepEqual(textDiff('一样', '一样'), [{ kind: 'same', text: '一样' }])
  assert.deepEqual(textDiff('', ''), [])
  const long = 'a'.repeat(20), parts = textDiff(long + 'x', long + 'y', 0)
  assert.equal(side(parts, 'ins'), long + 'x')
  assert.equal(side(parts, 'del'), long + 'y')
})

test('structured JSON values are recognised', () => {
  assert.ok(isStructuredText('{"lane":"main"}'))
  assert.ok(isStructuredText(' [1,2]'))
  assert.ok(!isStructuredText('主线任务'))
})
