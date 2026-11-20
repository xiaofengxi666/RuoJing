import { Plus, Trash2 } from 'lucide-react'
import type { ModelLimit } from '../../types'

const blank = (): ModelLimit => ({ pattern: '', context_window: 128_000, max_output: 8_192, vision: null, tools: null, reasoning: null })

export default function ModelLimitsSettings({ value, onChange }: { value: ModelLimit[]; onChange: (value: ModelLimit[]) => void }) {
  const rows = value ?? []
  const update = (index: number, patch: Partial<ModelLimit>) => onChange(rows.map((row, i) => i === index ? { ...row, ...patch } : row))
  return <div className="model-limits">
    <div className="model-limit-head"><span>模型名包含</span><span>上下文窗口</span><span>最大输出</span><span>工具结果 Token</span><span>能力声明</span><span/></div>
    {rows.map((row, index) => <div className="model-limit-row" key={index}>
      <input value={row.pattern} maxLength={200} placeholder="例如 qwen3.6" aria-label="模型名包含" onChange={e => update(index, { pattern: e.target.value })}/>
      <input type="number" min={4_096} max={4_000_000} step={1_024} value={row.context_window} aria-label="上下文窗口" onChange={e => update(index, { context_window: Number(e.target.value) || 4_096 })}/>
      <input type="number" min={256} max={1_000_000} step={256} value={row.max_output} aria-label="最大输出" onChange={e => update(index, { max_output: Number(e.target.value) || 256 })}/>
      <input type="number" min={256} max={12000} aria-label="工具结果 Token" placeholder="自动" value={row.tool_output_tokens ?? ''} onChange={e => update(index, { tool_output_tokens: e.target.value === '' ? null : Number(e.target.value) })}/>
      <div className="model-capabilities">{([['vision', '图片'], ['tools', '工具调用'], ['reasoning', '思考控制']] as const).map(([key, label]) => <label key={key}>{label}<select aria-label={label} value={row[key] == null ? 'unknown' : String(row[key])} onChange={e => update(index, { [key]: e.target.value === 'unknown' ? null : e.target.value === 'true' })}><option value="unknown">未声明</option><option value="true">支持</option><option value="false">不支持</option></select></label>)}</div>
      <button type="button" className="btn small danger" aria-label={`删除 ${row.pattern || '模型'}`} onClick={() => onChange(rows.filter((_, i) => i !== index))}><Trash2 size={14}/></button>
    </div>)}
    {!rows.length && <p className="pref-hint">未配置时使用内置的常见模型窗口估算。</p>}
    <div><button type="button" className="btn small" disabled={rows.length >= 50} onClick={() => onChange([...rows, blank()])}><Plus size={14}/>添加模型</button></div>
    <p className="pref-hint">按模型名包含匹配，从上到下优先。明确声明不支持图片或工具调用时，会在发送请求前提示更换模型。思考控制设为不支持时，自动模式不主动请求思考；手动指定强度会报错。未声明沿用服务商行为；支持声明不会启用未经核实的接口参数。输出上限同样适用于视觉请求。</p>
  </div>
}
