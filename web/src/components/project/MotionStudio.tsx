import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { PenTool, Play, RotateCcw, Save } from 'lucide-react'
import { api, errMsg } from '../../api'
import { studioApi } from '../../studio-api'
import type { GameTuning } from '../../types'
import { demoInk, fitTrajectory, mapTrajectory, suggestedMapping, labels, units,
  type Axis, type Ink, type Mapping, type MotionKind, type Point } from '../../trajectory'
import MotionMeasure from './MotionMeasure'
import type { MeasuredPair } from '../../motion-measure'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'

const modes = { jump: '匀速跳跃', drift: '按时间加速', follow: '镜头跟随' }
const instructions = {
  jump: '从起跳点画到落点。横向匀速，用水平位置推算时间，画慢一点也可以。',
  drift: '按希望的节奏拖动，保留每个采样点的相对时间，允许折返。',
  follow: '按希望的节奏向十字目标拖动。点「设置目标」可移动固定的跟随目标。',
}
const path = (points: Point[]) => points.map(p => p.x + ',' + p.y).join(' ')
const fmt = (n: number) => +n.toFixed(3)
const focusDefault = { x: 560, y: 70 }

type Preview = Awaited<ReturnType<typeof studioApi.previewOrbit>>
const parametersOf = (example: Preview) => example.tuning.parameters.map(p => ({ ...p, unit: p.unit ?? '' }))
type Orbit = { original: Preview; showing: Preview; values: Record<string, number>; request: string; mapping: Mapping }

