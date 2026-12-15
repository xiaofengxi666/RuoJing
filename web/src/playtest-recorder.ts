import { useCallback, useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import type { RecordedPlayEvent } from './types'
import type { ClockMark } from './timeline'
import { MAX_RECORDED_EVENTS, MAX_TIMELINE_EVENTS, MAX_TIMELINE_MS, timelineEvent, type TimelineInput } from './playtest-recorder-utils'

export { MAX_RECORDED_EVENTS, MAX_TIMELINE_EVENTS, MAX_TIMELINE_MS, buildTextExpectation, formatRecordedEvent, summarizeStateDiff } from './playtest-recorder-utils'

export function usePreviewRecorder(src: string, nonce: number, frame: RefObject<HTMLIFrameElement | null>) {
  const [recording, setRecording] = useState(false)
  const [finishing, setFinishing] = useState(false)
  const stopTimer = useRef<number | undefined>(undefined)
  const [sampleId, setSampleId] = useState('')
  const [elapsed, setElapsed] = useState(0)
  const [clock, setClock] = useState<ClockMark[]>([])
  const [fromStart, setFromStart] = useState(false)
  const marks = useRef<ClockMark[]>([])
  const [precise, setPrecise] = useState<TimelineInput[]>([])
  const [clipped, setClipped] = useState(false)
  const [events, setEvents] = useState<RecordedPlayEvent[]>([])
  const [initialState, setInitialState] = useState<Record<string, unknown> | null>(null)
  const [finalState, setFinalState] = useState<Record<string, unknown> | null>(null)
  const [viewport, setViewport] = useState<{ width?: number; height?: number }>({})
  const requestRef = useRef('')

  const reset = useCallback(() => {
    window.clearTimeout(stopTimer.current)
    stopTimer.current = undefined
    setFinishing(false)
    setElapsed(0)
    marks.current = []
    setClock([])
    setFromStart(false)
    setPrecise([])
    setClipped(false)
    setSampleId('')
    setRecording(false)
    setEvents([])
    setInitialState(null)
    setFinalState(null)
    setViewport({})
    requestRef.current = ''
  }, [])

  useEffect(() => {
    reset()
    return () => window.clearTimeout(stopTimer.current)
  }, [src, nonce, reset])

  useEffect(() => {
    if (!src) return
    const origin = new URL(src, window.location.href).origin
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== origin) return
      const data = event.data
      if (!data || typeof data !== 'object' || !requestRef.current || data.request !== requestRef.current) return
      if (data.type === 'ruojing.record.started' || (data.type === 'ruojing.record.event' && 'width' in data && 'height' in data)) {
        const w = typeof data.width === 'number' && data.width >= 320 && data.width <= 1920 ? Math.round(data.width) : undefined
        const h = typeof data.height === 'number' && data.height >= 320 && data.height <= 1200 ? Math.round(data.height) : undefined
        setViewport({ width: w, height: h })
      }
      if (data.type === 'ruojing.record.started') {
        setInitialState(data.state && typeof data.state === 'object' ? data.state : null)
        return
      }
      if (data.type === 'ruojing.record.clock') {
        if (data.at === 0) setFromStart(true)
        else if (Number.isSafeInteger(data.at) && data.at > (marks.current.at(-1)?.at ?? 0)
          && data.at <= MAX_TIMELINE_MS && marks.current.length < 181) {
          setElapsed(data.at)
          if (data.state && typeof data.state === 'object') marks.current.push({ at: data.at, state: data.state })
        }
        return
      }
      if (data.type === 'ruojing.record.limit') {
        setClipped(true)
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
        setPrecise(list => list.length >= MAX_TIMELINE_EVENTS ? list : [...list, timelineEvent(item, data.raw_ms, data.order)].sort((a, b) =>
          a.t - b.t || (a.order?.[0] ?? 0) - (b.order?.[0] ?? 0)))
        if (item.state) setFinalState(item.state)
        return
      }
      if (data.type === 'ruojing.record.stopped') {
        window.clearTimeout(stopTimer.current)
        stopTimer.current = undefined
        setFinishing(false)
        setClipped(data.clipped === true)
        if (data.native === true && !data.clipped) setSampleId(crypto.randomUUID())
        if (Number.isSafeInteger(data.elapsed) && data.elapsed >= 0) setElapsed(data.elapsed)
        setClock(marks.current)
        requestRef.current = ''
        setRecording(false)
        if (data.state && typeof data.state === 'object') setFinalState(data.state)
      }
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [src, frame])

  const start = useCallback(() => {
    const win = frame.current?.contentWindow
    if (!win || !src || stopTimer.current !== undefined) return
    const origin = new URL(src, window.location.href).origin
    const req = `rec_${Date.now().toString(36)}`
    requestRef.current = req
    setElapsed(0)
    marks.current = []
    setClock([])
    setFromStart(false)
    setPrecise([])
    setClipped(false)
    setSampleId('')
    setEvents([])
    setInitialState(null)
    setFinalState(null)
    setRecording(true)
    win.postMessage({ type: 'ruojing.record.start', request: req }, origin)
  }, [src, frame])

  // Only focus after React has removed the loading frame's inert attribute.
  useEffect(() => {
    if (recording) frame.current?.focus()
  }, [recording, frame])

  const stop = useCallback(() => {
    const win = frame.current?.contentWindow
    const request = requestRef.current
    if (!request || stopTimer.current !== undefined) return
    // Wait for the final releases, marks and consent eligibility before
    // mounting the dialog. A disconnected preview cannot confirm them.
    const incomplete = () => {
      if (requestRef.current !== request) return
      stopTimer.current = undefined
      requestRef.current = ''
      setClock(marks.current)
      setClipped(true)
      setFinishing(false)
      setRecording(false)
    }
    if (!win || !src) return incomplete()
    setFinishing(true)
    stopTimer.current = window.setTimeout(incomplete, 4000)
    const origin = new URL(src, window.location.href).origin
    win.postMessage({ type: 'ruojing.record.stop', request }, origin)
  }, [src, frame])

  const clear = useCallback(() => {
    if (requestRef.current) stop()
    reset()
  }, [stop, reset])

  return { recording, finishing, sampleId, clock, fromStart, events, precise, clipped, elapsed, initialState, finalState, viewport, start, stop, clear }
}
