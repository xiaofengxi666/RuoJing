import { useEffect, useRef, useState, type RefObject } from 'react'
import { CheckCircle2, CircleHelp, RotateCcw, TriangleAlert } from 'lucide-react'
import type { GameTuningParameter, TuningGuide } from '../../types'
import { actionNames, checkTuning, unreachableReason, type TuningValues } from '../../tuning-guide'
import './ball-speed.css'

type Pending = { request: string; value: number; timer: number; retry?: number }
type Options = {
  parameters: GameTuningParameter[]
  guide?: TuningGuide | null
  frame: RefObject<HTMLIFrameElement | null>
  origin: string
  disabled: boolean
}

export function useTuningPreview({ parameters, guide, frame, origin, disabled }: Options) {
  const [values, setValues] = useState<TuningValues>(() => Object.fromEntries(parameters.map(p => [p.id, p.value])))
  const applied = useRef<TuningValues>({})
  const requests = useRef(new Map<string, Pending>())
  const [error, setError] = useState('')
  const [disconnected, setDisconnected] = useState(false)
  const [pending, setPending] = useState(0)
  const draft = parameters.filter(p => values[p.id] !== p.value)
  const check = checkTuning(parameters, guide, values)

  useEffect(() => {
    const outstanding = requests.current
    setPending(0)
    const result = (event: MessageEvent) => {
      const data = event.data
      if (event.source !== frame.current?.contentWindow || event.origin !== origin || data?.type !== 'ruojing.tuning.result') return
      const entry = outstanding.get(data.id)
      if (!entry || entry.request !== data.request || entry.value !== data.value) return
      // A reloaded starter may still be awaiting its assets. Retry only the latest edit.
      if (data.ok !== true && entry.retry != null) return
      clearTimeout(entry.timer)
      clearInterval(entry.retry)
      outstanding.delete(data.id)
      setPending(outstanding.size)
      if (data.ok === true) {
        applied.current[data.id] = entry.value
      } else {
        setValues(current => ({ ...current, [data.id]: applied.current[data.id] ?? parameters.find(p => p.id === data.id)!.value }))
        setError('游戏未接受参数，请确认工程已实现实时调参。')
      }
    }
    window.addEventListener('message', result)
    return () => {
      window.removeEventListener('message', result)
      for (const request of outstanding.values()) {
        clearTimeout(request.timer)
        clearInterval(request.retry)
      }
      outstanding.clear()
    }
  }, [origin, frame, parameters])

  function preview(next: TuningValues, reload = false) {
    const target = frame.current?.contentWindow
    if (!target || !origin || (disabled && !reload)) return
    setError('')
    if (reload) {
      applied.current = {}
      setDisconnected(false)
    }
    const outstanding = requests.current
    for (const item of parameters) {
      const id = item.id
      const value = next[id]
      // Reapply the full draft after a theme switch. Even the default preset must
      // acknowledge readiness before the creator can save a frozen preview.
      if (value === undefined || (!reload && value === values[id])) continue
      const request = crypto.randomUUID()
      clearTimeout(outstanding.get(id)?.timer)
      clearInterval(outstanding.get(id)?.retry)
      const send = () => target.postMessage({ type: 'ruojing.tuning.preview', request, id, value }, origin)
      const retry = reload ? window.setInterval(send, 100) : undefined
      const timer = window.setTimeout(() => {
        clearInterval(retry)
        outstanding.delete(id)
        setPending(outstanding.size)
        // A lost acknowledgement leaves the actual game value uncertain until reload.
        setDisconnected(true)
        if (!reload) setValues(current => ({ ...current, [id]: applied.current[id] ?? item.value }))
        setError('游戏未确认调参，请重新加载试玩。')
      }, reload ? 3000 : 1000)
      outstanding.set(id, { request, value, timer, retry })
      send()
    }
    setPending(outstanding.size)
    setValues(current => ({ ...current, ...next }))
  }

  return { parameters, guide, values, draft, preview, check, pending, disabled: disabled || disconnected, disconnected, error, setError }
}

export default function GameTuningControls({ controls }: { controls: ReturnType<typeof useTuningPreview> }) {
  const { parameters, guide, values, check, preview, disabled, error } = controls
  const defaults = guide?.presets.find(p => p.name === '标准')
  const status = check.status
  return <>
    {guide && <div className="tuning-presets" role="group" aria-label="难度预设">
      {guide.presets.map(p => <button key={p.name} type="button" disabled={disabled}
        aria-pressed={parameters.every(item => values[item.id] === p.values[item.id])}
        onClick={() => preview(p.values)}>{p.name}</button>)}
    </div>}
    <div className="game-tuning-fields">
      {parameters.map(item => <label key={item.id} className="game-tuning-field">
        <span>{item.name}</span>
        <input type="range" min={item.min} max={item.max} step={item.step} value={values[item.id]}
          disabled={disabled} data-tuning-id={item.id} aria-label={item.name} aria-valuetext={values[item.id] + item.unit}
          onChange={event => preview({ [item.id]: event.target.valueAsNumber })} />
        <output>{values[item.id]}{item.unit && ' ' + item.unit}</output>
      </label>)}
    </div>
    <div className="tuning-check" data-status={status}>
      <div role="status" aria-live="polite">
        {status === 'unknown' ? <><CircleHelp size={15} /><span>尚未验证 · 请从新局试玩，确认能否通关。</span></>
          : status === 'won' ? <><CheckCircle2 size={15} /><span><strong>有解</strong> · 固定当前参数，从新局可通关。</span></>
          : <><TriangleAlert size={15} /><span><strong>已证无解</strong> · {unreachableReason(values, check.fixes)}</span></>}
      </div>
      {check.weakWin && 'fan_limit' in values && <p className="tuning-weak-win">
        不开风机，连续开闸三次也能赢。想让布置风机更重要，可以降低屏障容量或增加来潮。
      </p>}
      {status === 'won' && <details>
        <summary>查看一条通关路线</summary>
        <p>{actionNames(check.actions)}</p>
        <p>路线来自规则计算。中途调参后请重新开局，实际体验以试玩为准。</p>
      </details>}
      {status === 'unreachable' && <div className="tuning-fixes">
        {check.fixes.map(({ parameter: p, value }) => <button key={p.id} type="button" disabled={disabled}
          data-fix={p.id} onClick={() => preview({ [p.id]: value })}>{p.name}调到 {value}{p.unit}</button>)}
        {defaults && <button type="button" disabled={disabled} onClick={() => preview(defaults.values)}><RotateCcw size={13} />恢复默认</button>}
      </div>}
    </div>
    {error && <p className="tuning-error" role="alert">{error}</p>}
  </>
}
