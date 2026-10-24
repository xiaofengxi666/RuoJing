import { Plus, Trash2 } from 'lucide-react'
import type { ModelPrice } from '../../types'

export default function ModelPricesSettings({ value, endpoint, onChange }: {
  value: ModelPrice[]; endpoint: string; onChange: (value: ModelPrice[]) => void
}) {
  const update = (index: number, patch: Partial<ModelPrice>) => onChange(value.map((row, i) => i === index ? { ...row, ...patch } : row))
  return <div className="model-prices">
    {value.map((row, index) => <fieldset key={index} className="model-price-row"><legend>单价 {index + 1} · 每百万 Token</legend>
      <div className="pref-form-grid">
        <label>模型完整名称<input value={row.model} maxLength={200} onChange={e => update(index, { model: e.target.value })}/></label>
        <label>服务地址<input value={row.base_url} maxLength={2000} onChange={e => update(index, { base_url: e.target.value })}/></label>
        <label>币种代码<input value={row.currency} maxLength={3} placeholder="CNY / USD" onChange={e => update(index, { currency: e.target.value.toUpperCase() })}/></label>
        <label>价格来源<input value={row.source} maxLength={500} placeholder="服务商报价链接或账户约定，可选" onChange={e => update(index, { source: e.target.value })}/></label>
        {([['input', '普通输入'], ['output', '输出'], ['cache_read', '缓存命中（可选）'], ['cache_write', '缓存写入（可选）']] as const).map(([key, label]) => <label key={key}>{label}<input type="number" min={0} max={1000000} step="any" value={row[key] ?? ''} placeholder="未配置" onChange={e => update(index, { [key]: e.target.value === '' ? null : Number(e.target.value) })}/></label>)}
      </div><button type="button" className="btn small danger" onClick={() => onChange(value.filter((_, i) => i !== index))}><Trash2 size={14}/>删除此单价</button>
    </fieldset>)}
    <button type="button" className="btn small" disabled={value.length >= 50} onClick={() => onChange([...value, { model: '', base_url: endpoint, currency: 'CNY', input: null, output: null, cache_read: null, cache_write: null, source: '' }])}><Plus size={14}/>添加单价</button>
    <p className="pref-hint">请填写服务商或账户实际报价，0 表示明确免费。服务地址和模型名称精确匹配；保存后只影响新请求。费用按请求时单价估算，各币种分别显示，不换汇，也不作为停止运行的费用上限。缓存读/写均填完整单价，不填折扣比例；服务商未报告所需缓存用量时显示无法估算。</p>
  </div>
}
