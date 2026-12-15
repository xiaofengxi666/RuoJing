import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, History, LoaderCircle, Play, UsersRound } from 'lucide-react'
import { api, errMsg } from '../../api'
import { cohortDraft, cohortSummary, eventKeys, events, memberForStep, outcomes, stepObservation, stepSummary } from '../../player-cohort'
import type { CohortMember, CohortPoint, CohortResult, WorldModel } from '../../types'
import { worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './play-lab.css'
import './player-cohort.css'

type Props = {
  pid: string; model: WorldModel; disabled: boolean; onClose: () => void; onBack: () => void
  onRecord?: () => void; onAskFix?: (text: string) => void
}

function DifficultyChart({ curve, step, choose }: { curve: CohortPoint[]; step: number; choose: (step: number) => void }) {
  const chart = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const bar = chart.current?.querySelector<HTMLElement>('[aria-pressed=true]')
    if (bar && chart.current) chart.current.scrollLeft = bar.offsetLeft - (chart.current.clientWidth - bar.clientWidth) / 2
  }, [step])
  const max = curve[0].reached
  return <section aria-label="分步难度曲线" className="cohort-curve">
    <div className="cohort-legend"><strong>难度曲线</strong><small>点选步数 · 柱高为到达局数</small>
      {eventKeys.map(key => <small key={key}><i data-event={key}/>{events[key]}</small>)}<small><i/>其他</small>
    </div>
    <div className="cohort-bars" ref={chart}>{curve.map(point => {
      const label = stepSummary(point)
      return <button type="button" key={point.step} aria-pressed={point.step === step} data-step={point.step}
        title={label} aria-label={label} onClick={() => choose(point.step)}>
        <span className="cohort-stack" style={{ height: `${point.reached / max * 64}px` }}>
          {eventKeys.map(key => <i key={key} data-event={key} style={{ height: `${point[key] / point.reached * 100}%` }}/>)}</span>
        <span>{point.step}</span>
      </button>
    })}</div>
    <div className="cohort-readout" aria-live="polite">{stepSummary(curve[step - 1])}</div>
  </section>
}

function EndFrame({ member, highlight }: { member: CohortMember; highlight: number | null }) {
  return <article>
    <header><strong>{member.name} · 种子 {member.seed}</strong>
      <span>{outcomes[member.outcome]}{member.score != null && ` · ${member.metric} ${member.score}`}</span></header>
    {member.frame_url && <ResourceLink href={member.frame_url} target="_blank" title="打开原始截图">
      <ResourceImage src={member.frame_url} alt={`${member.name}第 ${member.actions.length} 步结尾画面`}/></ResourceLink>}
    {member.problem ? <p>{member.problem}</p> : <ol>{member.actions.map((action, index) =>
      <li key={index} className={index + 1 === highlight ? 'changed' : ''}><b>{index + 1}</b>{action}</li>)}</ol>}
  </article>
}

function Results({ result }: { result: CohortResult }) {
  const { members, curve, hotspot } = result
  const [step, setStep] = useState(hotspot ?? curve.length)
  const [selected, setSelected] = useState(() => memberForStep(members, step))
  const reference = members.find(member => member.role === 'reference' && member.seed === selected.seed)
  const choose = (next: number) => { setStep(next); setSelected(memberForStep(members, next)) }
  return <section className="lab-results">
    <div className="lab-result" role="status">
      <strong>{cohortSummary(members)}</strong>
      <small>{result.source_name} · {result.device === 'mobile' ? '手机' : '桌面'} · {result.rounds} 轮</small>
      <p>{result.advice}</p>
      {result.warnings.map(warning => <div key={warning}>{warning}</div>)}
    </div>
    {!!curve.length && <DifficultyChart curve={curve} step={step} choose={choose}/>}
    <div className="cohort-members" aria-label="每局策略与报告">
      {members.map(member => <div key={member.id} data-role={member.role}>
        <button type="button" disabled={member.role === 'reference'} aria-pressed={selected === member} onClick={() => setSelected(member)}>
          <strong>{member.name}</strong>
          <small>种子 {member.seed}</small>
          <span>{step ? stepObservation(member, step) : member.problem || member.change}</span>
          <span data-outcome={member.outcome}>{outcomes[member.outcome]}{member.actions.length > 0 && ` · ${member.actions.length} 步`}</span>
        </button>
        <ResourceLink href={member.report_url} target="_blank" aria-label={`种子 ${member.seed} ${member.name}的原始报告`}>报告<ArrowUpRight size={13}/></ResourceLink>
      </div>)}
    </div>
    <p className="cohort-change"><strong>{selected.name}</strong> · {selected.change}</p>
    <div className="lab-comparison">
      {reference && selected !== reference && <EndFrame member={reference} highlight={selected.changed_step}/>}
      <EndFrame member={selected} highlight={selected.changed_step}/>
    </div>
    <p className="lab-hint">截图为各局最后观测画面，高亮的是改动步骤。曲线按输入步序统计，不代表关卡顺序。参照和排除项不计入；共享操作的样本不独立，不能推算真人通过率。</p>
  </section>
}

