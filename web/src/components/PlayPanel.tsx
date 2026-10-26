import { useEffect, useRef, useState } from 'react'
import { ChevronDown, Code2, ExternalLink, Gamepad2, Maximize2, RotateCw, Wrench, X } from 'lucide-react'
import { api, errMsg } from '../api'
import type { Project, IterationDraft } from '../types'
import IterationPanel from './IterationPanel'
import type { Tab } from '../ui'
import { fixRequest, MAX_ISSUES } from '../preview-issues'
import { usePreviewIssues } from '../preview-frame'
import './play-issues.css'

type Props = { project: Project; onRefresh: () => void; onOpenTab: (tab: Tab) => void; onAskFix?: (text: string) => void; onIterationDraft?: (draft: IterationDraft) => void }

export default function PlayPanel({ project, onRefresh, onOpenTab, onAskFix, onIterationDraft }: Props) {
  const [nonce, setNonce] = useState(0)
  const frame = useRef<HTMLIFrameElement>(null)
  const [src, setSrc] = useState('')
  const [previewRevision, setPreviewRevision] = useState('')
  const [error, setError] = useState('')
  const [issues, setIssues] = usePreviewIssues(project.id, src, nonce, frame)
  const [showIssues, setShowIssues] = useState(false)

  useEffect(() => {
    let active = true
    setSrc('')
    setPreviewRevision('')
    setError('')
    if (project.preview_url) (async () => {
      const before = await api.iterations(project.id)
      const result = await api.preview(project.id)
      const after = await api.iterations(project.id)
      if (before.current_revision !== after.current_revision) throw new Error('工程正在变化，请结束制作后重新加载试玩')
      if (active) { setSrc(result.url); setPreviewRevision(before.current_revision) }
    })().catch(e => { if (active) setError(errMsg(e)) })
    return () => { active = false }
  }, [project.id, project.preview_url, nonce])

  // 每次重新加载都从干净的错误列表开始。
  useEffect(() => { setShowIssues(false) }, [src, nonce])

  // Pick up a preview_url that may have appeared since the project was loaded.
  useEffect(() => {
    onRefresh()
  }, [onRefresh])

  if (!project.preview_url) {
    return (
      <div className="viewport">
        <div className="empty-viewport">
          <div className="orbital">
            <Gamepad2 size={34} strokeWidth={1.6} />
            <span />
            <span />
          </div>
          <h2>做好之后，就在这里试玩。</h2>
          <p>
            {project.engine === 'web'
              ? '网页小游戏会在网页工程师完成后自动生成预览。'
              : '请在工程页运行或导出 Web 版本，导出后即可在这里试玩。'}
          </p>
          <div className="empty-actions">
            <button className="secondary" onClick={onRefresh}>
              <RotateCw size={14} /> 重新检查
            </button>
            {project.engine !== 'web' && (
              <button className="primary" onClick={() => onOpenTab('workspace')}>
                <Code2 size={14} /> 去工程页导出
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }

  const sep = src.includes('?') ? '&' : '?'

  return (
    <div className="play-panel">
      <div className="panel-toolbar">
        <span className="status-chip good">
          <i />
          可试玩
        </span>
        <span className="toolbar-hint ellipsis">{project.preview_url}</span>
        <span className="grow" />
        <button className="text-button" onClick={() => setNonce((n) => n + 1)}>
          <RotateCw size={13} /> 重新加载
        </button>
        <button className="text-button" onClick={() => frame.current?.requestFullscreen?.()}>
          <Maximize2 size={13} /> 全屏
        </button>
        {src && <a className="secondary small" href={src} target="_blank" rel="noreferrer">
          <ExternalLink size={13} /> 新窗口打开
        </a>}
      </div>
      {issues.length > 0 && (
        <div className="play-issues" role="alert">
          <div className="play-issues-bar">
            <span className="play-issues-count">{issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : issues.length} 个运行错误</span>
            <span className="play-issues-first ellipsis">{issues[0].message}</span>
            <button type="button" className="text-button" aria-expanded={showIssues} onClick={() => setShowIssues((v) => !v)}>
              详情<ChevronDown size={13} className={showIssues ? 'flip' : ''} />
            </button>
            {onAskFix && <button type="button" className="primary small" onClick={() => onAskFix(fixRequest(issues))}>
              <Wrench size={13} />让专家修复
            </button>}
            <button type="button" className="icon-button" aria-label="清除错误" onClick={() => setIssues([])}><X size={14} /></button>
          </div>
          {showIssues && <ol className="play-issues-list">
            {issues.map((issue) => (
              <li key={`${issue.message}|${issue.source}|${issue.line}`}>
                <code>{issue.message}</code>
                {issue.source && <small>{issue.source}{issue.line ? `:${issue.line}` : ''}{issue.count > 1 ? ` · ${issue.count} 次` : ''}</small>}
              </li>
            ))}
          </ol>}
        </div>
      )}
      <div className="play-stage">
        {src ? <iframe
          ref={frame}
          key={nonce}
          className="play-frame"
          src={nonce ? `${src}${sep}_r=${nonce}` : src}
          title="试玩"
          sandbox="allow-scripts allow-same-origin allow-pointer-lock"
          referrerPolicy="no-referrer"
          allow="autoplay; fullscreen; gamepad; cross-origin-isolated"
          allowFullScreen
        /> : <p role="status">{error || '正在准备试玩…'}</p>}
      </div>
      <IterationPanel key={project.id} project={project} revision={previewRevision} onDraft={onIterationDraft}/>
    </div>
  )
}
