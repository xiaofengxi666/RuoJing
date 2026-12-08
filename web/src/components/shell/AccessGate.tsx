import { useEffect, useState, type ReactNode } from 'react'
import { api, API_BASE, errMsg } from '../../api'
import { accessHeaders, setAccessToken } from '../../access'
import './access.css'

export default function AccessGate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false)
  const [checking, setChecking] = useState(true)
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    const expired = () => { setReady(false); setError('后端会话已失效，请重新连接。') }
    window.addEventListener('ruojing:unauthorized', expired)
    if (accessHeaders().Authorization) {
      api.getSettings().then(() => { if (active) setReady(true) }).catch(() => {}).finally(() => { if (active) setChecking(false) })
    } else {
      setChecking(false)
    }
    return () => { active = false; window.removeEventListener('ruojing:unauthorized', expired) }
  }, [])
  if (ready) return children
  return <main className="access-gate"><form onSubmit={async event => {
    event.preventDefault()
    setChecking(true); setError('')
    try {
      const response = await fetch(API_BASE + '/api/access/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: code.trim() }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || '连接失败')
      setAccessToken(result.token)
      await api.getSettings()
      setCode(''); setReady(true)
    } catch (e) { setError(errMsg(e)) } finally { setChecking(false) }
  }}>
    <h1>连接若境</h1><p>请输入后端启动终端中显示的本次配对码。桌面版通常会自动连接。</p>
    <label htmlFor="pair-code">本机配对码</label>
    <input id="pair-code" autoComplete="off" type="password" value={code} onChange={e => setCode(e.target.value)} disabled={checking} required />
    <button className="primary" disabled={checking || !code.trim()}>{checking ? '正在连接…' : '连接'}</button>
    {error && <p role="alert">{error}</p>}
  </form></main>
}
