import { areas, comparesPrevious, fileCheck, operators, ruleError, sources } from '../../acceptance'
import type { AcceptanceCriterion, RecordedBaselineExpect } from '../../types'

type Assertion = RecordedBaselineExpect
type Props = { criterion: AcceptanceCriterion; update: (change: Partial<AcceptanceCriterion>) => void }

function AssertionFields({ expect, change }: { expect: Assertion; change: (value: Assertion) => void }) {
  const { source, path, area, operator, value } = expect
  const needsNumber = (condition: Assertion['operator']) => source === 'event' || condition === 'greater_than' || condition === 'less_than'
  const selectSource = (source: Assertion['source']) => change({ source, area, path: source === 'event' ? '' : 'phase',
    operator: source === 'text' ? 'contains' : 'equals', value: source === 'event' ? 1 : '' })
  const selectOperator = (operator: Assertion['operator']) => {
    let nextValue = value
    if (comparesPrevious(operator) || (needsNumber(operator) && typeof value !== 'number')) nextValue = null
    else if (operator === 'contains' && typeof value !== 'string') nextValue = ''
    else if (value === null) nextValue = ''
    change({ ...expect, operator, value: nextValue })
  }
  return <div className="verification-assertion">
      <label>流程<select value={area} onChange={event => change({ ...expect, area: event.target.value as Assertion['area'] })}>
        {Object.entries(areas).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label>观测来源<select value={source} onChange={event => selectSource(event.target.value as Assertion['source'])}>
        {Object.entries(sources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    {source !== 'text' && <label>{source === 'event' ? '事件名' : '状态字段'}<input maxLength={120} required value={path}
      placeholder={source === 'event' ? 'coin_collected' : 'player.score'} onChange={event => change({ ...expect, path: event.target.value })}/></label>}
    <label>判断条件<select value={operator} onChange={event => selectOperator(event.target.value as Assertion['operator'])}>
      {Object.entries(operators).filter(([key]) => source === 'event' ? ['equals', 'not_equals', 'greater_than', 'less_than'].includes(key)
        : source !== 'text' || !['greater_than', 'less_than'].includes(key))
        .map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    {!comparesPrevious(operator) && <>
      {source === 'state' && !needsNumber(operator) && operator !== 'contains' && <label>值类型<select value={value === null ? 'number' : typeof value}
        onChange={event => change({ ...expect, value: event.target.value === 'number' ? null : event.target.value === 'boolean' ? true : '' })}>
        <option value="string">文本</option><option value="number">数字</option><option value="boolean">布尔值</option></select></label>}
      <label>预期值{typeof value === 'boolean'
        ? <select value={String(value)} onChange={event => change({ ...expect, value: event.target.value === 'true' })}><option value="true">真</option><option value="false">假</option></select>
        : typeof value !== 'string'
          ? <input type="number" required step={source === 'event' ? 1 : 'any'} min={source === 'event' ? 0 : undefined} max={source === 'event' ? 32 : undefined}
            value={value ?? ''} onChange={event => change({ ...expect, value: Number.isFinite(event.target.valueAsNumber) ? event.target.valueAsNumber : null })}/>
          : <input maxLength={240} value={value} onChange={event => change({ ...expect, value: event.target.value })}/>}</label>
    </>}
  </div>
}

export default function AcceptanceRuleFields({ criterion, update }: Props) {
  const { method, expect } = criterion
  const error = ruleError(criterion)
  return <>
    {fileCheck(method) && <label>JSON 文件路径<input required maxLength={240} placeholder="data/levels.json" value={criterion.path ?? ''}
      onChange={event => update({ path: event.target.value })}/></label>}
    {method === 'json_keys' && <label>必需的顶层键（每行一个）<textarea required placeholder={'version\nlevels'} value={criterion.keys?.join('\n') ?? ''}
      onChange={event => update({ keys: event.target.value.split('\n') })}/></label>}
    {method === 'asset_refs_valid' && <label>资源字段<input required maxLength={160} placeholder="slots.*.path" value={criterion.field ?? ''}
      onChange={event => update({ field: event.target.value })}/><small>用 * 遍历非空数组或对象。每条引用都必须指向工程根目录下的文件。</small></label>}
    {method === 'playtest' && <>
      <div className="verification-options"><label><input type="checkbox" checked={!!expect} onChange={event => update({ expect: event.target.checked
        ? { area: 'start', source: 'state', path: 'phase', operator: 'equals', value: 'playing' } : undefined })}/>固定试玩断言（所有所选设备）</label></div>
      {expect && <AssertionFields expect={expect} change={next => update({ expect: next })}/>}
    </>}
    {error && <small role="status">{error}</small>}
  </>
}
