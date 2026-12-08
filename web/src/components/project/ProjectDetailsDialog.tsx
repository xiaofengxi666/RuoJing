import { useConfirm } from '../shared/ConfirmDialog'
import { useState } from 'react'
import { api, errMsg } from '../../api'
import type { Project } from '../../types'
import Modal from '../shared/Modal'

type Props = { project: Project; onClose: () => void; onSaved: (project: Project) => void }

export default function ProjectDetailsDialog({ project, onClose, onSaved }: Props) {
  const confirm = useConfirm()
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dirty = name.trim() !== project.name || description.trim() !== project.description
  const close = async () => { if (!busy && (!dirty || await confirm('放弃未保存的项目资料修改？'))) onClose() }
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy || !name.trim()) return
    setBusy(true)
    setError('')
    try { onSaved(await api.editProject(project.id, { name: name.trim(), description: description.trim() })) }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <Modal title="编辑项目资料" onClose={close} footer={<>
    <button className="secondary" onClick={close} disabled={busy}>取消</button>
    <button className="primary" form="project-details" disabled={busy || !name.trim() || !dirty}>{busy ? '保存中…' : '保存'}</button>
  </>}>
    <form className="form" id="project-details" onSubmit={submit}>
      <label className="field"><span>项目名称</span><input autoFocus required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} disabled={busy}/></label>
      <label className="field"><span>项目描述</span><textarea rows={5} maxLength={4000} value={description} onChange={(e) => setDescription(e.target.value)} disabled={busy}/></label>
      {error && <p className="job-error" role="alert">{error}</p>}
    </form>
  </Modal>
}
