/** 试玩中捕获的一条运行错误；相同位置的同一错误合并计数。 */
export type PreviewIssue = { message: string; source: string; line: number; count: number }

export const MAX_ISSUES = 20
const MAX_PROMPT = 3800

/** 把预览能力地址换成工程内的相对路径，避免把临时访问凭据交给模型。 */
export function issueSource(source: string, previewSrc: string): string {
  if (!source) return ''
  try {
    const url = new URL(source)
    if (url.origin !== new URL(previewSrc).origin) return url.href
    return url.pathname.replace(/^\/p\/[^/]+\//, '') || 'index.html'
  } catch {
    return source
  }
}

/** 记录一条错误：同一消息与位置只累加次数，最多保留 MAX_ISSUES 条。 */
export function addIssue(list: PreviewIssue[], message: string, source: string, line: number): PreviewIssue[] {
  const same = list.findIndex((i) => i.message === message && i.source === source && i.line === line)
  if (same >= 0) return list.map((i, n) => (n === same ? { ...i, count: i.count + 1 } : i))
  return list.length >= MAX_ISSUES ? list : [...list, { message, source, line, count: 1 }]
}

/** 生成给专家团的修复请求：列出去重后的错误与位置，并要求修复后复查。 */
export function fixRequest(issues: PreviewIssue[]): string {
  let text = `试玩时发现 ${issues.length} 个运行时错误，请定位原因并修复，保留现有玩法与美术。` +
    '修复后调用 engine_run 和 read_runtime_errors 确认不再出现：\n'
  for (const [index, issue] of issues.entries()) {
    const where = issue.source ? `（${issue.source}${issue.line ? `:${issue.line}` : ''}）` : ''
    const line = `${index + 1}. ${issue.message.slice(0, 400)}${where}${issue.count > 1 ? `，出现 ${issue.count} 次` : ''}\n`
    if (text.length + line.length > MAX_PROMPT) {
      text += `……另有 ${issues.length - index} 个错误未列出，可用 read_runtime_errors 查看。\n`
      break
    }
    text += line
  }
  return text.trimEnd()
}
