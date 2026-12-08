import { Bot, Terminal } from 'lucide-react'
import { runtimeContracts, runtimeIds } from '../../agent-runtimes'
import type { AgentRuntime, RunMode } from '../../types'
import CreationSelect from '../home/CreationSelect'

type Props = {
  value: AgentRuntime
  mode: RunMode
  disabled: boolean
  onChange: (value: AgentRuntime) => void
}

export default function AgentRuntimeSelect({ value, mode, disabled, onChange }: Props) {
  const selected = runtimeContracts[value]
  return <CreationSelect<AgentRuntime> label="智能体运行时" value={value} icon={Terminal}
    hint={selected.description + (selected.run_budget ? '' : '。运行与阶段 Token 上限须为 0')}
    disabled={disabled} onChange={onChange} options={runtimeIds.filter(id => runtimeContracts[id].modes.includes(mode))
      .map(id => ({ value: id, label: runtimeContracts[id].label, description: runtimeContracts[id].description,
        icon: id === 'native' ? Bot : Terminal }))} />
}
