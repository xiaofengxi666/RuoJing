import { useState } from 'react'
import { api, errMsg } from '../../api'
import { createNode, emptyDoc, NODE_SPECS, projectGameNode } from '../../canvas'
import { hasDesignEdits, readDrafts } from '../../canvas-reliability'
import type { DiscussionTurn, Project } from '../../types'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'

type Props = {
  target: 'canvas' | 'knowledge'
  projects: Project[]
  turns: DiscussionTurn[]
  onClose: () => void
}

async function appendNotes(project: Project, title: string, text: string) {
  const saved = await api.canvas(project.id)
  if (readDrafts(localStorage, project.id).some(hasDesignEdits)) throw Error('画布还有本地修改，请先在画布中保存，再导入便签。')
  const withGame = project.description?.trim() || (project.engine === 'web' && project.template_source)
  const doc = saved.doc ?? { ...emptyDoc(), nodes: withGame ? [projectGameNode(project)] : [] }
  const parts = text.match(/[\s\S]{1,3000}/gu) ?? []
  if (doc.nodes.length + parts.length > 400) throw Error('导入后将超过画布的 400 个节点上限，请先整理画布。')
  const left = Math.max(0, ...doc.nodes.map(node => node.x + (node.frame?.width ?? NODE_SPECS[node.type].width) + 48))
  const notes = parts.map((part, index) => createNode('note', left + index * (NODE_SPECS.note.width + 48), 0,
    parts.length > 1 ? `${title} ${index + 1}/${parts.length}` : title, { text: part }))
  await api.saveCanvas(project.id, { ...doc, nodes: [...doc.nodes, ...notes] }, saved.revision)
}

function replyTitle(turn: DiscussionTurn) {
  const heading = turn.answer.match(/^#{1,3}\s+(.+)$/m)?.[1] ?? turn.question.split('\n')[0]
  return Array.from(heading).slice(0, 32).join('')
}

export default function DiscussionSaveDialog({ target, projects, turns, onClose }: Props) {
  const notify = useToast()
  const canvas = target === 'canvas'
  const [projectId, setProjectId] = useState('')
  const project = projects.find(item => item.id === projectId)
  const [index, setIndex] = useState(turns.length - 1)
  const [edits, setEdits] = useState<Record<number, { title: string; content: string }>>({})
  const { title, content } = edits[index] ?? { title: replyTitle(turns[index]), content: turns[index].answer }
  const edit = (value: { title: string; content: string }) => setEdits(current => ({ ...current, [index]: value }))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const count = Array.from(content.trim()).length
  const notes = Math.ceil(count / 3000)
  const titleLimit = canvas ? (notes > 1 ? 36 : 40) : 160
  const valid = project && title.trim() && count > 0 && count <= 16000 && Array.from(title.trim()).length <= titleLimit

  const save = async () => {
    if (!valid || !project || saving) return
    setSaving(true)
    setError('')
    try {
      if (canvas) await appendNotes(project, title.trim(), content.trim())
      else await api.saveKnowledge({ project_id: project.id, title: title.trim(), content: content.trim(),
        source: '若境创作首页 · 创意对话', tags: ['创意对话'], roles: [], engines: [], status: 'draft' })
      notify(`已保存到「${project.name}」的${canvas ? '画布便签' : '项目知识草稿'}`)
      onClose()
    } catch (failure) {
      setError(errMsg(failure))
      setSaving(false)
    }
  }

  return <Modal title={canvas ? '导入画布' : '加入项目知识'} className="discussion-dialog" onClose={() => { if (!saving) onClose() }} footer={<>
    <button className="btn" disabled={saving} onClick={onClose}>取消</button>
    <button className="primary" disabled={!valid || saving} onClick={() => void save()}>{saving ? '正在保存…' : canvas ? '保存便签' : '保存知识草稿'}</button>
  </>}>
    <p>{canvas ? `将回复添加为 ${notes || 1} 张便签，不会同步到游戏或执行任务。` : '仅保存为所选项目的知识草稿，发布前不会用于制作。'}</p>
    <label>目标项目<select value={projectId} disabled={saving} onChange={event => { setProjectId(event.target.value); setError('') }}>
      <option value="">请选择已有项目</option>
      {projects.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
    </select></label>
    {turns.length > 1 && <label>来源回复<select aria-label="来源回复" value={index} disabled={saving}
      onChange={event => { setIndex(Number(event.target.value)); setError('') }}>
      {turns.map((turn, i) => <option key={i} value={i}>第 {i + 1} 轮 · {replyTitle(turn)}</option>)}
    </select></label>}
    <label>标题<input value={title} disabled={saving} onChange={event => edit({ title: event.target.value, content })}/></label>
    {Array.from(title.trim()).length > titleLimit && <span className="discussion-error">标题最多 {titleLimit} 字。</span>}
    <label>回复正文<textarea rows={8} value={content} disabled={saving} onChange={event => edit({ title, content: event.target.value })}/></label>
    {count > 16000 && <span className="discussion-error">正文最多 16000 字。</span>}
    {error && <div role="alert" className="discussion-error">{error}</div>}
  </Modal>
}
