import { useState } from 'react'
import { CirclePlay, ShieldCheck, TriangleAlert } from 'lucide-react'
import type { PermissionMode } from '../types'
import CreationSelect from './CreationSelect'
import Modal from './Modal'

const STORAGE_KEY = 'ruojing.composerPermission'
const PERMISSION_MODES: PermissionMode[] = ['ask', 'auto', 'full']

/** 创作者上次在输入框选的权限模式 */
export function savedPermissionMode(): PermissionMode {
  try {
    const saved = localStorage.getItem(STORAGE_KEY) as PermissionMode | null
    return saved && PERMISSION_MODES.includes(saved) ? saved : 'auto'
  }
  catch { return 'auto' }
}

export function useComposerPermission() {
  const [mode, setMode] = useState<PermissionMode>(savedPermissionMode)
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
  const [confirming, setConfirming] = useState(false)
  const [acknowledged, setAcknowledged] = useState(false)
  const select = (mode: PermissionMode) => {
    if (locked) return
    if (mode === 'full' && value !== 'full') {
      setAcknowledged(false)
      setConfirming(true)
      return
    }
    onChange?.(mode)
  }
  const close = () => setConfirming(false)

  return <>
    <CreationSelect<PermissionMode> label="执行权限" hint={locked ? '本次任务的权限已固定，新任务开始前可重新选择' : '选择本次任务的工具审批方式'}
      icon={value === 'ask' ? ShieldCheck : value === 'full' ? TriangleAlert : CirclePlay} value={value} disabled={disabled}
      onChange={select} warning={value === 'full'}
      options={[
        { value: 'ask', label: '每次询问', icon: ShieldCheck, disabled: locked,
          description: '修改工程、生成资源或调用执行工具前，逐次询问' },
        { value: 'auto', label: '自动审批', icon: CirclePlay, disabled: locked,
          description: '工程内常规操作自动执行，本机执行和未信任扩展仍需确认' },
        { value: 'full', label: '完全访问', icon: TriangleAlert, disabled: locked, badge: '高风险', tone: 'warning',
          description: '允许主机文件读写、终端命令及已启用扩展，不再逐次确认' },
      ]}
      note={value === 'full' ? '完全访问可修改本机文件并执行命令；任务计划确认仍由原有设置决定。' : '权限仅作用于工具操作；任务计划确认仍由原有设置决定。'}/>
    {confirming && <Modal title={<><TriangleAlert size={18}/>启用完全访问？</>} onClose={close} className="permission-risk-modal"
      footer={<><button type="button" className="btn" onClick={close}>取消</button>
        <button type="button" className="btn primary" disabled={!acknowledged} onClick={() => { onChange?.('full'); close() }}>确认启用</button></>}>
      <div className="permission-risk-content">
        <p>此模式面向你信任的任务。专家将能在当前用户权限范围内访问本机资源，而不再逐次询问：</p>
        <ul>
          <li>读取、创建或修改本机文件，包括当前工程外的文件；</li>
          <li>执行终端命令，访问进程、网络和本机已安装的程序；</li>
          <li>调用已启用且当前专家可用的扩展，包括未信任扩展。</li>
        </ul>
        <p>误操作或恶意提示可能修改、删除数据或泄露信息。参数校验、审计和任务计划确认仍然保留；制作路线只约束普通工具，不约束已经明确授权的终端命令。</p>
        <label className="permission-risk-ack"><input type="checkbox" checked={acknowledged}
          onChange={event => setAcknowledged(event.target.checked)}/>我已了解上述风险，并授权使用完全访问</label>
      </div>
    </Modal>}
  </>
}
