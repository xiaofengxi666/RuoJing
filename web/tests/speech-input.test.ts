import assert from 'node:assert/strict'
import { test } from 'node:test'
import { appendSpeech, speechConstructor, speechErrorText } from '../src/speech-input.ts'

test('dictation appends to the existing draft with sensible Chinese and Latin spacing', () => {
  assert.equal(appendSpeech('做一个', ' 猫咪游戏 ', 8000).value, '做一个猫咪游戏')
  assert.equal(appendSpeech('make', 'a game', 8000).value, 'make a game')
  assert.equal(appendSpeech('第一行\n', '第二行', 8000).value, '第一行\n第二行')
  assert.equal(appendSpeech('保留草稿', '  ', 8000).value, '保留草稿')
})

test('dictation respects each composer limit without cutting existing text or emoji', () => {
  assert.deepEqual(appendSpeech('已有', '新内容', 4), { value: '已有新内', truncated: true })
  assert.deepEqual(appendSpeech('已有内容', '新增', 4), { value: '已有内容', truncated: true })
  assert.deepEqual(appendSpeech('已有', '😀', 3), { value: '已有', truncated: true })
  assert.deepEqual(appendSpeech('已有', '😀', 4), { value: '已有😀', truncated: false })
})

test('unsupported environments and common service failures have actionable messages', () => {
  assert.equal(speechConstructor(), undefined)
  assert.match(speechErrorText('not-allowed'), /麦克风权限/)
  assert.match(speechErrorText('network'), /网络/)
  assert.match(speechErrorText('audio-capture'), /设备连接/)
  assert.match(speechErrorText('unknown'), /系统听写/)
})
