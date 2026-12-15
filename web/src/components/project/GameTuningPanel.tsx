import { useEffect, useState } from 'react'
import type { RefObject } from 'react'
import { Save, Undo2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { GameTuning } from '../../types'
import GameTuningControls, { useTuningPreview } from './GameTuningControls'

export default function GameTuningPanel({ pid, tuning, frame, origin, disabled, onSaved, onDraft }: {
  pid: string
  tuning: GameTuning
  frame: RefObject<HTMLIFrameElement | null>
  origin: string
  disabled: boolean
  onSaved: (tuning: GameTuning) => void
  onDraft: (dirty: boolean) => void
}) {
  const [busy, setBusy] = useState(false)
  const controls = useTuningPreview({ ...tuning, frame, origin, disabled: disabled || busy })
  const { draft, values, pending, check, setError } = controls
  useEffect(() => { onDraft(draft.length > 0) }, [draft.length, onDraft])
  useEffect(() => () => onDraft(false), [onDraft])

  const commit = async (undo = false) => {
    setBusy(true)
    setError('')
    try {
      onSaved(await (undo
        ? api.undoGameTuning(pid, tuning.current_revision)
        : api.saveGameTuning(pid, Object.fromEntries(draft.map(item => [item.id, values[item.id]])), tuning.current_revision)))
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <div className="ball-speed-panel game-tuning-panel" aria-label="玩法参数" aria-busy={busy || pending > 0}>
    <GameTuningControls controls={controls} />
    <div className="ball-speed-actions">
      <button className="primary small" disabled={controls.disabled || pending > 0 || !draft.length || check.status === 'unreachable'} onClick={() => void commit()}><Save size={14} /> 保存参数</button>
      <button className="secondary small" disabled={disabled || busy || pending > 0 || !tuning.can_undo} onClick={() => void commit(true)}><Undo2 size={14} /> 撤销上次保存</button>
    </div>
  </div>
}
