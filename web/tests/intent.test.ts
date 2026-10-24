import assert from 'node:assert/strict'
import { test } from 'node:test'
import { localIntent } from '../src/intent.ts'

test('only complete, explicit navigation requests use the local path', () => {
  assert.equal(localIntent('  打开预览。 '), 'play')
  assert.equal(localIntent('查看工程文件'), 'workspace')
  assert.equal(localIntent('打开素材库'), 'assets')
  assert.equal(localIntent('查看版本历史'), 'history')
  for (const text of ['不要打开预览', '打开预览并修复报错', '把按钮文字改为打开预览', '删除项目', 'toString', '__proto__', '']) {
    assert.equal(localIntent(text), null, text)
  }
})
