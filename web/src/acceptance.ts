import type { AcceptanceCriterion, DeliveryStatus, RecordedBaselineExpect, Run } from './types'

export function harnessVerification(run: Pick<Run, 'id' | 'runtime' | 'status'> | null,
                                    delivery: DeliveryStatus | null) {
  return run?.runtime === 'deepseek_harness' && (run.status === 'completed' || run.status === 'incomplete')
    && delivery?.run_id === run.id && !!delivery.acceptance && !delivery.accepted
    && delivery.state !== 'stale' && delivery.state !== 'checking' && delivery.purpose !== 'verification'
    && !!delivery.current_revision && delivery.current_revision === delivery.checked_revision
}

export function matchesVerificationTarget(target: { revision: string; source: string | null },
                                          delivery: DeliveryStatus | null) {
  return target.revision === delivery?.current_revision && target.source === delivery.run_id
}

export const methods = {
  engine_validate: '工程校验', engine_run: '实际运行', simulate: '规则仿真', playtest: '实际试玩',
  json_valid: 'JSON 格式', json_keys: 'JSON 必需键', asset_refs_valid: '资源引用完整性',
  visual_review: '截图视觉验收', source_review: '源码审查', human_review: '人工评审',
}
export const areas = { start: '开始', controls: '操作响应', progress: '目标进展', ending: '结算', restart: '重开', layout: '布局', feedback: '交互反馈' }
export const operators = { equals: '等于', not_equals: '不等于', greater_than: '大于', less_than: '小于', contains: '包含', changed: '发生变化', unchanged: '保持不变' }
export const sources = { state: '游戏状态', text: '页面文字', event: '事件次数' }
export const fileCheck = (method: AcceptanceCriterion['method']) => ['json_valid', 'json_keys', 'asset_refs_valid'].includes(method)
export const comparesPrevious = (operator: RecordedBaselineExpect['operator']) => operator === 'changed' || operator === 'unchanged'

export function changeMethod(criterion: AcceptanceCriterion, method: AcceptanceCriterion['method']): AcceptanceCriterion {
  if (criterion.method === method) return criterion
  const { path, keys, field, expect, ...base } = criterion
  if (!fileCheck(method)) return { ...base, method }
  return { ...base, method, path: path ?? '', ...(method === 'json_keys' && { keys: [''] }),
    ...(method === 'asset_refs_valid' && { field: '' }) }
}

export function ruleSummary(criterion: AcceptanceCriterion): string {
  if (criterion.path) {
    const detail = criterion.keys ? `必需键：${criterion.keys.join('、')}` : criterion.field ? `资源字段：${criterion.field}` : '验证 JSON 语法'
    return `${criterion.path} · ${detail}`
  }
  if (!criterion.expect) return ''
  const { source, area, path, operator, value } = criterion.expect
  const subject = source === 'text' ? sources.text : `${sources[source]} ${path}`
  return `${areas[area]} · ${subject} ${operators[operator]}${comparesPrevious(operator) ? '' : ' ' + JSON.stringify(value)}`
}

export function ruleError(criterion: AcceptanceCriterion): string {
  if (fileCheck(criterion.method)) {
    const path = criterion.path?.trim()
    if (!path || /[\\:*?"<>|]/.test(path) || path.split('/').some(part => !part || part.startsWith('.'))) return '请填写工程内的相对文件路径，用 / 分隔。'
    if (criterion.method === 'json_keys') {
      const keys = criterion.keys?.map(key => key.trim()) ?? []
      if (!keys.length || keys.length > 24 || keys.some(key => !key || key.length > 80) || new Set(keys).size !== keys.length) return '请填写 1–24 个不重复的键，每行一个，单键最多 80 字。'
    }
    if (criterion.method === 'asset_refs_valid') {
      const parts = criterion.field?.split('.') ?? []
      if (!parts.length || parts.length > 12 || parts.some(part => !part.trim() || (part.includes('*') && part !== '*'))) return '请填写点分隔的字段，* 必须独占一层，最多 12 层。'
    }
  }
  if (criterion.expect) {
    const { source, operator, path, value } = criterion.expect
    if (source === 'state' && path.split('.').some(key => !key.trim())) return '请填写状态字段，如 player.score。'
    if (source === 'event' && !/^[a-z][a-z0-9_]{0,39}$/.test(path)) return '事件名以小写字母开头，只含小写字母、数字或下划线，最多 40 字。'
    if (!comparesPrevious(operator) && value === null) return '请填写预期值。'
    if (source === 'event' && (typeof value !== 'number' || !Number.isInteger(value) || value < 0 || value > 32)) return '事件次数须为 0–32 的整数。'
    if (operator === 'contains' && !value) return '请填写要包含的文字。'
  }
  return ''
}
