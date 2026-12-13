import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, Download, Pause, Play, RotateCw, Wrench, X } from 'lucide-react'
import { api, type GodotRecording, type GodotSlots } from '../../api'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'

function Sequence({ recording }: { recording: GodotRecording }) {
  const [time, setTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  useEffect(() => {
    if (!playing) return
    const origin = performance.now() - time
    const timer = window.setInterval(() => {
      const next = Math.min(recording.duration_ms, Math.round(performance.now() - origin))
      setTime(next)
      if (next >= recording.duration_ms) setPlaying(false)
    }, 50)
    return () => window.clearInterval(timer)
  }, [playing, recording])
  const frame = recording.frames.reduce((last, next) => next.elapsed_ms <= time ? next : last, recording.frames[0])
  if (!frame) return null
  const step = recording.steps.find(s => s.start_ms <= time && time < s.end_ms)
  return <section className="godot-sequence" aria-label="试玩时序">
    <ResourceImage src={frame.url} alt={step?.label ?? '试玩画面'} />
    <div><button className="btn" aria-label={playing ? '暂停录制回放' : '播放录制回放'} onClick={() => {
      if (time === recording.duration_ms) setTime(0)
      setPlaying(!playing)
    }}>{playing ? <Pause size={15}/> : <Play size={15}/>}</button>
    <input type="range" aria-label="录制模拟时间" min={0} max={recording.duration_ms} value={time} onChange={e => {
      setPlaying(false); setTime(Number(e.target.value))
    }} /><output>{(time / 1000).toFixed(1)} s · {step?.label ?? '试玩画面'}</output></div>
    <small>{recording.sampled_frames} 帧采样 · {recording.fps} Hz · {recording.truncated ? '达到录制上限' : '录制结束'}</small>
    {recording.video_url && <ResourceLink className="btn" href={recording.video_url} download="Godot-playtest.mp4"><Download size={14}/>下载 MP4</ResourceLink>}
    {recording.video_error && <p>{recording.video_error}</p>}
    <p>闪烁 {recording.facts.flicker.length} 处 · 跳变 {recording.facts.jumps.length} 处 · 输入后无明显变化 {recording.facts.unchanged_inputs.length} 处</p>
    {recording.facts.unchanged_inputs.length > 0 && <small>{recording.facts.unchanged_inputs.map(s => s.label).join('、')}</small>}
  </section>
}

export default function GodotModelSlots({ pid, onClose }: { pid: string; onClose: () => void }) {
  const [state, setState] = useState<GodotSlots | null>(null)
  const [slot, setSlot] = useState('')
  const [asset, setAsset] = useState('')
  const [capture, setCapture] = useState(false)
  const [record, setRecord] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [repairId, setRepairId] = useState('')
  useEffect(() => {
    if (!repairId) return
    let live = true
    let timer: number
    async function poll() {
      try {
        const run = await api.run(repairId)
        if (!live) return
        if (['completed', 'failed', 'cancelled', 'incomplete', 'interrupted'].includes(run.status)) {
          setRepairId('')
          setRefresh(n => n + 1)
          if (run.status !== 'completed') setError(run.error || '专家修复尚未交付，请查看运行记录。')
        } else timer = window.setTimeout(poll, 1500)
      } catch (e) {
        if (live) { setRepairId(''); setError(e instanceof Error ? e.message : String(e)) }
      }
    }
    void poll()
    return () => { live = false; window.clearTimeout(timer) }
  }, [repairId])
  useEffect(() => {
    let live = true
    api.godotSlots(pid).then(result => {
      if (!live) return
      setState(result)
      setSlot(current => current in result.slots ? current : Object.keys(result.slots)[0] ?? '')
      setAsset(current => result.candidates.some(item => item.id === current) ? current : '')
    }).catch(e => { if (live) setError(String(e.message ?? e)) })
    return () => { live = false }
  }, [pid, refresh])

  async function replay() {
    if (!state?.has_route || busy) return
    setBusy(true)
    setError('')
    try {
      const report = await api.tryGodotSlot(pid, { slot: slot || null, expected_revision: state.revision, asset_id: slot && asset || null, capture, record: capture && record })
      setState({ ...state, revision: report.revision, report })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const report = state?.report
  async function repair() {
    if (!state || !report?.id || busy || repairId) return
    setBusy(true)
    setError('')
    try { setRepairId((await api.repairGodotSlot(pid, report.id, state.revision)).id) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }
  const subject = report?.candidate ? state?.candidates.find(item => item.id === report.candidate)?.name ?? report.candidate : '当前模型'
  return createPortal(<Modal title="模型换装与复验" wide onClose={onClose}
    footer={<button className="btn primary" disabled={!state?.has_route || busy || !!repairId} onClick={() => void replay()}><Play size={15} />
      {busy ? '正在试玩…' : !slot ? '试玩当前工程' : asset ? '复验并应用' : '复验当前模型'}</button>}>
    {error && <p role="alert">{error} <button className="btn" disabled={busy} onClick={() => setRefresh(n => n + 1)}><RotateCw size={14} />刷新</button></p>}
    {!state && !error && <p role="status">读取工程槽位…</p>}
    {state && !state.has_route && <p>工程缺少试玩路线 ruojing-playtest.json。</p>}
    {state?.has_route && <div className="godot-slot-form">
      {slot && <><label>工程槽位<select value={slot} disabled={busy} onChange={e => setSlot(e.target.value)}>
        {Object.entries(state.slots).map(([id, item]) => <option key={id} value={id}>{item.label || id} · {item.target}</option>)}</select></label>
      <label>替换模型<select value={asset} disabled={busy} onChange={e => setAsset(e.target.value)}>
        <option value="">当前模型</option>{state.candidates.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></>}
      <label className="godot-slot-capture"><input type="checkbox" checked={capture} disabled={busy} onChange={e => setCapture(e.target.checked)} />
        打开 Godot 渲染窗口并保存实机帧</label>
      {capture && <label className="godot-slot-capture"><input type="checkbox" checked={record} disabled={busy} onChange={e => setRecord(e.target.checked)} />
        录制连续帧并检查画面变化</label>}
    </div>}
    {report && <section aria-label="最近一次复验" className="godot-slot-report">
      <h3>{report.ok ? <Check size={17} /> : <X size={17} />}{report.ok ? '通过' : '失败'} · {report.slot ? (state?.slots[report.slot]?.label || report.slot) + ' · ' + subject : '工程试玩'}</h3>
      {report.revision !== state?.revision && <p>此报告来自较早的工程版本。</p>}
      {report.route_check && <p>原路线通过 {report.route_check.passed}/{report.route_check.total} 步
        {report.route_check.failed_step ? ' · 失败步骤 ' + report.route_check.failed_step : ' · 全部步骤通过'}</p>}
      {!report.ok && report.candidate && report.id && report.revision === state?.revision &&
        <button className="btn" disabled={busy || !!repairId} onClick={() => void repair()}><Wrench size={15}/>
          {repairId ? '专家正在修复…' : '交给 Godot 专家修复'}</button>}
      <ul>{report.observations.map(item => <li key={item.step}>步骤 {item.step} · {state?.slots[item.slot]?.label || item.slot}
        {item.ok ? item.clip ? ` · ${item.clip} 骨骼姿态变化 ${item.changed_frames} 帧` : ' · 模型已实例化' : ` · ${item.reason}`}
        {item.facing?.forward_axis && ` · 正面 ${item.facing.forward_axis}，移动 ${item.facing.moving_frames} 帧`}
        {item.facing?.min_dot != null && `，最小点积 ${item.facing.min_dot.toFixed(2)}`}</li>)}</ul>
      {report.frames.length > 0 && <div className="godot-slot-frames">{report.frames.map(frame =>
        <figure key={frame.url}><ResourceImage src={frame.url} alt={frame.label} /><figcaption>{frame.label}</figcaption></figure>)}</div>}
      {report.recording && <Sequence key={report.recording.frames[0]?.url} recording={report.recording} />}
      <details open={!report.ok}><summary>Godot 运行记录</summary><pre>{report.log}</pre></details>
    </section>}
  </Modal>, document.body)
}

