// .rj / .rj.ts 的 Monaco 编辑器。Monaco 本体懒加载（dynamic import → 独立 chunk），
// 只有打开 DSL 文件才下载；失败时由 FileEditor 退回 textarea。
import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import type * as Monaco from 'monaco-editor/editor/editor.api'
import { api } from '../../api'
import { checkSources, formatSource } from '../../../../dsl/src/editor.ts'
import { completionItems, diagToMarker, markersForFile, monarchTokens } from '../../dslLanguage.ts'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'

type MonacoApi = typeof Monaco

export type DslEditorHandle = { format: () => boolean }

type Props = {
  value: string
  onChange: (value: string) => void
  onSave: () => void
  onError: (message: string) => void
  onNotice: (message: string) => void
  readOnly: boolean
  language: 'ruojing-dsl' | 'typescript'
  filePath: string
  projectId: string
  siblingPaths: string[]
  position?: SourceLocation
}

let monacoReady: Promise<MonacoApi> | null = null

function revealSource(editor: Monaco.editor.IStandaloneCodeEditor, source?: SourceLocation) {
  const position = source && editor.getModel()?.validatePosition({ lineNumber: source.line, column: source.column })
  if (!position) return
  editor.setPosition(position)
  editor.revealPositionInCenter(position)
  editor.focus()
}

async function loadMonaco(): Promise<MonacoApi> {
  if (!monacoReady) {
    monacoReady = (async () => {
      const [monaco, worker] = await Promise.all([
        import('monaco-editor/editor/editor.api'),
        import('monaco-editor/editor/editor.worker?worker'),
      ])
      ;(self as unknown as { MonacoEnvironment: Monaco.Environment }).MonacoEnvironment = {
        getWorker: () => new worker.default(),
      }
      if (!monaco.languages.getLanguages().some((l: { id: string }) => l.id === 'ruojing-dsl')) {
        monaco.languages.register({ id: 'ruojing-dsl' })
        monaco.languages.setMonarchTokensProvider('ruojing-dsl', monarchTokens() as Monaco.languages.IMonarchLanguage)
        monaco.languages.setLanguageConfiguration('ruojing-dsl', {
          comments: { lineComment: '//', blockComment: ['/*', '*/'] },
          brackets: [['{', '}'], ['(', ')'], ['[', ']']],
          autoClosingPairs: [
            { open: '{', close: '}' }, { open: '(', close: ')' }, { open: '[', close: ']' },
            { open: '"', close: '"' }, { open: "'", close: "'" },
          ],
        })
        const items = completionItems()
        monaco.languages.registerCompletionItemProvider('ruojing-dsl', {
          provideCompletionItems(model: Monaco.editor.ITextModel, position: Monaco.Position) {
            const word = model.getWordUntilPosition(position)
            const range = { startLineNumber: position.lineNumber, endLineNumber: position.lineNumber,
              startColumn: word.startColumn, endColumn: word.endColumn }
            return {
              suggestions: items.map(i => ({
                label: i.label,
                kind: monaco.languages.CompletionItemKind.Function,
                insertText: i.insertText,
                detail: i.detail,
                documentation: i.doc,
                range,
              })),
            }
          },
        })
      }
      return monaco
    })()
  }
  return monacoReady!
}

