import { useEffect, useRef, useState, type DragEvent } from 'react'
import { BookOpen, Box, ChevronDown, FileSpreadsheet, FileText, ListChecks, NotebookPen, SlidersHorizontal, Upload, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import { characterRoleOf, characterRoles, questLanes } from '../../canvas-design'
import { importKinds, officeDraft, type OfficeRow } from '../../canvas-office'
import type { CanvasDraftNode } from '../../types'
import './office-design.css'

type ReviewRow = OfficeRow & { selected: boolean }
type ReviewFile = { id: string; name: string; rows: ReviewRow[] }
type Kind = OfficeRow['kind']
const kindIcons = { character: Users, quest: ListChecks, item: Box, params: SlidersHorizontal, note: NotebookPen }
const fieldNames: Record<string, string> = {
  identity: '身份', personality: '性格', motivation: '动机', when: '触发条件', then: '任务结果', description: '说明'
}

function SourceDocument({ rows, active, open }: { rows: ReviewRow[]; active: number; open: (i: number) => void }) {
  const sections: { title: string; start: number; rows: ReviewRow[] }[] = []
  rows.forEach((row, i) => {
    const title = row.section || ''
    if (sections.at(-1)?.title !== title) sections.push({ title, start: i, rows: [] })
    sections[sections.length - 1].rows.push(row)
  })
  return sections.map((section) => {
    const sheet = !!section.rows[0].cells
    const headers = sheet ? [...new Set(section.rows.flatMap(row => (row.cells || []).map(([key]) => key)))] : []
    return <section key={section.start} className="office-section">
      {section.title && <h4>{section.title}</h4>}
      {sheet ? <div className="office-table-scroll"><table><thead><tr>{headers.map(key => <th key={key}>{key}</th>)}</tr></thead>
        <tbody>{section.rows.map((row, offset) => {
          const i = section.start + offset
          return <tr key={i} data-source={i} data-active={active === i} data-kind={row.kind} onClick={() => open(i)}>
            {headers.map((key, col) => {
              const value = row.cells?.find(([k]) => k === key)?.[1]
              return <td key={key}>{col === 0 ? <button type="button" onClick={event => { event.stopPropagation(); open(i) }}
                aria-label={'对照' + row.at}>{value || row.at}</button> : value}</td>
            })}
          </tr>
        })}</tbody></table></div> : section.rows.map((row, offset) => {
          const i = section.start + offset
          return <button type="button" key={i} className="office-passage" data-source={i} data-kind={row.kind}
            aria-pressed={active === i} onClick={() => open(i)}><small>{row.at}</small>{row.source}</button>
        })}
    </section>
  })
}

function RowEditor({ row, edit }: { row: ReviewRow; edit: (patch: Partial<ReviewRow>) => void }) {
  const setField = (key: string, value: string) => edit({ fields: { ...row.fields, [key]: value } })
  const keys = row.kind === 'character' ? ['identity', 'personality', 'motivation', 'description']
    : row.kind === 'quest' ? ['when', 'then'] : row.kind === 'note' ? ['description'] : Object.keys(row.fields)
  return <div className="office-editor">
    <label>类型<select value={row.kind} onChange={e => edit({ kind: e.target.value as Kind })}>
      {Object.entries(importKinds).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>
    <label>名称<input value={row.name} maxLength={40} onChange={e => edit({ name: e.target.value })} /></label>
    {row.kind === 'character' && <label>定位<select value={characterRoleOf(row.fields.role)} onChange={e => setField('role', e.target.value)}>
      {Object.entries(characterRoles).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>}
    {row.kind === 'quest' && <label>任务线<select value={row.fields.lane || 'main'} onChange={e => setField('lane', e.target.value)}>
      {Object.entries(questLanes).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>}
    {keys.map(key => {
      const fallback = key === 'then' ? row.fields.description : key === 'motivation' ? row.fields.then : row.kind === 'note' ? row.source : ''
      return <label key={key}>{fieldNames[key] || key}<input value={row.fields[key] ?? fallback ?? ''} onChange={e => setField(key, e.target.value)} /></label>
    })}
  </div>
}

export default function OfficeDesign({ pid, apply, close }: {
  pid: string
  apply: (rows: CanvasDraftNode[], current: () => boolean) => Promise<void>
  close: () => void
}) {
  const [files, setFiles] = useState<ReviewFile[]>([])
  const [fileId, setFileId] = useState('')
  const [active, setActive] = useState(0)
  const [filter, setFilter] = useState<Kind | ''>('')
  const [dropActive, setDropActive] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const revision = useRef(0)
  const dragDepth = useRef(0)
  const picker = useRef<HTMLInputElement>(null)
  const body = useRef<HTMLDivElement>(null)
  useEffect(() => () => { revision.current++ }, [])

  const file = files.find(f => f.id === fileId)
  const visible = (file?.rows ?? []).map((row, index) => ({ row, index })).filter(({ row }) => !filter || row.kind === filter)
  const focused = visible.find(({ index }) => index === active)
  const selected = files.flatMap(f => f.rows.filter(r => r.selected))
  const allVisibleSelected = visible.length > 0 && visible.every(({ row }) => row.selected)

  function editFile(change: (rows: ReviewRow[]) => ReviewRow[]) {
    setFiles(old => old.map(f => f.id === fileId ? { ...f, rows: change(f.rows) } : f))
  }
  function choose(id: string) {
    setFileId(id)
    setActive(0)
    setFilter('')
    body.current?.querySelectorAll('.office-pane-content').forEach(el => { el.scrollTop = 0 })
  }
  function reveal(i: number, target: 'source' | 'result') {
    setActive(i)
    if (target === 'result' && filter && file?.rows[i].kind !== filter) setFilter('')
    requestAnimationFrame(() => {
      body.current?.querySelector('[data-' + target + '="' + i + '"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    })
  }
  function cancel() {
    revision.current++
    close()
  }
  async function read(incoming: File[], warning = '') {
    if (!incoming.length || busy) return
    const id = ++revision.current
    const loaded: ReviewFile[] = []
    const errors: string[] = warning ? [warning] : []
    const existing = new Set(files.map(f => f.id))
    let first = ''
    setError(warning)
    for (const item of incoming) {
      if (revision.current !== id) return
      const key = JSON.stringify([item.name, item.size, item.lastModified])
      if (existing.has(key)) {
        first ||= key
        continue
      }
      setBusy('正在读取 ' + item.name)
      try {
        const rows = await api.previewCanvasOffice(pid, item)
        loaded.push({ id: key, name: item.name, rows: rows.map(row => ({ ...row, selected: true })) })
        existing.add(key)
        first ||= key
      } catch (e) {
        errors.push(item.name + ' · ' + errMsg(e))
      }
    }
    if (revision.current !== id) return
    setFiles(old => [...old, ...loaded])
    if (first) choose(first)
    setError(errors.join('\n'))
    setBusy('')
  }
  function dragEnter(event: DragEvent<HTMLDivElement>) {
    if (busy || !Array.from(event.dataTransfer.types).includes('Files')) return
    event.preventDefault()
    dragDepth.current++
    setDropActive(true)
  }
  function dragLeave(event: DragEvent<HTMLDivElement>) {
    if (!Array.from(event.dataTransfer.types).includes('Files')) return
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (!dragDepth.current) setDropActive(false)
  }
  function dropFiles(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    dragDepth.current = 0
    setDropActive(false)
    if (busy) return
    const dropped = Array.from(event.dataTransfer.files)
    const accepted = dropped.filter(file => /\.(docx|xlsx)$/i.test(file.name))
    const rejected = dropped.filter(file => !/\.(docx|xlsx)$/i.test(file.name))
    const warning = rejected.length ? `不支持的文件已跳过：${rejected.map(file => file.name).join('、')}` : ''
    if (accepted.length) void read(accepted, warning)
    else if (warning) setError(warning)
  }
  async function confirm() {
    if (busy || !selected.length) return
    const id = ++revision.current
    setBusy('正在导入所选条目…')
    setError('')
    try {
      await apply(selected.map(officeDraft), () => id === revision.current)
      if (id === revision.current) close()
    } catch (e) {
      if (id === revision.current) setError(errMsg(e))
    } finally {
      if (id === revision.current) setBusy('')
    }
  }
  return <div className="office-review" ref={body} data-drop-active={dropActive || undefined}
    onDragEnter={dragEnter} onDragOver={event => { if (Array.from(event.dataTransfer.types).includes('Files')) event.preventDefault() }}
    onDragLeave={dragLeave} onDrop={dropFiles}>
    <input ref={picker} type="file" hidden multiple accept=".docx,.xlsx" aria-label="选择 Word 或 Excel 文件" disabled={!!busy}
      onChange={e => { const incoming = Array.from(e.target.files || []); e.target.value = ''; void read(incoming) }} />
    <header className="office-toolbar">
      <h2>导入预览</h2>
      {files.length > 0 && <button className="btn" disabled={!!busy} onClick={() => picker.current?.click()}><Upload size={15} />添加文件</button>}
    </header>
    {dropActive && <div className="office-drop-hint" role="status"><Upload size={16} />松开以添加 Word 或 Excel 文件</div>}
    {busy && <p role="status">{busy}</p>}
    {error && <p className="office-error" role="alert">{error}</p>}
    {!file && <div className="office-empty">
      <span className="office-empty-icon"><BookOpen size={32} /></span><h3>导入设计文档</h3>
      <p>同时选择 Word 策划案和 Excel 数值表，对照原文挑选要加入画布的条目。</p>
      <button className="btn primary" disabled={!!busy} onClick={() => picker.current?.click()}><Upload size={16} />选择文件</button>
      <small>.docx / .xlsx · 每个文件最多 12 MB</small>
    </div>}
    {file && <>
      <nav className="office-files" aria-label="预览文件">{files.map(f => {
        const Icon = f.name.toLowerCase().endsWith('.xlsx') ? FileSpreadsheet : FileText
        return <button key={f.id} aria-pressed={f.id === fileId} onClick={() => choose(f.id)}>
          <Icon size={16} /><span>{f.name}</span><small>{f.rows.filter(r => r.selected).length}/{f.rows.length}</small></button>
      })}</nav>
      <div className="office-columns">
        <div className="office-pane office-source-pane"><header><h3>原文</h3><span>{file.name}</span>
          {focused && <small className="office-source-location">定位 · {focused.row.at}</small>}</header>
          <div className="office-pane-content"><SourceDocument rows={file.rows} active={active} open={i => reveal(i, 'result')} /></div>
        </div>
        <div className="office-pane office-results"><header><div><h3>识别条目</h3><span>待加入画布 · {file.rows.filter(row => row.selected).length} / {file.rows.length}</span></div>
          <select aria-label="筛选条目类型" value={filter} onChange={e => setFilter(e.target.value as Kind | '')}>
            <option value="">全部类型</option>{Object.entries(importKinds).map(([key, title]) => <option value={key} key={key}>{title}</option>)}</select>
        </header>
        <div className="office-pane-content">
          {visible.map(({ row, index }) => {
            const focused = index === active, Icon = kindIcons[row.kind]
            const summary = row.kind === 'item' || row.kind === 'params'
              ? Object.entries(row.fields).filter(([, value]) => value.trim()).map(([key, value]) => key + ' ' + value).join(' · ')
              : row.fields.motivation || row.fields.then || row.fields.description || row.source
            return <article className="cv-import-row" key={index} data-result={index} data-kind={row.kind} data-active={focused} data-included={row.selected}>
              <div className="office-card-head">
                <input type="checkbox" checked={row.selected} disabled={!!busy} aria-label={'导入' + row.name}
                  onChange={e => editFile(rows => rows.map((r, i) => i === index ? { ...r, selected: e.target.checked } : r))} />
                <button className="office-card-button" aria-expanded={focused} onClick={() => focused ? setActive(-1) : reveal(index, 'source')}>
                  <span className="office-kind-icon"><Icon size={17} /></span>
                  <span><strong>{row.name || '未命名'}</strong><small>{importKinds[row.kind]} · {row.at}</small></span>
                  <span className="office-queue-state">{row.selected ? '纳入' : '排除'}</span><ChevronDown size={14} /></button>
              </div>
              <p title={summary}>{summary}</p>
              {focused && <fieldset disabled={!!busy}><RowEditor row={row} edit={patch => editFile(rows => rows.map((r, i) => i === index ? { ...r, ...patch } : r))} /></fieldset>}
            </article>
          })}
          {!visible.length && <p>当前文件没有此类条目。</p>}
        </div></div>
      </div>
    </>}
    <footer className="office-actions">
      {file && <button className="btn" disabled={!!busy || !visible.length} onClick={() => editFile(rows => rows.map(row =>
        !filter || row.kind === filter ? { ...row, selected: !allVisibleSelected } : row))}>{allVisibleSelected ? '取消选择当前列表' : '选择当前列表'}</button>}
      {files.length > 1 && <small>共 {files.length} 个文件</small>}
      <button className="btn office-cancel" onClick={cancel}>取消</button>
      {file && <button className="btn primary" disabled={!!busy || !selected.length} onClick={() => void confirm()}>导入所选条目（{selected.length}）</button>}
    </footer>
  </div>
}
