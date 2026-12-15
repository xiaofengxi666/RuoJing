import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import { mindDiscussion } from '../../game-mind'
import type { Project } from '../../types'
import Modal from '../shared/Modal'

type Props = {
  projects: Project[]
  draft: string
  onInsert: (value: string) => void
  onClose: () => void
}

export default function DiscussionMindDialog({ projects, draft, onInsert, onClose }: Props) {
  // Keep the chosen snapshot stable if the project list reloads while the user edits the excerpt.
  const [project, setProject] = useState<Project>()
  const [excerpt, setExcerpt] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const available = project && projects.some(item => item.id === project.id)
  const combined = draft ? draft + '\n\n' + excerpt.trim() : excerpt.trim() + '\n\n'
  const tooLong = combined.length > 8000

  useEffect(() => {
    if (!project) return
    const controller = new AbortController()
    setLoading(true)
    setError('')
    void api.gameMind(project.id, controller.signal).then(mind => {
      if (!controller.signal.aborted) setExcerpt(mindDiscussion(project, mind))
    }).catch(reason => {
      if (!controller.signal.aborted) setError(errMsg(reason))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [project, retry])

  return <Modal title="引用 GameMind 项目概览" className="discussion-dialog discussion-mind-dialog" onClose={onClose} footer={<>
    <button className="btn" onClick={onClose}>取消</button>
    <button className="primary" disabled={!available || loading || !!error || !excerpt.trim() || tooLong}
      onClick={() => onInsert(combined)}>插入对话框</button>
  </>}>
    <p>先预览并编辑要引用的文字。发送后，模型才能看到这段内容。</p>
    <label>参考项目<select value={available ? project.id : ''} onChange={event => {
      setProject(projects.find(item => item.id === event.target.value))
      setExcerpt('')
      setError('')
    }}>
      <option value="">选择已有项目</option>
      {projects.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
    </select></label>
    {project && !available && <span className="discussion-error" role="alert">所选项目已不可用，请重新选择。</span>}
    {available && (loading ? <span role="status">正在读取项目概览…</span>
      : error ? <div className="discussion-error" role="alert">{error}
        <button type="button" className="text-button" onClick={() => setRetry(value => value + 1)}>重试</button></div>
      : <><label>引用内容<textarea rows={8} value={excerpt} onChange={event => setExcerpt(event.target.value)}/></label>
        <small>不包含工程文件、便签正文、知识草稿或项目记忆。引用不会更改制作目标。</small>
        {tooLong && <span className="discussion-error" role="alert">合并后超过 8000 字，请缩短引用内容。</span>}</>)}
  </Modal>
}
