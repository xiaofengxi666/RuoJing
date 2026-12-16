import type { FeedItem } from './feed.ts'

export type ToolItem = Extract<FeedItem, { kind: 'tool' }>
type ToolGroup = { kind: 'tool-group'; id: string; tools: ToolItem[] }
type Fields = Record<string, unknown>

const TOOL_ACTIONS = new Map<string, [title: string, targetField?: string]>([
  ['read_project', ['查看项目概况']],
  ['list_files', ['查看工程文件']],
  ['read_file', ['读取文件', 'path']],
  ['read_tool_output', ['回读历史输出']],
  ['history_search', ['检索任务历史', 'query']],
  ['history_read', ['回读历史原文']],
  ['task_note', ['工作便签', 'key']],
  ['search_files', ['搜索工程', 'query']],
  ['write_file', ['写入文件', 'path']],
  ['edit_file', ['修改文件', 'path']],
  ['patch_files', ['批量修改文件']],
  ['delete_file', ['删除文件', 'path']],
  ['bundle_web_game', ['打包网页游戏', 'entry']],
  ['read_runtime_errors', ['查看运行日志']],
  ['engine_detect', ['检查引擎环境']],
  ['engine_validate', ['校验工程']],
  ['engine_run', ['运行游戏检查']],
  ['engine_export', ['导出游戏', 'target']],
  ['play_game', ['试玩游戏', 'name']],
  ['review_playtest', ['评审试玩画面']],
  ['report_qa', ['提交验收结果']],
  ['list_assets', ['查看项目资产']],
  ['view_image', ['查看图像', 'path']],
  ['generate_image', ['生成图像', 'name']],
  ['import_asset', ['导入资产', 'target']],
  ['check_model_delivery', ['检查模型交付']],
  ['lookup_api', ['查阅引擎文档', 'query']],
  ['search_game_wiki', ['搜索游戏知识库', 'query']],
  ['search_godot_wiki', ['搜索 Godot 文档', 'query']],
  ['search_knowledge', ['搜索项目知识', 'query']],
  ['read_knowledge', ['查阅项目知识', 'knowledge_id']],
  ['use_skill', ['查阅 Skill', 'skill_id']],
  ['read_notes', ['查看团队笔记']],
  ['post_note', ['记录团队笔记']],
  ['submit_plan', ['提交制作计划']],
  ['update_execution_plan', ['更新执行计划']],
  ['delegate_task', ['委派子任务', 'title']],
  ['ask_user', ['向你提问', 'question']],
  ['mcp_call_tool', ['调用扩展工具', 'name']],
  ['read', ['读取文件', 'file_path']],
  ['write', ['写入文件', 'file_path']],
  ['edit', ['修改文件', 'file_path']],
  ['grep', ['搜索工程', 'pattern']],
  ['glob', ['查找文件', 'pattern']],
  ['bash', ['运行命令', 'command']],
  ['pwsh', ['运行命令', 'command']],
  ['exec_command', ['运行命令', 'cmd']],
  ['apply_patch', ['批量修改文件']],
  ['read_image', ['查看图像', 'file_path']],
])

export const isImageInspection = (tool: string) => tool === 'view_image' || tool === 'read_image'

export function groupConversationActivity(items: FeedItem[]): (FeedItem | ToolGroup)[] {
  const groups: (FeedItem | ToolGroup)[] = []
  for (const item of items) {
    if (item.kind !== 'tool') {
      groups.push(item)
      continue
    }
    const previous = groups.at(-1)
    const first = previous?.kind === 'tool-group' ? previous.tools[0] : undefined
    if (previous?.kind === 'tool-group' && first && first.task_id === item.task_id
      && first.subagent_id === item.subagent_id && first.agent === item.agent
      && !isImageInspection(first.tool) && !isImageInspection(item.tool)) {
      previous.tools.push(item)
    } else {
      groups.push({ kind: 'tool-group', id: item.id, tools: [item] })
    }
  }
  return groups
}

export function toolActivityTitle(tool: string) {
  return TOOL_ACTIONS.get(tool)?.[0] ?? '调用工具'
}

export function toolActivityImages(item: ToolItem, projectId: string | undefined) {
  if (!item.ok || !projectId || item.tool !== 'view_image') return []
  const prefix = `/files/${encodeURIComponent(projectId)}/runtime/visual/`
  // Use the persisted snapshots returned by the image tool, scoped to this project.
  return [...new Set(item.artifacts?.filter(path => path.startsWith(prefix)
    && /^image_[a-f0-9]+\/(?:current|reference)\.(?:png|jpe?g|webp|gif)$/i.test(path.slice(prefix.length))))]
}

function asFields(value: unknown): Fields | undefined {
  if (typeof value === 'string' && value.trimStart().startsWith('{')) {
    try { value = JSON.parse(value) } catch { return undefined }
  }
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Fields : undefined
}

function stringField(fields: Fields | undefined, key: string) {
  const value = fields?.[key]
  return typeof value === 'string' ? value : undefined
}

function count(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : undefined
}

const number = new Intl.NumberFormat('zh-CN')
const position = (offset: number, unit: string) => `从第 ${number.format(offset + 1)} ${unit}起`

export function toolPlaytestFailed(item: ToolItem, result = asFields(item.output)) {
  return item.done && !!item.ok && item.tool === 'play_game' && (item.playtest?.ok ?? result?.ok) === false
}

