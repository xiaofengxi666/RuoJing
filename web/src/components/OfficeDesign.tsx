import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../api'
import { importKinds, officeDraft, type OfficeRow } from '../canvas-office'
import { questLanes } from '../canvas-design'
import type { CanvasDraftNode } from '../types'
import Modal from './Modal'
import './canvas-design.css'

const fieldNames: Record<string, string> = {
  identity: '身份',
  motivation: '动机',
  when: '触发条件',
  then: '任务结果',
  description: '说明'
}

export default function OfficeDesign({
  pid,
  apply,
  close
}: {
  pid: string
  apply: (rows: CanvasDraftNode[], current: () => boolean) => Promise<void>
  close: () => void
}) {
  const [rows, setRows] = useState<(OfficeRow & { selected: boolean })[]>([])
  const [fileName, setFileName] = useState('')
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const active = useRef(0)
  useEffect(
    () => () => {
      active.current++
    },
    []
  )
  function cancel() {
    active.current++
    close()
  }
  const count = rows.filter((r) => r.selected).length
  async function read(file?: File) {
    if (!file) return
    const id = ++active.current
    setRows([])
    setFileName(file.name)
    setError('')
    setBusy(true)
    try {
      const result = await api.previewCanvasOffice(pid, file)
      if (id === active.current) setRows(result.map((r) => ({ ...r, selected: true })))
    } catch (e) {
      if (id === active.current) setError(errMsg(e))
    } finally {
      if (id === active.current) setBusy(false)
    }
  }
  function edit(i: number, patch: Partial<(typeof rows)[number]>) {
    setRows((old) => old.map((r, ix) => (i === ix ? { ...r, ...patch } : r)))
  }
  async function confirm() {
    setBusy(true)
    setError('')
    const id = ++active.current
    try {
      await apply(rows.filter((r) => r.selected).map(officeDraft), () => id === active.current)
      if (id === active.current) close()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="导入设计文档" wide onClose={cancel} className="cv-design-dialog">
      <div className="cv-design-fields">
        <label>
          Word 或 Excel 文件
          <input
            type="file"
            accept=".docx,.xlsx"
            disabled={busy}
            onChange={(e) => void read(e.target.files?.[0])}
          />
        </label>
        {busy && <span role="status">正在处理…</span>}
        {error && <div role="alert">{error}</div>}
        {rows.map((row, i) => {
          const keys =
            row.kind === 'character'
              ? ['identity', 'motivation', 'description']
              : row.kind === 'quest'
                ? ['when', 'then']
                : row.kind === 'note'
                  ? ['description']
                  : Object.keys(row.fields)
          return (
            <fieldset key={i} className="cv-import-row">
              <legend>
                <label className="cv-quest-game">
                  <input
                    type="checkbox"
                    checked={row.selected}
                    onChange={(e) => edit(i, { selected: e.target.checked })}
                  />
                  {row.at}
                </label>
              </legend>
              <blockquote>{row.source}</blockquote>
              <label>
                类型
                <select value={row.kind} onChange={(e) => edit(i, { kind: e.target.value as OfficeRow['kind'] })}>
                  {Object.entries(importKinds).map(([v, title]) => (
                    <option key={v} value={v}>
                      {title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                名称
                <input value={row.name} maxLength={40} onChange={(e) => edit(i, { name: e.target.value })} />
              </label>
              {row.kind === 'quest' && (
                <label>
                  任务线
                  <select
                    value={row.fields.lane || 'main'}
                    onChange={(e) => edit(i, { fields: { ...row.fields, lane: e.target.value } })}
                  >
                    {Object.entries(questLanes).map(([v, title]) => (
                      <option key={v} value={v}>
                        {title}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {keys.map((k) => (
                <label key={k}>
                  {fieldNames[k] || k}
                  <input
                    value={row.fields[k] ?? (row.kind === 'note' ? row.source : '')}
                    onChange={(e) => edit(i, { fields: { ...row.fields, [k]: e.target.value } })}
                  />
                </label>
              ))}
            </fieldset>
          )
        })}
        <footer className="cv-design-actions">
          <button className="btn" onClick={cancel}>
            取消
          </button>
          <button className="btn primary" disabled={busy || !count} onClick={() => void confirm()}>
            导入所选条目（{count}）
          </button>
          {fileName && <small>{fileName}</small>}
        </footer>
      </div>
    </Modal>
  )
}
