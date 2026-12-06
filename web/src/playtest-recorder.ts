import { useCallback, useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import type { RecordedPlayEvent } from './types'
import { MAX_RECORDED_EVENTS } from './playtest-recorder-utils'

export { MAX_RECORDED_EVENTS, buildTextExpectation, formatRecordedEvent, summarizeStateDiff } from './playtest-recorder-utils'

export function usePreviewRecorder(src: string, nonce: number, frame: RefObject<HTMLIFrameElement | null>) {
  const [recording, setRecording] = useState(false)
  const [events, setEvents] = useState<RecordedPlayEvent[]>([])
  const [initialState, setInitialState] = useState<Record<string, unknown> | null>(null)
  const [finalState, setFinalState] = useState<Record<string, unknown> | null>(null)
  const [viewport, setViewport] = useState<{ width?: number; height?: number }>({})
  const requestRef = useRef('')

  const reset = useCallback(() => {
    setRecording(false)
    setEvents([])
    setInitialState(null)
    setFinalState(null)
    setViewport({})
    requestRef.current = ''
  }, [])

  useEffect(() => { reset() }, [src, nonce, reset])

  useEffect(() => {
    if (!src) return
    const origin = new URL(src, window.location.href).origin
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== origin) return
      const data = event.data
      if (!data || typeof data !== 'object' || typeof data.type !== 'string') return
      if (data.type === 'ruojing.record.started' && data.request === requestRef.current) {
        setInitialState(data.state && typeof data.state === 'object' ? data.state : null)
        const w = typeof data.width === 'number' && data.width >= 320 && data.width <= 1920 ? Math.round(data.width) : undefined
        const h = typeof data.height === 'number' && data.height >= 320 && data.height <= 1200 ? Math.round(data.height) : undefined
        setViewport({ width: w, height: h })
        return
      }
      if (data.type === 'ruojing.record.event') {
        if (!['key', 'click', 'touch', 'wait'].includes(data.kind)) return
        const item: RecordedPlayEvent = {
          kind: data.kind,
          t: Number.isFinite(data.t) ? Math.max(0, Math.round(data.t)) : 0,
          code: typeof data.code === 'string' ? data.code.slice(0, 32) : '',
          duration_ms: Number.isFinite(data.duration_ms) ? Math.max(0, Math.min(5000, Math.round(data.duration_ms))) : 150,
          x: Number.isFinite(data.x) ? Math.max(0, Math.min(1920, Math.round(data.x))) : 0,
          y: Number.isFinite(data.y) ? Math.max(0, Math.min(1200, Math.round(data.y))) : 0,
          selector: typeof data.selector === 'string' ? data.selector.slice(0, 200) : '',
          state: data.state && typeof data.state === 'object' ? data.state : null,
        }
        setEvents(list => (list.length >= MAX_RECORDED_EVENTS ? list : [...list, item]))
        if (item.state) setFinalState(item.state)
        return
      }
      if (data.type === 'ruojing.record.stopped' && data.request === requestRef.current) {
        setRecording(false)
        if (data.state && typeof data.state === 'object') setFinalState(data.state)
      }
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [src, frame])

  const start = useCallback(() => {
    const win = frame.current?.contentWindow
    if (!win || !src) return
    const origin = new URL(src, window.location.href).origin
    const req = `rec_${Date.now().toString(36)}`
    requestRef.current = req
    setEvents([])
    setInitialState(null)
    setFinalState(null)
    setRecording(true)
    win.postMessage({ type: 'ruojing.record.start', request: req }, origin)
    frame.current?.focus?.()
  }, [src, frame])

  const stop = useCallback(() => {
    const win = frame.current?.contentWindow
    setRecording(false)
    if (!win || !src) return
    const origin = new URL(src, window.location.href).origin
    win.postMessage({ type: 'ruojing.record.stop', request: requestRef.current || 'rec_stop' }, origin)
  }, [src, frame])

  return { recording, events, initialState, finalState, viewport, start, stop, clear: reset }
}
