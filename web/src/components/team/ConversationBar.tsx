import { useEffect, useRef } from 'react'
import { LoaderCircle, Maximize2, MessageSquare, Minimize2, Plus, RefreshCw } from 'lucide-react'
import type { ConversationList } from '../../types'

export default function ConversationBar({ chats, selected, busy, disabled, onSelect, onCreate, onReload, focused, onFocusChange }: {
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
    <div className="conversation-controls">
      <MessageSquare size={17} aria-hidden="true" />
      <label>
        <span className="sr-only">当前聊天</span>
        <select value={selected ?? ''} disabled={disabled || busy || !chats} onChange={event => onSelect(event.target.value)}>
          {!selected && <option value="">{busy ? '正在读取聊天…' : '聊天暂时无法加载'}</option>}
          {chats?.items.map(item => <option key={item.id} value={item.id}>{item.title} · {item.run_count} 轮</option>)}
        </select>
      </label>
      <button type="button" className="secondary small" disabled={disabled || busy || !selected} onClick={onCreate}
        title="开始新话题，继承当前聊天摘要和项目背景">
        {busy ? <LoaderCircle size={14} className="spin" /> : <Plus size={14} />}新聊天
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
    {chat?.inherited_from && <p>已继承「{chat.inherited_from}」的交接摘要。</p>}
  </section>
}
