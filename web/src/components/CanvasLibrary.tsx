import { useRef, useState } from 'react'
import { api, errMsg } from '../api'
import { canvasStatus, type CanvasFilter, type CanvasTemplate } from '../canvas-workbench'
import { newId } from '../canvas'
import type { CanvasDoc, CanvasNode } from '../types'
import Modal from './Modal'

const KEY = 'ruojing.canvasTemplates.v1'
function readTemplates(): CanvasTemplate[] {
  try { const data = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(data) ? data.filter(t => typeof t.id === 'string' && typeof t.name === 'string' && t.doc?.version === 1).slice(0, 20) : [] } catch { return [] }
}
export function downloadCanvas(doc: CanvasDoc, name: string, kind = 'canvas') {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ format: 'ruojing-canvas', version: 1, name, kind, doc }, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a'); link.href = url; link.download = `${name.replace(/[<>:"/\\|?*]/g, '_')}.json`; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
type Props = { pid: string; doc: CanvasDoc; selection: Set<string>; query: string; filter: CanvasFilter; matches: CanvasNode[]; runs: Record<string, string>
  setQuery: (s: string) => void; setFilter: (s: CanvasFilter) => void; locate: (id: string) => void
  group: (name: string) => void; collapse: (name: string, collapsed: boolean) => void; insert: (doc: CanvasDoc) => void }
export default function CanvasLibrary(p: Props) {
  const [templates, setTemplates] = useState(readTemplates), [name, setName] = useState(''), [groupName, setGroupName] = useState('')
  const [error, setError] = useState(''), [incoming, setIncoming] = useState<{ name: string; doc: CanvasDoc } | null>(null), [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const chosen: CanvasDoc = { version: 1, nodes: p.doc.nodes.filter(n => p.selection.has(n.id)), edges: p.doc.edges.filter(e => p.selection.has(e.from) && p.selection.has(e.to)), removed: [], viewport: null }
  const groups = [...new Set(p.doc.nodes.map(n => n.layout_group).filter((s): s is string => !!s))]
  function persist(next: CanvasTemplate[]) {
    try { localStorage.setItem(KEY, JSON.stringify(next)); setTemplates(next); setError('') } catch { setError('本机模板空间不足，请导出模板文件备份') }
  }
  async function prepare(raw: unknown, label: string) {
    setBusy(true); setError('')
    try { const result = await api.validateCanvas(p.pid, raw); setIncoming({ name: label, doc: result.doc }) } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <div className="cv-workbench cv-library">
    <section><h3>搜索与筛选</h3><input aria-label="搜索画布节点" placeholder="节点名称、内容、分组…" value={p.query} onChange={e => p.setQuery(e.target.value)} />
      <select aria-label="节点状态筛选" value={p.filter} onChange={e => p.setFilter(e.target.value as CanvasFilter)}>{Object.entries({all:'全部状态',pending:'待同步',running:'执行中 / 暂停',failed:'执行失败',applied:'已生效'}).map(([key,value]) => <option value={key} key={key}>{value}</option>)}</select>
      <p className="cv-hint">{p.matches.length} / {p.doc.nodes.length} 个节点 · 筛选只改变显示。</p>
      <div className="cv-search-results">{p.matches.map(n => <button key={n.id} onClick={() => p.locate(n.id)}><strong>{n.name}</strong><small>{{pending:'待同步',running:'执行中',failed:'失败',applied:'已生效'}[canvasStatus(n,p.runs[n.id])]}</small></button>)}</div>
    </section>
    <section><h3>分组与折叠</h3><input aria-label="新画布分组" maxLength={60} placeholder="分组名称" value={groupName} onChange={e => setGroupName(e.target.value)} />
      <button className="btn" disabled={!p.selection.size || !groupName.trim()} onClick={() => p.group(groupName.trim())}>将选中 {p.selection.size} 个节点归组</button>
      <button className="btn" disabled={!p.selection.size} onClick={() => p.group('')}>移出分组</button>
      {groups.map(group => { const members = p.doc.nodes.filter(n => n.layout_group === group), collapsed = members.every(n => n.group_collapsed); return <div className="cv-library-row" key={group}><span>{group} · {members.length} 节点</span><button onClick={() => p.collapse(group, !collapsed)}>{collapsed ? '展开分组' : '折叠分组'}</button></div> })}
    </section>
    <section><h3>子图模板</h3><input aria-label="模板名称" maxLength={60} placeholder="模板名称" value={name} onChange={e => setName(e.target.value)} />
      <div className="cv-workbench-actions"><button className="btn" disabled={!chosen.nodes.length || !name.trim() || templates.length >= 20} onClick={() => persist([...templates, { id: newId('tpl'), name: name.trim(), doc: structuredClone(chosen) }])}>保存选中子图</button>
        <button className="btn" disabled={!chosen.nodes.length} onClick={() => downloadCanvas(chosen, name || '画布子图', 'template')}>导出选中子图</button></div>
      <p className="cv-hint">本机保存最多 20 个模板。插入时生成新 ID，清除原项目源码关联和生效状态。</p>
      {templates.map(t => <div key={t.id} className="cv-library-row"><span>{t.name}</span><button disabled={busy} onClick={() => void prepare(t.doc,t.name)}>插入</button><button aria-label={`删除模板${t.name}`} onClick={() => persist(templates.filter(v => v.id !== t.id))}>删除</button></div>)}
    </section>
    <section><h3>画布导入 / 导出</h3><div className="cv-workbench-actions"><button className="btn" onClick={() => downloadCanvas(p.doc,'规则画布')}>导出完整画布</button><button className="btn" disabled={busy} onClick={() => file.current?.click()}>导入 JSON</button></div>
      <input ref={file} hidden type="file" accept=".json,application/json" onChange={e => { const selected = e.target.files?.[0]; e.target.value = ''; if (!selected) return; if (selected.size > 1_000_000) { setError('文件不能超过 1 MB'); return } void selected.text().then(text => { const raw = JSON.parse(text); return prepare(raw.doc ?? raw, selected.name) }).catch(e => setError(errMsg(e))) }} />
      <p className="cv-hint">导入前校验格式与节点上限；确认后追加到当前画布，可撤销。节点、连线类型、布局和执行配置会保留，源码关联需在当前项目重新确认。</p>
    </section>
    {error && <p role="alert" className="cv-workbench-error">{error}</p>}
    {incoming && <Modal title={`导入预览：${incoming.name}`} onClose={() => setIncoming(null)} footer={<><button className="btn" onClick={() => setIncoming(null)}>取消</button><button className="btn primary" disabled={p.doc.nodes.length + incoming.doc.nodes.length > 400 || p.doc.edges.length + incoming.doc.edges.length > 1200} onClick={() => { try { p.insert(incoming.doc); setIncoming(null) } catch(e) { setError(errMsg(e)) } }}>追加到画布</button></>}>
      <p>新增 {incoming.doc.nodes.length} 个节点、{incoming.doc.edges.length} 条连线。导入后共 {p.doc.nodes.length + incoming.doc.nodes.length} / 400 个节点。</p>
      <ul>{incoming.doc.nodes.slice(0, 30).map(n => <li key={n.id}>{n.name} · {n.type}{n.exec?.group ? ` · 任务组 ${n.exec.group}` : ''}</li>)}</ul>
      {incoming.doc.nodes.length > 30 && <p>其余 {incoming.doc.nodes.length - 30} 个节点也会一并导入。</p>}
    </Modal>}
  </div>
}