function readOutputPage(output: string, result: Fields | undefined) {
  const offset = count(result?.offset)
  const total = count(result?.total_chars)
  if (offset !== undefined && total !== undefined && typeof result?.content === 'string') {
    return { offset, total, text: result.content, clipped: false }
  }

  // Older and live events can cut off the JSON at the output preview limit.
  // Recover the page header and only complete JSON string characters before that cut.
  const header = output.match(/^\s*\{\s*"(?:reference|source_id)"\s*:\s*"[^"\\]+"\s*,\s*(?:"role"\s*:\s*"\w+"\s*,\s*)?"offset"\s*:\s*(\d+)\s*,\s*"total_chars"\s*:\s*(\d+)\s*,\s*"content"\s*:\s*"/u)
  if (!header) return undefined
  const rest = output.slice(header[0].length)
  const encoded = rest.match(/^(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*/u)?.[0] ?? ''
  return { offset: Number(header[1]), total: Number(header[2]), text: JSON.parse(`"${encoded}"`) as string, clipped: true }
}

function filePath(args: Fields | undefined, raw: unknown, field: 'path' | 'file_path') {
  // Large write/edit requests may be clipped after the leading path field.
  if (args || typeof raw !== 'string') return stringField(args, field)
  const match = raw.match(/^\s*\{\s*"(path|file_path)"\s*:\s*("(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*")\s*,/u)
  return match?.[1] === field ? JSON.parse(match[2]) as string : undefined
}

export function presentToolActivity(item: ToolItem) {
  const args = asFields(item.arguments)
  const output = typeof item.output === 'string' ? item.output : ''
  const result = asFields(output)
  const page = item.ok && (item.tool === 'read_tool_output' || item.tool === 'history_read') ? readOutputPage(output, result) : undefined
  const action = TOOL_ACTIONS.get(item.tool)
  const [title, targetField] = action ?? ['调用工具']
  let target = action ? (targetField ? stringField(args, targetField) : undefined) : item.tool
  const fields: { label: string; value: string }[] = []
  const jsonLike = /^\s*(?:\{\s*(?:"|\})|\[\s*(?:"|\{|\[|\]|-?\d|true\b|false\b|null\b))/u.test(output)
  let text = result ? stringField(result, 'summary') ?? stringField(result, 'message') ?? stringField(result, 'error') : jsonLike ? undefined : output

  if (targetField === 'path' || targetField === 'file_path') target = filePath(args, item.arguments, targetField) ?? stringField(result, 'path')
  if (targetField === 'command' || targetField === 'cmd') target = target?.replace(/\s+/g, ' ').trim()

  if (item.tool === 'read_file') {
    if (stringField(args, 'source') === 'template' || result?.source === 'template') fields.push({ label: '来源', value: '参考模板' })
    if (args && args.path !== undefined) {
      const offset = count(args.offset ?? 0)
      const limit = count(args.limit ?? 200)
      if (offset !== undefined && limit !== undefined) {
        fields.push({ label: '读取范围', value: `${position(offset, '行')}，最多 ${number.format(limit)} 行` })
      }
    }
    if (item.ok && result?.binary === true) {
      const size = count(result.size)
      text = size === undefined ? '二进制文件' : `二进制文件 · ${number.format(size)} 字节`
    } else if (item.ok) {
      // Source code can itself contain JSON.
      text = output
    }
  } else if (item.tool === 'read' && item.ok) {
    text = output
  } else if (item.tool === 'history_search' && Array.isArray(result?.results)) {
    fields.push({ label: '返回记录', value: `${result.results.length} 条${result.partial ? '（部分历史不可用）' : ''}` })
  } else if (item.tool === 'task_note' && item.ok) {
    if (result?.status === 'saved') text = '已保存到当前任务'
    if (result?.status === 'deleted') text = '已从当前任务删除'
    if (Array.isArray(result?.notes)) text = `查看了 ${result.notes.length} 条工作便签`
  } else if (item.tool === 'read_tool_output' || item.tool === 'history_read') {
    const offset = page?.offset ?? count(args?.offset)
    if (offset !== undefined) target = position(offset, '字符')
    if (page) {
      fields.push({ label: '历史输出长度', value: `${number.format(page.total)} 字符` })
      if (result?.truncated) fields.push({ label: '来源', value: '仅保留原文前段' })
      text = page.text
    }
  } else if (item.tool === 'search_files') {
    const glob = stringField(args, 'glob')
    if (glob) fields.push({ label: '搜索范围', value: glob })
  }

  if (item.tool === 'play_game' && item.playtest) {
    const report = item.playtest
    const device = report.device === 'desktop' ? '桌面' : '手机'
    fields.push({ label: report.evidence_scope === 'choice_preview' ? '预演' : '试玩',
      value: device + (report.ok ? ' · 通过' : ' · 未通过') },
    { label: '工程版本', value: report.revision.slice(0, 12) }, { label: '报告编号', value: report.id })
  }
  if (item.outputTruncated && count(item.outputChars) !== undefined) {
    fields.push({ label: '完整输出长度', value: number.format(item.outputChars!) + ' 字符' })
  }
  const playtestFailed = toolPlaytestFailed(item, result)
  if (playtestFailed && Array.isArray(result?.errors)) {
    const errors = result.errors.filter((error): error is string => typeof error === 'string')
    if (errors.length) text = errors.join('\n')
  }
  const failed = item.done && (!item.ok || playtestFailed)
  const status = playtestFailed ? '试玩未通过' : failed ? '调用失败' : item.done ? '已完成' : '执行中'
  const progress = !item.done && item.progress
    ? `${item.progress}${item.percent === undefined ? '' : ` (${item.percent}%)`}` : undefined
  const note = failed ? text?.trim().split(/\r?\n/u, 1)[0] || status : progress
  return { title, target, fields, text, clipped: item.outputTruncated || page?.clipped, status, failed, note }
}
