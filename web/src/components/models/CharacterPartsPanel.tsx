import { useEffect, useMemo, useState } from 'react'
import { Eye, EyeOff, Focus, Lock, RotateCcw } from 'lucide-react'
import { errMsg } from '../../api'
import type { PartInspection, PartTransform } from '../../model-viewer-state'
import { partColor } from '../../model-viewer-state'
import type { CharacterPart, CharacterPartChange, CharacterPartCheck, CharacterPartRole } from '../../types'

const ROLES: Record<CharacterPartRole, string> = { unassigned: '待标记', body: '素体', head: '头部', hair: '头发', inner: '内搭', outer: '外衣', socks: '袜子', shoes: '鞋', accessory: '配饰' }
const REST: PartTransform = { offset: [0, 0, 0], rotation: [0, 0, 0], scale: 1 }
type Pair = CharacterPartCheck['pairs'][number]
type Props = { assetId: string; parts: CharacterPart[]; active: boolean; editable: boolean; busy: boolean; blender: boolean
  inspect: (value: { assetId: string; view: PartInspection } | null) => void
  draftChanged: (assetId: string | null) => void
  save: (changes: CharacterPartChange[]) => void; check: () => Promise<CharacterPartCheck>
  repair: (part: CharacterPart, issue?: Pair) => void }

