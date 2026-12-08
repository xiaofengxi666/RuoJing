import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Skill } from '../../types'

export default function SkillVersions({ item, pid, onRestored }: { item: Skill; pid?: string; onRestored: (item: Skill) => void }) {
  const [open, setOpen] = useState(false)
  const [versions, setVersions] = useState<Skill[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!open) return
    let alive = true
    api.skillVersions(item, pid).then(rows => { if (alive) { setVersions(rows); setError('') } })
      .catch(e => { if (alive) setError(errMsg(e)) })
    return () => { alive = false }
  }, [open, item.id, item.version, pid])
  const restore = async (version: number) => {
    setBusy(true); setError('')
    try { onRestored(await api.restoreSkill(item, version, pid)) }
    catch (e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }
  return <div>
    <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>历史与回滚 · v{item.version}</button>
    {open && <div>
      <p className="muted">回滚会生成新版本；已开始的任务继续使用原来的快照。升级前已覆盖的内容无法补回。</p>
      {error && <p role="alert">{error}</p>}
      {versions.map(version => <details key={version.version}>
        <summary>v{version.version} · {version.name}{version.version === item.version ? '（当前）' : ''}</summary>
        <p>{version.description} · {version.enabled ? '启用' : '停用'} · {version.activation === 'always' ? '常驻' : '按需'}
          {' · '}{version.roles.length ? version.roles.join('、') : '全部专家'} · {version.engines.length ? version.engines.join('、') : '全部引擎'}</p>
        <pre style={{ whiteSpace: 'pre-wrap' }}>{version.instructions}</pre>
        {version.version !== item.version && <button type="button" disabled={busy} onClick={() => void restore(version.version)}>恢复此版本</button>}
      </details>)}
    </div>}
  </div>
}
