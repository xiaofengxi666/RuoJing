import { useEffect, useState } from 'react'
import { LoaderCircle, LockKeyhole } from 'lucide-react'
import { api, errMsg } from '../../api'
import { demoBaseline, displayValue, orderedPaths, type DemoLock } from '../../parallel-play'

type Props = {
  pid: string; lock: DemoLock; disabled: boolean; onBusy: (value: boolean) => void
  onSaved: (name: string, replaced: boolean) => void; onDismiss?: () => void
}

export default function DemoLockPanel({ pid, lock, disabled, onBusy, onSaved, onDismiss }: Props) {
  const [baselines, setBaselines] = useState<Awaited<ReturnType<typeof api.playtestBaselines>>>()
  const [selected, setSelected] = useState(lock.preferred ?? '')
  const [name, setName] = useState('')
  const [replace, setReplace] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const paths = orderedPaths([lock.fields])
  const path = paths.includes(selected) ? selected : paths[0]
  const payload = path && demoBaseline(lock, path, name)
  const full = baselines && baselines.items.length >= baselines.limit
  const target = full ? baselines.items.find(item => item.id === replace) : undefined
  const blocked = disabled || pending || !baselines

  useEffect(() => {
    setReplace('')
  }, [pid, lock.demo.events.length, lock.revision])

  useEffect(() => {
    let active = true
    void api.playtestBaselines(pid).then(data => { if (active) setBaselines(data) })
      .catch(reason => { if (active) setError(errMsg(reason)) })
    return () => { active = false }
  }, [pid, refresh])

  async function save() {
    if (blocked || !payload || (full && !target)) return
    setError(''); setPending(true); onBusy(true)
    try {
      const { item } = await api.recordBaseline(pid, { ...payload, replace_id: target?.id, replace_expected_revision: target?.revision })
      onSaved(item.scenario.name, !!target)
    } catch (reason) {
      setError(errMsg(reason)); setReplace(''); setBaselines(undefined); setRefresh(value => value + 1)
    } finally { setPending(false); onBusy(false) }
  }

  return <section className="parallel-lock" aria-label="锁定现场示范">
    <div><strong><LockKeyhole size={14}/>{onDismiss ? '参数已保存，是否锁定新版本的结果？' : '锁定 A 版的结果'}</strong>
      <small>从头重放 {lock.demo.events.length} 步，核对种子 {lock.demo.seed} 下的指定字段。通过后才写入回归基线。</small></div>
    <label>保留结果<select value={path} disabled={blocked} onChange={event => setSelected(event.target.value)}>
      {paths.map(key => <option key={key} value={key}>{key} = {displayValue(lock.fields, key)}</option>)}
    </select></label>
    <label>基线名称<input value={name} placeholder={payload ? payload.name : ''} maxLength={120} disabled={blocked} onChange={event => setName(event.target.value)}/></label>
    {full && <label className="parallel-replace">已满，明确选择替换哪一条<select value={replace} disabled={blocked} onChange={event => setReplace(event.target.value)}>
      <option value="">不替换</option>
      {baselines.items.map(item => <option key={item.id} value={item.id}>{item.scenario.name} · {item.scenario.device === 'mobile' ? '手机' : '桌面'} · 修订 {item.revision}</option>)}
    </select></label>}
    <div className="parallel-lock-actions">
      {onDismiss && <button className="text-button" type="button" disabled={pending} onClick={onDismiss}>暂不锁定</button>}
      <button type="button" className="primary parallel-pin" disabled={blocked || !payload || name.trim().length === 1 || (full && !target)}
        onClick={() => void save()}>{pending && <LoaderCircle size={14} className="spin"/>}{pending ? '独立复验中…' : target ? '复验并替换' : '复验并锁定'}</button>
    </div>
    {error && <p role="alert">{error}{!baselines && <button type="button" className="text-button"
      onClick={() => { setRefresh(value => value + 1); setError('') }}>重新读取</button>}</p>}
  </section>
}
