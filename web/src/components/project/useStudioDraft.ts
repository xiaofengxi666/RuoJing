import { createContext, useContext, useLayoutEffect, useState } from 'react'

// The dialog owns these values. Switching tools still unmounts the old iframe,
// stops playback and aborts exploration. No draft outlives this dialog.
export const StudioDrafts = createContext<{ scope: string; values: Map<string, unknown> } | null>(null)

export function useStudioDraft<T>(field: string, initial: T | (() => T)) {
  const session = useContext(StudioDrafts)
  const values = session?.values
  const key = session?.scope + '/' + field
  const state = useState<T>(() => {
    if (values?.has(key)) return values.get(key) as T
    return typeof initial === 'function' ? (initial as () => T)() : initial
  })
  const [value] = state
  useLayoutEffect(() => { values?.set(key, value) }, [key, values, value])
  return state
}
