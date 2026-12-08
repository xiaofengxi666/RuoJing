import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

type Confirm = (message: string) => Promise<boolean>
type Request = { message: string; resolve: (accepted: boolean) => void }
const ConfirmContext = createContext<Confirm | null>(null)

export function useConfirm(): Confirm {
  const confirm = useContext(ConfirmContext)
  if (!confirm) throw new Error('ConfirmProvider is required')
  return confirm
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const pending = useRef<Request | null>(null)
  const [request, setRequest] = useState<Request | null>(null)
  const confirm = useCallback<Confirm>(message => {
    if (pending.current) return Promise.resolve(false)
    return new Promise(resolve => {
      pending.current = { message, resolve }
      setRequest(pending.current)
    })
  }, [])
  const finish = (accepted: boolean) => {
    const current = pending.current
    pending.current = null
    setRequest(null)
    current?.resolve(accepted)
  }
  useEffect(() => () => {
    pending.current?.resolve(false)
    pending.current = null
  }, [])
  return <ConfirmContext.Provider value={confirm}>
    {children}
    {request && createPortal(<ConfirmDialog message={request.message} onDecision={finish} />, document.body)}
  </ConfirmContext.Provider>
}

function ConfirmDialog({ message, onDecision }: { message: string; onDecision: (accepted: boolean) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const title = useId()
  const description = useId()
  useLayoutEffect(() => {
    const element = dialog.current!
    const previous = document.activeElement
    element.showModal()
    cancel.current?.focus()
    return () => {
      element.close()
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus()
    }
  }, [])
  return <dialog ref={dialog} className="modal confirm-dialog" role="alertdialog" aria-modal="true"
    aria-labelledby={title} aria-describedby={description}
    onCancel={event => { event.preventDefault(); onDecision(false) }}
    onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}>
    <div className="modal-header"><strong id={title} className="modal-title">确认操作</strong></div>
    <div id={description} className="modal-body">{message}</div>
    <div className="modal-footer">
      <button ref={cancel} type="button" className="btn" onClick={() => onDecision(false)}>取消</button>
      <button type="button" className="btn primary" onClick={() => onDecision(true)}>确认</button>
    </div>
  </dialog>
}
