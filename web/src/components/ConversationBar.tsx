import { LoaderCircle, MessageSquare, Plus, RefreshCw } from 'lucide-react'
import type { ConversationList } from '../types'

export default function ConversationBar({ chats, selected, busy, disabled, onSelect, onCreate, onReload }: {
  chats: ConversationList | null
  selected: string | null
  busy: boolean
  disabled: boolean
  onSelect: (id: string) => void
  onCreate: () => void
  onReload: () => void
}) {
  const chat = chats?.items.find(item => item.id === selected)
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
    </div>
    {chat && <p>{chat.inherited_from ? `已继承「${chat.inherited_from}」的交接摘要。` : ''}
      继续发送会接续本聊天，重新打开项目可恢复。
    </p>}
  </section>
}
