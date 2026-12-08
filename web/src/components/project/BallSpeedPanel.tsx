import { useEffect, useId, useState } from 'react'
import { api, errMsg } from '../../api'
import type { ExampleTuning, ExampleTuningPreview } from '../../types'
import './ball-speed.css'

export default function BallSpeedPanel({ pid, active, revision, preview, onPreview, onSaved }: {
  pid: string
  active: boolean
  revision: string
  preview: ExampleTuningPreview | null
  onPreview: (preview: ExampleTuningPreview | null) => void
  onSaved: (tuning: ExampleTuning) => void
}) {
  const inputId = useId()
  const [tuning, setTuning] = useState<ExampleTuning | null>(null)
  const [input, setInput] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')

  useEffect(() => {
    let live = true
    setError('')
    setTuning(null)
    void api.exampleTuning(pid).then(result => {
      if (live) { setTuning(result); setInput(String(result.speed)) }
    }).catch(cause => { if (live) setError(errMsg(cause)) })
    return () => { live = false }
  }, [pid, attempt])

  const speed = Number(input)
  const valid = !!tuning && input !== '' && Number.isInteger(speed) && speed >= tuning.min && speed <= tuning.max
  const stale = !!tuning && !!revision && revision !== tuning.current_revision
  const disabled = active || busy || stale
  const changed = valid && speed !== tuning?.speed

  const apply = async (action: 'preview' | 'save' | 'undo') => {
    if (!tuning || disabled || (action === 'undo' ? tuning.undo_speed === null : !changed)) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      if (action === 'preview') {
        onPreview(await api.previewBallSpeed(pid, speed, tuning.current_revision))
      } else {
        const result = await (action === 'save'
          ? api.saveBallSpeed(pid, speed, tuning.current_revision) : api.undoBallSpeed(pid, tuning.current_revision))
        setTuning(result)
        setInput(String(result.speed))
        onSaved(result)
        setStatus(action === 'undo' ? '已撤销球速改动' : '已保存球速')
      }
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <div className="ball-speed-panel" aria-label="玩法参数" aria-busy={busy || !tuning && !error}>
    {tuning && <>
      <div className="ball-speed-field">
        <label htmlFor={inputId}>首关初始球速</label>
        <input id={inputId} type="number" inputMode="numeric" min={tuning.min} max={tuning.max} step={1} value={input}
          disabled={active || busy} aria-invalid={!valid} aria-describedby={inputId + '-range'}
          onChange={event => { setInput(event.target.value); setStatus('') }} />
        <span id={inputId + '-range'}>{tuning.min}–{tuning.max} px/s</span>
      </div>
      <div className="ball-speed-actions">
        <button className="secondary small" disabled={disabled || !changed} onClick={() => void apply('preview')}>预览改动</button>
        <button className="primary small" disabled={disabled || !changed} onClick={() => void apply('save')}>保存球速</button>
        <button className="secondary small" disabled={disabled || tuning.undo_speed === null} onClick={() => void apply('undo')}>撤销球速改动</button>
        {preview && <button className="text-button" disabled={busy} onClick={() => onPreview(null)}>返回已保存版本</button>}
      </div>
    </>}
    {!tuning && !error && <p role="status">正在读取玩法参数…</p>}
    {preview && <p role="status">正在试玩未保存的 {preview.speed} px/s</p>}
    {tuning && !valid && <p role="alert">请输入 {tuning.min} 到 {tuning.max} 之间的整数。</p>}
    {status && <p role="status">{status}</p>}
    {stale && <p role="status">工程有新版本，请读取当前球速。</p>}
    {error && <p role="alert">{error}</p>}
    {(error || stale) && <button type="button" className="text-button" disabled={busy} onClick={() => {
      onPreview(null)
      setAttempt(value => value + 1)
    }}>重新读取球速</button>}
  </div>
}
