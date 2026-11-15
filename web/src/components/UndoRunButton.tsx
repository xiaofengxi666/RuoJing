import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { api, errMsg } from '../api'
import type { ProjectVersion } from '../types'
import { undoRunCandidate } from '../undo-run'
import { useToast } from '../ui'
import Modal from './Modal'

export default function UndoRunButton({ pid, active, onRestored, onHistory }: { pid: string; active: boolean; onRestored: () => void; onHistory: () => void }) {
  const [busy, setBusy] = useState(false)
  const [candidate, setCandidate] = useState<{ version: ProjectVersion; revision: string } | null>(null)
  const [error, setError] = useState('')
  const notify = useToast()
  const prepare = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await api.versions(pid)
      const version = undoRunCandidate(result.versions, result.current_source_revision ?? result.current_revision)
      if (version) setCandidate({ version, revision: result.current_revision })
      else { notify('当前内容没有可直接撤销的一轮修改，请在版本历史中选择快照。'); onHistory() }
    } catch (error) { notify(errMsg(error)) }
    finally { setBusy(false) }
  }
  const restore = async () => {
    if (!candidate || active) return
    setBusy(true)
    setError('')
    try {
      await api.restoreVersion(pid, candidate.version.id, candidate.revision)
      setCandidate(null)
      notify('已撤销本轮修改，撤销前的工程也已保存为备份。')
      onRestored()
    } catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }
  return <>
    <button type="button" className="secondary small" disabled={active || busy} onClick={() => void prepare()}><RotateCcw size={14}/>{busy ? '处理中…' : '撤销本轮修改'}</button>
    {candidate && <Modal title="撤销本轮修改" onClose={() => { if (!busy) setCandidate(null) }} footer={<>
      <button type="button" className="secondary" disabled={busy} onClick={() => setCandidate(null)}>保留当前版本</button>
      <button type="button" className="primary" disabled={busy || active} onClick={() => void restore()}>备份并撤销</button>
    </>}>
      <p>将恢复到「{candidate.version.label}」。当前工程会先保存为备份，可以在版本历史中找回。已导出的作品包和商店保持原样。</p>
      {active && <p role="status">项目正在制作，请结束本轮运行后再撤销。</p>}
      {error && <p role="alert" className="job-error">{error}</p>}
    </Modal>}
  </>
}
