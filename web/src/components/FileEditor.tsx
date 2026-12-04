import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { Download, FileText, LoaderCircle, RefreshCw, Save, WandSparkles } from 'lucide-react'
import { api, errMsg } from '../api'
import { dslLanguage, isDslLike, isDslPath, siblingDslPaths } from '../dslLanguage'
import type { DslEditorHandle } from './DslEditor'
import { ResourceLink } from './Resource'
import type { SourceLocation } from './RuntimeEntityTrace'
import type { FileSnapshot } from '../types'
import './file-editor.css'

const DslEditor = lazy(() => import('./DslEditor'))

type Props = { projectId: string; path: string; onSaved: () => void; dslPaths?: string[]; position?: SourceLocation }
type Draft = { content: string; baseContent: string; revision: string }

export default function FileEditor({ projectId, path, onSaved, dslPaths = [], position }: Props) {
  const dslFile = isDslLike(path)
  const [monacoFailed, setMonacoFailed] = useState(false)
  const dslRef = useRef<DslEditorHandle>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const [snapshot, setSnapshot] = useState<FileSnapshot | null>(null)
  const [content, setContent] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [reload, setReload] = useState(0)
  const savePending = useRef(false)
  const draftKey = `ruojing.draft.${projectId}.${path}`
  const dirty = !!snapshot && content !== snapshot.content

  useEffect(() => {
    let disposed = false
    setLoading(true)
    setError('')
    setNotice('')
    api.file(projectId, path).then((file) => {
      if (disposed) return
      let draft: Draft | null = null
      try {
        const stored = JSON.parse(sessionStorage.getItem(draftKey) ?? 'null')
        if (stored && typeof stored.content === 'string' && typeof stored.baseContent === 'string'
          && /^[a-f0-9]{64}$/.test(stored.revision) && stored.content.length <= 200000) draft = stored
      } catch { /* unavailable storage or invalid old draft */ }
      if (draft && !file.truncated && draft.content !== file.content) {
        setSnapshot({ ...file, content: draft.baseContent, revision: draft.revision })
        setContent(draft.content)
        setNotice(draft.revision === file.revision
          ? '已恢复此标签页中的未保存草稿。'
          : '已恢复草稿，但磁盘文件已更新。请下载草稿，重新加载最新文件后合并修改。')
      } else {
        setSnapshot(file)
        setContent(file.content)
        try { sessionStorage.removeItem(draftKey) } catch { /* unavailable storage */ }
      }
    }).catch((e) => { if (!disposed) setError(errMsg(e)) })
      .finally(() => { if (!disposed) setLoading(false) })
    return () => { disposed = true }
  }, [projectId, path, draftKey, reload])

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  useEffect(() => {
    const input = textRef.current
    if (!position || !input || loading) return
    const lines = input.value.split('\n')
    const row = Math.min(position.line, lines.length) - 1
    const offset = lines.slice(0, row).reduce((length, line) => length + line.length + 1, 0)
      + Math.min(position.column - 1, lines[row].length)
    input.focus({ preventScroll: true })
    input.setSelectionRange(offset, offset)
    const lineHeight = Number.parseFloat(getComputedStyle(input).lineHeight)
    input.scrollTop = Math.max(0, row * lineHeight - input.clientHeight / 2)
  }, [position, loading, monacoFailed])

  const change = (value: string) => {
    setContent(value)
    if (!snapshot) return
    try {
      if (value === snapshot.content) sessionStorage.removeItem(draftKey)
      else sessionStorage.setItem(draftKey, JSON.stringify({ content: value, baseContent: snapshot.content, revision: snapshot.revision }))
    } catch {
      setNotice('浏览器暂时无法保留草稿，请及时保存或下载修改内容。')
    }
  }

  const save = async () => {
    if (!snapshot || snapshot.truncated || !dirty || savePending.current || loading) return
    savePending.current = true
    setSaving(true)
    setError('')
    try {
      const saved = await api.saveFile(projectId, path, content, snapshot.revision)
      setSnapshot(saved)
      setContent(saved.content)
      try {
        const latestDraft = JSON.parse(sessionStorage.getItem(draftKey) ?? 'null')
        // A remounted editor may already hold newer changes while this request was in flight.
        if (!latestDraft || latestDraft.content === content) sessionStorage.removeItem(draftKey)
      } catch { /* unavailable storage */ }
      setNotice('已保存。可重新校验或刷新试玩查看效果。')
      onSaved()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      savePending.current = false
      setSaving(false)
    }
  }

  const reloadFile = () => {
    if (dirty && !confirm('重新加载会丢弃此文件的未保存修改。建议先下载草稿，是否继续？')) return
    try { sessionStorage.removeItem(draftKey) } catch { /* unavailable storage */ }
    setSnapshot(null)
    setReload((n) => n + 1)
  }

  const downloadDraft = () => {
    const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = path.split('/').at(-1) || 'draft.txt'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return <>
    <div className="panel-head file-editor-head">
      <FileText size={14}/><span className="ellipsis" title={path}>{path}</span>
      {position && <small title="已保存源码的位置">第 {position.line} 行，第 {position.column} 列</small>}
      <span className="grow"/>
      <small>{!snapshot ? '未加载' : snapshot.truncated ? '只读节选' : dirty ? '未保存' : '已保存'}</small>
      <button className="text-button" disabled={saving || loading} onClick={reloadFile} title="重新加载文件"><RefreshCw size={13}/> 重新加载</button>
      {dirty && <button className="text-button" onClick={downloadDraft}><Download size={13}/> 下载草稿</button>}
      <ResourceLink className="text-button" download href={`/files/${encodeURIComponent(projectId)}/game/${path.split('/').map(encodeURIComponent).join('/')}?download=true`}><Download size={13}/> 原文件</ResourceLink>
      {dslFile && !monacoFailed && isDslPath(path) && !snapshot?.truncated
        && <button className="text-button" title="Shift+Alt+F"
          onClick={() => { dslRef.current?.format() }}><WandSparkles size={13}/> 格式化</button>}
      <button className="secondary small" onClick={save} disabled={!dirty || saving || loading || !!snapshot?.truncated}>
        {saving ? <LoaderCircle size={13} className="spin"/> : <Save size={13}/>} {saving ? '保存中…' : '保存'}
      </button>
    </div>
    {error && <p className="job-error pad" role="alert">{error}</p>}
    {notice && <p className="editor-notice" role="status">{notice}</p>}
    {snapshot?.truncated && <p className="editor-notice">文件超过 200000 字，仅显示开头。请下载原文件，在本地编辑。</p>}
    {loading ? <p className="side-empty">加载中…</p> : snapshot && <>
      {dslFile && !monacoFailed
        ? <Suspense fallback={<p className="side-empty">加载编辑器中…</p>}>
            <DslEditor ref={dslRef} value={content} onChange={change} onSave={() => void save()}
              position={position}
              onError={(msg) => { setMonacoFailed(true); setNotice(msg) }} onNotice={setNotice}
              readOnly={snapshot.truncated || saving} language={dslLanguage(path)}
              filePath={path} projectId={projectId} siblingPaths={siblingDslPaths(dslPaths, path)}/>
          </Suspense>
        : <textarea ref={textRef} className="file-editor-input" aria-label={`编辑 ${path}`} value={content}
        spellCheck={false} autoCapitalize="off" autoCorrect="off" readOnly={snapshot.truncated || saving}
        maxLength={200000} onChange={(event) => change(event.target.value)}
        onKeyDown={(event) => {
          if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); void save() }
        }}/>}
      <div className="file-editor-footer"><span>{content.split('\n').length} 行 · {content.length.toLocaleString()} 字</span>{path.endsWith('.rj.ts') ? <span>.rj.ts 使用 TypeScript 语法高亮；实时诊断与格式化仅适用于 .rj</span> : <span>Ctrl / ⌘ + S 保存 · 切换页面保留当前标签页草稿</span>}</div>
    </>}
  </>
}
