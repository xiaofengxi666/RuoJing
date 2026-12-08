import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Search } from 'lucide-react'
import { api, errMsg } from '../../api'
import { RunHistoryPages } from '../../run-history'
import type { ConversationSearchPage } from '../../types'
import { fmtRelative } from '../../ui'

const fieldLabel: Record<string, string> = { prompt: '需求', summary: '总结', plan: '计划', error: '错误', steering: '补充要求' }

type Props = { projectId: string; chatId: string; selected: string | null; onSelect: (id: string) => void }

export default function ConversationSearch({ children, ...props }: Props & { children: ReactNode }) {
  const [text, setText] = useState('')
  const query = text.trim()
  return <>
    <label className="chat-history-search">
      <Search size={15} aria-hidden="true" />
      <input type="search" aria-label="搜索本聊天记录" placeholder="搜索本聊天记录" value={text} maxLength={200}
        onChange={event => setText(event.target.value)} />
    </label>
    {query ? <SearchResults key={query} {...props} query={query} /> : children}
  </>
}

function SearchResults({ projectId, chatId, selected, onSelect, query }: Props & { query: string }) {
  const pages = useMemo(() => new RunHistoryPages(cursor => api.searchConversation(projectId, chatId, query, cursor)), [projectId, chatId, query])
  const [items, setItems] = useState<ConversationSearchPage['items']>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  async function load(first: boolean) {
    setLoading(true)
    setError('')
    try {
      const page = await pages.load(first)
      if (page) setItems(current => first ? page.items : [...new Map([...current, ...page.items].map(hit => [hit.id, hit])).values()])
    } catch (failure) { setError(errMsg(failure)) }
    finally { setLoading(false) }
  }

  useEffect(() => {
    const timer = window.setTimeout(() => { void load(true) }, 220)
    return () => { window.clearTimeout(timer); pages.invalidate() }
  }, [pages])

  return <div className="version-list" aria-label="聊天搜索结果" aria-busy={loading}>
    {items.map(hit => <button type="button" key={hit.id} className={'version-item' + (hit.id === selected ? ' current-version' : '')}
      aria-pressed={hit.id === selected} onClick={() => onSelect(hit.id)}>
      <span className="version-dot" />
      <span className="version-content">
        <span className="label-row"><strong>{fieldLabel[hit.field]}</strong><small>{fmtRelative(hit.created_at)}</small></span>
        {hit.field !== 'prompt' && <span className="version-prompt">{hit.prompt}</span>}
        <span className="chat-search-excerpt">{hit.excerpt}</span>
      </span>
    </button>)}
    {loading && <p className="muted" role="status">正在搜索…</p>}
    {!loading && !error && !items.length && <p className="muted" role="status">本聊天没有匹配记录</p>}
    {error && <p className="muted" role="alert">{error}</p>}
    {(pages.cursor || error) && <button type="button" className="btn" disabled={loading} onClick={() => void load(!pages.cursor)}>
      {error ? '重试搜索' : '更多搜索结果'}
    </button>}
  </div>
}
