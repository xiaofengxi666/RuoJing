import { useRef } from 'react'
import { Search, X } from 'lucide-react'
import './studio-page.css'

type Props = {
  label: string
  placeholder: string
  value: string
  onChange: (value: string) => void
  onSubmit?: () => void
  clearLabel?: string
}

export default function StudioSearch({ label, placeholder, value, onChange, onSubmit, clearLabel = '清除搜索' }: Props) {
  const input = useRef<HTMLInputElement>(null)
  return <div className="studio-search">
    <Search size={15} aria-hidden="true" />
    <input ref={input} type="search" aria-label={label} placeholder={placeholder} value={value}
      onChange={event => onChange(event.target.value)}
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.nativeEvent.isComposing && value.trim()) onSubmit?.()
      }} />
    {value && <button type="button" className="icon-button tiny" aria-label={clearLabel}
      onClick={() => { onChange(''); input.current?.focus() }}><X size={14} /></button>}
  </div>
}
