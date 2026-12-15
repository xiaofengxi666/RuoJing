import { useState } from 'react'
import { errMsg } from '../../api'
import { studioApi } from '../../studio-api'
import { histogram, timingSummary, twinAction } from '../../twin'
import type { RecordedPlayEvent } from '../../types'

type Props = { pid: string; revision: string; events: RecordedPlayEvent[]; sampleId: string; viewport: { width?: number; height?: number }; disabled: boolean }

export default function CalibrateTake({ pid, revision, events, sampleId, viewport, disabled }: Props) {
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(0)
  const [error, setError] = useState('')
  const data = histogram(events, viewport)
  if (!data) return <p className="machine-warning">这段操作的按键或点击分区无法完整核对，未用于分身校准。</p>
  const submit = async () => {
    if (disabled || !consent || busy) return
    setBusy(true); setError('')
    try {
      const result = await studioApi.calibrate(pid, { expected_revision: revision, sample_id: sampleId, consent, ...data })
      setSaved(result.habits?.samples ?? 0)
    } catch (reason) { setError(errMsg(reason)) }
    finally { setBusy(false) }
  }
  return <details className="calibrate-take" onToggle={event => {
    if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: 'nearest' })
  }}>
    <summary>用这段真人试玩校准玩家分身</summary>
    <p>仅向本机核心提交按键和点击分区的次数与按住时长分布、间隔分布、重复次数及录制编号。分身校准不保存原始序列、页面文字或游戏状态。可在 GameMind 的「玩家分身」里清除。</p>
    <div className="calibration-preview">
      <strong>整段共 {events.length} 次操作 · 连续重复 {data.repeats} 次</strong>
      <span>操作间隔　{timingSummary(data.gaps, 'gaps') || '只有一次操作'}</span>
      <div tabIndex={0} role="region" aria-label="按键与点击分区的按住时长统计">
        {Object.entries(data.actions).sort((a, b) => b[1] - a[1]).map(([key, count]) =>
          <div key={key}><b>{twinAction(key)} × {count}</b><span>按住　{timingSummary(data.action_holds[key])}</span></div>)}
      </div>
    </div>
    {saved ? <p role="status">已校准，本项目共 {saved} 段授权样本。</p> : <div className="machine-row">
      <label><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} disabled={disabled || busy}/> 试玩者已同意用本段操作统计校准分身</label>
      <button className="secondary small" disabled={!consent || disabled || busy} onClick={() => void submit()}>保存统计</button>
    </div>}
    {error && <p role="alert">{error}</p>}
  </details>
}
