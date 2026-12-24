import { useEffect, useMemo, useRef, useState } from 'react'
import { editSourceKey, pendingChanges, pendingCount, type CanvasEditSource, type CanvasEditSources } from '../../canvas'
import { same } from '../../canvas-reliability'
import type { CanvasDocument } from './canvas-stores'

const EDIT_SOURCES_KEY = 'ruojing.canvasEditSources:'

function readCanvasEditSources(pid: string): CanvasEditSources {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(EDIT_SOURCES_KEY + encodeURIComponent(pid)) ?? '{}')
    if (!stored || typeof stored !== 'object' || Array.isArray(stored)) return {}
    return Object.fromEntries(Object.entries(stored).flatMap(([nodeId, fields]) => {
      if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return []
      const valid = Object.fromEntries(Object.entries(fields).filter((entry): entry is [string, CanvasEditSource] => entry[1] === 'user' || entry[1] === 'ai'))
      return Object.keys(valid).length ? [[nodeId, valid]] : []
    }))
  } catch { return {} }
}

/** Keep the source of each pending field across edits, undo and reload. */
export function useCanvasEdits(pid: string, doc: CanvasDocument) {
  const [editSources, setEditSources] = useState<CanvasEditSources>(() => readCanvasEditSources(pid))
  const editSourcesRef = useRef(editSources)
  function updateEditSources(update: CanvasEditSources | ((current: CanvasEditSources) => CanvasEditSources)) {
    const next = typeof update === 'function' ? update(editSourcesRef.current) : update
    editSourcesRef.current = next
    setEditSources(next)
  }
  useEffect(() => {
    try { localStorage.setItem(EDIT_SOURCES_KEY + encodeURIComponent(pid), JSON.stringify(editSources)) }
    catch { /* Canvas drafts remain editable if local provenance cannot be stored. */ }
  }, [editSources, pid])

  const pending = useMemo(() => pendingChanges({ version: 1, ...doc }), [doc])
  const pendingTotal = pendingCount(pending)
  const activeEditSources = useMemo(() => {
    const active: CanvasEditSources = {}
    for (const change of pending) {
      if (change.kind === 'removed') continue
      const sources = editSources[change.node.id]
      if (!sources) continue
      if (change.kind === 'added') {
        active[change.node.id] = sources
        continue
      }
      const fields = Object.fromEntries(change.diffs.flatMap(diff => {
        const key = editSourceKey(diff), source = sources[key]
        return source ? [[key, source]] : []
      }))
      if (Object.keys(fields).length) active[change.node.id] = fields
    }
    return active
  }, [pending, editSources])
  useEffect(() => {
    if (!same(editSources, activeEditSources)) updateEditSources(activeEditSources)
  }, [editSources, activeEditSources])
  const sourceCounts = useMemo(() => {
    let user = 0, ai = 0
    for (const change of pending) {
      if (change.kind === 'removed') { user++; continue }
      const sources = activeEditSources[change.node.id]
      if (change.kind === 'added') {
        if (sources?.['@node'] === 'ai') ai++
        else user++
        continue
      }
      for (const diff of change.diffs) {
        if (sources?.[editSourceKey(diff)] === 'ai') ai++
        else user++
      }
    }
    return { user, ai }
  }, [pending, activeEditSources])
  const dirtyOf = useMemo(() => Object.fromEntries(pending.flatMap(p => p.kind === 'node' ? [[p.node.id, p.diffs.length]] : [])), [pending])

  return { editSourcesRef, updateEditSources, pending, pendingTotal, activeEditSources, sourceCounts, dirtyOf }
}
