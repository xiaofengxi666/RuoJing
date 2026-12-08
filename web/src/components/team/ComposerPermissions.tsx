import { useState } from 'react'
import { CirclePlay, ShieldCheck, TriangleAlert } from 'lucide-react'
import type { PermissionMode } from '../../types'
import { rememberPermissionMode, savedPermissionMode } from '../../permission-preference'
import CreationSelect from '../home/CreationSelect'
import Modal from '../shared/Modal'

export { savedPermissionMode } from '../../permission-preference'

export function useComposerPermission() {
  const [mode, setMode] = useState<PermissionMode>(savedPermissionMode)
  const change = (value: PermissionMode) => {
    setMode(value)
    rememberPermissionMode(value)
  }
  return { mode, change }
}

export default function ComposerPermissions({ value, onChange, disabled, locked = false, askDisabled = false }: {
  value: PermissionMode
  onChange?: (mode: PermissionMode) => void
  disabled?: boolean
  locked?: boolean
  askDisabled?: boolean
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
    <CreationSelect<PermissionMode> label="执行权限" hint={locked ? '本次任务的权限已固定，新任务开始前可重新选择' : askDisabled ? 'DeepSeek Harness 暂不支持若境逐工具审批' : '选择本次任务的工具审批方式'}
      icon={value === 'ask' ? ShieldCheck : value === 'full' ? TriangleAlert : CirclePlay} value={value} disabled={disabled}
      onChange={select} warning={value === 'full'}
      options={[
        { value: 'ask', label: '每次询问', icon: ShieldCheck, disabled: locked || askDisabled,
          description: '修改工程、生成资源或调用执行工具前，逐次询问' },
        { value: 'auto', label: '自动审批', icon: CirclePlay, disabled: locked,
          description: '工程内常规操作自动执行，本机执行和未信任扩展仍需确认' },
        { value: 'full', label: '完全访问', icon: TriangleAlert, disabled: locked, badge: '高风险', tone: 'warning',
          description: '允许主机文件读写、终端命令和已启用扩展，识别出的高风险命令须单次确认' },
      ]}
      note={value === 'full' ? '完全访问可修改本机文件并执行命令；任务计划确认仍由原有设置决定。' : '权限仅作用于工具操作；任务计划确认仍由原有设置决定。'}/>
    {confirming && <Modal title={<><TriangleAlert size={18}/>启用完全访问？</>} onClose={close} className="permission-risk-modal"
      footer={<><button type="button" className="btn" onClick={close}>取消</button>
        <button type="button" className="btn primary" disabled={!acknowledged} onClick={() => { onChange?.('full'); close() }}>确认启用</button></>}>
      <div className="permission-risk-content">
        <p>请仅为信任的任务启用此模式。专家将使用当前用户的主机权限。</p>
        <ul>
          <li>读取、创建或修改工程外文件。主机文件工具会拒绝若境凭据配置和密钥文件。</li>
          <li>执行终端命令。识别出删除、强制重置等高风险操作时，你需要核对命令和工作目录并确认本次执行。</li>
          <li>调用已启用且当前专家可用的扩展，包括未信任扩展。</li>
        </ul>
        <p>误操作或恶意提示可能修改、删除数据或泄露信息。参数校验、审计和任务计划确认仍然保留；制作路线只约束普通工具，不约束已经明确授权的终端命令。</p>
        <label className="permission-risk-ack"><input type="checkbox" checked={acknowledged}
          onChange={event => setAcknowledged(event.target.checked)}/>我已了解上述风险，并授权使用完全访问</label>
      </div>
    </Modal>}
  </>
}
