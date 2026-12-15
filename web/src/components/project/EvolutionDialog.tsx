import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Check, FlaskConical, History, LoaderCircle, Play } from 'lucide-react'
import { api, errMsg } from '../../api'
import { evaluationDraft, evolutionGoals, evolutionOutcome, evolutionRoles, evolutionStatus, recommendedTrial } from '../../evolution'
import type { EvolutionRequest, EvolutionResult, EvolutionTrial, GameTuning, WorldModel } from '../../types'
import { worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './play-lab.css'

type Props = {
  pid: string; model: WorldModel; tuning: GameTuning | null; disabled: boolean; onClose: () => void
  onBack: () => void; onRecord?: () => void; onAdopted: (tuning: GameTuning) => void; onAskFix?: (text: string) => void
}

function Comparison({ result }: { result: EvolutionResult }) {
  const [selected, setSelected] = useState(result.best_index ?? 1)
  const { parameter, trials } = result
  const target = trials[selected]
  const guard = target.role === 'guard_before' || target.role === 'guard_after'
  const pair = guard ? trials.slice(-2) : [trials[0], target]
  const title = (trial: EvolutionTrial) => `${evolutionRoles[trial.role]} · ${trial.value}${parameter.unit || ''}`
  return <section className="lab-results" data-status={result.status}>
    <div className="lab-result" role="status">
      <div><strong>{evolutionStatus[result.status]}</strong> {result.detail}</div>
      <p><b>{parameter.name}</b> · {result.rationale}</p>
      <small>{evolutionGoals[result.goal]} · {result.source_name} · {result.device === 'mobile' ? '手机' : '桌面'} · 种子 {result.seed}
        {result.guard_name && ` · 另测胜局：${result.guard_name}`}</small>
    </div>
    <details className="evolution-actions"><summary>目标路线 · {result.actions.length} 步</summary>{result.actions.join(' → ')}</details>
    <div className="lab-comparison">{pair.map(trial => <article key={trial.id}>
      <header><strong>{title(trial)}</strong><span>{evolutionOutcome(trial, result.metric)}</span></header>
      {trial.frame_url && <ResourceLink href={trial.frame_url} target="_blank" title="查看原始截图">
        <ResourceImage src={trial.frame_url} alt={`${title(trial)}结尾画面`}/></ResourceLink>}
    </article>)}</div>
    <div className="lab-trials" aria-label="参数对照报告">{trials.map((trial, index) => <div key={trial.id}>
      <button type="button" disabled={!index} aria-pressed={selected === index} onClick={() => setSelected(index)}>
        <span>{index + 1}</span><span>{result.status === 'confirmed' && result.best_index === index && <b>推荐 · </b>}{title(trial)}</span>
        <small>{evolutionOutcome(trial, result.metric)}</small>
      </button>
      <ResourceLink href={trial.report_url} target="_blank" aria-label={`查看第 ${index + 1} 页报告`}>报告 <ArrowUpRight size={13}/></ResourceLink>
    </div>)}</div>
    <p className="lab-hint">这些结果只涵盖所测路线。提分或通关不代表更好玩，采用后仍需回归和交付验收。</p>
  </section>
}

export default function EvolutionDialog({ pid, model, tuning, disabled, onClose, onBack, onRecord, onAdopted, onAskFix }: Props) {
  const [route, setRoute] = useState('')
  const [parameter, setParameter] = useState('')
  const [goal, setGoal] = useState<EvolutionRequest['goal']>('auto')
  const [result, setResult] = useState<EvolutionResult | null>(null)
  const [pending, setPending] = useState<'read' | 'run' | 'apply' | ''>('read')
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState('')
  const stale = disabled || (!!tuning && tuning.current_revision !== model.revision) || (!!result && result.revision !== model.revision)
  const blocked = stale || !!pending
  const best = recommendedTrial(result, model.revision)
  const change = result && best ? `${result.parameter.name} ${result.parameter.value} → ${best.value}${result.parameter.unit || ''}` : ''

  useEffect(() => {
    const request = new AbortController()
    void api.latestEvolution(pid, request.signal).then(data => { if (!request.signal.aborted) setResult(data) })
      .catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
      .finally(() => { if (!request.signal.aborted) setPending('') })
    return () => request.abort()
  }, [pid, model.revision])

  const run = async () => {
    if (blocked || confirming || !tuning || !model.routes.length) return
    setPending('run'); setError(''); setResult(null)
    try {
      setResult(await api.evolve(pid, { expected_revision: model.revision, route_id: route || null, parameter_id: parameter || null, goal }))
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  const apply = async () => {
    if (blocked || !confirming || !best || !tuning) return
    setPending('apply'); setError('')
    try { onAdopted(await api.adoptEvolution(pid, { expected_revision: model.revision, evidence_id: best.id })) }
    catch (reason) { setError(errMsg(reason)); setConfirming(false) }
    finally { setPending('') }
  }

  return <Modal wide className="play-lab evolution" title={<><FlaskConical size={20}/> 自进化 · 参数对照</>}
    onClose={() => { if (pending !== 'apply') onClose() }} footer={confirming && best ? <>
      <span className="evolution-confirm" role="status">将保存「{change}」并重新加载游戏。可在调参数中撤销，原版保留在版本历史。</span>
      <button type="button" className="secondary" disabled={!!pending} onClick={() => setConfirming(false)}>取消</button>
      <button type="button" className="primary evolution-apply" disabled={blocked} onClick={() => void apply()}>
        <Check size={15}/>{pending === 'apply' ? '保存中…' : '确认采用并重载'}</button>
    </> : <>
      <button type="button" className="secondary" disabled={!!pending} onClick={onBack}><ArrowLeft size={14}/> 世界模型</button>
      {result && onAskFix && <button type="button" className="secondary" disabled={blocked} onClick={() => onAskFix(evaluationDraft(result))}>生成评估草稿</button>}
      {best && tuning && <button type="button" className="primary evolution-adopt" disabled={blocked} onClick={() => setConfirming(true)}>采用建议 · {change}</button>}
    </>}>
    {stale && <p role="alert">工程已变化或正在制作，请刷新后再试。</p>}
    {!tuning ? <section className="lab-empty"><h3>需要可调参的 Web 游戏</h3>
      <p>请让 Web 游戏启动时读取根目录的 tuning.json，并通过 __ruojingInspect() 提供只读状态。DSL 项目可使用自主探索。</p></section>
      : !model.routes.length ? <section className="lab-empty"><h3>先录制一条可复验的短路线</h3>
        <p>使用时光机做一次对照，或重跑回归。失败的游戏路线也能用于试验。</p>
        {onRecord && <button type="button" className="secondary" disabled={blocked} onClick={onRecord}><History size={14}/> 去时光机</button>}</section>
        : <>
          <div className="lab-setup">
            <label>对照路线<select value={route} disabled={blocked || confirming} onChange={event => setRoute(event.target.value)}>
              <option value="">自动选取路线</option>
              {model.routes.map(item => <option key={item.id} value={item.id}>{worldSources[item.source]} · {item.name}</option>)}
            </select></label>
            <label>试验参数<select value={parameter} disabled={blocked || confirming} onChange={event => setParameter(event.target.value)}>
              <option value="">根据目标选择</option>
              {tuning.parameters.map(item => <option key={item.id} value={item.id}>{item.name} · {item.value}{item.unit}</option>)}
            </select></label>
            <label>目标<select value={goal} disabled={blocked || confirming} onChange={event => setGoal(event.target.value as EvolutionRequest['goal'])}>
              {Object.entries(evolutionGoals).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select></label>
            <button type="button" className="primary lab-run" disabled={blocked || confirming} onClick={() => void run()}>
              {pending === 'run' ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>} 对照试玩</button>
          </div>
          <p className="lab-hint">只改副本中的一个参数，最多试两档。使用相同输入、设备和种子，最多打开 7 页。确认采用前不改工程。</p>
        </>}
    {error && <p role="alert">{error}</p>}
    {pending === 'read' ? <p role="status">正在核对上次试验…</p>
      : pending === 'run' ? <p role="status" className="lab-wait">正在隔离副本中对照试玩，复跑原版与改善候选。关闭后仍会继续，稍后可重新打开查看。</p>
        : result ? <Comparison key={result.trials[0].id} result={result}/>
          : tuning && !!model.routes.length && !error && <section className="lab-empty"><FlaskConical size={32}/><h3>相同的操作，换一档参数会怎样？</h3>
            <p>选一条 40 步、20 秒操作预算内的路线。若还有其他通关记录，会另选一条检查候选是否保住原有胜局。</p></section>}
  </Modal>
}
