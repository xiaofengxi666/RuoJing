import { Suspense, useEffect } from 'react'
import { LoaderCircle, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import type { Subscribe } from '../../events'
import type { CapabilitySettings, Project, ProjectChatSelection } from '../../types'
import type { Tab } from '../../ui'
import TeamPanel from '../team/TeamPanel'

type Props = {
  project: Project
  subscribe: Subscribe
  initialRunId?: string
  chatFocused: boolean
  onChatFocusChange: (focused: boolean) => void
  onChatSelected: (chat: ProjectChatSelection) => void
  onOpenRun: (runId?: string) => void
  onOpenTab: (tab: Tab) => void
  onConfigure: (section: CapabilitySettings) => void
  onClose: () => void
}

export default function CanvasConversationDrawer({ project, subscribe, initialRunId, chatFocused, onChatFocusChange,
  onChatSelected, onOpenRun, onOpenTab, onConfigure, onClose }: Props) {
  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented || (event.target instanceof Element && event.target.closest('[role="dialog"], [role="alertdialog"]'))) return
      event.stopPropagation()
      onClose()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [onClose])

  return createPortal(
    <aside className="cv-conversation-drawer" aria-label={`${project.name}项目对话`}>
      <header className="cv-conversation-header">
        <span className="cv-conversation-title"><strong>{project.name}</strong><small>项目对话</small></span>
        <button className="icon-btn" onClick={onClose} title="关闭项目对话" aria-label="关闭项目对话"><X size={18} /></button>
      </header>
      <div className="cv-conversation-body">
      <Suspense fallback={<div className="cv-conversation-loading"><LoaderCircle size={16} className="spin" />正在打开项目对话…</div>}>
        <TeamPanel project={project} subscribe={subscribe} onChatSelected={onChatSelected}
          chatFocused={chatFocused} onChatFocusChange={onChatFocusChange}
          initialRunId={initialRunId} onOpenRun={onOpenRun} onOpenTab={onOpenTab} onConfigure={onConfigure} />
      </Suspense>
      </div>
    </aside>,
    document.body,
  )
}
