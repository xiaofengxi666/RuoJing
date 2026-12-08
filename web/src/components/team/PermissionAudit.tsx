import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { PermissionRecord, RunStatus } from '../../types'

const labels = { allow: '允许', deny: '拒绝', ask: '等待确认' }

export default function PermissionAudit({ runId, status }: { runId: string; status: RunStatus }) {
  const [open, setOpen] = useState(false)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{ records: PermissionRecord[]; total: number } | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open) return
    let current = true
    setResult(null)
    setError('')
    api.runPermissions(runId).then(data => { if (current) setResult(data) })
      .catch(reason => { if (current) setError(errMsg(reason)) })
    return () => { current = false }
  }, [open, runId, status, revision])

  return <details className="run-block" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>审批与权限记录</summary>
    {open && <>
      <button className="secondary" onClick={() => setRevision(value => value + 1)}>刷新记录</button>
      {error ? <p role="alert" className="job-error">{error}</p> : !result ? <p>正在读取…</p> : <>
        <p className="muted">共 {result.total} 条，显示最近 {result.records.length} 条。</p>
        <div style={{ overflowX: 'auto' }}><table>
          <thead><tr><th>时间</th><th>操作</th><th>决定</th><th>说明</th></tr></thead>
          <tbody>{result.records.map(record => <tr key={`${record.session_id}:${record.seq}`}>
            <td>{new Date(record.ts).toLocaleTimeString()}</td>
            <td>{record.tool === 'approve_task' ? '阶段确认' : record.tool}</td>
            <td>{record.actor === 'user' ? '用户' : '规则'}：{labels[record.decision]}</td>
            <td>{record.reason}</td>
          </tr>)}</tbody>
        </table></div>
      </>}
    </>}
  </details>
}