export default function PlayerCohortDialog({ pid, model, disabled, onClose, onBack, onRecord, onAskFix }: Props) {
  const [route, setRoute] = useState('')
  const [rounds, setRounds] = useState(1)
  const [result, setResult] = useState<CohortResult | null>(null)
  const [pending, setPending] = useState<'read' | 'run' | ''>('read')
  const [error, setError] = useState('')
  const stale = disabled || (!!result && result.revision !== model.revision)
  const blocked = stale || !!pending

  useEffect(() => {
    const request = new AbortController()
    void api.latestCohort(pid, request.signal).then(data => {
      if (request.signal.aborted || !data) return
      setResult(data); setRounds(data.rounds)
      if (model.routes.some(item => item.id === data.route_id)) setRoute(data.route_id)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
      .finally(() => { if (!request.signal.aborted) setPending('') })
    return () => request.abort()
  }, [pid, model])

  const run = async () => {
    if (blocked || !model.routes.length) return
    setPending('run'); setError('')
    try {
      setResult(await api.simulateCohort(pid, { expected_revision: model.revision, route_id: route || null, rounds }))
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  return <Modal wide className="play-lab player-cohort" title={<><UsersRound size={20}/> 虚拟玩家群体</>} onClose={onClose}
    footer={<>
      <button type="button" className="secondary" disabled={!!pending} onClick={onBack}><ArrowLeft size={14}/> 世界模型</button>
      {result && onAskFix && <button type="button" className="primary cohort-draft" disabled={blocked}
        onClick={() => onAskFix(cohortDraft(result))}>生成改进草稿</button>}
    </>}>
    {stale && <p role="alert">工程已变化或正在制作，请刷新后再试。</p>}
    {!model.routes.length ? <section className="lab-empty"><h3>先录一条有实际操作的短路线</h3>
      <p>在时光机中做一次对照，或重跑回归。需要连续可读的游戏状态和开局后的操作。</p>
      {onRecord && <button type="button" className="secondary" disabled={blocked} onClick={onRecord}><History size={14}/> 去时光机</button>}
    </section> : <>
      <div className="lab-setup">
        <label>参照路线<select value={route} disabled={blocked} onChange={event => setRoute(event.target.value)}>
          <option value="">自动选择 · 优先通关路线</option>
          {model.routes.map(item => <option value={item.id} key={item.id}>{worldSources[item.source]} · {item.name} · {item.device === 'mobile' ? '手机' : '桌面'}</option>)}
        </select></label>
        <label>轮次<select value={rounds} disabled={blocked} onChange={event => setRounds(Number(event.target.value))}>
          <option value={1}>1 轮 · 原种子</option><option value={2}>2 轮 · 加测相邻种子</option>
        </select></label>
        <button type="button" className="primary lab-run" disabled={blocked} onClick={() => void run()}>
          {pending === 'run' ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>} 群体试玩</button>
      </div>
      <p className="lab-hint">每轮重放原路，再让生疏型、探路型、谨慎型和进取型各改一步。最多打开 {rounds * 5} 页，不改工程，不计入交付。</p>
    </>}
    {error && <p role="alert">{error}</p>}
    {pending === 'read' ? <p role="status">正在核对上次试玩原件…</p>
      : pending === 'run' ? <p className="lab-wait" role="status">正在逐局重放和对照操作。关闭后仍会继续，稍后可重新打开查看。</p>
        : result ? <Results key={result.members[0].id} result={result}/>
          : !!model.routes.length && !error && <section className="lab-empty"><UsersRound size={32}/><h3>换一种操作，哪里最容易卡住？</h3>
            <p>选择 40 步、20 秒操作预算内的路线。结束后点选步骤，查看各策略的操作、结局和同种子参照画面。</p></section>}
  </Modal>
}
