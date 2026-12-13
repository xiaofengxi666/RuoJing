import type { CreationStage, ValidationBrief } from '../../types'
import { briefError, emptyBrief, STAGE_LABELS } from '../../iteration'
import '../project/iteration.css'

export default function ValidationBriefEditor({ value, onChange, disabled = false }: {
  value: ValidationBrief | null; onChange: (value: ValidationBrief | null) => void; disabled?: boolean
}) {
  return <div className="validation-brief-editor">
    <label className="iteration-toggle"><input type="checkbox" checked={!!value} disabled={disabled}
      onChange={event => onChange(event.target.checked ? emptyBrief() : null)}/>填写本轮验证卡 <small>明确一个问题、最多三个必要功能</small></label>
    {value && <ValidationBriefFields value={value} onChange={onChange} disabled={disabled} showSubmit/>}
  </div>
}

export function ValidationBriefFields({ value, onChange, disabled = false, showSubmit = false }: {
  value: ValidationBrief; onChange: (value: ValidationBrief) => void; disabled?: boolean; showSubmit?: boolean
}) {
  const set = <K extends keyof ValidationBrief>(key: K, field: ValidationBrief[K]) => onChange({ ...value, [key]: field })
  return (
    <fieldset disabled={disabled} className="iteration-fields">
      <label>本轮要验证的问题<input aria-label="本轮要验证的问题" required minLength={2} maxLength={600} value={value.question}
        onChange={event => set('question', event.target.value)} placeholder="例如：资源不足时，玩家是否会在建造和防守之间权衡？"/></label>
      <div className="iteration-feature-list"><span>必要功能（最多三项）</span>{value.features.map((feature, index) => <div key={index}>
        <input aria-label={'必要功能 ' + (index + 1)} maxLength={200} value={feature} placeholder={'必要功能 ' + (index + 1)}
          onChange={event => set('features', value.features.map((v, i) => i === index ? event.target.value : v))}/>
        {value.features.length > 1 && <button type="button" className="text-button" aria-label={'移除必要功能 ' + (index + 1)}
          onClick={() => set('features', value.features.filter((_, i) => i !== index))}>移除</button>}
      </div>)}{value.features.length < 3 && <button type="button" className="text-button" onClick={() => set('features', [...value.features, ''])}>添加必要功能</button>}</div>
      <label>本轮暂不制作<textarea aria-label="本轮暂不制作" rows={2} maxLength={600} value={value.excluded} onChange={e => set('excluded', e.target.value)} placeholder="例如：商店、装备与更多关卡"/></label>
      <div className="iteration-grid">
        <label>什么现象支持继续<textarea aria-label="支持继续的信号" required minLength={2} rows={2} maxLength={600} value={value.keep_if} onChange={e => set('keep_if', e.target.value)} placeholder="描述可以在试玩中观察的行为"/></label>
        <label>什么现象说明需要调整<textarea aria-label="需要调整的信号" required minLength={2} rows={2} maxLength={600} value={value.change_if} onChange={e => set('change_if', e.target.value)} placeholder="例如：玩家始终重复一种选择"/></label>
      </div>
      <label>本轮 Token 上限（可选）<input aria-label="本轮 Token 上限" type="number" min={1} max={100000000} step={1} value={value.max_tokens ?? ''}
        onChange={e => set('max_tokens', e.target.value === '' ? null : Number(e.target.value))} placeholder="留空沿用设置"/></label>
      <small>与全局预算取较小值；不足时暂停并保留进展。观察信号由真人判断，自动测试不能代替。</small>
      {showSubmit && <div className="iteration-actions"><button type="submit" className="secondary" disabled={!!briefError(value)}>使用验证卡提交本轮任务</button></div>}
    </fieldset>
  )
}

export function ValidationBriefSummary({ stage, brief, feedbackId }: { stage?: CreationStage | null; brief?: ValidationBrief | null; feedbackId?: string | null }) {
  if (!stage && !brief && !feedbackId) return null
  return <details className="validation-brief-summary" open={!!brief}>
    <summary>本轮目标{stage ? ' · ' + STAGE_LABELS[stage] : ''}</summary>
    {brief && <><p><strong>{brief.question}</strong></p><ul>{brief.features.map(feature => <li key={feature}>{feature}</li>)}</ul>
      {brief.excluded && <p>暂不制作：{brief.excluded}</p>}<p>支持继续：{brief.keep_if}</p><p>需要调整：{brief.change_if}</p>
      {brief.max_tokens != null && <p>本轮请求预算上限：{brief.max_tokens.toLocaleString()} Tokens（仍受全局上限约束）</p>}</>}
    {feedbackId && <p>来源试玩反馈：<code>{feedbackId}</code></p>}
  </details>
}
