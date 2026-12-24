import { useEffect, useRef, useState, type RefObject } from 'react'
import { api } from '../../api'
import type { CanvasDoc, Run } from '../../types'

export type TrackedRun = { snapshot: CanvasDoc; ids: string[]; all: boolean }
type Options = {
  pid: string
  recovering: RefObject<boolean>
  flushSave: () => Promise<unknown>
  onDraftError: (message: string) => void
  onStart: (id: string, record: TrackedRun) => void
  /** True once the editor has applied the final result and can save its acknowledgement. */
  onProgress: (run: Run, record: TrackedRun) => boolean
}

export function useCanvasRunJournal({ pid, recovering, flushSave, onDraftError, onStart, onProgress }: Options) {
  const [, setTick] = useState(0)
  const runKey = (id: string) => `ruojing.canvasRun:${pid}:${id}`
  const [tracked] = useState(() => {
    const records = new Map<string, TrackedRun>()
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (!key?.startsWith(`ruojing.canvasRun:${pid}:`)) continue
      try {
        const record = JSON.parse(localStorage.getItem(key) || '') as TrackedRun
        if (record.snapshot?.version === 1 && Array.isArray(record.ids)) records.set(key.split(':').at(-1)!, record)
      } catch { /* Preserve unreadable recovery records. */ }
    }
    return records
  })
  const reconciling = useRef(new Set<string>())
  const finalizing = useRef(new Set<string>())
  const editorLive = useRef(true)
  function trackRun(id: string, record: TrackedRun) {
    tracked.set(id, record)
    onStart(id, record)
    try { localStorage.setItem(runKey(id), JSON.stringify(record)) }
    catch { onDraftError('运行恢复记录保存失败，请保持页面打开直到执行结束') }
    // Let the submit handler finish its notice before reconciling a very fast run.
    window.setTimeout(() => { if (editorLive.current) void reconcileRef.current(id) }, 0)
  }

  async function finishAcknowledgement(id: string) {
    try {
      await flushSave()
      localStorage.removeItem(runKey(id))
      finalizing.current.delete(id); tracked.delete(id)
      setTick(t => t + 1)
    } catch { /* Keep the journal and prevent another run until the acknowledgement is saved. */ }
  }
  async function reconcileRun(id: string) {
    if (recovering.current || !tracked.has(id) || reconciling.current.has(id)) return
    if (finalizing.current.has(id)) { await finishAcknowledgement(id); return }
    reconciling.current.add(id)
    try {
      const run = await api.run(id)
      const record = tracked.get(id)
      if (editorLive.current && !recovering.current && record && onProgress(run, record)) {
        // Retain the immutable snapshot until its acknowledgement has reached the server.
        finalizing.current.add(id)
        await finishAcknowledgement(id)
      }
    } catch { /* Network recovery and polling retry without acknowledging changes. */ }
    finally { reconciling.current.delete(id) }
  }
  const reconcileRef = useRef(reconcileRun)
  reconcileRef.current = reconcileRun
  useEffect(() => {
    editorLive.current = true
    const refresh = () => { for (const id of tracked.keys()) void reconcileRef.current(id) }
    refresh()
    const timer = window.setInterval(refresh, 3000)
    window.addEventListener('online', refresh)
    return () => { editorLive.current = false; window.clearInterval(timer); window.removeEventListener('online', refresh) }
  }, [tracked])

  return { tracked, trackRun, reconcileRun }
}
