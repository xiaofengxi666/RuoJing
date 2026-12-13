import { useEffect, useRef, useState, type SetStateAction } from 'react'
import { ArrowUp, Check, LoaderCircle, PenLine, Undo2, X } from 'lucide-react'
import { API_BASE, api, errMsg } from '../../api'
import { blankSteeringDraft, draftKey, isSteeringDraft } from '../../drafts'
import { useDraft } from '../../useDraft'
import type { Run, SteeringInput, SteeringMemoryScope } from '../../types'
import { roleName, useMeta } from '../../meta'
import { TASK_STATUS_LABEL } from '../../feed'
import './steering.css'
import ComposerPermissions from './ComposerPermissions'
import { uploadAttachments, useAttachments } from './ComposerAttachments'
import ComposerPlusMenu from './ComposerPlusMenu'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { useVoiceInput } from './useVoiceInput'

const scopeLabels = { auto: '按文字判断', run: '仅本轮', project: '整个项目' } as const

function MemoryScopeSelect({ value, onChange, disabled }: {
  value: SteeringMemoryScope; onChange: (value: SteeringMemoryScope) => void; disabled: boolean
}) {
  return <label className="steering-scope">有效期 <select value={value} disabled={disabled}
    onChange={e => onChange(e.target.value as SteeringMemoryScope)}>
    {Object.entries(scopeLabels).map(([scope, label]) => <option key={scope} value={scope}>{label}</option>)}
  </select></label>
}

export function SteeringHistory({ run, active, onChanged }: { run: Run; active: boolean; onChanged: () => void }) {
  const { roles } = useMeta()
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editText, setEditText] = useState('')
  const [editScope, setEditScope] = useState<SteeringMemoryScope>('auto')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState('')

  const items = run.steering ?? []
  if (!items.length) return null

  const canModify = (item: SteeringInput) => active && item.status === 'queued' && !item.received
  const readerNames = (item: SteeringInput) => [...new Set(item.received_by ?? [])].map(sessionId => {
    if (sessionId.startsWith('task:')) {
      const taskId = sessionId.split(':', 2)[1]
      return run.tasks.find(task => task.id === taskId)?.title ?? taskId
    }
    if (sessionId === 'plan' || sessionId.startsWith('plan:') || sessionId.startsWith('steer:')) return '制作人'
    return roleName(roles, sessionId)
  })

  const startEdit = (item: SteeringInput) => {
    setEditingId(item.id)
    setEditText(item.text)
    setEditScope(item.memory_scope ?? 'auto')
    setError('')
  }

  const saveEdit = async (sid: string) => {
    const val = editText.trim()
    if (!val || busyId) return
    setBusyId(sid); setError('')
    try {
      await api.updateSteering(run.id, sid, val, editScope)
      setEditingId(null)
      onChanged()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusyId(null)
    }
  }

  const withdraw = async (sid: string) => {
    if (busyId) return
    setBusyId(sid); setError('')
    try {
      await api.withdrawSteering(run.id, sid)
      if (editingId === sid) setEditingId(null)
      onChanged()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="run-block steering-history">
      <span className="section-eyebrow">运行中补充</span>
      {error && <p role="alert" className="job-error">{error}</p>}
      {items.map(item => {
        const editable = canModify(item)
        const isEditing = editingId === item.id
        const readers = readerNames(item)
        const relatedTasks = (item.tasks ?? []).flatMap(id => {
          const task = run.tasks.find(entry => entry.id === id)
          return task ? [task] : []
        })
        const completedTasks = relatedTasks.filter(task => task.status === 'completed').length
        const allRelatedTasksCompleted = relatedTasks.length > 0 && completedTasks === relatedTasks.length
        const statusLabel = item.status === 'withdrawn'
          ? '已撤回'
          : item.status === 'queued'
            ? (item.received ? '专家已读取，处理中' : '已接收，等待安排')
            : allRelatedTasksCompleted
              ? `后续任务已完成（${completedTasks} 项）`
              : relatedTasks.length > 0
                ? `后续任务 ${completedTasks}/${relatedTasks.length} 项完成`
                : '已安排后续任务'
        return (
          <div key={item.id} className={item.status === 'withdrawn' ? 'faint' : undefined}>
            <div className="steering-item-head">
              <small>#{item.seq} · {statusLabel}{item.memory_scope && item.memory_scope !== 'auto' && ` · ${scopeLabels[item.memory_scope]}`}{item.target_task_id && ` · ${run.tasks.find(task => task.id === item.target_task_id)?.title ?? item.target_task_id}`}</small>
              {editable && !isEditing && (
                <span className="steering-item-actions">
                  {!item.visual_decision && <button type="button" className="icon-button tiny" title="编辑补充要求" aria-label="编辑补充要求"
                    disabled={!!busyId} onClick={() => startEdit(item)}>
                    <PenLine size={12} />
                  </button>}
                  <button type="button" className="icon-button tiny" title="撤回补充要求" aria-label="撤回补充要求"
                    disabled={!!busyId} onClick={() => void withdraw(item.id)}>
                    <Undo2 size={12} />
                  </button>
                </span>
              )}
            </div>
            {readers.length > 0 && <small className="steering-readers">已读取：{readers.join('、')}</small>}
            {relatedTasks.length > 0 && <small className="steering-followups">后续任务：{relatedTasks.map(task =>
              `${task.title} · ${TASK_STATUS_LABEL[task.status] ?? task.status}`).join('；')}</small>}
            {isEditing ? (
              <div className="steering-edit">
                <input
                  type="text"
                  value={editText}
                  maxLength={4000}
                  disabled={busyId === item.id}
                  onChange={e => setEditText(e.target.value)}
                />
                <MemoryScopeSelect value={editScope} onChange={setEditScope} disabled={busyId === item.id}/>
                <button type="button" className="icon-button tiny" title="保存修改" aria-label="保存修改"
                  disabled={busyId === item.id || !editText.trim()} onClick={() => void saveEdit(item.id)}>
                  <Check size={13} />
                </button>
                <button type="button" className="icon-button tiny" title="取消编辑" aria-label="取消编辑"
                  disabled={busyId === item.id} onClick={() => setEditingId(null)}>
                  <X size={13} />
                </button>
              </div>
            ) : (
              item.text && <p>{item.text}</p>
            )}
            {!!item.attachments?.length && <div className="composer-attachments" aria-label="补充图片">
              {item.attachments.map(image => <ResourceLink key={image.ref} href={image.url} target="_blank" title={image.name}>
                <ResourceImage src={image.url} alt={image.name} width={96} height={64} loading="lazy" style={{ objectFit: 'contain' }}/>
              </ResourceLink>)}
            </div>}
          </div>
        )
      })}
    </div>
  )
}

