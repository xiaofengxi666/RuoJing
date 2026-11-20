// DSL 编辑器纯逻辑：诊断 → marker 转换、同级文件筛选、Monarch 定义与补全数据。
// 不 import monaco / react，node --test 可直接测。
import { KEYWORDS, STDLIB_COMPLETIONS } from '../../dsl/src/language.ts'

export type DslDiagnostic = {
  code: string
  severity: 'error' | 'warning' | string
  message: string
  hint?: string
  file?: string
  line?: number
  col?: number
}

export const isDslPath = (path: string) => path.endsWith('.rj')
export const isDslLike = (path: string) => path.endsWith('.rj') || path.endsWith('.rj.ts')
export const dslLanguage = (path: string) => (path.endsWith('.rj.ts') ? 'typescript' : 'ruojing-dsl')

/** 同一目录下的其他 .rj 源文件（多文件诊断的工程上下文）。 */
export function siblingDslPaths(paths: string[], current: string): string[] {
  const dir = current.includes('/') ? current.slice(0, current.lastIndexOf('/')) : ''
  return paths.filter(p => isDslPath(p) && p !== current
    && (p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '') === dir)
}

export type MarkerData = {
  severity: 'error' | 'warning'
  message: string
  startLineNumber: number
  startColumn: number
  endLineNumber: number
  endColumn: number
}

/** Diagnostic → monaco marker（severity 由调用方映射成 monaco.MarkerSeverity）。 */
export function diagToMarker(d: DslDiagnostic, lineLength = 1): MarkerData {
  const line = Math.max(1, d.line ?? 1)
  const col = Math.max(1, d.col ?? 1)
  const hint = d.hint ? `（提示：${d.hint}）` : ''
  return {
    severity: d.severity === 'warning' ? 'warning' : 'error',
    message: `[${d.code}] ${d.message}${hint}`,
    startLineNumber: line,
    startColumn: col,
    endLineNumber: line,
    endColumn: Math.min(Math.max(col + 1, lineLength), lineLength + 1) || col + 1,
  }
}

export const markersForFile = (diags: DslDiagnostic[], file: string) => diags.filter(d => d.file === file)

/** ruojing-dsl 的 Monarch 高亮定义（关键字/类型/内置函数共用 dsl 编译器同一张表）。 */
export function monarchTokens() {
  const stdlib = [...new Set(STDLIB_COMPLETIONS.map(c => c.name.split('.')[0]!))].filter(n => !n.includes('.'))
  return {
    defaultToken: '',
    keywords: KEYWORDS,
    stdlib,
    tokenizer: {
      root: [
        [/#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b/, 'number.hex'],
        [/"[^"\n]*"|'[^'\n]*'/, 'string'],
        [/\/\/.*$/, 'comment'],
        [/\/\*/, 'comment', '@blockComment'],
        [/\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/, 'number'],
        [/\{\{|\}\}/, 'keyword.control'],
        [/[a-zA-Z_一-鿿][\w一-鿿.]*/, {
          cases: {
            '@keywords': 'keyword',
            '@stdlib': 'type.identifier',
            '2d': 'keyword', '3d': 'keyword',
            '@default': 'identifier',
          },
        }],
        [/[()[\]{}]/, '@brackets'],
        [/[+\-*/%=<>!&|.,:;]+/, 'operator'],
      ],
      blockComment: [
        [/[^/*]+/, 'comment'],
        [/\*\//, 'comment', '@pop'],
        [/[/*]/, 'comment'],
      ],
    },
  }
}

export type CompletionItem = { label: string; insertText: string; detail: string; doc?: string }

/** 补全项：标准库签名 + 关键字。kind 由调用方映射。 */
export function completionItems(): CompletionItem[] {
  return [
    ...STDLIB_COMPLETIONS.map(c => ({ label: c.name, insertText: c.name.split('.').pop()!, detail: c.detail, doc: c.doc })),
    ...KEYWORDS.map(k => ({ label: k, insertText: k, detail: '关键字' })),
  ]
}
