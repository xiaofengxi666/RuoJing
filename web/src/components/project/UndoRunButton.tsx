import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { canUndo, type UndoDecisions, type UndoPreview } from '../../undo-run'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'

export default function UndoRunButton({ pid, active, onRestored, onHistory }: { pid: string; active: boolean; onRestored: () => void; onHistory: () => void }) {
  const [busy, setBusy] = useState(false)
  const [candidate, setCandidate] = useState<UndoPreview | null>(null)
  const [decisions, setDecisions] = useState<UndoDecisions>({})
  const [error, setError] = useState('')
  const notify = useToast()
  const prepare = async () => {
    setBusy(true)
    setError('')
    try {
      const preview = await api.undoPreview(pid)
      setCandidate(preview)
      setDecisions({})
      if (!preview) { notify('当前没有可撤销的一轮修改，可在版本历史中查看快照。'); onHistory() }
    } catch (error) { notify(errMsg(error)) }
    finally { setBusy(false) }
  }
  const restore = async () => {
    if (!candidate || active || !canUndo(candidate.files, decisions)) return
    setBusy(true)
    setError('')
    try {
      await api.undoRun(pid, candidate, decisions)
      setCandidate(null)
      notify('已撤销所选文件的修改，可在版本历史中找回撤销前的备份。')
      onRestored()
    } catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }
  return <>
    <button type="button" className="secondary small" disabled={active || busy} onClick={() => void prepare()}><RotateCcw size={14}/>{busy ? '处理中…' : '撤销本轮修改'}</button>
    {candidate && <Modal title="撤销本轮修改" onClose={() => { if (!busy) setCandidate(null) }} footer={<>
      <button type="button" className="secondary" disabled={busy} onClick={() => setCandidate(null)}>保留当前版本</button>
      <button type="button" className="primary" disabled={busy || active || !canUndo(candidate.files, decisions)} onClick={() => void restore()}>备份并撤销</button>
    </>}>
      <p>「{candidate.label}」涉及以下文件。确认后先备份当前工程，再撤销所选修改。</p>
      <ul>{candidate.files.map(file => <li key={file.path}>
        <code>{file.path}</code>{file.conflict ? <label> · 运行后又有修改
          <select aria-label={`${file.path} 的冲突处理`} disabled={busy} value={Object.hasOwn(decisions, file.path) ? decisions[file.path] : ''}
            onChange={e => setDecisions({ ...decisions, [file.path]: e.target.value as 'keep' | 'restore' })}>
            <option value="" disabled>请选择</option><option value="keep">保留当前内容</option><option value="restore">恢复运行前状态</option>
          </select>
        </label> : ' · 恢复运行前状态'}
      </li>)}</ul>
      {active && <p role="status">项目正在制作，请结束本轮运行后再撤销。</p>}
      {error && <p role="alert" className="job-error">{error} <button type="button" disabled={busy} onClick={() => void prepare()}>重新核对文件</button></p>}
    </Modal>}
  </>
}
