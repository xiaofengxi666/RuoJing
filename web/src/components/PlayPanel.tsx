import { useEffect, useRef, useState } from 'react'
import { Code2, ExternalLink, Gamepad2, Maximize2, RotateCw } from 'lucide-react'
import { api, errMsg } from '../api'
import type { Project } from '../types'
import type { Tab } from '../ui'

type Props = { project: Project; onRefresh: () => void; onOpenTab: (tab: Tab) => void }

export default function PlayPanel({ project, onRefresh, onOpenTab }: Props) {
  const [nonce, setNonce] = useState(0)
  const frame = useRef<HTMLIFrameElement>(null)
  const [src, setSrc] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    setSrc('')
    setError('')
    if (project.preview_url) api.preview(project.id).then(result => {
      if (active) setSrc(result.url)
    }).catch(e => { if (active) setError(errMsg(e)) })
    return () => { active = false }
  }, [project.id, project.preview_url, nonce])

  useEffect(() => {
    if (!src) return
    let count = 0
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== new URL(src).origin) return
      const data = event.data
      if (!data || data.type !== 'ruojing.preview.console' || !['error', 'warn'].includes(data.level)) return
      if (typeof data.message !== 'string' || count++ >= 200) return
      void api.previewConsole(project.id, {
        level: data.level, message: data.message.slice(0, 2000),
        source: typeof data.source === 'string' ? data.source.slice(0, 500) : '',
        line: Number.isSafeInteger(data.line) && data.line >= 0 ? Math.min(data.line, 10_000_000) : 0,
      }).catch(() => {})
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [src, project.id, nonce])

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
              : 'Godot 项目请在工程页运行或导出 Web 版本，导出后即可在这里试玩。'}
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
    </div>
  )
}
