import { useEffect, useRef, useState } from 'react'
import { Plus, RefreshCw, Sparkles, Users } from 'lucide-react'
import { api, errMsg } from '../api'
import type { TeamProfile } from '../types'
import { useMeta } from '../meta'
import { engineShort, useToast } from '../ui'
import CreationSelect from './CreationSelect'
import TeamEditorDialog, { blankTeam } from './TeamEditorDialog'

export default function TeamSelector({ engine, value, onChange, disabled, onInvalid }: { engine: string; value: string; onChange: (value: string) => void; disabled?: boolean; onInvalid: (invalid: boolean) => void }) {
  const { engines, roles } = useMeta()
  const notify = useToast()
  const [items, setItems] = useState<TeamProfile[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [retry, setRetry] = useState(0)
  const [creating, setCreating] = useState(false)
  const loadId = useRef(0)
  useEffect(() => {
    let active = true
    const load = () => {
      const id = ++loadId.current
      setLoading(true)
      api.teams().then(items => { if (active && id === loadId.current) { setItems(items); setError('') } }).catch(e => { if (active && id === loadId.current) setError(errMsg(e)) }).finally(() => { if (active && id === loadId.current) setLoading(false) })
    }
    load(); window.addEventListener('focus', load)
    return () => { active = false; window.removeEventListener('focus', load) }
  }, [retry])
  const currentEngine = engines.find(item => item.id === engine)
  const available = items.filter(item => item.enabled && item.engine === engine)
  const missing = !!value && !available.some(item => item.id === value)
  useEffect(() => { onInvalid(!!value && (loading || !!error || missing)) }, [value, loading, error, missing, onInvalid])
  return <>
    <CreationSelect label="选择专家团" hint={`适用于 ${engineShort(engine)} 的创作团队`} icon={Users} value={value} onChange={onChange} disabled={disabled}
      options={[
        { value: '', label: '默认专家团', description: '由制作人按任务需要协调专家', icon: Sparkles },
        ...(missing ? [{ value, label: loading ? '读取已选团队…' : '所选团队不可用，请重选', disabled: true }] : []),
        ...available.map(item => ({ value: item.id, label: item.name, description: item.description || item.members.map(member => roles.find(role => role.id === member.role)?.name ?? member.role).join(' · '), badge: `${item.members.length} 人`, disabled: loading || !!error })),
      ]}
      note={error || (loading ? '正在读取你的专家团…' : !available.length ? '还没有适用的自定义团队，创建一支专属专家团吧。' : undefined)} warning={!!error}
      actions={[
        ...(error ? [{ label: '重试团队列表', icon: RefreshCw, disabled: loading, onClick: () => setRetry(value => value + 1) }] : []),
        { label: '添加专家团', description: '自由组合成员，定制分工与 Skill', icon: Plus, disabled: !currentEngine, onClick: () => setCreating(true) },
      ]}/>
    {error && <button type="button" className="team-selector-retry" title={error} disabled={disabled || loading} onClick={() => setRetry(value => value + 1)}>重试团队列表</button>}
    {creating && currentEngine && <TeamEditorDialog initial={blankTeam(currentEngine.id)} lockEngine useAfterSave onClose={() => setCreating(false)} onSaved={team => {
      ++loadId.current
      setItems(current => [team, ...current.filter(item => item.id !== team.id)])
      setLoading(false)
      setError('')
      setCreating(false)
      if (team.enabled) onChange(team.id)
      notify(team.enabled ? `已添加并选用「${team.name}」` : `已保存「${team.name}」，启用后即可选择`)
    }}/>}
  </>
}
