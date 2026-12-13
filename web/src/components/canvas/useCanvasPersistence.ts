import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { emptyDoc } from '../../canvas'
import { CanvasSaver, draftKey, hasDesignEdits, mergeDocuments, readDrafts, same,
  type CanvasDraft, type MergeChoices, type SaveState } from '../../canvas-reliability'
import type { CanvasDoc, CanvasViewport } from '../../types'
import { useUnsavedWorkspace } from '../../useWorkspaceRouter'
import type { CanvasDocument } from './canvas-stores'

type Comparison = { base: CanvasDoc; remote: CanvasDoc; revision: string | null; draft?: CanvasDraft }
type Options = {
  pid: string
  initial: CanvasDoc
  revision: string | null
  doc: CanvasDocument
  viewport: CanvasViewport
  readDocument: () => CanvasDoc
  isDragging: () => boolean
  onMerged: (doc: CanvasDoc) => void
  onMergeError: (message: string) => void
}

export function useCanvasPersistence({ pid, initial, revision, doc, viewport, readDocument, isDragging, onMerged, onMergeError }: Options) {
  const [save, setSave] = useState<SaveState>('saved')
  const [saveError, setSaveError] = useState('')
  const [draftError, setDraftError] = useState('')
  const [drafts, setDrafts] = useState(() => readDrafts(localStorage, pid).filter(d => !same(d.doc, initial)
    && (!initial.game_source_revision || d.base.game_source_revision === initial.game_source_revision || hasDesignEdits(d))))
  const [comparison, setComparison] = useState<Comparison | null>(null)
  const [mergeChoices, setMergeChoices] = useState<MergeChoices>({})
  const [merging, setMerging] = useState(false)
  const recovering = useRef(false)
  recovering.current = !!drafts.length || !!comparison
  const checkpointFailed = useRef(false)
  const [writer] = useState(() => crypto.randomUUID())
  const [saver] = useState(() => new CanvasSaver({ ...initial, viewport }, revision,
    (payload, expected) => api.saveCanvas(pid, payload, expected),
    (state, error) => { setSave(state); setSaveError(error ? errMsg(error) : '') },
    (latest, base, expected) => {
      try {
        const key = draftKey(pid, writer)
        if (same(latest, base)) localStorage.removeItem(key)
        else localStorage.setItem(key, JSON.stringify({ version: 1, pid, writer, updatedAt: Date.now(), revision: expected, base, doc: latest } satisfies CanvasDraft))
        checkpointFailed.current = false
        setDraftError('')
      } catch {
        checkpointFailed.current = true
        setDraftError('本地草稿保存失败，请导出备份后再关闭页面')
      }
    }))
  useUnsavedWorkspace(!!draftError && !same(saver.doc, saver.base))
  useEffect(() => {
    if (!drafts.length && !comparison && !isDragging()) saver.update(readDocument())
  }, [doc, viewport, drafts, comparison, isDragging, readDocument, saver])
  useEffect(() => {
    saver.resume()
    const online = () => { if (saver.state === 'error') void saver.flush().catch(() => {}) }
    const leave = (event: BeforeUnloadEvent) => {
      if (!recovering.current) saver.update(readDocument())
      if (checkpointFailed.current && !same(saver.doc, saver.base)) { event.preventDefault(); event.returnValue = '' }
    }
    window.addEventListener('online', online)
    window.addEventListener('beforeunload', leave)
    return () => {
      if (!recovering.current) {
        saver.update(readDocument())
        if (saver.state === 'pending') void saver.flush().catch(() => {})
      }
      saver.stop()
      window.removeEventListener('online', online)
      window.removeEventListener('beforeunload', leave)
    }
  }, [readDocument, saver])
  useEffect(() => { setMergeChoices({}) }, [doc])

  const flushSave = useCallback(async () => {
    if (recovering.current) throw new Error('请先处理草稿恢复或版本冲突')
    saver.update(readDocument())
    return saver.flush()
  }, [readDocument, saver])
  const compileSaved = useCallback(async (ids: string[], teamId?: string) => {
    const saved = await flushSave()
    try {
      return await api.compileCanvas(pid, ids, saved.revision, teamId)
    } catch (e) {
      if ((e as { status?: number }).status === 409) saver.blockConflict(e)
      throw e
    }
  }, [flushSave, pid, saver])
  async function compareRemote() {
    try {
      const remote = await api.canvas(pid)
      setMergeChoices({})
      setComparison({ base: saver.base, remote: remote.doc ?? emptyDoc(), revision: remote.revision })
    } catch (e) { setSaveError(errMsg(e)) }
  }
  function exportDraft() {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ doc: readDocument(), base: saver.base, revision: saver.revision }, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'canvas-' + pid + '-draft.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const merged = comparison ? mergeDocuments(comparison.base, comparison.draft?.doc ?? readDocument(), comparison.remote, mergeChoices) : null
  async function acceptMerge() {
    if (!comparison || !merged || merging || merged.conflicts.some(c => !mergeChoices[c.path])) return
    setMerging(true)
    try {
      saver.rebase(comparison.remote, comparison.revision, merged.value)
      onMerged(merged.value)
      // Wait for acknowledgement before removing the original local draft.
      const saved = await saver.flush()
      const restored = comparison.draft
      if (restored) {
        const current = readDrafts(localStorage, pid).find(d => d.writer === restored.writer)
        if (same(current, restored)) localStorage.removeItem(draftKey(pid, restored.writer))
      }
      setDrafts(readDrafts(localStorage, pid).filter(d => d.writer !== writer && !same(d.doc, saved.doc)))
    } catch (e) {
      onMergeError('合并尚未保存，草稿已保留：' + errMsg(e))
      setDrafts([])
    } finally {
      setComparison(null)
      setMerging(false)
    }
  }

  return { saver, save, saveError, draftError, setDraftError, drafts, setDrafts, comparison, setComparison,
    mergeChoices, setMergeChoices, merging, merged, recovering, flushSave, compileSaved, compareRemote, exportDraft, acceptMerge }
}
