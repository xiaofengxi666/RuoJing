import { useEffect, useImperativeHandle, useRef, useState, type ReactNode, type Ref } from 'react'
import { Check, ChevronRight, Gamepad2, GitFork, GitMerge, Keyboard, Link2, LoaderCircle, LockKeyhole, Pause, PenLine, Play, RotateCcw, Unlink } from 'lucide-react'
import { api, errMsg } from '../../api'
import { inspectPoint, inspectionDraft, relatedRequirements } from '../../parallel-inspection'
import { demoTiming, displayValue, firstDifference, gameKey, liveDraft, orderedPaths, slots, stageSize, takeDemo, type Adopted, type Demonstration, type Reading, type StageReplay } from '../../parallel-play'
import { playKeys } from '../../playtest-branches'
import { experimentFrame } from '../../preview-command'
import { formatRecordedEvent } from '../../playtest-recorder-utils'
import type { CoPlayAdopt, CoPlayVariants, PlaytestRegression, RecordedPlayEvent } from '../../types'
import DemoLockPanel from './DemoLockPanel'
import ParallelReadings, { LaneOutcome } from './ParallelReadings'
import { useParallelPlay } from './useParallelPlay'

type Props = {
  pid: string; build: CoPlayVariants; seed: number; replay: StageReplay; resume: Ref<StageReplay>; disabled: boolean
  onSaving: (saving: boolean) => void; onReplay: (events: RecordedPlayEvent[], candidate: number) => void
  onFusion: (take: Demonstration) => void
  onTimeline: (events: RecordedPlayEvent[], snapshot: Reading) => void
  onAskFix?: (text: string) => void; onAdopted: Adopted; onSaved: (name: string, replaced: boolean) => void
}

