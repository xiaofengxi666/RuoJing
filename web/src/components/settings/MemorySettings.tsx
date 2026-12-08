import { useConfirm } from '../shared/ConfirmDialog'
import { useEffect, useRef, useState } from 'react'
import { Brain, Check, Download, Pencil, Plus, Search, Sparkles, Trash2, Upload, X } from 'lucide-react'
import { errMsg } from '../../api'
import type { MemoryItem, Settings } from '../../types'
import { Failure, Field, Group, Toggle, useUnsaved } from './controls'
import './skills-memory.css'

const MAX_MEMORIES = 50
const MAX_LENGTH = 500
const normalize = (text: string) => text.trim().replace(/\s+/g, ' ').toLocaleLowerCase()
const suggestions = [
  { title: '界面与语言', text: '默认使用简体中文界面，按钮与提示文案简短清楚，交付时附上操作说明。' },
  { title: '视觉风格', text: '偏好清晰、简洁的视觉风格，保持角色、场景和界面的配色与比例一致。' },
  { title: '交互习惯', text: '游戏优先支持键盘操作；移动端提供触控操作，并保留暂停与重新开始入口。' },
  { title: '交付偏好', text: '先完成可以实际游玩的最小版本；交付时说明已验证的功能、操作方式与待解决问题。' },
]
type ImportedMemory = Pick<MemoryItem, 'text' | 'enabled'>

function readMemories(content: string, filename: string): ImportedMemory[] {
  const source = content.replace(/^\uFEFF/, '')
  if (/\.txt$/i.test(filename)) {
    const lines = source.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
    if (!lines.length) throw new Error('文件中没有记忆内容，请按每行一条填写。')
    return lines.map((text, index) => {
      if (text.length > MAX_LENGTH) throw new Error(`第 ${index + 1} 条记忆超过 ${MAX_LENGTH} 字，请精简后导入。`)
      return { text, enabled: true }
    })
  }
  let data: unknown
  try { data = JSON.parse(source) } catch { throw new Error('JSON 文件格式有误，请检查后重新导入。') }
  const items: unknown = Array.isArray(data) ? data : data && typeof data === 'object' && 'items' in data ? data.items : null
  if (!Array.isArray(items) || !items.length) throw new Error('JSON 需要包含非空数组，或带有 items 数组的对象。')
  return items.map((item: unknown, index) => {
    const text = typeof item === 'string' ? item : item && typeof item === 'object' && 'text' in item ? item.text : null
    const enabled = item && typeof item === 'object' && 'enabled' in item ? item.enabled : true
    if (typeof text !== 'string' || !text.trim()) throw new Error(`第 ${index + 1} 条记忆缺少有效的 text 内容。`)
    if (text.trim().length > MAX_LENGTH) throw new Error(`第 ${index + 1} 条记忆超过 ${MAX_LENGTH} 字，请精简后导入。`)
    if (typeof enabled !== 'boolean') throw new Error(`第 ${index + 1} 条记忆的 enabled 必须为 true 或 false。`)
    return { text: text.trim(), enabled }
  })
}

type Props = { value: Settings['memory']; onChange: (v: Settings['memory']) => void; onDraftChange?: (dirty: boolean) => void }

