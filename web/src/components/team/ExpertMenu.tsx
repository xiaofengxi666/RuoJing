import { useEffect, useRef, useState } from 'react'
import { Plus, RefreshCw, Sparkles, User, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { Role, RunMode, TeamProfile } from '../../types'
import { useMeta } from '../../meta'
import { useToast } from '../../ui'
import TeamEditorDialog, { blankTeam } from './TeamEditorDialog'
import { ComposerChip, type PlusEntry } from './ComposerPlusMenu'

type Options = {
  engine: string
  mode: RunMode
  role: string
  teamId: string
  experts: Role[]
  disabled?: boolean
  onMode: (mode: RunMode) => void
  onRole: (role: string) => void
  onTeam: (teamId: string, team?: TeamProfile) => void
}

/** 「+」菜单里的「专家」二级面板：默认/自定义专家团与单个专家合并为一个选择。 */
export function useExpertMenu({ engine, mode, role, teamId, experts, disabled, onMode, onRole, onTeam }: Options) {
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
  const team = available.find(item => item.id === teamId)
  const missing = !!teamId && !team
  const teamIssue = !!teamId && (loading || !!error || missing)
  const expertName = experts.find(item => item.id === role)?.name ?? role
  const chooseTeam = (id: string, selected?: TeamProfile) => { onMode('team'); onTeam(id, selected) }

  const entry: PlusEntry = {
    kind: 'submenu', id: 'experts', label: '创作模式', icon: Users, searchPlaceholder: '搜索模式、专家团或专家…',
    value: mode === 'agent' ? '单智能体' : mode === 'auto' ? '自动安排' : mode === 'expert' ? expertName : team?.name ?? '默认专家团',
    groups: [
      { title: '按需求安排', options: [
        { id: 'agent', label: '单智能体', description: '一个智能体独立制作与自测，节省专家规划和交接 Token', icon: User,
          checked: mode === 'agent', onSelect: () => { onMode('agent'); onTeam('') } },
        { id: 'auto', label: '自动安排', description: '局部任务交给一名专家，复杂制作安排专家团；保留验收', icon: Sparkles,
          checked: mode === 'auto', onSelect: () => { onMode('auto'); onTeam('') } },
      ] },
      { title: '专家团协作', options: [
        { id: 'team:', label: '默认专家团', description: '由制作人按任务需要协调专家', icon: Sparkles, checked: mode === 'team' && !teamId, onSelect: () => chooseTeam('') },
        ...available.map(item => ({ id: `team:${item.id}`, label: item.name, icon: Users, badge: `${item.members.length} 人`, disabled: loading || !!error,
          description: item.description || item.members.map(member => roles.find(r => r.id === member.role)?.name ?? member.role).join(' · '),
          checked: mode === 'team' && teamId === item.id, onSelect: () => chooseTeam(item.id, item) })),
      ] },
      { title: '单个专家', options: experts.filter(expert => !expert.engines?.length || expert.engines.includes(engine)).map(expert => ({ id: `expert:${expert.id}`, label: expert.name, description: expert.description || expert.title, icon: User,
        checked: mode === 'expert' && role === expert.id, onSelect: () => { onMode('expert'); onRole(expert.id) } })) },
    ],
    note: error || (loading ? '正在读取你的专家团…' : !available.length ? '还没有适用的自定义团队，创建一支专属专家团吧。' : undefined), warning: !!error,
    actions: [
      ...(error ? [{ label: '重试团队列表', icon: RefreshCw, disabled: loading, onClick: () => setRetry(value => value + 1) }] : []),
      { label: '添加专家团', icon: Plus, disabled: !currentEngine, onClick: () => setCreating(true) },
    ],
  }

  const chip = mode === 'agent'
    ? <ComposerChip icon={User} kind="模式" label="单智能体" disabled={disabled} onRemove={() => onMode('team')}/>
    : mode === 'auto'
    ? <ComposerChip icon={Sparkles} kind="协作" label="自动安排" disabled={disabled} onRemove={() => onMode('team')}/>
    : mode === 'expert'
    ? <ComposerChip icon={User} kind="专家" label={expertName || '未选择'} disabled={disabled} onRemove={() => onMode('team')}/>
    : teamId ? <ComposerChip icon={Users} kind="专家团" label={team?.name ?? (loading ? '读取中…' : '所选专家团不可用')} warning={!loading && (missing || !!error)} disabled={disabled} onRemove={() => onTeam('')}/>
    : null

  const dialog = creating && currentEngine && <TeamEditorDialog initial={blankTeam(currentEngine.id)} lockEngine useAfterSave onClose={() => setCreating(false)} onSaved={saved => {
    ++loadId.current
    setItems(current => [saved, ...current.filter(item => item.id !== saved.id)])
    setLoading(false)
    setError('')
    setCreating(false)
    if (saved.enabled) chooseTeam(saved.id, saved)
    notify(saved.enabled ? `已添加并选用「${saved.name}」` : `已保存「${saved.name}」，启用后即可选择`)
  }}/>

  return { entry, chip, dialog, teamIssue, team }
}
