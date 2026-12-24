import { useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { ChevronRight, LoaderCircle, Maximize2, MessageSquare, Minimize2, PanelRight, Plus, RefreshCw, Search, SquarePen } from 'lucide-react'
import type { ConversationList } from '../../types'

export type ChatNavigation = {
  chatList: HTMLDivElement | null
  sidebarToggle: ReactNode
  closeSidebar: () => void
  inbox: ReactNode
}
export type ChatWorkspace = ChatNavigation & {
  compact: boolean
  connected: boolean
  controls: ReactNode
  verification: (runId: string | undefined, actions: HTMLDivElement | null) => ReactNode
}

export default function ConversationBar({ chats, selected, busy, disabled, onSelect, onCreate, onReload, focused, onFocusChange,
  workspace, projectName, details, onDetails, onSearch }: {
  workspace?: ChatWorkspace
  projectName: string
  details: boolean
  onDetails: () => void
  onSearch: () => void
  chats: ConversationList | null
  selected: string | null
  busy: boolean
  disabled: boolean
  onSelect: (id: string) => void
  onCreate: () => void
  onReload: () => void
  focused: boolean
  onFocusChange: (focused: boolean) => void
}) {
  const chat = chats?.items.find(item => item.id === selected)
  const focusButton = useRef<HTMLButtonElement>(null)
  const focusLabel = focused ? '退出专注' : '专注模式'

  useEffect(() => {
    if (!focused) return
    const exitOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || event.repeat) return
      if (document.activeElement?.closest('dialog, [role="dialog"], [role="menu"]')) return
      onFocusChange(false)
      focusButton.current?.focus({ preventScroll: true })
    }
    window.addEventListener('keydown', exitOnEscape)
    return () => window.removeEventListener('keydown', exitOnEscape)
  }, [focused, onFocusChange])

  return <section className="conversation-bar" aria-label="项目聊天">
    {workspace?.chatList && createPortal(<nav aria-label="本项目聊天" className="chat-list">
      <div className="chat-list-actions">
        <button disabled={disabled || busy || !selected} onClick={() => { workspace.closeSidebar(); onCreate() }}
          title="继承当前聊天摘要和项目背景"><SquarePen size={16}/>新聊天</button>
        <button disabled={!selected} aria-label="搜索本聊天记录" title="搜索本聊天记录" onClick={() => { workspace.closeSidebar(); onSearch() }}><Search size={15}/></button>
      </div>
      {chats?.items.map(item => <button key={item.id} aria-current={item.id === selected ? 'page' : undefined}
        disabled={disabled || busy} title={item.title + ' · ' + item.run_count + ' 轮'}
        onClick={() => { workspace.closeSidebar(); onSelect(item.id) }}>
        <MessageSquare size={15}/><span>{item.title}</span>
        {item.status && ['running', 'planning', 'queued', 'awaiting_approval', 'interrupted'].includes(item.status) &&
          <i className={'chat-signal ' + item.status} />}
      </button>)}
    </nav>, workspace.chatList)}
    {!focused && workspace?.sidebarToggle}
    <div className="conversation-controls">
      {workspace ? <span className="chat-project-name" title={projectName}><span>{projectName}</span><ChevronRight size={14}/></span> : <MessageSquare size={17} aria-hidden="true" />}
      <label>
        <span className="sr-only">当前聊天</span>
        <select title={chat?.title} value={selected ?? ''} disabled={disabled || busy || !chats} onChange={event => onSelect(event.target.value)}>
          {!selected && <option value="">{busy ? '正在读取聊天…' : '聊天暂时无法加载'}</option>}
          {chats?.items.map(item => <option key={item.id} value={item.id}>{item.title} · {item.run_count} 轮</option>)}
        </select>
      </label>
      <button type="button" aria-label="新聊天" className="secondary small conversation-new" disabled={disabled || busy || !selected} onClick={onCreate}
        title="开始新话题，继承当前聊天摘要和项目背景">
        {busy ? <LoaderCircle size={14} className="spin" /> : workspace ? <SquarePen size={17}/> : <Plus size={14} />}<span>新聊天</span>
      </button>
      {!selected && !busy && <button type="button" className="secondary small" onClick={onReload}>
        <RefreshCw size={14} />重试
      </button>}
      <button ref={focusButton} type="button" className="secondary small conversation-focus" aria-label={focusLabel}
        title={focused ? '退出专注（Esc）' : focusLabel} onClick={() => onFocusChange(!focused)}>
        {focused ? <Minimize2 size={14} aria-hidden="true" /> : <Maximize2 size={14} aria-hidden="true" />}
        <span>{focusLabel}</span>
      </button>
    </div>
    {workspace && !focused && <>
      {!workspace.connected && <span className="chat-offline" role="status">重连中</span>}
      {workspace.inbox}
      <button className="chat-details-toggle" aria-controls="chat-details" aria-expanded={details} aria-label="制作详情" title="制作详情" onClick={onDetails}>
        <PanelRight size={17}/><span>制作详情</span>
      </button>
      {workspace.controls}
    </>}
    {!workspace && chat?.inherited_from && <p>已继承「{chat.inherited_from}」的交接摘要。</p>}
  </section>
}
