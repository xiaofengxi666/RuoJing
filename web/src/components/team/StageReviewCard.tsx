import { useEffect, useState } from 'react'
import { ArrowRight, Check, FolderOpen, Gamepad2, LoaderCircle, MessageSquare, PackageCheck, ShieldCheck, X } from 'lucide-react'
import { api } from '../../api'
import { roleName, useMeta } from '../../meta'
import { stageReview, type PendingCall } from '../../stage-review'
import type { Asset, CallResolution, Run, StageDecision } from '../../types'
import type { Tab } from '../../ui'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import TaskDiffPanel from './TaskDiffPanel'
import './stage-review.css'

type Props = {
  run: Run
  pending: PendingCall
  resolution?: CallResolution
  busy: boolean
  /** 只有这一项待处理时，确认会直接从中断处继续；否则只记下选择，和其他待处理项一起提交。 */
  submitsDirectly: boolean
  canPlay: boolean
  onDecide: (decision: StageDecision, value?: string) => void
  onOpenTab: (tab: Tab) => void
}

export default function StageReviewCard({ run, pending, resolution, busy, submitsDirectly, canPlay, onDecide, onOpenTab }: Props) {
  const { roles } = useMeta()
  const [assets, setAssets] = useState<Asset[]>([])
  const [editing, setEditing] = useState<'reject' | 'revise' | null>(null)
  const [feedback, setFeedback] = useState('')
  const decision = resolution?.decision
  const needsAssets = /"ast_[a-f0-9]{12}"/.test(pending.arguments)
  useEffect(() => {
    if (!needsAssets) return
    let alive = true
    api.assets(run.project_id).then(items => { if (alive) setAssets(items) }).catch(() => { /* 资产库不可用时仍显示文件清单 */ })
    return () => { alive = false }
  }, [run.project_id, needsAssets])
  const review = stageReview(pending, run, assets)
  if (!review) return null
  const { spec, after, changed, images, files, downstream, skills, skillReferences, references } = review
  const titleId = `stage-review-${run.id}-${spec.id}`
  const approveLabel = submitsDirectly ? (after ? '确认并继续' : '批准此阶段') : '选择批准'

  return (
    <section className={'stage-review' + (changed ? ' changed' : '')} aria-labelledby={titleId}>
      <header>
        {after ? <PackageCheck size={18}/> : <ShieldCheck size={18}/>}
        <strong id={titleId}>{after ? `${roleName(roles, spec.role)} 交付了「${spec.title}」` : `「${spec.title}」等待开工确认`}</strong>
        <span className="stage-review-kind">{spec.review_round ? `第 ${spec.review_round} 次修改` : after ? '完成后确认' : '执行前确认'}</span>
      </header>
      {changed && <p className="stage-review-changed" role="status">{pending.message}</p>}

      {after ? <>
        {spec.review_feedback && <p className="stage-review-feedback">上次修改意见：{spec.review_feedback}</p>}
        {spec.result && <p className="stage-review-result">{spec.result}</p>}
        {!!images.length && <div className="stage-review-images">
          {images.map(image => <ResourceLink key={image.key} href={image.url} target="_blank" title={`打开 ${image.name}`}>
            <ResourceImage src={image.url} alt={image.name} loading="lazy"/>
            <small>{image.name}</small>
          </ResourceLink>)}
        </div>}
        {!!files.length && <details className="stage-review-files">
          <summary>改动的文件 · {files.length} 个</summary>
          <ul>{files.map(file => <li key={file.path} className={file.deleted ? 'deleted' : ''}><code>{file.path}</code>{file.deleted && ' · 已删除'}</li>)}</ul>
          <TaskDiffPanel key={`${run.id}:${spec.id}`} runId={run.id} taskId={spec.id}/>
        </details>}
        {!files.length && !images.length && <p className="muted small">此阶段没有记录文件改动。外部引擎、Blender 或 MCP 直接写入的内容请在工程中核对。</p>}
        <div className="stage-review-links">
          <button type="button" className="btn small" onClick={() => onOpenTab('workspace')}><FolderOpen size={13}/>在工程中查看</button>
          {canPlay && <button type="button" className="btn small" onClick={() => onOpenTab('play')}><Gamepad2 size={13}/>去试玩</button>}
          {spec.revision && <small className="muted">确认针对工程版本 {spec.revision.slice(0, 12)}；等待期间工程有改动会重新请你确认。</small>}
        </div>
      </> : <p className="stage-review-result">{spec.instructions}</p>}

      {!!skills.length && <p className="stage-review-context">使用技能：{skills.map(item => `${item.name} v${item.version}`).join('、')}</p>}
      {!!skillReferences.length && <p className="stage-review-context">已读技能资料：{skillReferences.join('、')}</p>}
      {!!references.length && <p className="stage-review-context">已读知识库资料：{references.join('、')}</p>}

      <p className="stage-review-next">
        <ArrowRight size={13}/>
        {downstream.length
          ? <>依赖此交付的任务：{downstream.map(task => `${roleName(roles, task.role)}「${task.title}」`).join('、')}</>
          : after ? '确认后继续本次运行的后续步骤。' : `确认后由${roleName(roles, spec.role)}开始此阶段。`}
      </p>

      <div className="stage-review-actions">
        {editing === 'revise' ? <>
          <label className="stage-review-editor">给{roleName(roles, spec.role)}的修改意见
            <textarea autoFocus rows={3} maxLength={4000} value={feedback} disabled={busy}
              placeholder="哪些地方需要调整？" onChange={event => setFeedback(event.target.value)}/>
          </label>
          <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(null)}>返回</button>
          <button type="button" className="primary" disabled={busy || !feedback.trim()} onClick={() => {
            onDecide('revise', feedback.trim())
            if (!submitsDirectly) setEditing(null)
          }}>{submitsDirectly ? '发回专家修改' : '记下修改意见'}</button>
        </> : editing === 'reject' ? <>
          <span className="stage-review-warn">拒绝会结束本次运行，已产出的文件会保留。</span>
          <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(null)}>返回</button>
          <button type="button" className="btn danger" disabled={busy} onClick={() => { setEditing(null); onDecide('skip') }}>
            <X size={14}/>{submitsDirectly ? '确定拒绝并结束' : '记下拒绝选择'}
          </button>
        </> : <>
          <button type="button" className={'secondary danger-hover' + (decision === 'skip' ? ' selected' : '')} disabled={busy} onClick={() => setEditing('reject')}>
            <X size={14}/>{submitsDirectly ? '拒绝并结束运行' : '选择拒绝'}{!submitsDirectly && decision === 'skip' && '（已选择）'}
          </button>
          {after && <button type="button" className="secondary stage-review-revise" disabled={busy} onClick={() => {
            if (decision === 'revise') setFeedback(resolution?.value ?? '')
            setEditing('revise')
          }}><MessageSquare size={14}/>{decision === 'revise' ? '修改意见（已选择）' : '要求修改'}</button>}
          <button type="button" className={decision === 'retry' && !submitsDirectly ? 'primary selected' : 'primary'} disabled={busy} onClick={() => onDecide('retry')}>
            {busy ? <LoaderCircle size={15} className="spin"/> : <Check size={15}/>}
            {approveLabel}{!submitsDirectly && decision === 'retry' && '（已选择）'}
          </button>
        </>}
      </div>
      {!submitsDirectly && <p className="muted small" role="status">{decision ? '已记下选择，可在提交前更改。' : '请先选择。'}处理完其余待办后，在恢复面板一并提交。</p>}
    </section>
  )
}