const DslEditor = forwardRef<DslEditorHandle, Props>(function DslEditor(props, ref) {
  const host = useRef<HTMLDivElement>(null)
  const editorRef = useRef<Monaco.editor.IStandaloneCodeEditor | null>(null)
  const modelRef = useRef<Monaco.editor.ITextModel | null>(null)
  const monacoRef = useRef<MonacoApi | null>(null)
  const latest = useRef(props)
  latest.current = props
  const siblingCache = useRef(new Map<string, string>())
  const checkTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  async function runChecks() {
    const monaco = monacoRef.current
    const model = modelRef.current
    if (!monaco || !model || props.language !== 'ruojing-dsl') return
    const inputs = [{ path: latest.current.filePath, source: model.getValue() }]
    for (const p of latest.current.siblingPaths) {
      try {
        if (!siblingCache.current.has(p)) {
          siblingCache.current.set(p, (await api.file(latest.current.projectId, p)).content)
        }
        inputs.push({ path: p, source: siblingCache.current.get(p)! })
      } catch { /* 同级文件读不到就跳过，只查当前缓冲区 */ }
    }
    const diags = checkSources(inputs)
    const markers = markersForFile(diags, latest.current.filePath).map(d => {
      const line = Math.max(1, d.line ?? 1)
      const lineLength = line <= model.getLineCount() ? model.getLineMaxColumn(line) : 1
      const m = diagToMarker(d, lineLength)
      return {
        ...m,
        severity: m.severity === 'warning' ? monaco.MarkerSeverity.Warning : monaco.MarkerSeverity.Error,
      }
    })
    monaco.editor.setModelMarkers(model, 'ruojing-dsl', markers)
    ;(window as unknown as { __rjMarkers?: unknown[] }).__rjMarkers = markers
  }

  function scheduleChecks() {
    if (checkTimer.current) clearTimeout(checkTimer.current)
    checkTimer.current = setTimeout(() => void runChecks(), 300)
  }

  const format = () => {
    const editor = editorRef.current
    const model = modelRef.current
    if (!editor || !model) return false
    const result = formatSource(model.getValue(), latest.current.filePath)
    if (!result.ok) {
      latest.current.onNotice(`格式化被拒绝：${result.diagnostics[0]?.message ?? '源文件无法解析'}`)
      return false
    }
    if (result.text !== model.getValue()) {
      editor.pushUndoStop()
      editor.executeEdits('ruojing.format', [{ range: model.getFullModelRange(), text: result.text }])
      editor.pushUndoStop()
    }
    editor.focus()
    return true
  }
  const formatRef = useRef(format)
  formatRef.current = format

  useImperativeHandle(ref, () => ({ format: () => formatRef.current() }), [])

  useEffect(() => {
    let disposed = false
    let cleanup: (() => void) | null = null
    loadMonaco().then(async monaco => {
      if (disposed || !host.current) return
      monacoRef.current = monaco
      if (props.language === 'typescript') {
        await import('monaco-editor/languages/definitions/typescript/register')
        if (disposed) return
      }
      const model = monaco.editor.createModel(latest.current.value, latest.current.language)
      const editor = monaco.editor.create(host.current, {
        model,
        readOnly: latest.current.readOnly,
        automaticLayout: true,
        minimap: { enabled: false },
        fontSize: 13,
        lineHeight: 22,
        tabSize: 2,
        theme: 'vs-dark',
        scrollBeyondLastLine: false,
        fixedOverflowWidgets: true,
      })
      editorRef.current = editor
      modelRef.current = model
      revealSource(editor, latest.current.position)
      // Let Monaco tokenize the first viewport before the user scrolls or types.
      editor.handleInitialized?.()
      const sub = model.onDidChangeContent(() => {
        latest.current.onChange(model.getValue())
        if (latest.current.language === 'ruojing-dsl') scheduleChecks()
      })
      editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => latest.current.onSave())
      editor.addCommand(monaco.KeyMod.Shift | monaco.KeyMod.Alt | monaco.KeyCode.KeyF, () => formatRef.current())
      cleanup = () => { sub.dispose(); editor.dispose(); model.dispose() }
      if (latest.current.language === 'ruojing-dsl') scheduleChecks()
    }).catch(() => {
      if (!disposed) latest.current.onError('Monaco 编辑器加载失败，已退回纯文本编辑。')
    })
    return () => {
      disposed = true
      if (checkTimer.current) clearTimeout(checkTimer.current)
      cleanup?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 外部 value 变化（重新加载/草稿恢复）时同步进 model
  useEffect(() => {
    const model = modelRef.current
    if (model && model.getValue() !== props.value) model.setValue(props.value)
  }, [props.value])

  // readOnly 动态更新
  useEffect(() => {
    editorRef.current?.updateOptions({ readOnly: props.readOnly })
  }, [props.readOnly])

  useEffect(() => {
    if (editorRef.current) revealSource(editorRef.current, props.position)
  }, [props.position])

  return <div ref={host} className="file-editor-input dsl-monaco-host" aria-label={`编辑 ${props.filePath}`}/>
})

export default DslEditor
