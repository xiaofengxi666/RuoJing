import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Clock3, GitFork, Play, RotateCcw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { experimentFrame, loadFrame, previewCommand } from '../../preview-command'
import { displayValue, orderedPaths, type Reading } from '../../parallel-play'
import { blockedRule, checkpoint, clockMatch, comparePaused, diagnose, durationOf, recordingMatch, suggestedValue, timelineDraft, validValue,
  type Checkpoint, type ClockMark, type TimelinePair } from '../../timeline'
import { formatRecordedEvent, MAX_TIMELINE_MS, type TimelineInput } from '../../playtest-recorder-utils'
import type { GameTuning } from '../../types'
import Modal from '../shared/Modal'
import './rule-timeline.css'

type Props = {
  pid: string; revision: string; seed: number; recordingSeed?: number; events: TimelineInput[]; marks: ClockMark[]; clipped: boolean; elapsed: number
  viewport: { width?: number; height?: number }; disabled: boolean; tuning: GameTuning | null; parallel?: Reading
  onBack: () => void; onClose: () => void; onAskFix?: (text: string) => void
}

type Blocker = NonNullable<ReturnType<typeof blockedRule>>

function RuleList({ data, disabled, onReturn }: { data: Checkpoint; disabled: boolean; onReturn?: (blocker: Blocker, name: string) => void }) {
  if (!data.rules.length) return <small>游戏未报告规则判定，只能对照状态和文字。</small>
  return <div className="rule-trace">
    {data.limited && <small>只显示最近 64 次判定</small>}
    {[...data.rules].reverse().map((rule, i) => {
      const cause = onReturn && blockedRule(rule)
      return <details key={i} open={i === 0}>
      <summary>{rule.at} ms · {rule.label} · {rule.passed ? '通过' : '未通过'}</summary>
      {rule.edit && <small>实验规则 · {rule.edit}，下列为实际条件值</small>}
      {rule.tests.map(([name, ok], index) => <div key={index} className={ok ? '' : 'blocked'}>{ok ? '✓' : '×'} {name}</div>)}
      {rule.source && <small>游戏标注位置 · {rule.source}</small>}
      {cause && <div className="rule-cause">
        <p>{cause.explanation}</p>
        {cause.failed.map(name => <button key={name} className="secondary small rule-return" disabled={disabled}
          onClick={() => onReturn?.(cause, name)}>回到判定前 · 试改「{name}」</button>)}
      </div>}
    </details>})}
  </div>
}

