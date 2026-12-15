import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight, ArrowUpRight, CheckCircle2, ChevronLeft, ChevronRight, CircleAlert, GitFork,
  GitMerge, History, LoaderCircle, LockKeyhole, MousePointerClick, RotateCcw,
} from 'lucide-react'
import { api, errMsg } from '../../api'
import { branchChoices, branchDemo, branchDraft, branchLock, differentFields, directionalCheck, inputOnly, type BranchSide } from '../../playtest-branches'
import { demoTiming, type Adopted } from '../../parallel-play'
import { baselineCapacity, formatRecordedEvent, MAX_TIMELINE_EVENTS, type TimelineInput } from '../../playtest-recorder-utils'
import type { BranchComparison, BranchRequest, BranchSample, GameTuning, RecordedPlayEvent, TuningDemo } from '../../types'
import CalibrateTake from './CalibrateTake'
import RuleTimeline from './RuleTimeline'
import type { ClockMark } from '../../timeline'
import FusionDialog from './FusionDialog'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './play-time-machine.css'

type Props = {
  pid: string; revision: string; events: RecordedPlayEvent[]; precise: TimelineInput[]; marks: ClockMark[]; clipped: boolean; sampleId: string; elapsed: number; viewport: { width?: number; height?: number }
  disabled: boolean; onClose: () => void; onRecord: (seed: number) => void; recordingSeed?: number; onSaved: (name: string) => void
  onRegression: () => void; onAskFix?: (text: string) => void; tuning: GameTuning | null; onAdopted: Adopted
}
type Trial = { request: BranchRequest; result: BranchComparison; baselines: Awaited<ReturnType<typeof api.playtestBaselines>> }
const sides = ['original', 'alternate'] as const
const labels = { original: 'A · 原路线', alternate: 'B · 分支' }

function valueAt(sample: BranchSample, path: string) {
  return Object.hasOwn(sample.fields, path) ? JSON.stringify(sample.fields[path]) : '未观测'
}

function momentLabel(index: number, fork: number, end: number, first: number | null) {
  if (index < 0) return '分岔前'
  const label = index === first ? '首次差异' : index === fork ? '分岔' : '结尾'
  return `第 ${index + 1} 步 · ${label}${index === end && label !== '结尾' ? ' / 结尾' : ''}`
}