function ScaledGame({ children }: { children: ReactNode }) {
  const surface = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = surface.current!
    const observer = new ResizeObserver(([entry]) => {
      element.style.setProperty('--preview-scale', String(entry.contentRect.width / stageSize.width))
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return <div ref={surface} className="parallel-viewport" style={{ aspectRatio: stageSize.width / stageSize.height }}>{children}</div>
}

export default function CoPlayStage({ pid, build, seed, replay, resume, disabled, onSaving, onReplay, onFusion, onTimeline, onAskFix, onAdopted, onSaved }: Props) {
  const play = useParallelPlay(build, replay)
  const { lanes, independent, active, candidate, cursor, paused, setCursor } = play
  const [duration, setDuration] = useState(replay.duration ?? 150)
  const [key, setKey] = useState(replay.key ?? 'Space')
  const [field, setField] = useState(replay.field ?? '')
  const [intent, setIntent] = useState(replay.intent ?? '')
  const [questionField, setQuestionField] = useState('')
  const [guards, setGuards] = useState<PlaytestRegression['items'] | null>()
  const [confirm, setConfirm] = useState<CoPlayAdopt>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState('')
  const inspection = useRef<HTMLElement>(null)
  const timeline = useRef<HTMLDivElement>(null)
  const confirmation = useRef<HTMLDivElement>(null)
  const { parameter, versions } = build
  const blocked = disabled || play.busy || !!confirm
  const stopped = blocked || play.stopped
  const inspecting = paused && cursor === null
  const inspectable = !blocked && inspecting
  const detail = inspecting && play.point && play.snapshot
    ? inspectPoint(play.point, play.snapshot, lanes, independent, questionField) : null
  const related = detail && guards && play.point ? relatedRequirements(guards, lanes[play.point.lane]) : []
  useEffect(() => { if (play.point) inspection.current?.scrollIntoView({ block: 'nearest' }) }, [play.point])
  useEffect(() => { if (confirm) confirmation.current?.scrollIntoView({ block: 'nearest' }) }, [confirm])
  useEffect(() => {
    setGuards(undefined)
    if (!paused) return
    let active = true
    void api.playtestRegression(pid).then(data => {
      if (active) setGuards(data.current_revision === build.revision ? data.items : null)
    }).catch(() => { if (active) setGuards(null) })
    return () => { active = false }
  }, [paused, pid, build.revision, saved])
  const master = lanes[active]
  // Keep inputs and editor choices for a return trip. All observations must come from fresh pages.
  useImperativeHandle(resume, () => master ? {
    routes: independent ? lanes.map(lane => lane.events) : [master.events],
    candidate, active, cursor, intent, field, key, duration,
  } : replay, [master, independent, lanes, candidate, active, cursor, intent, field, key, duration, replay])
  const events = master?.events ?? []
  const step = cursor ?? events.length
  const samples = lanes.map(lane => cursor === null ? lane.samples.at(-1)! : lane.samples[step])
  const states = samples.map(sample => sample.fields)
  const choice = states[candidate]
  const paths = orderedPaths(states).filter(path => Object.hasOwn(choice, path))
  const path = paths.includes(field) ? field : paths[0]
  const take = !independent && master && takeDemo(build, seed, master, candidate, step)
  const canFuse = take && demoTiming(take.demo.events).canFuse
  const change = `${parameter.name} ${parameter.value} → ${versions[candidate].value}${parameter.unit ?? ''}`
  const choose = (index: number) => {
    play.setActive(index)
    play.setCandidate(index)
    setField(''); setError('')
  }
  const seek = (index: number) => {
    setCursor(index === events.length ? null : index)
    setField(''); setError('')
  }
  const save = async () => {
    if (disabled || !confirm || saving || play.busy || !take) return
    setSaving(true); onSaving(true); setError('')
    try {
      const result = await api.adoptCoPlay(pid, confirm)
      onAdopted(result.tuning, { revision: result.tuning.current_revision, demo: take.demo, fields: choice, preferred: path })
    } catch (reason) { setError(errMsg(reason)); setConfirm(undefined) }
    finally { setSaving(false); onSaving(false) }
  }

  return <>
    <div className="parallel-modes" data-paused={paused}>
      <div className="parallel-toggle" role="group" aria-label="操作方式">
        <button type="button" aria-pressed={!independent} disabled={blocked || paused}
          onClick={() => { if (independent) onReplay(events, candidate) }}><Link2 size={14}/>{independent ? `同步 ${slots[active]} 的操作` : '同步试玩'}</button>
        <button type="button" aria-pressed={independent} disabled={blocked || paused || cursor !== null}
          onClick={() => play.setIndependent(true)}><Unlink size={14}/> 分开试玩</button>
      </div>
      {master && lanes.every(lane => lane.canPause) && <button type="button" className="secondary small" disabled={blocked}
        onClick={() => void play.togglePause()}>{paused ? <Play size={14}/> : <Pause size={14}/>}{paused ? '继续' : '全部暂停'}</button>}
      {inspecting && !independent && lanes[0]?.events.length > 0 && play.snapshot?.[0] &&
        <button type="button" className="secondary small parallel-rules" disabled={blocked}
          title="在时光机重放原版的同步操作，返回时会从头重建平行试玩"
          onClick={() => onTimeline(lanes[0].events, play.snapshot![0])}><GitFork size={14}/>推演 A 版规则</button>}
      <small role="status">{play.pending || (inspecting ? '已暂停。点击画面提问，或聚焦画面按回车选中中心。点选不会操作游戏。'
        : cursor !== null ? '下方显示历史状态，画面仍为当前游戏。' : independent ? '操作只发给一版。重新同步会按选中版本的路线从头回放。'
          : '点击任一画面，或聚焦画面后按游戏键。每次发送一步，等待各版响应。')}</small>
    </div>
    <div className="parallel-games" style={{ '--lane-count': versions.length } as React.CSSProperties}>
      {versions.map((version, index) => {
        const lane = lanes[index]
        const first = lane && index && !independent ? firstDifference(lanes[0], lane) : null
        const url = new URL(version.url)
        url.searchParams.set('__ruojing_coplay', String(seed))
        const label = `${slots[index]} · ${index ? '候选' : '原版'}`
        const selected = independent ? active === index : candidate === index
        const canLock = !index && !independent && step > 0 && Object.keys(states[0] ?? {}).length > 0
        return <article key={version.url} data-selected={selected}>
          <button type="button" className="parallel-lane" disabled={blocked} aria-pressed={selected}
            title={canLock ? '选择原版，复验并锁定这段体验' : `选择 ${slots[index]} 版`}
            onClick={() => choose(index)}>
            <strong>{label}{selected ? <Check size={15}/> : canLock && <LockKeyhole size={13}/>}</strong>
            <span>{parameter.name} <b>{version.value}{parameter.unit}</b></span>
          </button>
          <ScaledGame>
            <iframe ref={frame => { if (frame) play.frames.current[index] = frame }} title={label} {...experimentFrame}
              sandbox="allow-scripts allow-same-origin" tabIndex={-1} {...stageSize} src={url.href}
              onLoad={() => void play.loaded(index)}/>
            <div className="parallel-hit" role={inspecting ? 'button' : 'group'} aria-label={label + (inspecting ? ' 选择提问位置' : ' 游戏操作区')}
              tabIndex={stopped && !inspectable ? -1 : 0} aria-disabled={stopped && !inspectable}
              onClick={event => {
                if (stopped && !inspectable) return
                event.currentTarget.focus({ preventScroll: true })
                const rect = event.currentTarget.getBoundingClientRect()
                const x = Math.floor((event.clientX - rect.left) * stageSize.width / rect.width)
                const y = Math.floor((event.clientY - rect.top) * stageSize.height / rect.height)
                if (x < 0 || x >= stageSize.width || y < 0 || y >= stageSize.height) return
                if (inspectable) void play.pick(index, x, y)
                else void play.action({ kind: 'click', x, y }, index)
              }}
              onKeyDown={event => {
                if (event.ctrlKey || event.altKey || event.metaKey || event.code === 'Escape' || !gameKey.test(event.code)) return
                event.preventDefault()
                if (event.repeat) return
                if (inspectable && (event.code === 'Enter' || event.code === 'Space')) void play.pick(index, stageSize.width / 2, stageSize.height / 2)
                else if (!stopped) void play.action({ kind: 'key', code: event.code, duration_ms: duration }, index)
              }}>
              {inspecting && play.point?.lane === index && <span className="parallel-marker" aria-hidden="true"
                style={{ left: play.point.x / stageSize.width * 100 + '%', top: play.point.y / stageSize.height * 100 + '%' }}/>}
            </div>
          </ScaledGame>
          <div className="parallel-caption">
            <LaneOutcome fields={lane?.samples.at(-1)?.fields}/>
            {!lane ? '等待游戏就绪' : independent ? `单独操作 ${lane.events.length} 步` : !index ? `原版 · 共 ${events.length} 步`
              : first === undefined ? '观测不全，无法可靠对照' : first === null ? '尚未观察到差异' : <button type="button" className="text-button" disabled={blocked}
                title="查看首次不同的状态字段，现场画面保持不变"
                onClick={() => { choose(index); seek(first); timeline.current?.scrollIntoView({ block: 'nearest' }) }}>
                <GitFork size={14}/>
                {first ? `第 ${first} 步首次不同` : '初始状态已不同'} <ChevronRight size={13}/></button>}
          </div>
          {samples[index]?.text && <small className="parallel-text">{samples[index].text}</small>}
        </article>
      })}
    </div>
    {play.error && <p role="alert">{play.error}</p>}
    {play.note && <p className="parallel-notice" role="status">{play.note}</p>}
    {master && !play.error && <>
      {detail && <section ref={inspection} className="parallel-inspect" aria-label="暂停位置详情">
        <div className="parallel-inspect-head">
          <strong>{detail.position}</strong>
          <small>{detail.entity ? '游戏报告对象 · ' + detail.entity : '未识别到具体实体，按画面位置提问'}</small>
          {detail.paths.length > 0 && <label>关注状态<select aria-label="暂停时关注的状态" value={detail.path} disabled={blocked}
            onChange={event => setQuestionField(event.target.value)}>
            {detail.paths.map(name => <option key={name} value={name}>{name}</option>)}
          </select></label>}
        </div>
        <div role="status">{detail.lines.map((line, index) => <p key={index}>{line}</p>)}</div>
        {guards === null && <small>未能读取本版回归要求，提问仅带上现场记录。</small>}
        {related.length > 0 && <details className="parallel-related">
          <summary>相同操作顺序的回归要求 · {related.length} 项</summary>
          {related.map((line, index) => <p key={index}>{line}</p>)}
          <small>仅按按键和按钮顺序关联。设备、种子和时长可能不同，仍须独立复验。</small>
        </details>}
        {onAskFix && !confirm && <div className="parallel-intent">
          <input value={intent} maxLength={500} disabled={blocked} aria-label="关于暂停位置的问题"
            placeholder="为什么这里会出现这个结果？" onChange={event => setIntent(event.target.value)}/>
          <button type="button" className="secondary small" disabled={blocked}
            onClick={() => onAskFix(inspectionDraft(build, lanes, seed, independent, intent, detail, related))}>
            <PenLine size={14}/> 生成提问草稿</button>
        </div>}
        <small>暂停画面仅作定位。下方的复验与锁定使用每步操作后的采样。</small>
      </section>}
      <div className="parallel-actions" aria-label="发送操作">
        <strong><Gamepad2 size={17}/>{independent ? `操作 ${slots[active]}` : '全部版本'}</strong>
        {master.controls.map(({ label, selector }, i) => <button type="button" key={i} disabled={stopped} className="secondary small parallel-control"
          title={selector} onClick={() => void play.action({ kind: 'click', selector })}>{label}</button>)}
        <div className="parallel-key"><Keyboard size={16}/>
          <select value={key} aria-label="选择游戏按键" disabled={stopped} onChange={event => setKey(event.target.value)}>
            {playKeys.map(code => <option key={code}>{code}</option>)}
          </select>
          <select value={duration} aria-label="按键时长" disabled={stopped} onChange={event => setDuration(Number(event.target.value))}>
            {[80, 150, 300, 600, 1000, 2000].map(ms => <option key={ms} value={ms}>{ms} ms</option>)}
          </select>
          <button className="secondary small" type="button" disabled={stopped} onClick={() => void play.action({ kind: 'key', code: key, duration_ms: duration })}>发送</button>
        </div>
      </div>
      {!independent && events.length > 0 && <div className="parallel-scrub" ref={timeline}>
        <label>{step ? `第 ${step} 步` : '初始状态'}<input type="range" min="0" max={events.length} value={step} disabled={blocked}
          aria-label="查看操作后的状态" onChange={event => seek(Number(event.target.value))}/></label>
        <span>{step ? formatRecordedEvent(events[step - 1]) : '尚未操作'}</span>
        {cursor !== null && <button type="button" className="text-button" disabled={blocked} onClick={() => seek(events.length)}>回到当前</button>}
        <button type="button" className="text-button" disabled={blocked} onClick={() => onReplay(events.slice(0, step), candidate)}>
          <RotateCcw size={14}/> 重放到此步</button>
        {cursor !== null && <small role="status">状态表显示所选步骤，游戏画面仍停留在第 {events.length} 步。</small>}
      </div>}
      <ParallelReadings states={states} independent={independent} step={step}/>
      {independent ? <p className="parallel-hint">每版的操作可能不同。选择一个版本同步后，可对照参数并复验。</p>
        : !paths.length ? <p className="parallel-hint">该版本没有可用的只读状态。可继续试玩，需提供 __ruojingInspect() 才能复验保存。</p>
          : !candidate && step > 0 ? <>
            <DemoLockPanel pid={pid} lock={{ revision: build.revision, fields: choice,
              demo: { ...stageSize, seed, events: events.slice(0, step) } }} disabled={blocked} onBusy={onSaving}
              onSaved={(name, replaced) => { setSaved(name); choose(1); onSaved(name, replaced) }}/>
            <button type="button" className="text-button" disabled={blocked} onClick={() => choose(1)}>返回候选</button>
          </> : !!take && <div className="parallel-pick">
            <label>选择版本<select value={candidate} disabled={blocked} onChange={event => choose(Number(event.target.value))}>
              <option value={0}>A · 锁定原版</option>
              {versions.slice(1).map((version, i) => <option value={i + 1} key={version.value}>{slots[i + 1]} · {version.value}{parameter.unit}</option>)}
            </select></label>
            <label>复验第 {step} 步的结果<select disabled={blocked} value={path} onChange={event => { setField(event.target.value); setError('') }}>
              {paths.map(name => <option key={name} value={name}>{name} = {displayValue(choice, name)}</option>)}
            </select></label>
            <button type="button" className="secondary parallel-use" disabled={blocked || !canFuse}
              onClick={() => onFusion(take)}><GitMerge size={15}/> 用这段示范做融合</button>
            <button type="button" className="primary parallel-keep" disabled={blocked} onClick={() => {
              setError('')
              setConfirm({ ...take.demo, expected_revision: build.revision, parameter_id: take.edit.id, value: take.edit.value, path, observed: choice[path] })
            }}>保留 {slots[candidate]} 版</button>
          </div>}
      {take && !canFuse && <small>四组融合的操作预算为 20 秒。请用滑块选取较早一步。</small>}
      {confirm ? <div ref={confirmation} className="parallel-confirm" role="status">
        <div><strong>{change}</strong><p>将独立复验第 {step} 步 {confirm.path} = {JSON.stringify(confirm.observed)} 和当前全部回归要求。
          通过后保存参数并重新加载游戏，可在「调参数」撤销。</p></div>
        <button type="button" className="secondary" disabled={saving} onClick={() => setConfirm(undefined)}>取消</button>
        <button type="button" className="primary parallel-apply" disabled={saving || disabled || play.busy} onClick={() => void save()}>
          {saving ? <LoaderCircle size={15} className="spin"/> : <Check size={15}/>}{saving ? '复验中…' : '复验通过后保存'}</button>
      </div> : !detail && onAskFix && (independent ? lanes.some(lane => lane.events.length) : step > 0) && <div className="parallel-intent">
        <input value={intent} maxLength={500} aria-label="共创目标" disabled={blocked} placeholder="想改哪里？例如，保留原解法，让失误后有机会补救"
          onChange={event => setIntent(event.target.value)}/>
        <button type="button" className="text-button" disabled={blocked}
          onClick={() => onAskFix(liveDraft(build, lanes, seed, step, intent, independent))}><PenLine size={14}/> 生成共创草稿</button>
      </div>}
      {saved && <p role="status" className="parallel-saved">已锁定原版 · {saved}</p>}
      {error && <p role="alert">{error}</p>}
    </>}
  </>
}