export default function MotionStudio({ project, revision, disabled, onAdopted, onAskFix, onBusy, onPrototype }: StudioProps) {
  const [orbit, setOrbit] = useStudioDraft<Orbit | undefined>('orbit', undefined)
  const [showGame, setShowGame] = useState(false)
  const [mode, setMode] = useStudioDraft<MotionKind>('mode', 'jump')
  const [ink, setInk] = useStudioDraft<Ink[]>('ink', () => demoInk('jump'))
  const [focus, setFocus] = useStudioDraft('focus', focusDefault)
  const [placing, setPlacing] = useState(false)
  const [example, setExample] = useStudioDraft('example', true)
  const [seconds, setSeconds] = useStudioDraft('seconds', '1.2')
  const [scale, setScale] = useStudioDraft('scale', '1')
  const [invert, setInvert] = useStudioDraft('invert', false)
  const [tuning, setTuning] = useState<GameTuning | null>()
  const [projectMapping, setProjectMapping] = useStudioDraft<Mapping | undefined>('projectMapping', undefined)
  const mapping = orbit?.mapping ?? projectMapping ?? {}
  const setMapping = (next: Mapping) => orbit ? setOrbit({ ...orbit, mapping: next }) : setProjectMapping(next)
  const [error, setError] = useState('')
  const [playing, setPlaying] = useState(false)
  const [cursor, setCursor] = useState(1)
  const pointer = useRef<{ id: number; inverse: DOMMatrix; points: Ink[] } | null>(null)
  const [stroke, setStroke] = useState<Ink[]>()
  const [measurement, setMeasurement] = useStudioDraft<{ key: string; pair: MeasuredPair } | undefined>('measurement', undefined)
  const [confirm, setConfirm] = useState(false)
  const target = { mode, scale: mode === 'follow' ? 1 : +scale, seconds: +seconds, points: ink, focus }
  const params = orbit ? parametersOf(orbit.original) : tuning?.parameters ?? []
  let fit: ReturnType<typeof fitTrajectory> | undefined
  let baseline: ReturnType<typeof mapTrajectory> | undefined
  let simulated, previous, problem = ''
  try {
    fit = fitTrajectory(target)
    baseline = mapTrajectory(fit, params, mapping, invert)
  } catch (reason) { problem = errMsg(reason) }
  // Key comparisons by the original fit. Selecting a measured alternative
  // should not invalidate the very evidence used to choose it.
  const signature = JSON.stringify([target, baseline?.values, mapping, invert, orbit?.original.fingerprint])
  const measured = measurement?.key === signature ? measurement.pair : undefined
  const refined = measured?.refinement?.selected ? measured.refinement.best : undefined
  const realPath = refined?.result ?? measured?.candidate
  let mapped = baseline
  try {
    if (fit && baseline) {
      if (refined) mapped = mapTrajectory(fit, params, mapping, invert, refined.values)
      simulated = fitTrajectory(target, mapped!.overrides)
      previous = fitTrajectory(target, mapped!.original)
    }
  } catch (reason) { problem = errMsg(reason) }
  const proposed = simulated || fit
  const candidateLabel = refined ? '微调值' : '拟合值'
  const fitted = !!orbit && Object.keys(orbit.values).length > 0
  const outdated = fitted && JSON.stringify(orbit.values) !== JSON.stringify(mapped?.values)
  const current = proposed?.path[Math.round((proposed.path.length - 1) * cursor)]

  useEffect(() => {
    let active = true
    void api.gameTuning(project.id).then(data => {
      if (!active) return
      if (data && data.current_revision !== revision) throw Error('参数版本已变化，请刷新概览。')
      setTuning(data)
      if (data) setProjectMapping(previous => previous ?? suggestedMapping(data.parameters))
    }).catch(reason => { if (active) { setError(errMsg(reason)); setTuning(null) } })
    return () => { active = false }
  }, [project.id, revision])

  useEffect(() => {
    if (!playing) return
    const start = performance.now() - (cursor >= 1 ? 0 : cursor) * +seconds * 1000
    let frame: number
    const tick = (time: number) => {
      const next = Math.min(1, Math.max(0, (time - start) / (+seconds * 1000)))
      setCursor(next)
      if (next < 1) frame = requestAnimationFrame(tick)
      else setPlaying(false)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, seconds])

  async function previewExample(values: Record<string, number> = {}) {
    if (disabled) return
    onBusy(true); setError('')
    try {
      const showing = Object.keys(values).length === 0 && orbit ? orbit.original
        : await studioApi.previewOrbit(project.id, { expected_revision: revision, values })
      const original = orbit?.original ?? showing
      setOrbit({ original, showing, values, request: crypto.randomUUID(),
        mapping: orbit?.mapping ?? suggestedMapping(parametersOf(original)) })
      setShowGame(true)
    } catch (reason) { setError(errMsg(reason)) }
    finally { onBusy(false) }
  }

  async function keepExample() {
    if (disabled || !orbit || outdated) return
    onBusy(true); setError('')
    try {
      const child = await studioApi.keepOrbit(project.id, { expected_revision: revision, values: orbit.values,
        fingerprint: orbit.showing.fingerprint, request_id: orbit.request })
      onPrototype(child)
    } catch (reason) { setError(errMsg(reason)) }
    finally { onBusy(false) }
  }

  function reset(next: MotionKind) {
    setShowGame(false)
    setMode(next); setInk(demoInk(next)); setFocus(focusDefault); setPlacing(false)
    setPlaying(false); setCursor(1); setConfirm(false); setExample(true)
  }
  function draw(event: PointerEvent<SVGSVGElement>) {
    if (confirm || disabled || !event.isPrimary) return
    const svg = event.currentTarget
    // Keep both the pad transform and the last fit stable during a stroke.
    // Reflowing a centered modal as intermediate fits fail would bend the input.
    const inverse = pointer.current?.inverse ?? svg.getScreenCTM()!.inverse()
    const pos = new DOMPoint(event.clientX, event.clientY).matrixTransform(inverse)
    const point = { x: Math.max(0, Math.min(640, pos.x)), y: Math.max(0, Math.min(310, pos.y)), t: event.timeStamp }
    if (event.type === 'pointerdown') {
      if (event.button !== 0) return
      setPlaying(false); setCursor(1)
      if (placing) { setFocus(point); setPlacing(false); return }
      pointer.current = { id: event.pointerId, inverse, points: [point] }
      svg.setPointerCapture(event.pointerId)
      setStroke([point])
    } else if (pointer.current?.id === event.pointerId) {
      const list = pointer.current.points, last = list.at(-1)!
      if (event.type === 'pointermove' && Math.hypot(last.x - point.x, last.y - point.y) < 2) return
      const next = [...(list.length === 512 ? list.filter((_, i) => i % 2 === 0) : list), point]
      pointer.current.points = next
      if (event.type === 'pointerup') {
        pointer.current = null
        setInk(next); setExample(false); setStroke(undefined)
      } else setStroke(next)
    }
  }

  function draft() {
    if (!fit) return
    onAskFix(['请依据本次轨迹示范调整运动，保留原有规则和操作。', modes[mode] + '，总时长 ' + seconds + ' 秒，画板每像素 ' + target.scale + ' 游戏单位。',
      '横轴向右、纵轴向下，向上初速度按向上为正。' + (mode === 'follow' ? '镜头跟随固定点 ' + JSON.stringify(focus) : ''),
      (Object.keys(fit.params) as Axis[]).map(axis => labels[axis] + ' ' + fmt(fit.params[axis]!) + ' ' + units[axis]).join('，'),
      '模型拟合均方根误差 ' + fmt(fit.error) + ' px，尚需在游戏里验证。目标点 (x,y,相对时间) 如下',
      JSON.stringify(ink.filter((_, i) => i % Math.ceil(ink.length / 24) === 0 || i === ink.length - 1)
        .map(p => [fmt(p.x), fmt(p.y), fmt(mode === 'jump' ? (p.x - ink[0].x) / (ink.at(-1)!.x - ink[0].x) : (p.t - ink[0].t) / (ink.at(-1)!.t - ink[0].t))])),
      ...(mapped ? ['选中的' + candidateLabel + '（游戏参数）' + JSON.stringify(mapped.values)] : []),
      measured && realPath ? '游戏副本实测均方根误差 ' + fmt(measured.original.error) + ' → ' + fmt(realPath.error) +
        ' px，候选终点偏差 ' + fmt(realPath.landingError) + ' px。' : '请在游戏内测量运行轨迹，比较最高点和终点，说明偏差。'].join('\n'))
  }

  async function save() {
    if (disabled || !mapped || !confirm) return
    onBusy(true); setError('')
    try { await api.saveGameTuning(project.id, mapped.values, revision); onAdopted() }
    catch (reason) { setError(errMsg(reason)); setConfirm(false) }
    finally { onBusy(false) }
  }
  return <div className="studio-grid motion-studio">
    <section>
      <div className="studio-row motion-source">
        <strong>{orbit ? '示例游戏 · 星环邮差' : '当前工程'}</strong>
        <button className="secondary small orbit-open" disabled={disabled || confirm} onClick={() => {
          if (orbit) { setOrbit(undefined); setShowGame(false); setError('') }
          else void previewExample()
        }}>{orbit ? '返回当前工程' : '试用跳跃示例'}</button>
      </div>
      {orbit && <div className="studio-switch orbit-tabs">
        <button disabled={disabled} aria-pressed={!showGame} onClick={() => setShowGame(false)}>画轨迹</button>
        <button disabled={disabled} className="orbit-original" aria-pressed={showGame && !fitted} onClick={() => void previewExample()}>试玩原参数</button>
        <button disabled={disabled || !mapped?.changed} className="orbit-fitted" aria-pressed={showGame && fitted && !outdated}
          onClick={() => mapped && void previewExample(mapped.values)}>试玩{candidateLabel}</button>
      </div>}
      {showGame && orbit ? <>
        <iframe title="星环邮差跳跃示例" className="orbit-preview" key={orbit.request} src={orbit.showing.url}
          sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/>
        <small>起跳后尝试补跳，观察能否穿环。切换到「画轨迹」即可重画，默认 1.2 秒跳跃示例可一次穿环落地。选「镜头跟随」时按回车观察远景移动。</small>
      </> : <>
      <div className="studio-row"><h3><PenTool size={17}/> {example ? '示例轨迹 · 拖动重画' : '我的轨迹'}</h3>
        <button className="text-button" disabled={confirm} onClick={() => reset(mode)}><RotateCcw size={13}/> 恢复示例</button>
      </div>
      <p>{instructions[mode]}</p>
      <svg className="motion-pad" viewBox="0 0 640 310" role="img" aria-label="按住并拖动画出目标轨迹"
        onPointerDown={draw} onPointerMove={draw} onPointerUp={draw} onLostPointerCapture={() => { pointer.current = null; setStroke(undefined) }}>
        <defs><pattern id="motionGrid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="currentColor" opacity=".12"/></pattern></defs>
        <rect width="640" height="310" fill="url(#motionGrid)"/>
        {mode === 'follow' && <path d={'M' + (focus.x - 10) + ' ' + focus.y + 'h20m-10 -10v20'} stroke="currentColor" strokeWidth="3"/>}
        {!stroke && previous && mapped?.changed && <polyline points={path(previous.path)} stroke="var(--text-dim)" strokeDasharray="4 6" strokeWidth="2" fill="none"/>}
        <polyline points={path(stroke ?? ink)} stroke="var(--brand-strong)" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round" opacity=".65"/>
        {!stroke && proposed && <polyline points={path(proposed.path)} stroke="var(--ok)" strokeWidth="3" strokeDasharray="8 4" fill="none"/>}
        {!stroke && measured && realPath && <>
          <polyline points={path(measured.original.path)} stroke="var(--text)" strokeDasharray="2 5" strokeWidth="2" fill="none"/>
          <polyline points={path(realPath.path)} stroke="var(--warn)" strokeWidth="3" fill="none"/>
        </>}
        <circle r="6" cx={(stroke ?? ink)[0].x} cy={(stroke ?? ink)[0].y} fill="var(--brand-strong)"/>
        <circle r="9" cx={(stroke ?? ink).at(-1)!.x} cy={(stroke ?? ink).at(-1)!.y} fill="none" stroke="var(--brand-strong)" strokeWidth="2"/>
        {!stroke && current && <circle r="6" cx={current.x} cy={current.y} fill="var(--ok)"/>}
      </svg>
      <div className="studio-row motion-key"><span>━ 目标轨迹</span><b>┅ 模拟轨迹</b>{mapped?.changed && <small>┄ 原参数模拟</small>}
        {measured && <><small>· 原版实测</small><span style={{ color: 'var(--warn)' }}>━ {candidateLabel}实测</span></>}
        {mode === 'follow' && <button className="text-button" aria-pressed={placing} disabled={confirm} onClick={() => setPlacing(!placing)}>{placing ? '点击画板定位' : '设置目标'}</button>}
      </div>
      <div className="studio-row">
        <button className="secondary small" disabled={!proposed} onClick={() => setPlaying(!playing)}><Play size={13}/> {playing ? '暂停' : '模拟'}</button>
        <input type="range" aria-label="模拟进度" min="0" max="1" step=".001" value={cursor} onChange={e => { setPlaying(false); setCursor(+e.target.value) }}/>
        <output>{fmt(cursor * target.seconds)} s</output>
      </div>
      {proposed && <div className="studio-stats">
        <span>均方根误差<strong>{fmt(proposed.error)} px</strong></span><span>终点偏差<strong>{fmt(proposed.landingError)} px</strong></span>
        <span>相对起点升高<strong>{fmt(proposed.peak)} 单位</strong></span>
      </div>}
      <small>以 60 Hz 采样。模拟仅考虑选定的运动模型，不含碰撞、阻力和游戏中的其他规则。未映射的量按拟合值模拟。</small>
      </>}
    </section>
    <section>
      <h3>反求游戏参数</h3>
      <fieldset disabled={confirm || disabled}>
        <div className="studio-fields">
          <label>运动模型<select value={mode} onChange={e => reset(e.target.value as MotionKind)}>{Object.entries(modes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
          <label>时长 (s)<input type="number" min=".1" max="20" step=".1" value={seconds} onChange={e => { setPlaying(false); setSeconds(e.target.value) }}/></label>
          {mode !== 'follow' && <label>单位 / px<input type="number" min=".01" max="1000" step=".01" value={scale} onChange={e => setScale(e.target.value)}/></label>}
        </div>
        {fit && (Object.keys(fit.params) as Axis[]).map(axis => {
          const row = mapped?.rows.find(r => r.axis === axis)
          return <div className="motion-map" key={axis}>
            <label>{labels[axis]}<b>{fmt(fit!.params[axis]!)} {units[axis]}</b></label>
            {!!params.length && <select aria-label={labels[axis] + '对应参数'} value={mapping[axis] ?? ''} onChange={e => setMapping({ ...mapping, [axis]: e.target.value })}>
              <option value="">仅模拟</option>{params.map(p => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}</select>}
            {row?.param && <small>{row.param.value} → {row.value} {row.param.unit}</small>}
          </div>
        })}
        {!!params.length && mode !== 'follow' && <label className="studio-check"><input type="checkbox" checked={invert} onChange={e => setInvert(e.target.checked)}/> 游戏用负值表示向上速度</label>}
      </fieldset>
      {baseline && Object.keys(baseline.values).length > 0 && <MotionMeasure demoUrl={orbit?.original.url} key={(orbit ? 'demo' : 'project') + mode} pid={project.id} revision={revision} target={target} values={baseline.values} parameters={params} disabled={disabled || confirm}
        onBusy={onBusy} measured={measured} onChange={pair => { setMeasurement(pair ? { key: signature, pair } : undefined); if (pair) setShowGame(false) }}/>}
      {!orbit && tuning === null && <p>此工程没有调参表。可以生成创作草稿，或点「试用跳跃示例」实测轨迹。</p>}
      {problem && <p role="alert">{problem}</p>}{error && <p role="alert">{error}</p>}
      {confirm && <p>将按上方映射和步长把{candidateLabel}写入工程。请确认单位与方向，保存后在试玩页检查实际效果，可从调参面板撤销。</p>}
      <div className="studio-actions">
        {orbit ? <>
          <p>{outdated ? '映射已改变，请先试玩新的' + candidateLabel + '。' : '将当前预览的' + (fitted ? candidateLabel : '原参数') + '保存为独立 Web 项目。当前工程保持原样。'}</p>
          <button className="primary orbit-create" disabled={disabled || outdated} onClick={() => void keepExample()}><Save size={15}/> 将{fitted ? candidateLabel : '原参数'}存为新项目</button>
        </> : confirm ? <><button className="secondary" disabled={disabled} onClick={() => setConfirm(false)}>返回</button>
          <button className="primary" disabled={disabled} onClick={() => void save()}>确认保存并试玩</button></> :
          <><button className="secondary" disabled={disabled || !fit} onClick={draft}>生成草稿</button>
            {tuning && <button className="primary" disabled={disabled || !mapped?.changed} onClick={() => setConfirm(true)}><Save size={15}/> 应用参数</button>}</>}
      </div>
    </section>
  </div>
}
