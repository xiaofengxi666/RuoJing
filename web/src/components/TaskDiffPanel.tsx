import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../api'
import type { TaskDiffs } from '../types'

const reasons: Record<string, string> = { binary: '二进制文件，仅显示大小和版本', encoding: '非 UTF-8 文本，仅显示大小和版本', file_limit: '文件较大，未生成行级差异', line_limit: '文件行数过多，未生成行级差异', diff_limit: '差异过长，已截断' }

export default function TaskDiffPanel({ runId, taskId }: { runId: string; taskId: string }) {
  const [open, setOpen] = useState(false), [data, setData] = useState<TaskDiffs | null>(null)
  const [error, setError] = useState(''), [loading, setLoading] = useState(false)
  const generation = useRef(0)
  useEffect(() => { generation.current++; setOpen(false); setData(null); setError(''); setLoading(false); return () => { generation.current++ } }, [runId, taskId])
  async function load() {
    const ticket = ++generation.current
    setOpen(true); setLoading(true); setError('')
    try { const result = await api.taskChanges(runId, taskId); if (generation.current === ticket) setData(result) }
    catch (e) { if (generation.current === ticket) setError(errMsg(e)) }
    finally { if (generation.current === ticket) setLoading(false) }
  }
  return <div className="task-diff-panel">
    <button className="btn small" type="button" disabled={loading} onClick={() => open ? setOpen(false) : void load()}>{loading ? '读取差异…' : open ? '收起行级差异' : '查看行级差异'}</button>
    {open && <><p className="muted">按本任务实际写入顺序显示每次差异。其他任务的改动不归入本任务；外部引擎、Blender 或 MCP 直接写文件不在记录范围内。</p>
      {error && <p role="alert">{error}</p>}
      {data && <>{(data.incomplete || data.limited) && <p role="status">记录不完整或已达到保存上限，请结合工程历史核对。</p>}
        {!data.changes.length && <p className="muted">没有已保存的行级差异；历史任务不会自动补录。</p>}
        {data.changes.map(change => <details key={change.index}><summary>{change.status === 'added' ? 'A' : change.status === 'deleted' ? 'D' : 'M'} {change.path} · {change.before_size} → {change.after_size} 字节</summary>
          <p className="muted">{change.tool} · {new Date(change.at).toLocaleString()}<br/>版本 {change.before_revision?.slice(0, 12) ?? '不存在'} → {change.after_revision?.slice(0, 12) ?? '不存在'}</p>
          {change.reason && <p>{reasons[change.reason] ?? '差异未完整显示'}</p>}
          {change.diff && <pre className="task-diff" tabIndex={0}>{change.diff.split('\n').map((line, i) => <span key={i} className={line.startsWith('+') ? 'diff-added' : line.startsWith('-') ? 'diff-removed' : undefined}>{line}{'\n'}</span>)}</pre>}
        </details>)}<button className="btn small" type="button" disabled={loading} onClick={() => void load()}>刷新差异</button></>}
    </>}
  </div>
}
