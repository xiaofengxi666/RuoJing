import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export default function ChatInspector({ open, compact, onClose, children }: {
  open: boolean; compact: boolean; onClose: () => void; children: ReactNode
}) {
  const panel = useRef<HTMLElement>(null)
  const dismiss = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    if (compact) dismiss.current?.focus({ preventScroll: true })
    const keyboard = (event: KeyboardEvent) => {
      const current = document.activeElement
      const modal = current?.closest('dialog, [role="dialog"], [role="alertdialog"], [role="menu"], :popover-open')
      if (event.defaultPrevented || event.isComposing || (modal && modal !== panel.current)) return
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
        previous?.focus({ preventScroll: true })
      }
      if (!compact || event.key !== 'Tab') return
      const items = Array.from(panel.current?.querySelectorAll<HTMLElement>(
        'button:enabled, input:enabled, a[href], summary, select:enabled, textarea:enabled, [tabindex="0"]'
      ) ?? []).filter(el => el.getClientRects().length)
      const end = event.shiftKey ? items[0] : items.at(-1)
      if (current === end || !panel.current?.contains(current)) {
        event.preventDefault()
        const next = event.shiftKey ? items.at(-1) : items[0]
        next?.focus()
      }
    }
    window.addEventListener('keydown', keyboard)
    return () => window.removeEventListener('keydown', keyboard)
  }, [open, compact, onClose])

  return <>
    {open && compact && <button className="chat-details-backdrop" tabIndex={-1} aria-label="收起制作详情" onClick={onClose}/>}
    <aside ref={panel} className="inspector" id="chat-details" aria-label="制作详情" hidden={!open}
      role={compact ? 'dialog' : undefined} aria-modal={compact || undefined}>
      <div className="chat-details-head">
        <strong>制作详情</strong>
        <button ref={dismiss} className="icon-button" aria-label="关闭制作详情" onClick={onClose}><X size={17}/></button>
      </div>
      {children}
    </aside>
  </>
}
