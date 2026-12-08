import { useMemo } from 'react'
import { ArrowRight, Camera, CheckCircle2, Clock, Layers, LoaderCircle, MessageSquareShare, ShieldCheck, Sparkles, Users } from 'lucide-react'
import { fmtTime } from '../../api'
import { buildCollaborationTimeline, type MemberLiveState } from '../../collaboration-timeline'
import type { FeedItem } from '../../feed'
import { roleColor, roleName, useMeta } from '../../meta'
import type { Run } from '../../types'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './collaboration-timeline.css'

const STATE_TONE: Record<MemberLiveState, string> = {
  working: 'busy',
  waiting_job: 'info',
  waiting_user: 'warn',
  blocked_deps: '',
  queued: '',
  done: 'good',
  attention: 'warn',
}

type Props = {
  run: Run
  feed: FeedItem[]
  selectedTask?: string | null
  onSelectTask?: (taskId: string) => void
}

export default function CollaborationTimeline({ run, feed, selectedTask, onSelectTask }: Props) {
  const { roles } = useMeta()
  const data = useMemo(() => buildCollaborationTimeline(run, feed), [run, feed])
  if (!data.hasContent) return null

  const taskTitles = new Map(run.tasks.map(task => [task.id, task.title]))
  const titleOf = (id: string) => taskTitles.get(id) ?? id

  return (
    <section className="run-block collab-panel" aria-label="实时协作看板与画面演进">
      <div className="collab-head">
        <div className="collab-title">
          <Users size={15} aria-hidden="true" />
          <strong>协作看板与画面演进</strong>
        </div>
        <div className="collab-badges">
          {data.members.length > 0 && <span className="collab-pill">{data.members.length} 个成员任务</span>}
          {data.board.length > 0 && <span className="collab-pill">{data.board.length} 条协作记录</span>}
          {data.screenshots.length > 0 && <span className="collab-pill">{data.screenshots.length} 组实机截图</span>}
          {data.staging && (
            <span className={'collab-pill ' + (data.staging.published ? 'good' : 'info')}>
              <ShieldCheck size={12} aria-hidden="true" />
              {data.staging.published
                ? `${data.staging.kind === 'godot' ? 'Godot ' : ''}暂存原子发布 · ${data.staging.fileCount} 个文件`
                : '私有暂存副本制作中'}
            </span>
          )}
        </div>
      </div>

      {data.members.length > 0 && (
        <div className="collab-section">
          <div className="collab-section-head">
            <span className="section-eyebrow">成员实时状态</span>
            <span className="muted small">点击成员可筛选对应动态</span>
          </div>
          <div className="collab-members" role="list" aria-label="专家成员状态列表">
            {data.members.map(member => {
              const name = roleName(roles, member.role)
              const selected = selectedTask === member.taskId
              const latestSwitch = member.modelSwitches[member.modelSwitches.length - 1]
              return (
                <button
                  key={member.taskId}
                  type="button"
                  role="listitem"
                  className={'collab-member' + (selected ? ' selected' : '')}
                  style={{ ['--role' as string]: roleColor(roles, member.role) }}
                  onClick={() => onSelectTask?.(member.taskId)}
                >
                  <div className="collab-member-top">
                    <span className="role-avatar small" aria-hidden="true">{name.slice(0, 1)}</span>
                    <div className="collab-member-id">
                      <span className="collab-member-title">{member.title}</span>
                      <span className="collab-member-role">{name}</span>
                    </div>
                    <span className={'status-chip ' + STATE_TONE[member.liveState]}>
                      {member.liveState === 'working' ? <LoaderCircle size={11} className="spin" /> : <i />}
                      {member.liveLabel}
                    </span>
                  </div>
                  <div className="collab-member-meta">
                    {member.activeTool && <span className="collab-tag info">调用 {member.activeTool}</span>}
                    {member.steps > 0 && <span className="collab-tag">{member.steps} 步</span>}
                    {member.changedFiles > 0 && <span className="collab-tag">{member.changedFiles} 文件</span>}
                    {member.subagentCount > 0 && (
                      <span className="collab-tag">
                        子代理 {member.activeSubagents > 0 ? `${member.activeSubagents} 运行 / ` : ''}{member.subagentCount}
                      </span>
                    )}
                    {latestSwitch && (
                      <span className="collab-tag brand" title={`原会话第 ${latestSwitch.round} 轮切换模型`}>
                        <Sparkles size={11} aria-hidden="true" />
                        {latestSwitch.from_model} <ArrowRight size={10} aria-hidden="true" /> {latestSwitch.to_model}
                      </span>
                    )}
                  </div>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {data.board.length > 0 && (
        <div className="collab-section">
          <div className="collab-section-head">
            <span className="section-eyebrow">
              <MessageSquareShare size={12} aria-hidden="true" /> 共享协作流
            </span>
            <span className="muted small">团队笔记、定向投递、交接建议与原会话切模型</span>
          </div>
          <ol className="collab-board" aria-label="共享协作流">
            {data.board.map(entry => {
              if (entry.kind === 'note') {
                return (
                  <li key={entry.id} className={'collab-entry kind-note' + (entry.noteKind === 'issue' ? ' warn' : '')}>
                    <div className="collab-entry-head">
                      <span className={'collab-tag ' + (entry.noteKind === 'issue' ? 'warn' : 'brand')}>
                        {entry.noteKindLabel}
                      </span>
                      <strong>{roleName(roles, entry.role)}</strong>
                      <span className="muted small">· {titleOf(entry.taskId)}</span>
                      {entry.mentionTargets.map(target => (
                        <span key={target} className="collab-tag info">{target}</span>
                      ))}
                      {entry.deliveredTo.length > 0 && (
                        <span className="collab-tag good" title={`已投递给：${entry.deliveredTo.join('、')}`}>
                          <CheckCircle2 size={11} aria-hidden="true" />
                          已送达 {entry.deliveredTo.length} 处
                        </span>
                      )}
                      {entry.ts && <time className="collab-time" dateTime={entry.ts}>{fmtTime(entry.ts)}</time>}
                    </div>
                    <p className="collab-entry-body">{entry.text}</p>
                  </li>
                )
              }
              if (entry.kind === 'model_switch') {
                return (
                  <li key={entry.id} className="collab-entry kind-switch">
                    <div className="collab-entry-head">
                      <span className="collab-tag brand">
                        <Sparkles size={11} aria-hidden="true" /> {entry.inSession ? '原会话切模型' : '模型接管'}
                      </span>
                      <strong>{roleName(roles, entry.role)}</strong>
                      <span className="muted small">· {titleOf(entry.taskId)}</span>
                      {entry.ts && <time className="collab-time" dateTime={entry.ts}>{fmtTime(entry.ts)}</time>}
                    </div>
                    <p className="collab-entry-body">
                      {entry.fromModel ? `${entry.fromModel} → ${entry.toModel}` : entry.toModel}
                      {entry.reason ? ` · 原因：${entry.reason}` : ''}
                    </p>
                  </li>
                )
              }
              return (
                <li key={entry.id} className="collab-entry kind-handoff warn">
                  <div className="collab-entry-head">
                    <span className="collab-tag warn">制作人交接复核</span>
                    <strong>{titleOf(entry.taskId)}</strong>
                    <span className="muted small">{entry.summary}</span>
                    {entry.ts && <time className="collab-time" dateTime={entry.ts}>{fmtTime(entry.ts)}</time>}
                  </div>
                  <p className="collab-entry-body">{entry.detail}</p>
                </li>
              )
            })}
          </ol>
        </div>
      )}

      {data.screenshots.length > 0 && (
        <div className="collab-section">
          <div className="collab-section-head">
            <span className="section-eyebrow">
              <Camera size={12} aria-hidden="true" /> 试玩画面演进时间线
            </span>
            <span className="muted small">按工程修订追踪各轮实机截图变化</span>
          </div>
          <ol className="collab-timeline" aria-label="试玩截图时间线">
            {data.screenshots.map(point => (
              <li key={point.evidenceId} className={'collab-shot-step' + (point.revisionChanged ? ' milestone' : '')}>
                <div className="collab-shot-meta">
                  <span className="collab-milestone-badge">
                    <Layers size={11} aria-hidden="true" />
                    版本 #{point.milestoneIndex}
                    {point.shortRevision && <code>{point.shortRevision}</code>}
                  </span>
                  <strong>{point.name}</strong>
                  <span className="collab-tag">{point.device === 'mobile' ? '手机' : '桌面'}</span>
                  <span className={'collab-tag ' + (point.ok ? 'good' : 'warn')}>
                    {point.ok ? '通过' : '发现问题'}
                    {point.totalChecks > 0 && ` · ${point.passedChecks}/${point.totalChecks}`}
                  </span>
                  {point.superseded && <span className="collab-tag">前序轮次</span>}
                  <span className="muted small">
                    {roleName(roles, point.role)} · {point.taskTitle}
                  </span>
                  {point.reportUrl && (
                    <ResourceLink href={point.reportUrl} target="_blank" className="collab-report-link">
                      查看报告
                    </ResourceLink>
                  )}
                </div>
                {point.visualSummary && <p className="collab-shot-summary">{point.visualSummary}</p>}
                <div className="collab-shot-strip">
                  {point.frames.map((frame, index) => (
                    <figure key={`${point.evidenceId}:${frame.file}:${index}`} className="collab-shot-card">
                      <ResourceLink href={frame.url} target="_blank" className="collab-shot-thumb" title={`${point.name} · ${frame.label || frame.file}`}>
                        <ResourceImage src={frame.url} alt={`${point.name} - ${frame.label || frame.file}`} loading="lazy" />
                      </ResourceLink>
                      <figcaption>
                        <span className="collab-shot-label">{frame.label || frame.file}</span>
                        {typeof frame.elapsed_ms === 'number' && (
                          <span className="collab-shot-time">
                            <Clock size={10} aria-hidden="true" />
                            {(frame.elapsed_ms / 1000).toFixed(1)}s
                          </span>
                        )}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  )
}
