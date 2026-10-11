import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { EventSocket } from './api'
import type { RuoEvent } from './types'

export type Subscribe = (fn: (ev: RuoEvent) => void) => () => void

/** One WebSocket per selected project, fanned out to any number of subscribers. */
export function useProjectEvents(projectId: string | null): { subscribe: Subscribe; connected: boolean } {
  const listeners = useRef(new Set<(ev: RuoEvent) => void>())
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!projectId) return
    const sock = new EventSocket(
      projectId,
      (ev) => listeners.current.forEach((fn) => fn(ev)),
      (ready) => {
        setConnected(ready)
        // A socket reconnects without replaying missed frames. Reload authoritative snapshots.
        if (ready) listeners.current.forEach((fn) => fn({
          seq: -1, ts: new Date().toISOString(), project_id: projectId,
          run_id: null, task_id: null, agent: null, type: 'connection.restored', data: {},
        }))
      },
    )
    return () => {
      sock.close()
      setConnected(false)
    }
  }, [projectId])

  const subscribe = useMemo<Subscribe>(
    () => (fn) => {
      listeners.current.add(fn)
      return () => listeners.current.delete(fn)
    },
    [],
  )
  return { subscribe, connected }
}

/** Subscribe to events with an always-fresh handler (no need to memoize it). */
export function useEvents(subscribe: Subscribe, handler: (ev: RuoEvent) => void) {
  const ref = useRef(handler)
  useLayoutEffect(() => {
    ref.current = handler
  })
  useEffect(() => subscribe((ev) => ref.current(ev)), [subscribe])
}
