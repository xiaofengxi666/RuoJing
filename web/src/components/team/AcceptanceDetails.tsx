import type { AcceptanceContract, AcceptanceResult } from '../../types'
import { methods, ruleSummary } from '../../acceptance'
import './acceptance.css'

const scopes = { game: '完整游戏', increment: '已有项目修改', asset: '资产制作', presentation: '演出制作' }
const states = { passed: '通过', failed: '未通过', unverified: '未验证' }

type Props = {
  contract?: AcceptanceContract | null
  results?: AcceptanceResult[]
  history?: { contract: AcceptanceContract; steering_revision: number }[]
}

export default function AcceptanceDetails({ contract, results = [], history = [] }: Props) {
  if (!contract) return null
  const required = contract.criteria.filter(c => c.required)
  const passed = required.filter(c => results.some(r => r.id === c.id && r.status === 'passed')).length
  return <details className="acceptance-details" open>
    <summary>本次验收 · {scopes[contract.scope]} <span>{passed} / {required.length} 项必需检查通过</span></summary>
    <p>{contract.goal}</p>
    {contract.web_coverage && <p className="muted">试玩设备：{contract.web_coverage.devices.map(d => d === 'desktop' ? '桌面' : '手机').join('、')}</p>}
    <ul>{contract.criteria.map(criterion => {
      const result = results.find(r => r.id === criterion.id)
      return <li key={criterion.id}>
        <div className="acceptance-heading">
          <strong>{criterion.description}</strong>
          <span className={'status-chip ' + (result?.status === 'passed' ? 'good' : result?.status === 'failed' ? 'bad' : 'warn')}>
            {result ? states[result.status] : '待检查'}
          </span>
        </div>
        <small>{methods[criterion.method]} · {criterion.required ? '必需' : '参考项'}{criterion.regression ? ' · 保留已有行为' : ''}</small>
        <p>{criterion.procedure}</p>
        {(criterion.path || criterion.expect) && <p><code>{ruleSummary(criterion)}</code></p>}
        {result && <p>{result.detail}</p>}
        {criterion.field && result && result.evidence.length > 1 && <small>引用样例：{result.evidence.slice(1).join('、')}</small>}
      </li>
    })}</ul>
    {!!contract.visual_targets?.length && <details open><summary>固定参考图与视觉要求</summary>
      {contract.visual_targets.map(target => <div key={target.criterion_id}>
        <strong>{target.purpose}</strong><p>必须匹配：{target.must_match.join('；')}</p>
        {!!target.allowed_differences.length && <p>允许变化：{target.allowed_differences.join('；')}</p>}
        {!!target.frame_labels.length && <p>对应画面：{target.frame_labels.join('、')}</p>}
      </div>)}
    </details>}
    <small className="muted">源码审查、实际试玩与人工评审分别记录；人工评审项不会由 Agent 自动通过。</small>
    {!!history.length && <details className="acceptance-history">
      <summary>查看 {history.length} 份修订前清单</summary>
      {history.map((item, index) => <div key={index}>
        <strong>用户补充 #{item.steering_revision} 前</strong>
        <p>{item.contract.goal}</p>
        <ul>{item.contract.criteria.map(c => <li key={c.id}>{c.description} · {methods[c.method]} · {c.required ? '必需' : '参考项'}<p>{c.procedure}</p>{ruleSummary(c)}</li>)}</ul>
      </div>)}
    </details>}
  </details>
}
