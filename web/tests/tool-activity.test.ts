import assert from 'node:assert/strict'
import test from 'node:test'
import { reduceFeed, type FeedItem } from '../src/feed.ts'
import { groupConversationActivity, presentToolActivity, toolActivityImages, type ToolItem } from '../src/tool-activity.ts'
import type { RuoEvent } from '../src/types.ts'

function recordedTool(item: Partial<ToolItem>): ToolItem {
  return { kind: 'tool', id: '1', ts: '', task_id: 'web', agent: 'web_engineer',
    call_id: 'c1', tool: 'read_file', arguments: undefined, done: true, ok: true, ...item }
}

function tool(item: Partial<ToolItem>) {
  return presentToolActivity(recordedTool(item))
}

test('file activity reads recorded arguments and preserves the source text verbatim', () => {
  const source = '{"score": 3}\r\n'
  for (const args of [{ path: 'src/main.js', offset: 77, limit: 115 }, '{"path":"src/main.js","offset":77,"limit":115}']) {
    const view = tool({ arguments: args, output: source })
    assert.equal(view.title, '读取文件')
    assert.equal(view.target, 'src/main.js')
    assert.deepEqual(view.fields, [{ label: '读取范围', value: '从第 78 行起，最多 115 行' }])
    assert.equal(view.text, source)
  }
  assert.equal(tool({ arguments: '{"path":"src/main.js","content":"truncated', tool: 'write_file' }).target, 'src/main.js')
})

test('archived output pages display their decoded contents even when the event cuts a JSON escape', () => {
  const firstLines = '"vendor/ruojing-rig.js",\r\n"vendor/three/LICENSE",\n'
  const page = JSON.stringify({ reference: 'out_fixture', offset: 7700, total_chars: 11850, content: firstLines, next_offset: 7800 })
  const full = tool({ tool: 'read_tool_output', output: page })
  assert.equal(full.target, '从第 7,701 字符起')
  assert.deepEqual(full.fields, [{ label: '历史输出长度', value: '11,850 字符' }])
  assert.equal(full.text, firstLines)
  assert.equal(full.clipped, false)

  const contentEnd = page.indexOf('","next_offset"')
  for (const tail of ['\\', '\\u1']) {
    const clipped = tool({ tool: 'read_tool_output', output: page.slice(0, contentEnd) + tail })
    assert.equal(clipped.target, full.target)
    assert.equal(clipped.text, firstLines)
    assert.equal(clipped.clipped, true)
  }
})

test('task history distinguishes partial searches, clipped source pages and private working notes', () => {
  const search = tool({ tool: 'history_search', arguments: { query: '速度' }, output: '{"results":[],"partial":true}' })
  assert.equal(search.target, '速度')
  assert.equal(search.fields[0]?.value, '0 条（部分历史不可用）')
  const page = JSON.stringify({ source_id: 'src_fixture', role: 'user', offset: 17, total_chars: 80, content: '速度🚀', truncated: true })
  const read = tool({ tool: 'history_read', output: page })
  assert.equal(read.text, '速度🚀')
  assert.equal(read.target, '从第 18 字符起')
  assert.equal(read.fields[1]?.value, '仅保留原文前段')
  assert.equal(tool({ tool: 'history_read', output: page.slice(0, page.indexOf('","truncated"')) }).text, '速度🚀')
  assert.equal(tool({ tool: 'task_note', output: '{"status":"saved"}' }).text, '已保存到当前任务')
})

test('Harness file and command calls expose a readable action and target', () => {
  const command = tool({ tool: 'pwsh', arguments: '{"command":"Get-Location\\nGet-ChildItem"}', output: 'src' })
  assert.equal(command.title, '运行命令')
  assert.equal(command.target, 'Get-Location Get-ChildItem')
  assert.equal(tool({ tool: 'read', arguments: '{"file_path":"src/main.js"}' }).target, 'src/main.js')
  assert.equal(tool({ tool: 'edit', arguments: '{"file_path":"src/main.js","old_string":"truncated' }).target, 'src/main.js')
})

