import { useState } from 'react'
import { CirclePlay, ShieldCheck, TriangleAlert } from 'lucide-react'
import type { PermissionMode } from '../types'
import CreationSelect from './CreationSelect'

const STORAGE_KEY = 'ruojing.composerPermission'

export function useComposerPermission() {
  const [mode, setMode] = useState<PermissionMode>(() => {
    try { return localStorage.getItem(STORAGE_KEY) === 'ask' ? 'ask' : 'auto' }
    catch { return 'auto' }
  })
  const change = (value: PermissionMode) => {
    setMode(value)
    try { localStorage.setItem(STORAGE_KEY, value) } catch { /* Session-only preference. */ }
  }
  return { mode, change }
}

export default function ComposerPermissions({ value, onChange, disabled, locked = false }: {
  value: PermissionMode
  onChange?: (mode: PermissionMode) => void
  disabled?: boolean
  locked?: boolean
}) {
  return <CreationSelect<PermissionMode | 'full'> label="执行权限" hint={locked ? '本次任务的权限已固定，新任务开始前可重新选择' : '选择本次任务的工具审批方式'}
    icon={value === 'ask' ? ShieldCheck : CirclePlay} value={value} disabled={disabled}
    onChange={mode => { if (!locked && mode !== 'full') onChange?.(mode) }}
    options={[
      { value: 'ask', label: '每次询问', icon: ShieldCheck, disabled: locked,
        description: '修改工程、生成资源或调用执行工具前，逐次询问' },
      { value: 'auto', label: '自动审批', icon: CirclePlay, disabled: locked,
        description: '工程内常规操作自动执行，本机执行和未信任扩展仍需确认' },
      { value: 'full', label: '完全访问', icon: TriangleAlert, disabled: true, badge: '未开放',
        description: '当前版本不提供跨工程文件、任意终端和无限制网络访问' },
    ]}
    note="权限仅作用于工具操作；任务计划确认仍由原有设置决定。"/>
}