export default function PlayTimeMachine({ pid, revision, events, precise, marks, clipped, elapsed, sampleId, recordingSeed, viewport, disabled, tuning, onAdopted, onRecord, onClose, onSaved, onRegression, onAskFix }: Props) {
  const last = events.length - 1
  const [timeline, setTimeline] = useState(false)
  const [fork, setFork] = useState(last)
  const [end, setEnd] = useState(last)
  const [choice, setChoice] = useState('')
  const [seed, setSeed] = useState(String(recordingSeed ?? 123))
  const [pending, setPending] = useState<'compare' | 'lock' | ''>('')
  const [error, setError] = useState('')
  const [trial, setTrial] = useState<Trial | null>(null)
  const [fusion, setFusion] = useState<{ demo: TuningDemo; branch: string }>()
  const [moment, setMoment] = useState(last)
  const [side, setSide] = useState<BranchSide>('alternate')
  const [field, setField] = useState('')
  const [directional, setDirectional] = useState(false)
  const [text, setText] = useState('')
  const [name, setName] = useState('')
  const [replace, setReplace] = useState('')
  const [saved, setSaved] = useState('')
  const busy = !!pending
  const blocked = disabled || busy
  const options = events.length ? branchChoices(events, fork) : new Map<string, RecordedPlayEvent>()
  const selected = choice || options.keys().next().value || ''
  const capacity = Math.min(baselineCapacity(events), baselineCapacity(events.map((input, index) =>
    index === fork ? options.get(selected) ?? input : input)))
  const tooLong = end >= capacity
  const validSeed = /^\d{1,10}$/.test(seed) && Number(seed) <= 4294967295
  const result = trial?.result
  const before = moment === -1
  const sampleAt = (route: BranchSide) => before ? result![route].before : result![route].steps[moment]
  const changed = result ? differentFields(sampleAt('original'), sampleAt('alternate')) : []
  const fields = result ? Object.keys(sampleAt(side).fields).sort((left, right) => Number(changed.includes(right)) - Number(changed.includes(left))) : []
  const path = field || fields[0] || ''
  const summaryFields = result ? [...new Set([...changed, ...Object.keys(sampleAt('original').fields), ...fields])].slice(0, 5) : []
  if (path && !summaryFields.includes(path)) summaryFields.splice(4, 1, path)
  const canSelect = !saved && !before && result?.status !== 'unverified'
  const direction = trial && directionalCheck(trial.result[side], moment, path)
  const lock = trial && branchLock(trial.request, trial.result, side, moment, path, text, name, directional)
  const full = !!trial && trial.baselines.items.length >= trial.baselines.limit
  const target = trial?.baselines.items.find(item => item.id === replace)
  const moments = [...new Set([-1, fork, result?.first_difference ?? fork, end])]
  const track = useRef<HTMLDivElement>(null)
  const checkpoints = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const group = (trial ? checkpoints : track).current
    if (!group) return
    const current = group.querySelector<HTMLButtonElement>('[aria-pressed=true]')
    current?.focus({ preventScroll: true })
    current?.scrollIntoView({ block: 'nearest', inline: 'center' })
    if (trial) return
    // Resizing the preview or rotating a phone can hide the selected step.
    // Scroll just this strip, keeping the current form field in view.
    const observer = new ResizeObserver(() => {
      const item = group.querySelector('[aria-pressed=true]')?.getBoundingClientRect()
      const bounds = group.getBoundingClientRect()
      if (item && (item.left < bounds.left || item.right > bounds.right))
        group.scrollLeft += (item.left + item.right - bounds.left - bounds.right) / 2
    })
    observer.observe(group)
    return () => observer.disconnect()
  }, [trial, timeline])

  const showMoment = (index: number) => {
    setMoment(index); setField(''); setText(''); setError(''); setDirectional(false); setReplace('')
  }

  const selectValue = (route: BranchSide, key: string) => {
    if (side !== route) { setSide(route); showMoment(moment) }
    setField(key); setDirectional(false); setError('')
  }

  const compare = async () => {
    const replacement = options.get(selected)
    if (blocked || !replacement || !validSeed || tooLong) return
    const request: BranchRequest = { expected_revision: revision, device: 'desktop', ...viewport,
      seed: Number(seed), events: events.slice(0, end + 1).map(inputOnly), fork_index: fork, replacement }
    setError(''); setPending('compare')
    try {
      const [comparison, baselines] = await Promise.all([api.compareBranches(pid, request), api.playtestBaselines(pid)])
      setTrial({ request, result: comparison, baselines })
      showMoment(end); setSide('alternate'); setName(''); setSaved('')
    } catch (failure) { setError(errMsg(failure)) }
    finally { setPending('') }
  }

  const save = async () => {
    if (blocked || !lock || (full && !target)) return
    setError(''); setPending('lock')
    try {
      const { item } = await api.recordBaseline(pid, { ...lock, replace_id: target?.id, replace_expected_revision: target?.revision })
      setSaved(item.scenario.name)
      onSaved(item.scenario.name)
    } catch (failure) { setError(errMsg(failure)) }
    finally { setPending('') }
  }

  if (fusion && tuning) return <FusionDialog pid={pid} model={{ revision, routes: [] }} tuning={tuning} initial={fusion}
    disabled={disabled} onClose={onClose} onBack={() => setFusion(undefined)} onAdopted={onAdopted} onAskFix={onAskFix}/>

  if (timeline) return <RuleTimeline events={precise} marks={marks} {...{ pid, revision, clipped, elapsed, recordingSeed, viewport, disabled, tuning, onAskFix, onClose }}
    seed={Number(seed)} onBack={() => setTimeline(false)} />

  return <Modal wide={!!events.length} className="play-machine" onClose={() => { if (!busy) onClose() }}
    title={<><History size={19} /> 试玩时光机 <small title={revision}>版本 {revision.slice(0, 8)}</small></>}
    footer={<>
      <button type="button" className="secondary" disabled={busy} onClick={onClose}>关闭</button>
      {(!!events.length || elapsed > 0) && !trial && <button type="button" className="secondary open-rule-timeline" disabled={blocked || !validSeed}
        onClick={() => setTimeline(true)}><History size={15}/> 恢复现场与规则推演</button>}
      {!events.length ? <button type="button" className="primary" disabled={blocked || !validSeed} onClick={() => onRecord(Number(seed))}><RotateCcw size={15}/> 从头录制</button>
        : !trial ? <button type="button" className="primary" disabled={blocked || !validSeed || !selected || tooLong} onClick={() => void compare()}>
          {busy ? <LoaderCircle className="spin" size={15}/> : <GitFork size={15}/>} {busy ? '回放中…' : '对比两条路线'}</button>
          : <>
            <button type="button" className="secondary" disabled={busy} onClick={() => { setTrial(null); setError('') }}>调整分岔点</button>
            {saved ? <button type="button" className="primary" onClick={onRegression}>查看玩法回归</button> : <>
              {onAskFix && !before && <button type="button" className="secondary" disabled={blocked}
                onClick={() => onAskFix(branchDraft(trial.request, trial.result, moment))}>生成修改草稿</button>}
              <button type="button" className="primary" disabled={blocked || !lock || (full && !target) || name.trim().length === 1}
                onClick={() => void save()}>{busy ? <LoaderCircle className="spin" size={15}/> : <LockKeyhole size={15}/>}
                {busy ? '复验中…' : target ? '复验并替换基线' : '复验并锁定'}</button>
            </>}
          </>}
    </>}>
    {disabled && <p className="machine-warning" role="alert">当前预览已失效或项目正在制作，请重新加载稳定版本后录制。</p>}
    {clipped && <p role="alert">录制超限或未收到停止确认。仅收到 {precise.length} 步，本段无法用于分身校准。</p>}
    {precise.length > events.length && <p className="machine-warning">「恢复现场与规则推演」保留了 {precise.length} 步。输入分支只列出最先记录的 {events.length} 步。{sampleId && '校准分身会使用整段操作统计。'}</p>}
    {!clipped && !!precise.length && !sampleId && <p className="machine-warning">未确认所有操作均为完整的键鼠输入，本段无法校准分身。请在停止录制前松开按键和鼠标。</p>}
    {!events.length ? <div className="machine-intro">
        {elapsed > 0 && <p>已录制 {elapsed} ms，期间没有按键或点击。可以直接恢复到计时器、动画或自动结算前。</p>}
      <h3>录制后可恢复任意时刻，尝试另一种操作或规则。</h3>
      <p>从空白网页存储录制，本地回放不更改工程。按毫秒恢复最多支持 180 秒、{MAX_TIMELINE_EVENTS} 步。</p>
      <label>录制随机种子 <input type="text" inputMode="numeric" maxLength={10} value={seed} aria-invalid={!validSeed}
        onChange={event => setSeed(event.target.value)}/></label>
      {!validSeed && <p role="alert">请填写 0 到 4294967295 的整数。</p>}
      <ol>
        <li><MousePointerClick size={17}/><strong>录一段试玩</strong>录下开局和后续操作，再点「停止录制」。</li>
        <li><GitFork size={17}/><strong>选一步替换</strong>改用另一个按键或录过的点击，对照结果。</li>
        <li><LockKeyhole size={17}/><strong>锁定体验</strong>选中想保留的结果，复验后存为回归基线。</li>
      </ol>
      <p className="machine-warning"><CircleAlert size={16}/>从头录制会重新加载游戏，未保存的局内进度可能丢失。</p>
    </div> : !trial ? <div className="machine-setup">
      <div className="machine-row"><strong>选择分岔点</strong><span>共 {events.length} 步 · 用左右键切换，只替换一步</span></div>
      <div className="machine-track" role="group" aria-label="分岔点" ref={track} onKeyDown={event => {
        if (busy || event.altKey || event.metaKey || event.ctrlKey) return
        const index = { ArrowLeft: fork - 1, ArrowRight: fork + 1, Home: 0, End: last }[event.key]
        if (index === undefined) return
        event.preventDefault()
        const next = event.currentTarget.querySelectorAll('button')[index]
        if (next && index !== fork) { next.focus(); next.click() }
      }}>
        {events.map((event, index) => <button type="button" key={index} aria-pressed={fork === index} disabled={busy}
          tabIndex={fork === index ? 0 : -1} className={index > end ? 'omitted' : ''} title={formatRecordedEvent(event)}
          onClick={() => { setFork(index); setEnd(Math.max(end, index)); setChoice(''); setError('') }}>
          <small>第 {index + 1} 步 · {(event.t / 1000).toFixed(1)}s{index > end && ' · 跳过'}</small>
          <strong>{event.kind === 'key' ? event.code : formatRecordedEvent(event)}</strong>
        </button>)}
      </div>
      <div className="machine-controls">
        <label>A · 原路线第 {fork + 1} 步<output title={formatRecordedEvent(events[fork])}>{formatRecordedEvent(events[fork])}</output></label>
        <ArrowRight size={17} aria-hidden="true"/>
        <label>B · 分支改为<select disabled={busy} value={selected} title={selected} onChange={event => { setChoice(event.target.value); setError('') }}>
          {[...options.keys()].map(label => <option key={label}>{label}</option>)}
        </select></label>
        <label>回放到<select disabled={busy} value={end} onChange={event => { setEnd(Number(event.target.value)); setError('') }}>
          {events.map((_, index) => index >= fork && <option key={index} value={index}>第 {index + 1} 步{index === last ? ' · 结尾' : ''}</option>)}
        </select></label>
        <label>随机种子<input inputMode="numeric" value={seed} disabled={busy} maxLength={10} aria-invalid={!validSeed} onChange={event => setSeed(event.target.value)}/></label>
      </div>
      {!validSeed && <p role="alert">种子需为 0 至 4294967295 的整数。</p>}
      <p>两次回放都从游戏入口开始，沿用相同种子、视口和后续操作，压缩长停顿。实时物理、存档或计时可能导致结果不同于原录制。</p>
      {tooLong && <div className="machine-budget" role="status">
        <span>路线对比含等待最多 40 步、60 秒。要查看后续操作，请选「恢复现场与规则推演」。</span>
        <button type="button" className="secondary small" disabled={blocked} onClick={() => {
          const index = Math.min(fork, capacity - 1)
          if (fork !== index) { setFork(index); setChoice('') }
          setEnd(capacity - 1); setError('')
          const item = track.current?.querySelectorAll('button')[index]
          item?.focus({ preventScroll: true })
          item?.scrollIntoView({ block: 'nearest', inline: 'center' })
        }}>只对比前 {capacity} 次输入</button>
      </div>}
      {sampleId && <CalibrateTake events={precise} {...{ pid, revision, sampleId, viewport }} disabled={blocked}/>}
      {busy && <p role="status">正在启动隔离浏览器，采集两条路线的状态和画面…</p>}
    </div> : <>
      <div className="machine-row">
        <div className="machine-summary">
          <strong role="status" className={trial.result.status === 'unverified' ? 'machine-warning' : ''}>
            {trial.result.status === 'unverified' ? <CircleAlert size={16}/> : <GitFork size={16}/>}
            {trial.result.detail}
          </strong>
          <span>第 {fork + 1} 步分岔 · 种子 {trial.result.seed} · 预演不计入正式验收</span>
        </div>
        <div className="machine-moments" role="group" ref={checkpoints} aria-label="对照时刻">{moments.map(index => <button type="button" key={index}
          disabled={busy} aria-pressed={index === moment} onClick={() => showMoment(index)}>
          {momentLabel(index, fork, end, trial.result.first_difference)}
        </button>)}</div>
      </div>
      {end > fork && <div className="machine-scrub">
        <button type="button" disabled={busy || before} aria-label="上一步" onClick={() => showMoment(moment === fork ? -1 : moment - 1)}>
          <ChevronLeft size={16}/></button>
        <strong>{before ? '分岔前' : `第 ${moment + 1} 步`}</strong>
        <input type="range" min={fork - 1} max={end} value={before ? fork - 1 : moment} disabled={busy} aria-label="逐步回看"
          aria-valuetext={before ? '分岔前' : `第 ${moment + 1} 步`} onChange={event => {
            const index = Number(event.target.value)
            showMoment(index === fork - 1 ? -1 : index)
          }}/>
        <button type="button" disabled={busy || moment === end} aria-label="下一步" onClick={() => showMoment(before ? fork : moment + 1)}>
          <ChevronRight size={16}/></button>
      </div>}
      <div className="machine-split">{sides.map(route => {
        const sample = sampleAt(route)
        const demo = tuning?.current_revision === revision && branchDemo(trial.request, trial.result, route, moment)
        const timing = demo && demoTiming(demo.events)
        const routeName = route === 'original' ? '原路线' : '分支'
        const input = formatRecordedEvent(route === 'original' ? events[fork] : trial.request.replacement)
        return <article key={route} aria-label={labels[route]} data-selected={canSelect && route === side}>
          <div className="machine-row"><strong><b>{route === 'original' ? 'A' : 'B'}</b>{routeName}</strong>
            <span title={input}>第 {fork + 1} 步 · {input}</span>
            <ResourceLink href={trial.result[route].report_url} target="_blank" aria-label={routeName + '报告'}>报告<ArrowUpRight size={13}/></ResourceLink></div>
          {sample.frame_url ? <ResourceLink href={sample.frame_url} target="_blank" title="查看原始截图">
            <ResourceImage src={sample.frame_url} alt={`${labels[route]}${before ? '分岔前' : `第 ${moment + 1} 步`}`}/></ResourceLink>
            : <p>此步仅采集了状态。要取图，请把回放终点设在此步。</p>}
          <div className="machine-values">{sample.text || summaryFields.map(key => {
            const chosen = side === route && key === path
            const value = <>{key} <b>{valueAt(sample, key)}</b></>
            const style = changed.includes(key) ? 'changed' : ''
            return canSelect && Object.hasOwn(sample.fields, key)
              ? <button key={key} type="button" className={style} aria-pressed={chosen} disabled={blocked}
                title={`选择${routeName}的 ${key} 作为体验锁条件`} onClick={() => selectValue(route, key)}>
                {chosen && <LockKeyhole size={12}/>} {value}</button>
              : <span key={key} className={style}>{value}</span>
          })}</div>
          {demo && timing && (timing.canFuse ? <button type="button" className="text-button machine-fuse" disabled={blocked}
            onClick={() => setFusion({ demo, branch: '时光机 · ' + routeName })}>
            <GitMerge size={14}/> 用{routeName}前 {moment + 1} 步做四组融合</button>
            : <p>这段操作含等待共 {timing.steps} 步，计 {(timing.ms / 1000).toFixed(2)} 秒。四组融合限 40 步、20 秒，请选择更早的时刻。</p>)}
        </article>
      })}</div>
      {saved ? <p role="status" className="machine-success"><CheckCircle2 size={16}/> 已独立复验并保存：{saved}</p>
        : canSelect && <div className="machine-lock">
          <strong><LockKeyhole size={15}/> 锁定第 {moment + 1} 步的结果
            {!!fields.length && <small>{changed.length ? `${changed.length} 个字段有差异` : '所测字段相同'} · 点选画面下方的字段可切换条件</small>}
          </strong>
          <label>保留路线<select disabled={busy} value={side} onChange={event => { setSide(event.target.value as BranchSide); showMoment(moment) }}>
            {sides.map(route => <option key={route} value={route}>{labels[route]}</option>)}</select></label>
          {fields.length ? <label>状态字段<select disabled={busy} value={path} onChange={event => { setField(event.target.value); setDirectional(false); setError('') }}>
            {fields.map(key => <option key={key} value={key}>{key} = {valueAt(sampleAt(side), key)}{changed.includes(key) ? ' · 有差异' : ''}</option>)}
          </select></label> : <label>页面包含文字<input disabled={busy} placeholder="输入该画面中出现的文字" maxLength={120} value={text} onChange={event => setText(event.target.value)}/></label>}
          <label>基线名称（选填）<input disabled={busy} maxLength={120} placeholder={lock?.name || '至少 2 个字符'} value={name}
            aria-invalid={name.trim().length === 1} onChange={event => setName(event.target.value)}/></label>
          {name.trim().length === 1 && <p role="alert">基线名称至少需要 2 个字符，也可留空使用默认名称。</p>}
          {!fields.length && text.trim() && !sampleAt(side).text.includes(text.trim()) && <p role="alert">请输入所选路线画面中出现的文字。</p>}
          {direction && <label className="machine-direction"><input type="checkbox" checked={directional} disabled={busy}
            onChange={event => setDirectional(event.target.checked)}/> 只要求 {path} {direction.operator === 'greater_than' ? '大于' : '小于'} 分岔前的 {direction.value}，不要求数值完全相同</label>}
          {full && <label className="machine-replace">基线已满，选择要替换的旧基线<select disabled={busy} value={replace} onChange={event => setReplace(event.target.value)}>
            <option value="">不替换</option>{trial.baselines.items.map(item => <option key={item.id} value={item.id}>{item.scenario.name} · {item.scenario.device} · 修订 {item.revision}</option>)}
          </select></label>}
        </div>}
    </>}
    {error && <p role="alert" className="play-recorder-err">{error}</p>}
  </Modal>
}
