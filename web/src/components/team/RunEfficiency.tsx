import { useEffect, useState } from 'react'
import { api, errMsg, type CloudRunCharges } from '../../api'
import { useMeta } from '../../meta'
import type { Run } from '../../types'
import { phaseUsage } from '../../run-efficiency'

const chargesPageSize = 30
const count = (value: number) => value.toLocaleString('zh-CN')

function RunPointCharges({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  const [offset, setOffset] = useState(0)
  const [charges, setCharges] = useState<CloudRunCharges | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setCharges(null)
    setError('')
    api.cloudRunCharges(run.id, offset, chargesPageSize, controller.signal).then(result => {
      if (!controller.signal.aborted) setCharges(result)
    }).catch(cause => {
      if (!controller.signal.aborted) setError(errMsg(cause))
    })
    return () => controller.abort()
  }, [open, run.id, run.status, offset])

  return <details className="run-block run-efficiency" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>若境云模型扣费{charges ? ` · ${count(charges.spent)} 积分` : ''}</summary>
    {open && error && <p role="alert">{error}</p>}
    {open && !error && !charges && <p role="status">正在读取扣费明细…</p>}
    {open && charges?.calls === 0 && <p className="muted">这次任务暂无若境云模型扣费。</p>}
    {open && charges && charges.calls > 0 && <>
        <div className="phase-table-scroll"><table>
          <thead><tr><th>模型</th><th>结算时间</th><th>输入 Token</th><th>缓存命中</th><th>输出 Token</th><th>积分</th></tr></thead>
          <tbody>{charges.entries.map(entry => <tr key={entry.reference}>
            <td>{entry.model}</td>
            <td>{new Date(entry.at * 1000).toLocaleString('zh-CN')}</td>
            {entry.prompt_tokens == null ? <td colSpan={3}>未取得用量，预留已释放</td>
              : <><td>{count(entry.prompt_tokens)}</td><td>{count(entry.cached_tokens ?? 0)}</td><td>{count(entry.completion_tokens ?? 0)}</td></>}
            <td>{count(-entry.points)}</td>
          </tr>)}</tbody>
        </table></div>
        {charges.calls > chargesPageSize && <div>
          <button type="button" className="btn small" disabled={offset === 0}
            onClick={() => setOffset(offset - chargesPageSize)}>上一页</button>
          <button type="button" className="btn small" disabled={offset + chargesPageSize >= charges.calls}
            onClick={() => setOffset(offset + chargesPageSize)}>下一页</button>
        </div>}
    </>}
  </details>
}

export default function RunEfficiency({ run }: { run: Run }) {
  const { cloudModel } = useMeta()
  const rows = phaseUsage(run)
  return <>
    {rows.length > 0 && <details className="run-block run-efficiency">
      <summary>各阶段模型消耗 · {rows.reduce((sum, row) => sum + row.requests, 0)} 次请求</summary>
      <div className="phase-table-scroll"><table><thead><tr><th>阶段</th><th>请求</th><th>已知 Token</th><th>累计等待</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.phase}><td>{row.phase}</td><td>{row.requests}</td><td>{row.tokens.toLocaleString()}{row.unknown > 0 && <small>（{row.unknown} 次用量不完整）</small>}</td><td>{(row.elapsedMs / 1000).toFixed(1)} 秒</td></tr>)}</tbody></table></div>
      <p className="muted">按已记录请求汇总。累计等待可能重叠，不等于任务总耗时；不含素材生成服务费用。</p>
    </details>}
    {cloudModel?.signed_in && (run.runtime ?? 'native') === 'native' && <RunPointCharges key={`${cloudModel.username}:${run.id}`} run={run}/>}
  </>
}
