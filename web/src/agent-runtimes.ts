import contracts from '../../core/ruojing/agent-runtimes.json'
import type { AgentRuntime, RunMode } from './types'

export const runtimeContracts = contracts
export const runtimeIds = Object.keys(contracts) as AgentRuntime[]

export function runtimeForMode(runtime: AgentRuntime, mode: RunMode): AgentRuntime {
  return contracts[runtime].modes.includes(mode) ? runtime : 'native'
}

export function runtimeBudgetIssue(runtime: AgentRuntime, globalLimit?: number, briefLimit?: number | null) {
  if (contracts[runtime].run_budget) return ''
  if (briefLimit) return `${contracts[runtime].label} 无法强制执行 Token 预算。请清空验证卡预算，或选择若境 Agent。`
  if (globalLimit) return `${contracts[runtime].label} 无法强制执行运行 Token 总上限。请在设置中将总预算设为 0，或选择若境 Agent。`
  return ''
}
