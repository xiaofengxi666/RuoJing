import type { GameTuningParameter, IterationDraft, TuningImpact } from './types'

export function nearbyValue(p: GameTuningParameter) {
  const value = p.value === p.max ? p.value - p.step : p.value + p.step
  return String(Math.max(p.min, Math.min(p.max, Number(value.toPrecision(15)))))
}

export function tuningDraft(report: TuningImpact, goal: string): IterationDraft {
  const { parameter: p, proposed, revision, canvas_revision, snapshot } = report
  const text = [
    `评估将 tuning.json 中的 ${p.id} 从 ${p.value} 调到 ${proposed} ${p.unit ?? ''}。`,
    goal.trim(),
    '请先说明会影响的玩法、所需改动与复测步骤。保留现有体验锁，若有冲突请提出兼容方案，等待我确认计划。',
  ].filter(Boolean).join('\n')
  return { text, tuning_review: { parameter: p.id, value: proposed, expected_revision: revision,
    expected_canvas_revision: canvas_revision, snapshot } }
}

export function expectedState(check: TuningImpact['checks'][number]) {
  const operators: Record<string, string> = {
    equals: '=', not_equals: '≠', less_than: '<', greater_than: '>',
    contains: '包含', changed: '有变化', unchanged: '保持不变',
  }
  const value = typeof check.value === 'string' ? check.value : JSON.stringify(check.value)
  return [check.field, operators[check.operator] ?? check.operator, check.value === null ? '' : value].join(' ').trim()
}

export function replayInput(check: TuningImpact['checks'][number]) {
  return check.input_label + (check.duration_ms === null ? '' : ` ${check.duration_ms} ms`)
}
