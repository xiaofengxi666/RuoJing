import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useConfirm } from './components/shared/ConfirmDialog'
import { legacyWorkspaceRoute, readWorkspaceRoute, workspaceHref, type View } from './workspace-routes'

type Guard = (current: View, next: View) => boolean
export const WorkspaceGuards = createContext<((guard: Guard) => () => void) | null>(null)

export function useUnsavedWorkspace(dirty: boolean, guardCategories = false) {
  const register = useContext(WorkspaceGuards)
  useLayoutEffect(() => {
    if (!dirty) return
    return register?.((current, next) => guardCategories || current.kind !== 'settings' || next.kind !== 'settings')
  }, [register, dirty, guardCategories])
  useEffect(() => {
    if (!dirty) return
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [dirty])
}

type Entry = { view: View; index: number; href: string }
type Destination = View | ((current: View) => View)
const entry = (view: View, index: number): Entry => ({ view, index, href: workspaceHref(view) })
const historyIndex = (state: unknown) => (state as { workspaceIndex?: number } | null)?.workspaceIndex

export function useWorkspaceRouter() {
  const confirm = useConfirm()
  const [current, setCurrent] = useState(() => entry(
    location.hash ? readWorkspaceRoute(location.hash) : legacyWorkspaceRoute(localStorage),
    historyIndex(history.state) ?? 0,
  ))
  const active = useRef(current)
  const guards = useRef(new Set<Guard>())
  const pendingPop = useRef<Entry | null>(null)
  const restoring = useRef<number | null>(null)
  const register = useCallback((guard: Guard) => {
    guards.current.add(guard)
    return () => { guards.current.delete(guard) }
  }, [])
  const blocked = useCallback((previous: Entry, next: Entry) => previous.href !== next.href
    && [...guards.current].some(guard => guard(previous.view, next.view)), [])
  const commit = useCallback((next: Entry, replace: boolean) => {
    if (replace) history.replaceState({ workspaceIndex: next.index }, '', next.href)
    else history.pushState({ workspaceIndex: next.index }, '', next.href)
    active.current = next
    setCurrent(next)
  }, [])
  const navigate = useCallback((destination: Destination, replace = false) => {
    if (pendingPop.current || restoring.current !== null) return
    const previous = active.current
    const view = typeof destination === 'function' ? destination(previous.view) : destination
    if (view === previous.view) return
    const next = entry(view, previous.index + 1)
    const replaceEntry = replace || next.href === previous.href
    const accept = () => commit(replaceEntry ? { ...next, index: previous.index } : next, replaceEntry)
    if (blocked(previous, next)) {
      void confirm('有尚未保存的修改，确定离开吗？').then(accepted => {
        if (accepted && active.current === previous && !pendingPop.current && restoring.current === null) accept()
      })
    } else accept()
  }, [blocked, commit, confirm])

  useLayoutEffect(() => {
    history.replaceState({ workspaceIndex: active.current.index }, '', active.current.href)
    const onPop = (event: PopStateEvent) => {
      const previous = active.current
      const next = entry(readWorkspaceRoute(location.hash), historyIndex(event.state) ?? previous.index + 1)
      if (restoring.current === next.index) {
        restoring.current = null
        return
      }
      if (pendingPop.current) { pendingPop.current = next; return }
      if (!blocked(previous, next)) { commit(next, true); return }

      pendingPop.current = next
      void confirm('有尚未保存的修改，确定离开吗？').then(accepted => {
        const target = pendingPop.current
        pendingPop.current = null
        if (!target) return
        if (accepted) commit(target, true)
        else if (target.index === previous.index) history.replaceState({ workspaceIndex: previous.index }, '', previous.href)
        else {
          restoring.current = previous.index
          history.go(previous.index - target.index)
        }
      })
    }
    window.addEventListener('popstate', onPop)
    return () => { window.removeEventListener('popstate', onPop); pendingPop.current = null }
  }, [blocked, commit, confirm])

  return { view: current.view, navigate, register }
}
