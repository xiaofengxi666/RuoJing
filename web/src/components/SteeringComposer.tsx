import { useRef, useState } from 'react'
import { ArrowUp, Check, LoaderCircle, PenLine, Undo2, X } from 'lucide-react'
import { api, errMsg } from '../api'
import type { Run, SteeringInput } from '../types'

export function SteeringHistory({ run, active, onChanged }: { run: Run; active: boolean; onChanged: () => void }) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editText, setEditText] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState('')

  const items = run.steering ?? []
  if (!items.length) return null

  const canModify = (item: SteeringInput) => active && item.status === 'queued' && !item.received

  const startEdit = (item: SteeringInput) => {
    setEditingId(item.id)
    setEditText(item.text)
    setError('')
  }

  const saveEdit = async (sid: string) => {
    const val = editText.trim()
    if (!val || busyId) return
    setBusyId(sid); setError('')
    try {
      await api.updateSteering(run.id, sid, val)
      setEditingId(null)
      onChanged()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusyId(null)
    }
  }

  const withdraw = async (sid: string) => {
    if (busyId) return
    setBusyId(sid); setError('')
    try {
      await api.withdrawSteering(run.id, sid)
      if (editingId === sid) setEditingId(null)
      onChanged()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="run-block steering-history">
      <span className="section-eyebrow">运行中补充</span>
      {error && <p role="alert" className="job-error">{error}</p>}
      {items.map(item => {
        const editable = canModify(item)
        const isEditing = editingId === item.id
        const statusLabel = item.status === 'withdrawn'
          ? '已撤回'
          : item.status === 'queued'
            ? (item.received ? '专家已读取，处理中' : '已接收，等待安排')
            : '已安排后续任务'
        return (
          <div key={item.id} className={item.status === 'withdrawn' ? 'faint' : undefined}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <small>#{item.seq} · {statusLabel}</small>
              {editable && !isEditing && (
                <span style={{ display: 'inline-flex', gap: 4, marginLeft: 'auto' }}>
                  <button type="button" className="icon-button tiny" title="编辑补充要求" aria-label="编辑补充要求"
                    disabled={!!busyId} onClick={() => startEdit(item)}>
                    <PenLine size={12} />
                  </button>
                  <button type="button" className="icon-button tiny" title="撤回补充要求" aria-label="撤回补充要求"
                    disabled={!!busyId} onClick={() => void withdraw(item.id)}>
                    <Undo2 size={12} />
                  </button>
                </span>
              )}
            </div>
            {isEditing ? (
              <div style={{ display: 'flex', gap: 6, marginTop: 4, alignItems: 'center' }}>
                <input
                  type="text"
                  value={editText}
                  maxLength={4000}
                  disabled={busyId === item.id}
                  onChange={e => setEditText(e.target.value)}
                  style={{ flex: 1, minWidth: 0 }}
                />
                <button type="button" className="icon-button tiny" title="保存修改" aria-label="保存修改"
                  disabled={busyId === item.id || !editText.trim()} onClick={() => void saveEdit(item.id)}>
                  <Check size={13} />
                </button>
                <button type="button" className="icon-button tiny" title="取消编辑" aria-label="取消编辑"
                  disabled={busyId === item.id} onClick={() => setEditingId(null)}>
                  <X size={13} />
                </button>
              </div>
            ) : (
              <p style={item.status === 'withdrawn' ? { textDecoration: 'line-through' } : undefined}>{item.text}</p>
            )}
          </div>
        )
      })}
    </div>
  )
}

export default function SteeringComposer({ run, onSent, initialText = '' }: { run: Run; onSent: () => void; initialText?: string }) {
  const [text, setText] = useState(initialText)
  const [sending, setSending] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const pending = useRef<{ text: string; id: string } | null>(null)
  const inFlight = useRef(false)
  const send = async () => {
    const value = text.trim()
    if (!value || inFlight.current) return
    if (pending.current?.text !== value) pending.current = { text: value, id: crypto.randomUUID() }
    inFlight.current = true
    setSending(true); setError(''); setMessage('')
    try {
      await api.steerRun(run.id, value, pending.current.id)
      pending.current = null
      setText(''); setMessage('补充要求已保存，专家将结合现有工作继续处理。')
      onSent()
    } catch (e) { setError(errMsg(e)) }
    finally { inFlight.current = false; setSending(false) }
  }
  return <form className="composer revise-composer steering-composer" onSubmit={e => { e.preventDefault(); void send() }}>
    <label htmlFor={`steering-${run.id}`}><strong>补充本次要求</strong></label>
    <textarea id={`steering-${run.id}`} value={text} maxLength={4000} rows={2} disabled={sending}
      placeholder="例如：配色改为深蓝，保留现有玩法；请增加手机触屏操作。"
      onChange={e => setText(e.target.value)} onKeyDown={e => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) { e.preventDefault(); void send() }
      }}/>
    <div className="composer-bar"><span className="steering-hint">补充到当前运行；已开始的工具会先完成。</span>
      <span className="composer-spacer"/><small>{text.length} / 4000</small>
      <button className="send-button" aria-label="发送补充要求" disabled={sending || !text.trim()}>
        {sending ? <LoaderCircle className="spin" size={17}/> : <ArrowUp size={18}/>}
      </button>
    </div>
    {message && <p role="status" className="muted">{message}</p>}
    {error && <p role="alert" className="job-error">{error}</p>}
  </form>
}