export default function MemorySettings({ value, onChange, onDraftChange }: Props) {
  const confirm = useConfirm()
  const [draft, setDraft] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [editing, setEditing] = useState<{ id: string; initial: string; text: string } | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [importing, setImporting] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const draftInput = useRef<HTMLTextAreaElement>(null)
  const current = useRef(value)
  current.current = value
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const editDirty = !!editing && editing.text !== editing.initial
  const draftDirty = !!draft.trim() || editDirty
  useUnsaved(draftDirty, true)
  useEffect(() => { onDraftChange?.(draftDirty) }, [draftDirty, onDraftChange])
  useEffect(() => () => { onDraftChange?.(false) }, [onDraftChange])
  const duplicate = (text: string, id?: string) => value.items.some(item => item.id !== id && normalize(item.text) === normalize(text))
  const update = (id: string, patch: { text?: string; enabled?: boolean }) => onChange({ ...value, items: value.items.map(m => m.id === id ? { ...m, ...patch } : m) })
  const add = () => {
    if (!draft.trim() || draft.trim().length > MAX_LENGTH || duplicate(draft) || value.items.length >= MAX_MEMORIES) return
    onChange({ ...value, items: [...value.items, { id: crypto.randomUUID(), text: draft.trim(), enabled: true }] })
    setDraft(''); setNotice('记忆已添加到列表，保存设置后生效。'); setError(''); setQuery(''); setFilter('all')
  }
  const finishEdit = () => {
    if (!editing || !editing.text.trim() || editing.text.trim().length > MAX_LENGTH || duplicate(editing.text, editing.id)) return
    update(editing.id, { text: editing.text.trim() }); setEditing(null); setNotice('记忆已更新，保存设置后生效。'); setError('')
  }
  const cancelEdit = async () => {
    if (editDirty && !await confirm('这条记忆的编辑尚未完成，确定放弃吗？')) return false
    setEditing(null); return true
  }
  const startEdit = async (item: MemoryItem) => {
    if (editing && !await cancelEdit()) return
    setEditing({ id: item.id, initial: item.text, text: item.text }); setError(''); setNotice('')
  }
  const chooseSuggestion = async (text: string) => {
    if (draft.trim() && draft !== text && !await confirm('用所选偏好替换当前未添加的内容吗？')) return
    setDraft(text); setNotice('模板已填入输入框，可修改后添加。'); setError(''); draftInput.current?.focus()
  }
  const remove = (item: MemoryItem) => {
    onChange({ ...value, items: value.items.filter(m => m.id !== item.id) }); setNotice('记忆已从列表移除，保存设置后生效。'); setError('')
  }
  const importFile = async (input: File) => {
    setImporting(true); setError(''); setNotice('')
    try {
      if (!/\.(json|txt)$/i.test(input.name) || input.size > 256000) throw new Error('请选择不超过 256 KB 的 JSON 或 TXT 文件。')
      const imported = readMemories(await input.text(), input.name)
      if (!alive.current) return
      const latest = current.current
      const seen = new Set(latest.items.map(item => normalize(item.text)))
      const additions: MemoryItem[] = []
      let skipped = 0
      for (const item of imported) {
        const key = normalize(item.text)
        if (seen.has(key)) { skipped++; continue }
        seen.add(key); additions.push({ ...item, id: crypto.randomUUID() })
      }
      if (latest.items.length + additions.length > MAX_MEMORIES) throw new Error(`去重后有 ${additions.length} 条新记忆，但只剩 ${MAX_MEMORIES - latest.items.length} 个空位。本次未导入，请减少内容或删除不用的记忆。`)
      if (additions.length) onChange({ ...latest, items: [...latest.items, ...additions] })
      setNotice(additions.length ? `已导入 ${additions.length} 条记忆${skipped ? `，跳过 ${skipped} 条重复内容` : ''}。保存设置后生效。` : `文件中的 ${skipped} 条记忆均已存在，未重复添加。`)
      setQuery(''); setFilter('all')
    } catch (e) { if (alive.current) setError(errMsg(e)) } finally { if (alive.current) setImporting(false) }
  }
  const exportMemories = () => {
    const blob = new Blob([JSON.stringify({ format: 'ruojing-memory', version: 1, items: value.items }, null, 2) + '\n'], { type: 'application/json;charset=utf-8' })
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'ruojing-memories.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
    setNotice('已导出当前列表，包含尚未保存的列表修改。输入框中的草稿需添加后再导出。')
  }
  const enabledCount = value.items.filter(item => item.enabled).length
  // Keep the active edit visible when the user narrows the list, preserving its draft.
  const visible = value.items.filter(item => item.id === editing?.id || (item.text.toLowerCase().includes(query.trim().toLowerCase()) && (filter === 'all' || (filter === 'enabled' ? item.enabled : !item.enabled))))
  return <>
    <Group title="让若境记住你的创作习惯" description="记录不想反复交代的偏好。保存后，新任务会参考这些记忆；本次需求始终优先。">
      <Toggle label="在新任务中使用长期记忆" hint={`${enabledCount} 条记忆已启用 · 最多 ${MAX_MEMORIES} 条`} checked={value.enabled} onChange={enabled => onChange({ ...value, enabled })}/>
      {!value.enabled && <p className="memory-pause-note"><Brain size={15}/>长期记忆已暂停。已有内容会保留，开启并保存后恢复使用。</p>}
      <div className="memory-summary"><span><strong>{value.items.length}</strong> 已记录</span><span><strong>{enabledCount}</strong> 已启用</span><span><strong>{MAX_MEMORIES - value.items.length}</strong> 可添加</span></div>
    </Group>
    <Group title="我的记忆" aside={<span className="pref-tag">{value.items.length} / {MAX_MEMORIES}</span>}>
      <div className="library-toolbar"><label className="pref-search"><Search size={16}/><input aria-label="搜索记忆" value={query} onChange={e => setQuery(e.target.value)} placeholder="搜索已记录的偏好…"/></label><button className="btn" disabled={importing} onClick={() => file.current?.click()}><Upload size={15}/>{importing ? '导入中…' : '导入'}</button><button className="btn" disabled={!value.items.length || importing} onClick={exportMemories}><Download size={15}/>导出</button><input ref={file} type="file" accept=".json,.txt" hidden onChange={e => { const input = e.target.files?.[0]; if (input) void importFile(input); e.target.value = '' }}/></div>
      <p className="pref-hint">JSON 支持记忆数组或带 items 的对象，TXT 每行一条。导入会自动去重，单条最多 500 字。</p>
      <div className="library-filters memory-filters">{[['all', '全部', value.items.length], ['enabled', '已启用', enabledCount], ['disabled', '已停用', value.items.length - enabledCount]].map(([id, label, count]) => <button key={id} className={filter === id ? 'active' : ''} aria-pressed={filter === id} onClick={() => setFilter(String(id))}>{label}<span>{count}</span></button>)}</div>
      {error && <Failure error={error}/>} {notice && <p className="pref-notice" role="status">{notice}</p>}
      <div className={!value.enabled ? 'memory-paused' : ''}>{visible.map(item => <div className={'pref-memory' + (!item.enabled ? ' is-off' : '')} key={item.id}>
        <Brain size={18}/>{editing?.id === item.id ? <div className="memory-edit-form"><textarea aria-label="编辑记忆内容" maxLength={MAX_LENGTH} rows={3} value={editing.text} onChange={e => setEditing({ ...editing, text: e.target.value })} onKeyDown={e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); finishEdit() } else if (e.key === 'Escape') { e.preventDefault(); cancelEdit() } }}/><div className="memory-edit-meta"><small>{editing.text.length} / {MAX_LENGTH}{editing.text.trim() && duplicate(editing.text, item.id) ? ' · 已有相同的记忆' : ''}</small><div className="pref-actions"><button className="btn small" onClick={cancelEdit}><X size={14}/>取消</button><button className="btn small" disabled={!editing.text.trim() || duplicate(editing.text, item.id)} onClick={finishEdit}><Check size={14}/>完成编辑</button></div></div></div> : <>
          <p>{item.text}</p><div className="memory-actions"><Toggle label={`使用记忆：${item.text}`} checked={item.enabled} onChange={enabled => update(item.id, { enabled })}/><button className="icon-button" aria-label={`编辑记忆：${item.text}`} onClick={() => startEdit(item)}><Pencil size={15}/></button><button className="icon-button" aria-label={`删除记忆：${item.text}`} onClick={() => remove(item)}><Trash2 size={15}/></button></div>
        </>}
      </div>)}</div>
      {!visible.length && <div className="pref-empty"><Brain size={28}/><strong>{value.items.length ? '没有匹配的记忆' : '从一条偏好开始'}</strong><p>{value.items.length ? '调整搜索或启用状态，查看其他记忆。' : '记下喜欢的风格、交互方式或交付习惯，让下次协作更顺手。'}</p>{(query || filter !== 'all') && <button className="btn small" onClick={() => { setQuery(''); setFilter('all') }}>清除筛选</button>}</div>}
      <div className="memory-composer"><div className="memory-template-label"><Sparkles size={14}/><span>选一条偏好作为起点</span><small>选择后可自由修改</small></div><div className="memory-template-options">{suggestions.map(suggestion => <button key={suggestion.title} disabled={value.items.length >= MAX_MEMORIES} onClick={() => chooseSuggestion(suggestion.text)}>{suggestion.title}<Plus size={12}/></button>)}</div><Field label="添加一条长期偏好" hint={`${draft.length} / ${MAX_LENGTH} · Ctrl + Enter 添加，保存设置后生效`}><textarea ref={draftInput} rows={3} aria-label="新增记忆" maxLength={MAX_LENGTH} disabled={value.items.length >= MAX_MEMORIES} placeholder={value.items.length >= MAX_MEMORIES ? '已达到 50 条上限，删除不用的记忆后再添加。' : '例如：默认使用中文界面，交付时附上操作说明。'} value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); add() } }}/></Field>
        {draft.trim() && duplicate(draft) && <p className="pref-hint">已有相同的记忆，请修改内容后添加。</p>}
        <div className="pref-actions">{draft && <button className="btn" onClick={async () => { if (!draft.trim() || await confirm('清空尚未添加的记忆草稿吗？')) setDraft('') }}>清空草稿</button>}<button className="btn" disabled={!draft.trim() || duplicate(draft) || value.items.length >= MAX_MEMORIES} onClick={add}><Plus size={15}/>添加记忆</button></div>
      </div>
    </Group>
  </>
}
