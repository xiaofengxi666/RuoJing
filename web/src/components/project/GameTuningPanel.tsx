import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { Save, Undo2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { GameTuning } from '../../types'
import './ball-speed.css'

type Pending = { request: string; value: number; timer: number }

export default function GameTuningPanel({ pid, tuning, frame, origin, disabled, onSaved, onDraft }: {
  pid: string
  tuning: GameTuning
  frame: RefObject<HTMLIFrameElement | null>
  origin: string
  disabled: boolean
  onSaved: (tuning: GameTuning) => void
  onDraft: (dirty: boolean) => void
}) {
  const [values, setValues] = useState<Record<string, number>>({})
  const applied = useRef<Record<string, number>>({})
  const requests = useRef(new Map<string, Pending>())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(0)
  const draft = tuning.parameters.filter(item => item.id in values && values[item.id] !== item.value)

  useEffect(() => { onDraft(draft.length > 0) }, [draft.length, onDraft])
  useEffect(() => () => onDraft(false), [onDraft])

  useEffect(() => {
    const outstanding = requests.current
    const result = (event: MessageEvent) => {
      const data = event.data
      if (event.source !== frame.current?.contentWindow || event.origin !== origin || data?.type !== 'ruojing.tuning.result') return
      const request = outstanding.get(data.id)
      if (!request || request.request !== data.request || request.value !== data.value) return
      clearTimeout(request.timer)
      outstanding.delete(data.id)
      setPending(outstanding.size)
      if (data.ok === true) {
        applied.current[data.id] = request.value
      } else {
        setValues(current => ({ ...current, [data.id]: applied.current[data.id] ?? tuning.parameters.find(p => p.id === data.id)!.value }))
        setError('游戏未接受参数，请确认工程已实现实时调参。')
      }
    }
    window.addEventListener('message', result)
    return () => {
      window.removeEventListener('message', result)
      for (const request of outstanding.values()) clearTimeout(request.timer)
      outstanding.clear()
    }
  }, [origin, frame, tuning.parameters])

  const preview = (id: string, value: number, original: number) => {
    const target = frame.current?.contentWindow
    if (!target || !origin || disabled) return
    setError('')
    setValues(current => ({ ...current, [id]: value }))
    const request = crypto.randomUUID()
    const outstanding = requests.current
    clearTimeout(outstanding.get(id)?.timer)
    const timer = window.setTimeout(() => {
      outstanding.delete(id)
      setPending(outstanding.size)
      setValues(current => ({ ...current, [id]: applied.current[id] ?? original }))
      setError('游戏未确认调参，请重新加载试玩。')
    }, 1000)
    outstanding.set(id, { request, value, timer })
    setPending(outstanding.size)
    target.postMessage({ type: 'ruojing.tuning.preview', request, id, value }, origin)
  }

  const commit = async (undo = false) => {
    setBusy(true)
    setError('')
    try {
      onSaved(await (undo
        ? api.undoGameTuning(pid, tuning.current_revision)
        : api.saveGameTuning(pid, Object.fromEntries(draft.map(item => [item.id, values[item.id]])), tuning.current_revision)))
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <div className="ball-speed-panel game-tuning-panel" aria-label="玩法参数" aria-busy={busy || pending > 0}>
    <div className="game-tuning-fields">
      {tuning.parameters.map(item => <label key={item.id} className="game-tuning-field">
        <span>{item.name}</span>
        <input type="range" min={item.min} max={item.max} step={item.step} value={values[item.id] ?? item.value}
          disabled={disabled || busy} data-tuning-id={item.id}
          onChange={event => preview(item.id, event.target.valueAsNumber, item.value)} />
        <output>{values[item.id] ?? item.value}{item.unit && ' ' + item.unit}</output>
      </label>)}
    </div>
    <div className="ball-speed-actions">
      <button className="primary small" disabled={disabled || busy || pending > 0 || !draft.length} onClick={() => void commit()}><Save size={14} /> 保存参数</button>
      <button className="secondary small" disabled={disabled || busy || pending > 0 || !tuning.can_undo} onClick={() => void commit(true)}><Undo2 size={14} /> 撤销上次保存</button>
    </div>
    {error && <p role="alert">{error}</p>}
  </div>
}