test('tool summaries handle progress, failed playtests and unknown JSON payloads', () => {
  const running = tool({ tool: 'generate_image', done: false, progress: '正在生成', percent: 40 })
  assert.equal(running.status, '执行中')
  assert.equal(running.note, '正在生成 (40%)')

  const failed = tool({ tool: 'play_game', output: '{"ok":false,"errors":["默认入口无法打开"]}' })
  assert.equal(failed.failed, true)
  assert.equal(failed.status, '试玩未通过')
  assert.equal(failed.note, '默认入口无法打开')

  const unknown = tool({ tool: 'mcp_search', arguments: '{"query":"scene"}', output: '{"data":[1,2]}' })
  assert.equal(unknown.target, 'mcp_search')
  assert.equal(unknown.text, undefined)
})

test('playtest status survives clipped event output, including replay without tool.started', () => {
  const playtest = { id: 'pt_8', revision: 'f'.repeat(64), device: 'mobile', ok: false, evidence_scope: 'choice_preview' }
  const event = { type: 'tool.completed', task_id: 'web', seq: 1, ts: '', agent: 'web_engineer',
    data: { tool: 'play_game', call_id: 'play', ok: true, output: '{"page_budget":', output_truncated: true,
      output_chars: 6275, receipt: { playtest } } } as RuoEvent
  const [item] = reduceFeed([], event, () => '')
  assert.ok(item.kind === 'tool')
  const view = presentToolActivity(item)
  assert.equal(view.status, '试玩未通过')
  assert.equal(view.clipped, true)
  assert.deepEqual(view.fields.map(f => f.value), ['手机 · 未通过', 'f'.repeat(12), 'pt_8', '6,275 字符'])
  assert.equal(tool({ ...item, ok: false }).status, '调用失败')
})

test('conversation groups adjacent tool calls without crossing messages, tasks or subagents', () => {
  const items: FeedItem[] = [recordedTool({ id: '1' }), recordedTool({ id: '2', done: false }),
    { kind: 'text', id: '3', ts: '', task_id: 'web', agent: 'web_engineer', text: '已找到试玩入口', streaming: false },
    recordedTool({ id: '4' }), recordedTool({ id: '5', task_id: 'qa' }),
    recordedTool({ id: '6', subagent_id: 'helper' }), recordedTool({ id: '7', subagent_id: 'helper' }),
    recordedTool({ id: '8', subagent_id: 'helper', tool: 'view_image' }), recordedTool({ id: '9', subagent_id: 'helper' })]

  const groups = groupConversationActivity(items)
  assert.deepEqual(groups.map(row => row.kind === 'tool-group' ? row.tools.map(item => item.id) : row.id), [
    ['1', '2'], '3', ['4'], ['5'], ['6', '7'], ['8'], ['9'],
  ])
  const first = groups[0]
  assert.ok(first.kind === 'tool-group')
  assert.equal(first.id, groupConversationActivity(items.slice(0, 1))[0].id)
  assert.equal(first.tools[1].done, false)
})

test('a completed image call exposes only its recorded snapshots from the current project', () => {
  const image = '/files/p/runtime/visual/image_12abc/current.png'
  const reference = '/files/p/runtime/visual/image_12abc/reference.webp'
  const makeEvent = (seq: number, type: string, data: RuoEvent['data']): RuoEvent => ({ seq, ts: '', type,
    project_id: 'p', run_id: 'r', task_id: 'web', agent: 'web_engineer', data })
  const started = makeEvent(1, 'tool.started', { call_id: 'image-call', tool: 'view_image' })
  const completed = makeEvent(2, 'tool.completed', { call_id: 'image-call', tool: 'view_image', ok: true,
    artifacts: ['/files/p/runtime/visual/image_12abc/report.json', image, reference, image, 42,
      '/files/another/runtime/visual/image_12abc/current.png', 'https://example.com/photo.png'] })
  const items = [started, completed].reduce<FeedItem[]>((feed, event) => reduceFeed(feed, event, id => id), [])
  assert.equal(items.length, 1)
  assert.ok(items[0].kind === 'tool')
  assert.deepEqual(toolActivityImages(items[0], 'p'), [image, reference])
  assert.deepEqual(toolActivityImages(recordedTool({ ...items[0], ok: false }), 'p'), [])
})
