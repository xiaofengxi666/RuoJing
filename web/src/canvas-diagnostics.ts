import { connectionError, hasItems } from './canvas.ts'
import type { CanvasDoc, CanvasEdge, Run } from './types.ts'
import { ruleReferenceIssues } from './canvas-rules.ts'

export type CanvasProblem = {
  id: string
  severity: 'error' | 'warning'
  message: string
  nodeId?: string
  edgeId?: string
  field?: string
}

/** Layout and selection changes do not invalidate a semantic check. */
export function canvasCheckKey(doc: CanvasDoc) {
  return JSON.stringify([doc.nodes.map(n => [n.id, n.type, n.name, n.data, n.exec]), doc.edges.map(e => [e.id, e.from, e.to, e.kind])])
}

/** Retried nodes belong to their newer run; do not report the old task as a current failure. */
export function currentCanvasTasks(run: Run, doc: CanvasDoc) {
  return run.tasks.filter(task => !task.superseded && (!task.canvas_node_ids?.length || task.canvas_node_ids.some(id => {
    const node = doc.nodes.find(n => n.id === id)
    return node && (!node.evidence || node.evidence.run_id === run.id)
  })))
}

export function canvasProblems(doc: CanvasDoc, checkConnections = true): CanvasProblem[] {
  const issues: CanvasProblem[] = []
  for (const node of doc.nodes) {
    const warn = (suffix: string, message: string, field?: string) => issues.push({
      id: `${node.id}:${suffix}`, severity: 'warning', message: `${node.name}：${message}`, nodeId: node.id, field,
    })
    if (node.type === 'rule' && node.data.enabled) {
      if (!node.data.when.trim()) warn('when', '请补充触发条件', '触发条件')
      if (!node.data.then.trim()) warn('then', '请补充规则结果', '规则结果')
      const structure = node.data.structure
      if (structure) {
        issues.push(...ruleReferenceIssues(structure, doc.nodes).map(issue => ({ id: `${node.id}:ref:${issue.key}`, severity: 'error' as const, nodeId: node.id, field: issue.field, message: `${node.name}：${issue.message}` })))
        const condition = structure.conditions.findIndex(c => !c.field.trim() || !c.value.trim())
        if (condition >= 0) warn('condition', '存在未填完整的条件', `${structure.conditions[condition].field.trim() ? '条件值' : '条件字段'} ${condition + 1}`)
        if (!structure.actions.length) warn('actions', '至少添加一个动作', '规则表达')
        const target = structure.actions.findIndex(a => a.kind !== 'custom' && !a.target.trim())
        if (target >= 0) warn('target', '请补充动作目标', `动作目标 ${target + 1}`)
      }
    }
    if (hasItems(node)) for (const item of node.data.items) {
      if (item.kind !== 'number') continue
      const value = Number(item.value)
      let message = ''
      if (item.min != null && item.max != null && item.min > item.max) message = '最小值不能大于最大值'
      else if (!Number.isFinite(value)) message = '数值无效'
      else if ((item.min != null && value < item.min) || (item.max != null && value > item.max)) message = '当前值超出设置范围'
      if (message) issues.push({ id: `${node.id}:${item.id}`, severity: 'error', nodeId: node.id, field: item.label, message: `${node.name} / ${item.label}：${message}` })
    }
  }
  for (const edge of checkConnections ? doc.edges : []) {
    const source = doc.nodes.find(n => n.id === edge.from), target = doc.nodes.find(n => n.id === edge.to)
    let error = connectionError(doc.nodes, doc.edges.filter(e => e.id !== edge.id), edge.from, edge.to, edge.kind)
    if (!error && edge.kind === 'dependency' && source?.exec?.group && source.exec.group === target?.exec?.group) error = '两端属于同一任务分组，无法设置执行先后'
    if (error) issues.push({ id: `edge:${edge.id}`, severity: 'error', nodeId: target?.id ?? source?.id, edgeId: edge.id,
      message: `${source?.name ?? '缺失节点'} → ${target?.name ?? '缺失节点'}：${error}` })
  }
  return issues
}

/** Animate only a confirmed dependency feeding an executing task in the same run. */
export function dependencyIsRunning(edge: CanvasEdge, runs: Run[]) {
  if (edge.kind !== 'dependency') return false
  return runs.some(run => {
    if (run.status !== 'running') return false
    const tasks = run.tasks.filter(t => !t.superseded)
    const sources = tasks.filter(t => t.canvas_node_ids?.includes(edge.from) && t.status === 'completed')
    return tasks.some(t => t.status === 'running' && t.canvas_node_ids?.includes(edge.to)
      && sources.some(source => t.depends_on.includes(source.id)))
  })
}
