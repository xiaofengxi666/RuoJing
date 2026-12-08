import type { ExecutionPlan, Task } from './types.ts'

export function readExecutionPlan(value: unknown): ExecutionPlan | undefined {
  if (!value || typeof value !== 'object') return
  const plan = value as ExecutionPlan
  if (!Number.isSafeInteger(plan.version) || plan.version < 1 || typeof plan.reason !== 'string' || !Array.isArray(plan.steps)) return
  if (!plan.steps.every(step => step && typeof step.id === 'string' && typeof step.title === 'string'
    && ['pending', 'in_progress', 'completed', 'blocked'].includes(step.status) && Array.isArray(step.evidence)
    && step.evidence.every(item => item && typeof item.ref === 'string' && typeof item.label === 'string'
      && typeof item.revision === 'string'))) return
  return plan
}

export function applyExecutionPlan(tasks: Task[], taskId: string | null, value: unknown): Task[] {
  const plan = readExecutionPlan(value)
  if (!plan || !tasks.some(task => task.id === taskId && plan.version > (task.execution_plan?.version ?? 0))) return tasks
  return tasks.map(task => task.id === taskId ? { ...task, execution_plan: plan } : task)
}
