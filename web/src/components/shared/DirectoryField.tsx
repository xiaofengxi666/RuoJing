import { useId, useState } from 'react'
import { FolderOpen, LoaderCircle } from 'lucide-react'
import { errMsg } from '../../api'
import './directory-field.css'

export default function DirectoryField({ label, value, onChange, hint, disabled = false, placeholder = '留空使用应用管理的位置' }: {
  label: string; value: string; onChange: (value: string) => void; hint?: string; disabled?: boolean; placeholder?: string
}) {
  const id = useId()
  const [choosing, setChoosing] = useState(false)
  const [error, setError] = useState('')
  const nativePicker = window.ruojing?.selectDirectory
  const choose = async () => {
    if (!nativePicker || choosing) return
    setChoosing(true); setError('')
    try {
      const path = await nativePicker(value)
      if (path !== null) onChange(path)
    } catch (e) { setError(errMsg(e)) }
    finally { setChoosing(false) }
  }
  return <div className="directory-field">
    <label htmlFor={id}>{label}</label>
    <div className="directory-picker">
      <input id={id} value={value} disabled={disabled || choosing} maxLength={2000} spellCheck={false}
        aria-describedby={`${id}-hint`} placeholder={placeholder}
        onChange={event => { onChange(event.target.value); setError('') }}/>
      {nativePicker && <button type="button" disabled={disabled || choosing} onClick={choose}>
        {choosing ? <LoaderCircle size={15} className="spin"/> : <FolderOpen size={15}/>}选择文件夹
      </button>}
    </div>
    <p id={`${id}-hint`} className="hint">{hint}{!nativePicker && ' 请填写运行若境后端的电脑上的绝对路径。'}</p>
    {error && <p role="alert" className="error-box">{error}</p>}
  </div>
}
