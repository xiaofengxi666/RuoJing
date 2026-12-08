import { cloneElement, isValidElement, useId, useState, type ReactNode } from 'react'
import { AlertCircle, Eye, EyeOff, LoaderCircle } from 'lucide-react'
export { useUnsavedWorkspace as useUnsaved } from '../../useWorkspaceRouter'

export function Group({ title, description, children, aside }: { title: string; description?: string; children: ReactNode; aside?: ReactNode }) {
  return <section className="preferences-group"><div className="preferences-group-head"><div><h3>{title}</h3>{description && <p>{description}</p>}</div>{aside}</div><div className="preferences-fields">{children}</div></section>
}
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  const id = useId()
  return <div className="pref-field"><span id={id}>{label}</span>{isValidElement<{ 'aria-labelledby'?: string; 'aria-label'?: string }>(children) && !children.props['aria-label'] ? cloneElement(children, { 'aria-labelledby': id }) : children}{hint && <small>{hint}</small>}</div>
}
export function Toggle({ label, hint, checked, onChange, disabled }: { label: string; hint?: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return <label className="pref-toggle"><span><strong>{label}</strong>{hint && <small>{hint}</small>}</span><input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={e => onChange(e.target.checked)} /><i aria-hidden="true" /></label>
}
export function Failure({ error, retry }: { error: string; retry?: () => void }) {
  return <div className="pref-error" role="alert"><AlertCircle size={16}/><span>{error}</span>{retry && <button className="btn small" onClick={retry}>重试</button>}</div>
}
export function Loading() { return <div className="pref-empty" role="status"><LoaderCircle className="spin" size={22}/>正在读取…</div> }
export function Secret({ value, onChange, 'aria-labelledby': labelledBy }: { value: string; onChange: (v: string) => void; 'aria-labelledby'?: string }) {
  const [show, setShow] = useState(false)
  const masked = value === '***'
  return <div className="pref-secret"><input aria-labelledby={labelledBy} type={show ? 'text' : 'password'} autoComplete="off" value={masked ? '' : value} placeholder={masked ? '已保存密钥，输入以替换' : '输入 API Key'} onChange={e => onChange(e.target.value)} />{masked && <span className="pref-secret-status">已保存</span>}<button type="button" aria-label={show ? '隐藏密钥' : '显示密钥'} onClick={() => setShow(!show)}>{show ? <EyeOff size={16}/> : <Eye size={16}/>}</button>{value && <button type="button" onClick={() => onChange('')}>清除</button>}</div>
}
