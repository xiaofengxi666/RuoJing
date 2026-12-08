import type { SkillEvaluationReport } from '../../types'

const cases: Record<string, string> = {
  'fix-mobile-layout': '手机布局', 'extend-input-module': 'WASD 输入', 'add-pause': '添加暂停', 'fix-restart': '重开修复',
}
const checkNames: Record<string, string> = {
  'mobile/core/layout': '手机页面宽度', 'mobile/core/touch-targets': '手机触控目标尺寸',
}
const checks = (names: string[]) => names.map(name => checkNames[name] ? checkNames[name] + ' (' + name + ')' : name).join('、')

export default function SkillEvaluationDetails({ report }: { report: SkillEvaluationReport }) {
  const { derived_delivery, ...original } = report
  const delivery = derived_delivery ?? original.gate
  const effect = delivery?.delivery_effect
  const recorded = (arm: 'baseline' | 'candidate') => effect?.[arm].recorded_deliveries ?? effect?.[arm].deliveries
    ?? delivery?.delivery_pairs?.filter(pair => pair[arm].delivered === true).length ?? '未知'
  return <section aria-label="评测报告">
    {effect && <p><strong>预算内完整交付 · {effect.verdict}</strong> · 计划 {effect.planned_pairs} 对，可比 {effect.comparable_pairs} 对。
      已成对的记录中，基线交付 {recorded('baseline')} 次，候选交付 {recorded('candidate')} 次。</p>}
    <p>评测 {report.id} · {report.engine || 'web'}{report.mode === 'controlled' && ' · 本地受控'}
      {report.baseline_hash && <> · 基线 <code title={report.baseline_hash}>{report.baseline_hash.slice(0, 12)}</code></>}
      {report.candidate_hash && <> · 候选 <code title={report.candidate_hash}>{report.candidate_hash.slice(0, 12)}</code></>}
    </p>
    {delivery?.delivery_pairs?.map(pair => <details key={pair.case + '-' + pair.repetition}>
      <summary>{cases[pair.case] || pair.case} · 第 {pair.repetition} 对 · {pair.verdict}</summary>
      <div className="workspace-usage-table"><table><thead><tr><th>组别</th><th>预算内交付</th><th>断言通过</th><th>请求</th><th>Token</th><th>失败断言</th></tr></thead>
        <tbody>{(['baseline', 'candidate'] as const).map(arm => {
          const row = pair[arm]
          return <tr key={arm}><td>{arm === 'baseline' ? '基线' : '候选'}</td>
            <td>{row.delivered == null ? '未知' : row.delivered ? '是' : '否'}</td>
            <td>{row.passed_checks}/{row.checks}</td><td>{row.requests ?? '未知'}</td><td>{row.total_tokens ?? '未知'}</td>
            <td>{checks(row.failed_checks) || '—'}</td></tr>
        })}</tbody></table></div>
      <p>新增通过 {pair.gained_checks === null ? '未知' : checks(pair.gained_checks) || '0'}，
        丢失 {pair.regressed_checks === null ? '未知' : checks(pair.regressed_checks) || '0'}。</p>
    </details>)}
    <details><summary>原始 JSON</summary><pre style={{ whiteSpace: 'pre-wrap', maxHeight: 420, overflow: 'auto' }}>{JSON.stringify(original, null, 2)}</pre></details>
  </section>
}
