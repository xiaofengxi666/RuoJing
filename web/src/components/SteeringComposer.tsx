import { useRef, useState } from 'react'
import { ArrowUp, LoaderCircle } from 'lucide-react'
import { api, errMsg } from '../api'
import type { Run } from '../types'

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
