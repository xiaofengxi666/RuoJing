import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'

type Props = {
  title: ReactNode
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
  fullWindow?: boolean
  portal?: boolean
  headerActions?: ReactNode
  className?: string
}

export default function Modal({ title, onClose, children, footer, wide, fullWindow, portal, headerActions, className = '' }: Props) {
  const titleId = useId()
  const dialog = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const focusable = () => Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]') ?? []).filter(el => el.getClientRects().length)
    if (!dialog.current?.contains(document.activeElement)) (focusable()[0] ?? dialog.current)?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (document.activeElement?.closest('[role="dialog"], [role="alertdialog"]') !== dialog.current) return
      if (e.key === 'Escape' && document.fullscreenElement) return
      if (e.key === 'Escape') { e.stopPropagation(); close.current() }
      if (e.key !== 'Tab') return
      const items = focusable(), first = items[0], last = items.at(-1)
      if (!first) { e.preventDefault(); return }
      if (e.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) { e.preventDefault(); last?.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); if (previous?.isConnected) previous.focus() }
  }, [])

  const content = (
    <div className={'modal-backdrop' + (fullWindow ? ' full-window-backdrop' : '')} onMouseDown={(e) => !fullWindow && e.target === e.currentTarget && onClose()}>
      <div ref={dialog} className={'modal' + (wide ? ' wide' : '') + ' ' + className} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className="modal-header">
          <div className="modal-title" id={titleId}>{title}</div>
          {headerActions}
          <button className="icon-btn" onClick={onClose} title="关闭" aria-label="关闭弹窗">
            <X size={18} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  )
  return fullWindow || portal ? createPortal(content, document.body) : content
}
