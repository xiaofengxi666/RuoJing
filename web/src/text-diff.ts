// 字词级文字差异：用于 AI 建议的「原文 / 修改后」对照高亮。
// 不依赖 React，node --test 直接测（tests/text-diff.test.ts）。

export interface DiffSegment {
  kind: 'same' | 'del' | 'ins'
  text: string
}

// 英文单词、数字、连续空白各算一个词，其余（汉字、标点）逐字比较。
const TOKEN = /[A-Za-z0-9_]+|\s+|[\s\S]/gu

export function tokenize(text: string): string[] {
  return text.match(TOKEN) ?? []
}

/**
 * 先去掉相同的开头和结尾，再对中间部分求最长公共子序列。
 * 中间几乎全部改写（相同部分不到三成）或文字过长时，整段显示为替换，避免碎片化的高亮。
 */
export function textDiff(before: string, after: string, limit = 250_000): DiffSegment[] {
  const a = tokenize(before),
    b = tokenize(after)
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start++
  let endA = a.length,
    endB = b.length
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--
    endB--
  }
  const out: DiffSegment[] = []
  const push = (kind: DiffSegment['kind'], text: string) => {
    if (!text) return
    const last = out.at(-1)
    if (last?.kind === kind) last.text += text
    else out.push({ kind, text })
  }
  push('same', a.slice(0, start).join(''))
  const x = a.slice(start, endA),
    y = b.slice(start, endB)
  const middle = lcsSegments(x, y, limit)
  const kept = middle?.filter((s) => s.kind === 'same').reduce((n, s) => n + s.text.length, 0) ?? 0
  const longest = Math.max(x.join('').length, y.join('').length)
  if (!middle || kept < longest * 0.3) {
    push('del', x.join(''))
    push('ins', y.join(''))
  } else for (const s of middle) push(s.kind, s.text)
  push('same', a.slice(endA).join(''))
  return out
}

function lcsSegments(x: string[], y: string[], limit: number): DiffSegment[] | null {
  const n = x.length,
    m = y.length
  if (!n || !m) return []
  if (n * m > limit) return null
  const w = m + 1
  const dp = new Uint32Array((n + 1) * w)
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i * w + j] = x[i] === y[j] ? dp[(i + 1) * w + j + 1] + 1 : Math.max(dp[(i + 1) * w + j], dp[i * w + j + 1])
  const out: DiffSegment[] = []
  let i = 0,
    j = 0
  while (i < n && j < m) {
    if (x[i] === y[j]) {
      out.push({ kind: 'same', text: x[i++] })
      j++
    } else if (dp[(i + 1) * w + j] >= dp[i * w + j + 1]) out.push({ kind: 'del', text: x[i++] })
    else out.push({ kind: 'ins', text: y[j++] })
  }
  while (i < n) out.push({ kind: 'del', text: x[i++] })
  while (j < m) out.push({ kind: 'ins', text: y[j++] })
  return out
}

/** 结构化字段（JSON）不做字词高亮，整段对照即可。 */
export const isStructuredText = (text: string) => /^\s*[[{]/.test(text)
