import type { KeyboardEvent } from 'react'
import type { LucideIcon } from 'lucide-react'
import './library.css'

type Props<Id extends string> = {
  label: string
  items: readonly { id: Id; label: string; icon: LucideIcon }[]
  counts: Record<Id, number>
  value: Id
  onChange: (id: Id) => void
}

export default function LibraryTabs<Id extends string>({ label, items, counts, value, onChange }: Props<Id>) {
  const navigate = (event: KeyboardEvent<HTMLDivElement>) => {
    const current = items.findIndex(item => item.id === value)
    let next: number
    switch (event.key) {
      case 'ArrowRight': next = (current + 1) % items.length; break
      case 'ArrowLeft': next = (current + items.length - 1) % items.length; break
      case 'Home': next = 0; break
      case 'End': next = items.length - 1; break
      default: return
    }
    event.preventDefault()
    event.currentTarget.querySelectorAll('button')[next].focus()
    onChange(items[next].id)
  }

  return <div className="library-tabs" role="tablist" aria-label={label} onKeyDown={navigate}>
    {items.map(({ id, label: title, icon: Icon }) => (
      <button key={id} type="button" role="tab" aria-selected={value === id} tabIndex={value === id ? 0 : -1} onClick={() => onChange(id)}>
        <Icon size={15} aria-hidden="true" />{title} <span className="count">{counts[id]}</span>
      </button>
    ))}
  </div>
}