export default function RuleTimeline({ pid, revision, seed, recordingSeed, events, marks, clipped, elapsed, viewport, disabled, tuning, parallel, onBack, onClose, onAskFix }: Props) {
  const { width = 800, height = 640 } = viewport
  const total = durationOf(events, elapsed)
  const max = Math.min(total, MAX_TIMELINE_MS)
  const [at, setAt] = useState(parallel ? max : Math.min(events.at(-1)?.t ?? elapsed, max))
  const [until, setUntil] = useState(max)
  const params = tuning?.current_revision === revision ? tuning.parameters : []
  const [id, setId] = useState(params[0]?.id ?? '')
  const param = params.find(item => item.id === id) ?? params[0]
  const [value, setValue] = useState(param ? String(suggestedValue(param)) : '')
  const [result, setResult] = useState<TimelinePair>()
  const [testId, setTestId] = useState('')
  const [mode, setMode] = useState('omit')
  const [condition, setCondition] = useState('')
  const context = useRef('')
  const [field, setField] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [live, setLive] = useState<number>()
  const [session, setSession] = useState(0)
  const frames = useRef<HTMLIFrameElement[]>([])
  const request = useRef<AbortController | null>(null)
  const stage = useRef<HTMLDivElement>(null)
  const blocked = disabled || !!busy
  const diagnosis = result && diagnose(result, field || undefined)
  const match = result && recordingMatch(events, result)
  const clocks = result && clockMatch(marks, result)
  const samples = (result?.after || result?.before)?.slice(0, 2)
  const observed = samples?.map(item => item.samples.at(-1)!)
  const atPause = parallel && observed && samples?.[0].at === total
  const drift = atPause ? comparePaused(parallel, observed[0]) : undefined
  const pausedResult = !atPause ? '' : !drift ? '缺少与暂停现场可比的观测。'
    : drift.length ? '重建终点与暂停时的 A 版观测不同。推演只适用于重建副本。' : '重建终点的 A 版观测与暂停时一致。'
  const paths = orderedPaths(observed?.map(item => item.fields) ?? [])
  const moment = result?.before[0].at
  const current = !!result && moment === at && live === undefined
  const editable = result?.before[0].editable ?? []
  const rule = editable.find(r => r.id === testId) ?? (!param ? editable[0] : undefined)
  const method = rule?.conditions.length === 1 ? 'invert' : mode
  const name = rule?.conditions.includes(condition) ? condition : rule?.conditions.at(-1)
  const intervention = rule ? { id: rule.id, mode: method, name } : undefined
  const description = rule ? rule.label + ' · ' + (method === 'any' ? '满足任一条件' : (method === 'omit' ? '免除' : '反转') + '「' + name + '」')
    : param ? param.name + '（' + param.id + '）从 ' + param.value + ' 到 ' + value : ''
  const canEdit = !!rule || !!param && validValue(param, value)
  const approximate = !!parallel || clipped || recordingSeed !== seed || (!match?.seen && !clocks?.seen)
    || match?.matches !== match?.seen || clocks?.matches !== clocks?.seen || !diagnosis?.reliable
  const atEnd = !!result?.after
  const unchanged = current && !atEnd

  useEffect(() => {
    if (disabled) { request.current?.abort(); setBusy('') }
    return () => request.current?.abort()
  }, [disabled])

  // Opening from a paused scene is already an explicit request to replay.
  // Wait for the modal to mount and cancel if it closes before the next paint.
  useEffect(() => {
    if (!parallel || disabled) return
    const handle = requestAnimationFrame(() => void run(false, max))
    return () => cancelAnimationFrame(handle)
  }, [parallel, disabled])
  useEffect(() => {
    if (!session || !stage.current) return
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) (entry.target as HTMLElement).style.setProperty('--scale', String(entry.contentRect.width / width))
    })
    stage.current.querySelectorAll('.rule-frame').forEach(el => observer.observe(el))
    return () => observer.disconnect()
  }, [session, width])

  function fail(reason: unknown) {
    setResult(undefined); setError(errMsg(reason)); setSession(0)
  }

  async function run(compare: boolean, position = at) {
    if (blocked || compare && (!unchanged || !canEdit || until < at)) return
    request.current?.abort()
    const controller = new AbortController()
    const signal = controller.signal
    request.current = controller
    setBusy(compare ? '正在重放余下输入并复跑原规则…' : '正在按原时间恢复三份副本…')
    setError(''); setField(''); setLive(undefined)
    if (!compare) {
      context.current = crypto.randomUUID()
      setResult(undefined); setSession(value => value + 1)
    }
    try {
      const snapshot = await api.preview(pid, true, signal)
      signal.throwIfAborted()
      if (snapshot.revision !== revision || !snapshot.snapshot) throw Error('工程已变化，请重新录制。')
      const url = new URL(snapshot.url)
      url.searchParams.set('__ruojing_coplay', String(seed))
      url.searchParams.set('__ruojing_timeline', '1')
      const copies = await Promise.all([0, 1, 2].map(async index => {
        const frame = frames.current[index]
        if (!frame) throw Error('副本尚未就绪，请重新恢复。')
        if (!compare) await loadFrame(frame, url.href, signal)
        const edit = intervention ? { rule: intervention } : param ? { id: param.id, value: Number(value) } : undefined
        const command = compare
          ? { action: 'forward', at: until, edit: index === 1 ? edit : undefined }
          : { action: 'seek', at: position, marks: marks.map(m => m.at), events: events.map(({ kind, t, code, duration_ms, selector, x, y, order }) => ({ kind, t, code, duration_ms, selector, x, y, order })) }
        const response = await previewCommand<Parameters<typeof checkpoint>[0]>(frame, { ...command, context: context.current }, signal, 30000)
        return checkpoint(response, command.at)
      }))
      if (!signal.aborted && !compare && !param && !copies[0].editable?.length) setTestId('')
      if (!signal.aborted) setResult(compare ? { before: result!.before, after: copies } : { before: copies })
    } catch (reason) {
      if (!signal.aborted) fail(reason)
    } finally { if (!signal.aborted) setBusy('') }
  }

  function goBefore(cause: Blocker, name: string) {
    if (blocked) return
    setTestId(cause.id)
    setCondition(name)
    setMode(cause.mode)
    setAt(cause.at)
    setUntil(Math.min(max, Math.max(cause.at + 2, until)))
    void run(false, cause.at)
  }

  async function resume(index: number) {
    if (!current || blocked || !request.current) return
    const frame = frames.current[index], signal = request.current.signal
    setBusy('正在交还操作…')
    try {
      await previewCommand(frame, { action: 'live', context: context.current }, signal)
      setLive(index)
    } catch (reason) { if (!signal.aborted) fail(reason) }
    finally { if (!signal.aborted) setBusy('') }
  }

  // The iframe is inert until the state update has been committed.
  useEffect(() => {
    if (live !== undefined) frames.current[live]?.focus()
  }, [live])

  function draft() {
    if (!result || !diagnosis) return
    onAskFix?.(timelineDraft(result, diagnosis, events, {
      version: '版本 ' + revision + ' · 种子 ' + seed + ' · 分岔 ' + at + ' ms · 视口 ' + width + '×' + height,
      edit: description, approximate,
      checks: [parallel && '来自平行试玩 A 版，操作间隔按同步步骤重建。' + pausedResult,
        drift?.length && '暂停与重建的观测差异 ' + JSON.stringify(drift.slice(0, 6)),
        match?.seen && '操作状态吻合 ' + match.matches + '/' + match.seen,
        clocks?.seen && '定时状态吻合 ' + clocks.matches + '/' + clocks.seen + (clocks.drift ? '，首次不符 ' + clocks.drift + ' ms' : ''),
      ].filter(Boolean).join('，'),
    }))
  }

  return <Modal wide className="play-machine rule-timeline" title={<><Clock3 size={18}/> 恢复现场与规则推演 <small>种子 {seed}</small></>}
    onClose={onClose} footer={<>
      <button type="button" className="secondary" onClick={onBack}><ArrowLeft size={15}/> {parallel ? '返回平行试玩' : '输入分支'}</button>
      {result && onAskFix && <button className="secondary" disabled={blocked || !current} onClick={draft}>生成排查草稿</button>}
      <button className="primary rule-seek" disabled={blocked} onClick={() => void run(false)}><RotateCcw size={15}/> {result ? '重新恢复到' : '恢复到'} {at} ms</button>
    </>}>
    {parallel && <p className="machine-warning">来自平行试玩 A 版的 {events.length} 步操作，按统一间隔近似回放。此处 B 是新实验副本，另有一份原版用于复验。返回时会重放平行试玩并暂停，工程保持不变。</p>}
    <div className="rule-cursor">
      <label>恢复到 <input type="number" min={0} max={max} value={at} disabled={!!busy}
        onChange={e => { const t = Math.max(0, Math.min(max, Math.round(+e.target.value))); setAt(t); setUntil(Math.max(until, t)) }}/> ms</label>
      <input aria-label="恢复时刻" type="range" min={0} max={max} step={1} value={at} disabled={!!busy}
        onChange={e => { setAt(+e.target.value); setUntil(Math.max(until, +e.target.value)) }}/>
      {!!events.length && <label>定位操作<select value="" disabled={!!busy} onChange={e => { const t = events[+e.target.value].t; setAt(t); setUntil(Math.max(until, t)) }}>
        <option value="" disabled>选择起点</option>
        {events.map((ev, i) => <option key={i} value={i} disabled={ev.t > max}>{ev.t} ms · {formatRecordedEvent(ev)}</option>)}
      </select></label>}
    </div>
    {clipped && <p role="alert">录制不完整，仅收到 {events.length} 步。回放仅供近似参考。</p>}
    <p>从冻结版本按 60 Hz 模拟时钟重建，停在该毫秒的输入之前。可恢复到两步之间，或按键按住期间。外部资源、浏览器动画和存档可能使现场与录制不同。{total > max && '本次最多重建前 180 秒。'}</p>
    {disabled && <p role="alert">工程状态发生变化，请重新加载后录制。</p>}
    {busy && <p role="status">{busy}</p>}
    {error && <p role="alert">{error}</p>}
    {result && <p className={approximate ? 'machine-warning' : 'machine-success'} role="status">
      {approximate && <strong>近似回放 · </strong>}{diagnosis?.summary}
      {parallel ? pausedResult : <>
        {recordingSeed === undefined ? '本段未从固定种子录制。' : recordingSeed !== seed ? '录制种子为 ' + recordingSeed + '。' : ''} {match?.seen ? '录制状态吻合 ' + match.matches + '/' + match.seen + ' 次。' : clocks?.seen ? '' : '暂无同一步的录制状态可核对。'}
      </>}
      {!!clocks?.seen && <> 定时状态吻合 {clocks.matches}/{clocks.seen} 次。{clocks.drift && '最早不符 ' + clocks.drift + ' ms。'}</>}
      {moment !== at && '游标已移动，请重新恢复。'}
    </p>}
    {!!drift?.length && <details className="pause-comparison" open>
      <summary>暂停现场与重建终点相差 {drift.length} 项</summary>
      <div><b>字段</b><b>A · 暂停时</b><b>A · 重建终点</b></div>
      {drift.map(item => <div key={item.key}><strong>{item.key}</strong><span>{item.original}</span><span>{item.candidate}</span></div>)}
    </details>}
    {diagnosis?.first && !!diagnosis.changes?.length && <details className="first-observation" key={diagnosis.first.at + field}>
      <summary>{diagnosis.first.at} ms 首次观测差异 · {diagnosis.changes.length} 项</summary>
      <div><b>字段</b><b>A · 原规则</b><b>B · 实验副本</b></div>
      {diagnosis.changes.map(item => <div key={item.key}>
        <strong>{item.key}</strong><span>{item.original}</span><span>{item.candidate}</span>
      </div>)}
    </details>}
    {session > 0 && <div className="rule-lanes" ref={stage}>
      {[0, 1, 2].map(index => {
        const item = samples?.[index]
        return <article key={session + ':' + index} className={index === 2 ? 'rule-control' : ''} aria-hidden={index === 2}>
          <div className="machine-row"><strong>{index === 0 ? 'A · 原规则' : 'B · 实验副本'} {item && item.at + ' ms'}</strong>
            {item && <button className="text-button" disabled={blocked || !current} onClick={() => void resume(index)}>
              <Play size={14}/>{live === index ? '已接管' : '从这里继续玩'}</button>}</div>
          <div className="rule-frame" style={{ aspectRatio: width / height, width: 'min(100%, ' + 34 * width / height + 'vh)', alignSelf: 'center' }} inert={live !== index}>
            <iframe title={['原规则', '实验副本', '原规则复验'][index]} width={width} height={height} ref={node => { if (node) frames.current[index] = node }}
              sandbox="allow-scripts allow-same-origin" {...experimentFrame}/>
          </div>
          {item && <>{item.held.length > 0 && <small>按住 {item.held.join(' + ')}</small>}
            {observed?.[index].text && <p>{observed[index].text}</p>}<RuleList data={item} disabled={blocked || live !== undefined} onReturn={index === 0 ? goBefore : undefined}/></>}
        </article>
      })}
    </div>}
    {live !== undefined && <p>已放开录制的按键和鼠标，由你接管副本。下方数据停留在接管前，重新恢复可返回录制。</p>}
    {observed && paths.length > 0 && <div className="rule-readings">
      {paths.map(key => <button type="button" key={key} aria-pressed={field === key} onClick={() => setField(key === field ? '' : key)}>
        {key} <b>{displayValue(observed[0].fields, key)}</b>
        {observed[0].fields[key] !== observed[1].fields[key] && <em> → {displayValue(observed[1].fields, key)}</em>}
      </button>)}
    </div>}
    {param || rule ? <div className="rule-editor">
      <label>临时修改规则<select value={rule ? 'rule:' + rule.id : param.id} disabled={blocked || atEnd} onChange={e => {
        const key = e.target.value
        if (key.startsWith('rule:')) {
          setTestId(key.slice(5)); setMode('omit'); setCondition('')
        } else {
          setTestId(''); setId(key); setValue(String(suggestedValue(params.find(p => p.id === key)!)))
        }
      }}>
        {!!editable.length && <optgroup label="条件判定">{editable.map(r => <option key={r.id} value={'rule:' + r.id}>{r.label} · 全部满足</option>)}</optgroup>}
        {!!params.length && <optgroup label="数值规则">{params.map(p => <option key={p.id} value={p.id}>{p.name} · 原值 {p.value}{p.unit}</option>)}</optgroup>}
      </select></label>
      {rule ? <>
        <label>改用<select className="rule-mode" value={method} disabled={blocked || atEnd} onChange={e => setMode(e.target.value)}>
          {rule.conditions.length > 1 && <option value="omit">免除一项</option>}
          <option value="invert">反转一项</option>
          {rule.conditions.length > 1 && <option value="any">满足任一项</option>}
        </select></label>
        {method !== 'any' && <label>条件<select className="rule-condition" value={name} disabled={blocked || atEnd}
          onChange={e => setCondition(e.target.value)}>{rule.conditions.map(key => <option key={key}>{key}</option>)}</select></label>}
      </> : <label>B 版新值<input type="number" value={value} min={param.min} max={param.max} step={param.step} disabled={blocked || atEnd}
        onChange={e => setValue(e.target.value)}/></label>}
      <label>推演到 (ms)<input type="number" min={at} max={max} disabled={blocked || atEnd} value={until}
        onChange={e => setUntil(Math.min(max, Math.max(at, Math.round(+e.target.value))))}/></label>
      <button className="primary rule-compare" disabled={blocked || !unchanged || !canEdit} onClick={() => void run(true)}><GitFork size={15}/> 同输入推演</button>
    </div> : <p>{result ? '此场景未声明可编辑条件或实时参数，可以接管试玩。' : '恢复后可查看游戏在该时刻声明的条件判定。'}</p>}
    {param && !canEdit && <p role="alert">请选择不同于原值的刻度，范围 {param.min} 至 {param.max}，步长 {param.step}。</p>}
    {rule ? <p>仅修改 B 的「{description}」。条件值由游戏实时计算，后续操作和结局由游戏照常处理。</p>
      : param && <p>只在 B 的恢复时刻调用调参接口。部分规则要到下一局生效。点击字段可单独检查其首次差异。</p>}
    {onAskFix && result && !editable.length && <button className="text-button" disabled={blocked} onClick={() => onAskFix(
      '请为本项目需要排查的胜利判定接入时光机。保持现有 __ruojingRules 完整，另用 window.__ruojingPredicates() 返回 [{id:"level_goal",label:"本关达成",conditions:["到达出口","印记已收集"]}]，' +
      '根据实际逻辑命名。将全部满足的布尔条件保存在 tests 中，用 window.__ruojingResolveRule?.("level_goal", tests, "文件与函数") ?? Object.values(tests).every(Boolean) 取得判定结果。' +
      '仅接入等价的全满足判定，保留普通试玩和发布版原行为，请验证达成和未达成两条路线。')}>生成条件判定接入草稿</button>}
  </Modal>
}