export default function CharacterPartsPanel({ assetId, parts, active, editable, busy, blender, inspect, draftChanged, save, check, repair }: Props) {
  const [changes, setChanges] = useState<Record<string, CharacterPartChange>>({})
  const [selected, setSelected] = useState(parts[0].id), [hidden, setHidden] = useState<string[]>([])
  const [solo, setSolo] = useState<string | null>(null), [colors, setColors] = useState(false)
  const [finding, setFinding] = useState<Pair>(), [report, setReport] = useState<CharacterPartCheck>()
  const [checking, setChecking] = useState(false), [error, setError] = useState('')
  const rows = useMemo(() => parts.map(part => ({ ...part, ...changes[part.id] })), [parts, changes])
  const part = rows.find(row => row.id === selected) ?? rows[0]
  const source = parts.find(row => row.id === part.id)!
  const locked = source.role === 'body' || part.role === 'body'
  const draft = changes[part.id]?.transform ?? REST
  const dirty = Object.keys(changes).length > 0
  const disabled = !editable || busy

  useEffect(() => {
    if (!active) { inspect(null); return }
    const transforms = Object.fromEntries(Object.values(changes).flatMap(part => part.transform ? [[part.id, part.transform]] : []))
    const selectedParts = finding ? [finding.outer, finding.inner] : [selected]
    inspect({ assetId, view: { selected: selectedParts, hidden, solo, colors, transforms, focus: finding?.bounds } })
  }, [active, assetId, inspect, changes, selected, hidden, solo, colors, finding])
  useEffect(() => () => inspect(null), [inspect])
  useEffect(() => {
    draftChanged(dirty ? assetId : null)
    return () => draftChanged(null)
  }, [assetId, dirty, draftChanged])

  function change(patch: Partial<CharacterPartChange>) {
    const { id, role, covers } = part
    const next = { id, role, covers, transform: changes[id]?.transform, ...patch }
    if (next.role === 'body') next.transform = undefined
    if (next.transform && next.transform.scale === 1 && [...next.transform.offset, ...next.transform.rotation].every(value => value === 0)) next.transform = undefined
    setFinding(undefined)
    setChanges(value => {
      const draft = { ...value }
      if (next.role === source.role && next.covers === source.covers && !next.transform) delete draft[id]
      else draft[id] = next
      return draft
    })
  }

  function select(id: string) {
    setSelected(id); setFinding(undefined)
    if (solo) { setSolo(id); setHidden(values => values.filter(value => value !== id)) }
  }

  async function runCheck() {
    setChecking(true); setError(''); setReport(undefined); setFinding(undefined)
    try { setReport(await check()) }
    catch (error) { setError(errMsg(error)) }
    finally { setChecking(false) }
  }

  function locate(pair: Pair) {
    setSelected(pair.outer); setFinding({ ...pair, bounds: pair.bounds && [...pair.bounds] })
    setHidden(values => values.filter(id => id !== pair.outer && id !== pair.inner)); setSolo(null)
  }

  return <div className="cw-part-panel">
    <div className="cw-button-row"><button aria-pressed={colors} onClick={() => setColors(value => !value)}>部件分色</button>
      <button aria-pressed={!!solo} onClick={() => { setSolo(value => value ? null : part.id); setHidden(value => value.filter(id => id !== part.id)); setFinding(undefined) }}>只看选中</button>
      <button disabled={!hidden.length && !solo} onClick={() => { setHidden([]); setSolo(null) }}>显示全部</button></div>
    <div className="cw-part-list" role="group" aria-label="角色部件列表">
      {rows.map(row => <div className="cw-part-row" key={row.id}>
        <button type="button" aria-pressed={row.id === part.id} title={`${row.name} · ${row.id}`} onClick={() => select(row.id)}>
          <i style={{ background: `#${partColor(row.id).toString(16).padStart(6, '0')}` }} /><span>{row.name}<small>{ROLES[row.role]} · {row.id.slice(5)}</small></span>{row.role === 'body' && <Lock size={12} />}
        </button>
        <button type="button" aria-label={`${hidden.includes(row.id) ? '显示' : '隐藏'} ${row.name} ${row.id.slice(5)}`} aria-pressed={hidden.includes(row.id)} onClick={() => setHidden(values => values.includes(row.id) ? values.filter(id => id !== row.id) : [...values, row.id])}>{hidden.includes(row.id) ? <EyeOff size={15} /> : <Eye size={15} />}</button>
      </div>)}
    </div>
    <div className="cw-part-edit">
      <label>部件类型<select aria-label="部件类型" value={part.role} disabled={disabled} onChange={e => change({ role: e.target.value as CharacterPartRole })}>{Object.entries(ROLES).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>
      <label>覆盖内层<select aria-label="覆盖内层" value={part.covers ?? ''} disabled={disabled} onChange={e => change({ covers: e.target.value || null })}><option value="">未指定</option>{rows.filter(row => row.id !== part.id).map(row => <option key={row.id} value={row.id}>{row.name} · {row.id.slice(5)}</option>)}</select></label>
    </div>
    {locked && <p className="cw-muted">素体的几何变换已锁定。</p>}
    {!locked && editable && <details className="cw-part-transform" open><summary>位置、旋转与缩放</summary>
      <small>沿父节点坐标轴移动或旋转，以当前部件原点为基准。</small>
      {(['offset', 'rotation'] as const).map(kind => <div key={kind} className="cw-part-axes">{(['X', 'Y', 'Z'] as const).map((axis, i) => {
        const offset = kind === 'offset', label = (offset ? '位置 ' : '旋转 ') + axis
        return <label key={axis}><span>{label} <output>{draft[kind][i]}{offset ? ' m' : '°'}</output></span><input type="range" aria-label={label} disabled={disabled} min={offset ? -2 : -180} max={offset ? 2 : 180} step={offset ? .005 : 1} value={draft[kind][i]} onChange={e => { const values = [...draft[kind]] as PartTransform[typeof kind]; values[i] = Number(e.target.value); change({ transform: { ...draft, [kind]: values } }) }} /></label>
      })}</div>)}
      <label><span>等比缩放 <output>{Math.round(draft.scale * 100)}%</output></span><input type="range" aria-label="部件缩放" min="0.2" max="3" step="0.01" value={draft.scale} disabled={disabled} onChange={e => change({ transform: { ...draft, scale: Number(e.target.value) } })} /></label>
      <button disabled={disabled || !changes[part.id]?.transform} onClick={() => change({ transform: undefined })}><RotateCcw size={13} />复原部件位置</button>
    </details>}
    {editable && <div className="cw-button-row"><button className="cw-primary" disabled={busy || checking || !dirty} onClick={() => save(Object.values(changes))}>另存装配尝试</button><button disabled={busy || !dirty} onClick={() => setChanges({})}>丢弃草稿</button></div>}
    <section className="cw-part-check">
      <h3>部件相交检查</h3>
      <p className="cw-muted">检查已保存的覆盖关系。点选结果可定位相交区域，再判断是否露出或可以接受叠合。</p>
      <button disabled={!blender || !parts.some(row => row.covers) || dirty || busy || checking} onClick={() => void runCheck()}>{checking ? '正在检查…' : '检查已保存装配'}</button>
      {!blender && <p className="cw-muted">配置本机 Blender 后可运行相交检查。也可在分色视图中检查。</p>}
      {error && <p className="cw-error" role="alert">{error}</p>}
      {report?.asset_id === assetId && <ul className="cw-part-findings">{report.pairs.map(pair => <li key={pair.outer}>
        <strong>{rows.find(row => row.id === pair.outer)?.name} / {rows.find(row => row.id === pair.inner)?.name}</strong>
        {pair.status === 'intersection' ? <button disabled={dirty} aria-pressed={finding?.outer === pair.outer} onClick={() => finding?.outer === pair.outer ? setFinding(undefined) : locate(pair)}><Focus size={14} />{finding?.outer === pair.outer ? '退出定位' : '定位相交'} · {pair.count} 对三角面</button>
          : <span>{pair.status === 'clear' ? '未检出三角面相交' : '无法测量此部件对'}</span>}
      </li>)}</ul>}
      {editable && <button disabled={busy || checking || dirty || locked} onClick={() => repair(part, finding)}>将所选部件交给 Blender 修复</button>}
    </section>
  </div>
}
