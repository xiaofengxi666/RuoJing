import { Search, X } from 'lucide-react'
import { useRef, type ReactNode } from 'react'

type Props = {
  children: ReactNode
  searchLabel: string
  placeholder?: string
  query: string
  onQuery: (value: string) => void
  actions?: ReactNode
}

export default function CatalogToolbar({ children, searchLabel, placeholder, query, onQuery, actions }: Props) {
  const input = useRef<HTMLInputElement>(null)
  return <div className="store-toolbar">
    {children}
    <div className="store-search-tools">
      <div className="store-search">
        <Search size={16} aria-hidden="true"/>
        <input ref={input} aria-label={searchLabel} placeholder={placeholder ?? searchLabel} value={query} onChange={event => onQuery(event.target.value)}/>
        {query && <button type="button" aria-label="清除搜索" onClick={() => { onQuery(''); input.current?.focus() }}><X size={14}/></button>}
      </div>
      {actions}
    </div>
  </div>
}
