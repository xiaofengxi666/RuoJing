import { useEffect, useState } from 'react'
import { ChevronDown, Users } from 'lucide-react'
import { api, errMsg } from '../api'
import type { TeamProfile } from '../types'

export default function TeamSelector({ engine, value, onChange, disabled, onInvalid }: { engine: string; value: string; onChange: (value: string) => void; disabled?: boolean; onInvalid: (invalid: boolean) => void }) {
  const [items, setItems] = useState<TeamProfile[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let active = true
    const load = () => {
      setLoading(true)
      api.teams().then(items => { if (active) { setItems(items); setError('') } }).catch(e => { if (active) setError(errMsg(e)) }).finally(() => { if (active) setLoading(false) })
    }
    load(); window.addEventListener('focus', load)
    return () => { active = false; window.removeEventListener('focus', load) }
  }, [retry])
  const available = items.filter(item => item.enabled && item.engine === engine)
  const missing = !!value && !available.some(item => item.id === value)
  useEffect(() => { onInvalid(!!value && (loading || !!error || missing)) }, [value, loading, error, missing, onInvalid])
  return <>
    <label className="chip-select team-selector" title={error || '选择在专家菜单中创建的团队'}><Users size={14}/><select aria-label="选择专家团" value={value} disabled={disabled || loading} onChange={e => onChange(e.target.value)}><option value="">{loading ? '读取专家团…' : '默认专家团'}</option>{missing && <option value={value} disabled>{loading ? '读取已选团队…' : '所选团队不可用，请重选'}</option>}{available.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select><ChevronDown size={13}/></label>
    {error && <button type="button" className="team-selector-retry" title={error} disabled={disabled || loading} onClick={() => setRetry(value => value + 1)}>重试团队列表</button>}
  </>
}
