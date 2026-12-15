import { useState } from 'react'
import { ArrowLeft, ArrowUpRight, CheckCircle2, Compass, History, LoaderCircle, LockKeyhole, Play } from 'lucide-react'
import { api, errMsg } from '../../api'
import { labDraft, labGoals, labOutcome, labStatus } from '../../play-lab'
import type { LabRequest, LabResult, LabTrial, WorldModel } from '../../types'
import { worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './play-lab.css'

type Props = {
  pid: string; model: WorldModel; disabled: boolean; onClose: () => void; onBack: () => void; onRecord?: () => void
  onSaved: (name: string) => void; onRegression?: () => void; onAskFix?: (draft: string) => void
}

function RouteCard({ trial, title, metric, reference }: { trial: LabTrial; title: string; metric: string | null; reference?: LabTrial }) {
  return <article>
    <header><strong>{title}</strong><span>{labOutcome(trial, metric)}</span></header>
    {trial.frame_url && <ResourceLink href={trial.frame_url} target="_blank" title="查看原始截图">
      <ResourceImage src={trial.frame_url} alt={`${title}结尾画面`}/></ResourceLink>}
    <ol aria-label={`${title}操作`}>{trial.actions.map((action, index) =>
      <li key={index} className={reference && reference.actions[index] !== action ? 'changed' : ''}>
        <b>{index + 1}</b> {action}</li>)}</ol>
    {trial.discovery && <p className="lab-discovery">{trial.discovery}</p>}
    {!!trial.signals.length && <p>{trial.signals.join('；')}。仅为排查线索。</p>}
  </article>
}

function Results({ result }: { result: LabResult }) {
  const [selected, setSelected] = useState(result.best_index ?? Math.min(1, result.trials.length - 1))
  const reference = result.trials[0]
  const confirmed = result.status === 'confirmed'
  return <section className="lab-results" data-status={result.status}>
    <div className="lab-result" role="status">
      <div><strong>{labStatus[result.status]}</strong> {result.detail}</div>
      <small>{labGoals[result.goal]} · {result.source_name} · {result.device === 'mobile' ? '手机' : '桌面'} · 种子 {result.seed} · 用了 {result.trials.length}/{result.budget} 页</small>
      <p>{result.suggestion}</p>
    </div>
    <div className="lab-comparison">
      <RouteCard title="起点重放" trial={reference} metric={result.metric}/>
      {selected > 0 && <RouteCard title={confirmed && selected === result.best_index ? '复现路线' : `第 ${selected + 1} 页`}
        trial={result.trials[selected]} metric={result.metric} reference={reference}/>}
    </div>
    <div className="lab-trials" aria-label="逐次试玩报告">
      {result.trials.map((trial, index) => <div key={trial.id}>
        <button type="button" disabled={index === 0} aria-pressed={index === selected} onClick={() => setSelected(index)}>
          <span>{index + 1}</span><span>{confirmed && index === result.best_index && <b>已复现 · </b>}{trial.change}</span>
          <small>{labOutcome(trial, result.metric)}</small></button>
        <ResourceLink href={trial.report_url} target="_blank" aria-label={`查看第 ${index + 1} 页报告`}>报告 <ArrowUpRight size={13}/></ResourceLink>
      </div>)}
    </div>
  </section>
}

export default function PlayLabDialog({ pid, model, disabled, onClose, onBack, onRecord, onRegression, onSaved, onAskFix }: Props) {
  const routes = model.routes.filter(route => route.source !== 'exploration')
  const [route, setRoute] = useState('')
  const [goal, setGoal] = useState<LabRequest['goal']>('auto')
  const [budget, setBudget] = useState(5)
  const [result, setResult] = useState<LabResult | null>(model.lab ?? null)
  const [pending, setPending] = useState<'search' | 'save' | ''>('')
  const [saved, setSaved] = useState('')
  const [error, setError] = useState('')
  const blocked = !!pending || disabled
  const target = result?.status === 'confirmed' && result.goal !== 'explore' && result.best_index != null
    ? result.trials[result.best_index] : null

  const run = async () => {
    if (blocked || !routes.length) return
    setError(''); setPending('search'); setSaved('')
    try {
      setResult(await api.explore(pid, { expected_revision: model.revision, route_id: route || null, goal, budget }))
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }
  const pin = async () => {
    if (blocked || !target || !result || saved) return
    setError(''); setPending('save')
    try {
      const { item } = await api.pinExploration(pid, { expected_revision: result.revision, evidence_id: target.id })
      setSaved(item.scenario.name); onSaved(item.scenario.name)
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  return <Modal wide className="play-lab" title={<><Compass size={20}/> 自主探索</>} onClose={onClose}
    footer={<>
      <button type="button" className="secondary" disabled={!!pending} onClick={onBack}><ArrowLeft size={14}/> 世界模型</button>
      {result && onAskFix && <button type="button" className="secondary lab-draft" disabled={blocked}
        onClick={() => onAskFix(labDraft(result))}>生成优化草稿</button>}
      {saved ? onRegression && <button type="button" className="primary" onClick={onRegression}>查看玩法回归</button>
        : target && <button type="button" className="primary lab-pin" disabled={blocked} onClick={() => void pin()}>
          {pending === 'save' ? <LoaderCircle size={15} className="spin"/> : <LockKeyhole size={15}/>}
          {pending === 'save' ? '独立复验中…' : '复验并锁定已复现路线'}</button>}
    </>}>
    {disabled && <p role="alert">工程已变化或正在制作，请刷新后再试。</p>}
    {!routes.length ? <section className="lab-empty">
      <h3>先给探索器一条真实路线</h3>
      <p>一局失败的记录也可以。用时光机对照，或重新运行带游戏状态的回归。</p>
      {onRecord && <button type="button" className="secondary" disabled={blocked} onClick={onRecord}><History size={14}/> 去时光机</button>}
      {onRegression && <button type="button" className="secondary" disabled={blocked} onClick={onRegression}>查看回归</button>}
    </section> : <>
      <div className="lab-setup">
        <label>起点路线<select value={route} disabled={blocked} onChange={event => setRoute(event.target.value)}>
          <option value="">自动选取 · 优先尝试失败路线</option>
          {routes.map(item => <option key={item.id} value={item.id}>{worldSources[item.source]} · {item.name}</option>)}
        </select></label>
        <label>探索目标<select value={goal} disabled={blocked} onChange={event => setGoal(event.target.value as LabRequest['goal'])}>
          {Object.entries(labGoals).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        <label>页面上限<select value={budget} disabled={blocked} onChange={event => setBudget(Number(event.target.value))}>
          {[3, 4, 5, 6].map(pages => <option key={pages} value={pages}>{pages} 页</option>)}
        </select></label>
        <button type="button" className="primary lab-run" disabled={blocked} onClick={() => void run()}>
          {pending === 'search' ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>}
          {pending === 'search' ? '探索中…' : '开始探索'}</button>
      </div>
      <p className="lab-hint">在本机隔离回放，最多尝试 {budget - 2} 条新路线，另留一页重放起点、一页复跑候选。预演不改游戏，不计入交付。</p>
    </>}
    {error && <p role="alert">{error}</p>}
    {pending === 'search' ? <p role="status" className="lab-wait">正在重放、尝试不同输入并比对状态。关闭后仍会继续，完成后可回到世界模型查看。</p>
      : result ? <Results result={result} key={result.trials[0].id}/>
        : !!routes.length && <section className="lab-empty"><Compass size={32}/><h3>哪一步值得换个走法？</h3>
          <p>探索器从失败、停滞或新局面出发，按实测结果决定下一次操作。只在独立复跑的逐步状态一致时标记「已复现」。</p>
          <p>请选择 40 步以内、操作预算不超过 20 秒的短路线。结果不等于最优解。</p></section>}
    {saved && <p role="status" className="lab-saved"><CheckCircle2 size={15}/> 已独立复验并新增基线：{saved}</p>}
  </Modal>
}
