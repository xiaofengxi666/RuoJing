import type { Run } from '../types'
import { phaseUsage } from '../run-efficiency'

export default function RunEfficiency({ run }: { run: Run }) {
  const rows = phaseUsage(run)
  if (!rows.length) return null
  return <details className="run-block run-efficiency">
    <summary>各阶段模型消耗 · {rows.reduce((sum, row) => sum + row.requests, 0)} 次请求</summary>
    <div className="phase-table-scroll"><table><thead><tr><th>阶段</th><th>请求</th><th>已知 Token</th><th>累计等待</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.phase}><td>{row.phase}</td><td>{row.requests}</td><td>{row.tokens.toLocaleString()}{row.unknown > 0 && <small>（{row.unknown} 次用量不完整）</small>}</td><td>{(row.elapsedMs / 1000).toFixed(1)} 秒</td></tr>)}</tbody></table></div>
    <p className="muted">按已记录请求汇总。累计等待可能重叠，不等于任务总耗时；不含素材生成服务费用。</p>
  </details>
}
