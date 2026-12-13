import assert from 'node:assert/strict'
import { test } from 'node:test'
import { blenderCommandTask, changeComputerUseApp, computerUsePrefix, computerUseQuery, computerUseRequest, localIntent } from '../src/intent.ts'
import { computerUseRoute, matchingMcps, serverTarget } from '../src/computer-use.ts'

test('应用补全只响应开头的命令或未闭合的应用名', () => {
  for (const prompt of ['@', '＠CoM', ' @Computer', '@Computer use ', '@computer use【']) {
    assert.equal(computerUseQuery(prompt), '')
  }
  assert.equal(computerUseQuery('＠computer USE[Adobe Ph'), 'adobe ph')
  assert.equal(computerUseQuery('@computer use 【画'), '画')
  for (const prompt of ['@company', '正文 @Computer', '@Computer user', '@computer use 打开', '@computer use [画板]']) {
    assert.equal(computerUseQuery(prompt), null)
  }
  assert.equal(changeComputerUseApp('＠Comp', ''), '@Computer use ')
  assert.equal(changeComputerUseApp('@computer use [Ad', 'Adobe Photoshop'), '@Computer use [Adobe Photoshop] ')
  for (const target of ['[', '[]', '【 】', '[未闭合', '[错误\n名字]', `[${'名'.repeat(81)}]`]) {
    assert.equal(computerUseRequest(`@Computer use ${target} 执行任务`)?.invalidApp, true)
  }
})

test('切换、自动选择与退出不吞掉正文中的冒号、路径、换行或方括号', () => {
  const body = '需求：导出当前图层\n保留透明背景  '
  const prompt = changeComputerUseApp(body, 'Blender')
  assert.equal(prompt, `@Computer use Blender: ${body}`)
  const switched = changeComputerUseApp(prompt, '画板')
  assert.equal(switched, `@Computer use [画板] ${body}`)
  assert.equal(changeComputerUseApp(switched, null), body)
  for (const task of [body, '[第一步] 预览', '-- 引用原文', 'C:/temp/a.txt', 'https://example.com', ':原文']) {
    const auto = changeComputerUseApp(task, '')
    assert.deepEqual(computerUseRequest(auto), { app: '', task: task.trim() })
    assert.equal(changeComputerUseApp(auto, null), task)
    assert.equal(computerUseRequest(changeComputerUseApp(auto, '画板'))?.task, task.trim())
  }
  assert.deepEqual(computerUseRequest('＠Computer use【画板】：检查图层'), { app: '画板', task: '检查图层' })
})

test('应用匹配优先精确名称，重名需指定连接，失效连接不回退到本机', () => {
  const first = { id: 'first', name: '画板', description: '绘图' }
  const second = { id: 'second', name: '画板 Pro', description: '兼容画板' }
  const servers = [second, first]
  const catalog = { servers, blender_enabled: true }
  assert.deepEqual(matchingMcps(servers, '画板'), [first])
  assert.deepEqual(matchingMcps(servers, '绘图'), [first])
  assert.deepEqual(matchingMcps(servers, 'PRO'), [second])
  assert.deepEqual(matchingMcps(servers, 'mcp:firs'), [])
  assert.equal(computerUseRoute(catalog, 'Blender', false).kind, 'blender')
  assert.equal(computerUseRoute(catalog, 'Other', false).kind, 'missing')
  assert.equal(computerUseRoute(catalog, 'Other', true).kind, 'host')
  assert.equal(computerUseRoute(catalog, 'mcp:removed', true).kind, 'unavailable')
  assert.equal(serverTarget(first, servers), '画板')
  servers.push({ ...first, id: 'third' })
  assert.equal(computerUseRoute(catalog, '画板', true).kind, 'ambiguous')
  assert.equal(serverTarget(first, servers), 'mcp:first')
  assert.deepEqual(computerUseRoute(catalog, 'mcp:first', false), { kind: 'mcp', server: first })
  for (const name of ['Blender', '名称]含括号', 'mcp:reserved']) {
    const server = { ...first, name }
    assert.equal(serverTarget(server, [server]), 'mcp:first')
  }
})

test('Computer use commands support named apps and auto routing', () => {
  assert.deepEqual(computerUseRequest('@Computer use 制作调音台'), { app: '', task: '制作调音台' })
  assert.deepEqual(computerUseRequest('@Computer use '), { app: '', task: '' })
  assert.deepEqual(computerUseRequest('@Computer use [Adobe Photoshop] 打开海报.psd'), { app: 'Adobe Photoshop', task: '打开海报.psd' })
  assert.deepEqual(computerUseRequest('@Computer use [Adobe Photoshop]：打开海报.psd'), { app: 'Adobe Photoshop', task: '打开海报.psd' })
  assert.deepEqual(computerUseRequest('@Computer use Blender: 制作调音台'), { app: 'Blender', task: '制作调音台' })
  assert.deepEqual(computerUseRequest('@Computer use 打开 https://example.com'), { app: '', task: '打开 https://example.com' })
  assert.deepEqual(computerUseRequest('@Computer use 读取 C:\\temp\\a.txt'), { app: '', task: '读取 C:\\temp\\a.txt' })
  assert.equal(computerUsePrefix(), '@Computer use ')
  assert.equal(computerUsePrefix('Blender'), '@Computer use Blender: ')
  assert.equal(computerUsePrefix('Adobe Photoshop'), '@Computer use [Adobe Photoshop] ')
  for (const text of ['@Computer user', '@Computer use-case', '介绍 @Computer use 的用法', '']) {
    assert.equal(computerUseRequest(text), null, text)
  }
})

test('Blender commands require an explicit Blender app target', () => {
  assert.equal(blenderCommandTask('@Computer use Blender: 制作调音台'), '制作调音台')
  assert.equal(blenderCommandTask('  ＠computer USE [Blender]：制作调音台\n保留四个推子'), '制作调音台\n保留四个推子')
  assert.equal(blenderCommandTask('@Computer use Blender: '), '')
  for (const text of ['@Computer use 制作调音台', '@Computer use ', '@Computer user', '@Computer use-case', '介绍 @Computer use 的用法', '']) {
    assert.equal(blenderCommandTask(text), null, text)
  }
})

test('only complete, explicit navigation requests use the local path', () => {
  assert.equal(localIntent('  打开预览。 '), 'play')
  assert.equal(localIntent('查看工程文件'), 'workspace')
  assert.equal(localIntent('打开素材库'), 'assets')
  assert.equal(localIntent('查看版本历史'), 'history')
  for (const text of ['不要打开预览', '打开预览并修复报错', '把按钮文字改为打开预览', '删除项目', 'toString', '__proto__', '']) {
    assert.equal(localIntent(text), null, text)
  }
})
