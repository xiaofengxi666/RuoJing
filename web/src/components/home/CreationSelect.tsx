import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, type LucideIcon } from 'lucide-react'
import './creation-select.css'

type Option<T extends string> = {
  value: T
  label: string
  description?: string
  icon?: LucideIcon
  badge?: string
  tone?: 'ready' | 'warning'
  disabled?: boolean
}
type Action = { label: string; description?: string; icon: LucideIcon; onClick: () => void; disabled?: boolean }
type Props<T extends string> = {
  label: string
  hint?: string
  value: T
  options: Option<T>[]
  icon: LucideIcon
  placeholder?: string
  disabled?: boolean
  onChange: (value: T) => void
  actions?: Action[]
  note?: string
  warning?: boolean
}

export default function CreationSelect<T extends string>({ label, hint, value, options, icon: Icon, placeholder, disabled, onChange, actions = [], note, warning }: Props<T>) {
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState<CSSProperties>({})
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const lastOnOpen = useRef(false)
  const id = useId()
  const selected = options.find(option => option.value === value)
  const close = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) trigger.current?.focus({ preventScroll: true })
  }

  useEffect(() => { if (disabled) setOpen(false) }, [disabled])

  useLayoutEffect(() => {
    if (!open) return
    const place = () => {
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const width = Math.min(320, window.innerWidth - 24)
      const below = window.innerHeight - anchor.bottom - 20
      const above = anchor.top - 20
      const list = panel.current?.querySelector('.creation-select-options')
      const height = Math.min((panel.current?.scrollHeight ?? 360) + (list ? list.scrollHeight - list.clientHeight : 0), 500)
      const upwards = below < height && above > below
      setPosition({ width, left: Math.max(12, Math.min(anchor.left, window.innerWidth - width - 12)),
        top: upwards ? undefined : anchor.bottom + 8,
        bottom: upwards ? window.innerHeight - anchor.top + 8 : undefined,
        maxHeight: Math.max(100, Math.min(500, upwards ? above : below)),
      })
    }
    place()
    const outside = (event: PointerEvent | FocusEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !trigger.current?.contains(target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    const observer = new ResizeObserver(place)
    if (panel.current) observer.observe(panel.current)
    const composer = trigger.current?.closest('.hero-composer')
    if (composer) observer.observe(composer)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
      observer.disconnect()
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const items = panel.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)')
    const current = panel.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]:not(:disabled)')
    const target = current ?? (lastOnOpen.current ? items?.[items.length - 1] : items?.[0])
    ;(target ?? panel.current)?.focus({ preventScroll: true })
  }, [open])

  const keyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return }
    // Restore the trigger before the browser moves focus to the next toolbar control.
    if (event.key === 'Tab') { close(true); return }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const items = Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)') ?? [])
    if (!items.length) return
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : event.key === 'ArrowDown' ? (index + 1) % items.length : index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length
    items[next]?.focus()
  }

  return <>
    <button ref={trigger} type="button" className="creation-select-trigger" aria-label={`${label}：${selected?.label ?? placeholder ?? '请选择'}`} title={label}
      aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} disabled={disabled}
      onClick={() => { lastOnOpen.current = false; setOpen(current => !current) }}
      onKeyDown={event => {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); lastOnOpen.current = event.key === 'ArrowUp'; setOpen(true) }
        if (event.key === 'Escape') close()
      }}>
      <Icon size={15}/><span>{selected?.label ?? placeholder ?? '请选择'}</span><ChevronDown size={13} className="creation-select-chevron"/>
    </button>
    {open && createPortal(<div ref={panel} id={id} className="creation-select-panel" role="menu" aria-label={label} tabIndex={-1} style={position} onKeyDown={keyboard}>
      <div className="creation-select-heading" role="presentation"><span className="creation-select-symbol"><Icon size={18}/></span><div><strong>{label}</strong>{hint && <small>{hint}</small>}</div></div>
      <div className="creation-select-options" role="group" aria-label={label}>
        {options.map(option => {
          const OptionIcon = option.icon ?? Icon
          return <button type="button" role="menuitemradio" aria-checked={option.value === value} tabIndex={-1} disabled={option.disabled} key={option.value}
            className="creation-select-option" onClick={() => { close(true); onChange(option.value) }}>
            <span className="creation-select-option-icon"><OptionIcon size={17}/></span>
            <span className="creation-select-copy"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>
            {option.badge && <span className={'creation-select-badge ' + (option.tone ?? '')}>{option.tone && <i/>}{option.badge}</span>}
            <span className="creation-select-check">{option.value === value && <Check size={15}/>}</span>
          </button>
        })}
      </div>
      {note && <p className={'creation-select-note' + (warning ? ' warning' : '')} role={warning ? 'alert' : 'status'}>{note}</p>}
      {!!actions.length && <div className="creation-select-actions" role="group" aria-label="更多操作">{actions.map(action => <button type="button" role="menuitem" tabIndex={-1} key={action.label} disabled={action.disabled} onClick={() => { close(true); action.onClick() }}>
        <span className="creation-select-action-icon"><action.icon size={17}/></span><span className="creation-select-copy"><strong>{action.label}</strong>{action.description && <small>{action.description}</small>}</span>
      </button>)}</div>}
    </div>, document.body)}
  </>
}
