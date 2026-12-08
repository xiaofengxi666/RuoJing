import { useCallback, useEffect, useMemo, useSyncExternalStore, type SetStateAction } from 'react'
import { draftStore, type DraftRecord, type DraftState } from './drafts'

const EMPTY: DraftState = { record: null, ready: false, status: 'loading' }

export function useDraft<T>(key: string | null, blank: () => T, valid: (value: unknown) => value is T) {
  const initial = useMemo(blank, [key])
  const subscribe = useCallback((listener: () => void) => key ? draftStore.subscribe(key, listener) : () => {}, [key])
  const snapshot = useCallback(() => key ? draftStore.state(key) : EMPTY, [key])
  const state = useSyncExternalStore(subscribe, snapshot)
  useEffect(() => { if (key) void draftStore.load(key) }, [key])
  const value = state.record && valid(state.record.value) ? state.record.value : initial
  const setValue = useCallback((next: SetStateAction<T>) => {
    if (!key) return
    const record = draftStore.state(key).record
    const previous = record && valid(record.value) ? record.value : initial
    draftStore.write(key, typeof next === 'function' ? (next as (value: T) => T)(previous) : next)
  }, [key, initial, valid])
  const capture = () => {
    const record = key ? draftStore.state(key).record : null
    return record && valid(record.value) ? record as DraftRecord<T> : null
  }
  return {
    value, setValue, ready: state.ready, writing: state.status === 'saving',
    capture,
    clearIfUnchanged: (record: DraftRecord<T> | null) => !!key && !!record && draftStore.clearIfUnchanged(key, record),
    clearMatching: (submitted: T) => !!key && draftStore.clearMatching(key, submitted),
    warning: state.status === 'memory' ? '浏览器存储不可用，草稿仅在当前窗口保留；关闭或刷新窗口会丢失。' : '',
    restored: !!state.record,
  }
}