export default function SteeringComposer({ run, onSent, initialText = '', onBusyChange }: {
  run: Run; onSent: () => void; initialText?: string; onBusyChange?: (busy: boolean) => void
}) {
  const draft = useDraft(draftKey(API_BASE || window.location.origin, run.project_id, 'steering', run.id), blankSteeringDraft, isSteeringDraft)
  const { text, target } = draft.value
  const setText = (value: SetStateAction<string>) => draft.setValue(previous => ({ ...previous,
    text: typeof value === 'function' ? value(previous.text) : value }))
  const setTarget = (value: string) => draft.setValue(previous => ({ ...previous, target: value }))
  const seeded = useRef(false)
  useEffect(() => {
    if (!draft.ready || seeded.current) return
    seeded.current = true
    if (initialText) draft.setValue(previous => ({ ...previous, text: initialText }))
  }, [draft.ready, initialText])
  const [sending, setSending] = useState(false)
  const attachments = useAttachments({ project: { id: run.project_id, name: '' }, disabled: sending || !draft.ready,
    imagesOnly: true, items: draft.value.attachments ?? [],
    onItemsChange: update => draft.setValue(previous => ({ ...previous,
      attachments: typeof update === 'function' ? update(previous.attachments ?? []) : update })) })
  const voice = useVoiceInput({ onChange: setText, disabled: sending || !draft.ready, maxLength: 4000 })
  useEffect(() => {
    onBusyChange?.(sending || voice.active)
    return () => onBusyChange?.(false)
  }, [sending, voice.active, onBusyChange])
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const inFlight = useRef(false)
  const canSend = !!text.trim() || attachments.items.length > 0
  const send = async () => {
    if (!canSend || inFlight.current || voice.active || !draft.ready) return
    const submitted = draft.capture()
    if (!submitted) return
    inFlight.current = true
    setSending(true); setError(''); setMessage('')
    try {
      // Keep the draft revision stable until the server acknowledges it, including after a reload.
      const refs = submitted.value.attachments?.length ? await uploadAttachments(run.project_id, submitted.value.attachments) : undefined
      await api.steerRun(run.id, submitted.value.text.trim(), submitted.id, undefined, submitted.value.target || undefined, refs, submitted.value.memoryScope)
      draft.clearIfUnchanged(submitted); setMessage('补充要求已保存，专家将结合现有工作继续处理。')
      onSent()
    } catch (e) { setError(errMsg(e)) }
    finally { inFlight.current = false; setSending(false) }
  }
  return <form className="composer revise-composer steering-composer" {...attachments.dropProps} onSubmit={e => { e.preventDefault(); void send() }}>
    {attachments.input}
    <div className="steering-heading">
      <label htmlFor={`steering-${run.id}`}><strong>补充本次要求</strong></label>
      <MemoryScopeSelect value={draft.value.memoryScope ?? 'auto'} disabled={sending || !draft.ready}
        onChange={memoryScope => draft.setValue(previous => ({ ...previous, memoryScope }))}/>
      <label className="steering-target">发送给 <select value={target} disabled={sending || !draft.ready} onChange={e => setTarget(e.target.value)}>
        <option value="">整个制作流程</option>
        {run.tasks.filter(task => !task.superseded && (task.status === 'pending' || task.status === 'running' || task.id === target))
          .map(task => <option key={task.id} value={task.id}>{task.title}</option>)}
      </select></label>
    </div>
    {attachments.chips}
    <textarea id={`steering-${run.id}`} value={text} maxLength={4000} rows={2} disabled={sending || !draft.ready}
      placeholder="描述要调整的地方，或粘贴、拖入截图。" onPaste={attachments.onPaste}
      onChange={e => setText(e.target.value)} onKeyDown={e => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) { e.preventDefault(); void send() }
      }}/>
    {voice.feedback}
    <div className="composer-bar">
      <ComposerPlusMenu label="添加补充图片" entries={attachments.entries} onOpen={attachments.refresh} disabled={sending || !draft.ready}/>
      <ComposerPermissions value={run.permission_mode ?? 'auto'} locked disabled={sending}/>
      <span className="steering-hint">已开始的外部操作会继续执行。</span>
      <span className="composer-spacer"/><small>{text.length} / 4000</small>
      {voice.button}
      <button className="send-button" aria-label="发送补充要求" disabled={sending || voice.active || !draft.ready || !canSend}>
        {sending ? <LoaderCircle className="spin" size={17}/> : <ArrowUp size={18}/>}
      </button>
    </div>
    {message && <p role="status" className="muted">{message}</p>}
    {draft.warning && <p role="status" className="editor-notice">{draft.warning}</p>}
    {error && <p role="alert" className="job-error">{error}</p>}
  </form>
}
