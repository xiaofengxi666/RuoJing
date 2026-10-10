import { useEffect, useRef, useState } from 'react'
import { Code2, ExternalLink, Gamepad2, Maximize2, RotateCw } from 'lucide-react'
import { coreUrl } from '../api'
import type { Project } from '../types'
import type { Tab } from '../ui'

type Props = { project: Project; onRefresh: () => void; onOpenTab: (tab: Tab) => void }

export default function PlayPanel({ project, onRefresh, onOpenTab }: Props) {
  const [nonce, setNonce] = useState(0)
  const frame = useRef<HTMLIFrameElement>(null)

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

  const src = coreUrl(project.preview_url)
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
        <a className="secondary small" href={src} target="_blank" rel="noreferrer">
          <ExternalLink size={13} /> 新窗口打开
        </a>
      </div>
      <div className="play-stage">
        <iframe
          ref={frame}
          key={nonce}
          className="play-frame"
          src={nonce ? `${src}${sep}_r=${nonce}` : src}
          title="试玩"
          allow="autoplay; fullscreen; gamepad; cross-origin-isolated"
          allowFullScreen
        />
      </div>
    </div>
  )
}
