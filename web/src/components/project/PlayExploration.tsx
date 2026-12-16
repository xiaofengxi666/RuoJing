import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, GitCompareArrows, LoaderCircle, Play } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import type { GameTuning, WorldModel } from '../../types'
import { useConfirm } from '../shared/ConfirmDialog'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './play-exploration.css'

type Result = components['schemas']['ExploreResult']
type Setup = { state: components['schemas']['ExplorationState']; tuning: GameTuning | null; model: WorldModel }
type Props = {
  pid: string; revision: string; disabled: boolean; onClose: () => void; onRecord: () => void; onAdopted: () => void
}

const sourceNames: Record<string, string> = { minimal: '小幅调整', contrast: '对照探索' }
const statuses = { checked: '原版记录', kept: '保留原版', undecided: '未判定', compared: '等待选择', blocked: '暂不可用', verified: '复验通过' }
const outcomes: Record<string, string> = { won: '通关', lost: '未通关', playing: '进行中', win: '通关', victory: '通关', defeat: '未通关' }

export default function PlayExploration({ pid, revision, disabled, onClose, onRecord, onAdopted }: Props) {
  const [setup, setSetup] = useState<Setup>()
  const [parameter, setParameter] = useState('')
  const [goal, setGoal] = useState<'win' | 'score'>('win')
  const [route, setRoute] = useState('')
  const [source, setSource] = useState<'check' | 'local' | 'swarmflow'>('check')
  const [budget, setBudget] = useState(4096)
  const [result, setResult] = useState<Result | null>(null)
  const [pending, setPending] = useState<'read' | 'run' | 'verify' | 'apply' | ''>('read')
  const [error, setError] = useState('')
  const running = useRef<AbortController | null>(null)
  const confirm = useConfirm()
  const stale = disabled || (!!setup && (setup.model.revision !== revision || !!setup.tuning && setup.tuning.current_revision !== revision))
  const busy = !!pending || stale
  const cancellable = pending === 'run' || pending === 'verify'

  useEffect(() => {
    const ctrl = new AbortController()
    void Promise.all([api.exploration(pid, ctrl.signal), api.gameTuning(pid, ctrl.signal), api.worldModel(pid, ctrl.signal)])
      .then(([state, tuning, model]) => {
        if (ctrl.signal.aborted) return
        setSetup({ state, tuning, model })
        setError(state.warning || '')
        setParameter(state.latest?.parameter.id || tuning?.parameters[0]?.id || '')
        setResult(state.latest)
        setGoal(state.latest?.request.goal || 'win')
        const previous = state.latest?.request.route_id
        setRoute(model.routes.find(item => item.id === previous)?.id || '')
      }).catch(reason => { if (!ctrl.signal.aborted) setError(errMsg(reason)) })
      .finally(() => { if (!ctrl.signal.aborted) setPending('') })
    return () => { ctrl.abort(); running.current?.abort() }
  }, [pid])

  async function run(evidence?: string) {
    if (!setup || busy) return
    const controller = new AbortController()
    running.current = controller
    setPending(evidence ? 'verify' : 'run'); setError('')
    const expected = { expected_revision: revision, expected_snapshot: setup.state.snapshot }
    try {
      const data = evidence
        ? await api.verifyExploration(pid, { ...expected, evidence_id: evidence }, controller.signal)
        : await api.exploreTuning(pid, { ...expected, source, goal, parameter_id: parameter, route_id: route || null,
          token_budget: budget }, controller.signal)
      if (!controller.signal.aborted) setResult(data)
    } catch (reason) {
      setError(controller.signal.aborted ? '已请求停止。已发出的模型请求仍可能计费。' : errMsg(reason))
    } finally {
      running.current = null
      setPending('')
    }
  }

  async function apply(id: string, value: number) {
    if (!setup || !result || busy || result.status !== 'verified' || result.selected !== id) return
    if (!await confirm(`将「${result.parameter.name}」从 ${result.parameter.value} 改为 ${value}？原版会保存在版本历史中。`)) return
    setPending('apply'); setError('')
    try {
      await api.adoptExploration(pid, { expected_revision: revision, expected_snapshot: setup.state.snapshot, evidence_id: id })
      onAdopted()
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  return <Modal portal wide className="play-explore" title={<><GitCompareArrows size={18}/> 探索玩法</>}
    onClose={() => { if (pending !== 'apply') onClose() }}>
    {stale && <p role="alert">工程正在制作或版本已变化，请稍后重新打开。</p>}
    {setup && (!setup.tuning ? <p>需要游戏在启动时读取根目录的 tuning.json，并通过 __ruojingInspect() 提供状态。</p>
      : !setup.model.routes.length ? <div className="explore-line">
        <p>先在时光机对照一条短路线，或重新跑一次回归。路线最多 40 步、20 秒。</p>
        <button className="secondary" disabled={busy} onClick={onRecord}>去时光机</button></div>
      : <>
        <p>同一条操作路线，只改副本中的一个数值。采用前会独立复跑并检查全部回归基线。</p>
        <div className="explore-fields">
          <label>对照路线<select value={route} disabled={busy} onChange={e => setRoute(e.target.value)}>
            <option value="">自动选择</option>
            {setup.model.routes.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
          </select></label>
          <label>玩法参数<select value={parameter} disabled={busy} onChange={e => setParameter(e.target.value)}>
            {setup.tuning.parameters.map(item => <option key={item.id} value={item.id}>{item.name} · {item.value}{item.unit}</option>)}
          </select></label>
          <label>路线目标<select value={goal} disabled={busy} onChange={e => setGoal(e.target.value as typeof goal)}>
            <option value="win">通关</option><option value="score">提高得分</option>
          </select></label>
          <label>提案方式<select value={source} disabled={busy} onChange={e => setSource(e.target.value as typeof source)}>
            <option value="check">只检查原版</option><option value="local">本地规则 · 最多两档</option>
            <option value="swarmflow" disabled={!setup.state.team_available}>SwarmFlow 双路提案{!setup.state.team_available && ' · 未配置'}</option>
          </select></label>
        </div>
        <div className="explore-line">
          {source === 'swarmflow' ? <label>团队预算<select value={budget} disabled={busy} onChange={e => setBudget(Number(e.target.value))}>
            {[2048, 4096, 8192].map(n => <option key={n} value={n}>{n} Token</option>)}
          </select></label> : <small>仅本机试玩，不调用模型。{!setup.state.team_available && '团队配置见 README。'}</small>}
          {cancellable ? <button className="secondary" onClick={() => running.current?.abort()}>停止探索</button>
            : <button className="primary explore-run" disabled={busy} onClick={() => void run()}><Play size={14}/>
              {source === 'check' ? '检查原版' : source === 'local' ? '开始对照' : '调用模型并对照'}</button>}
        </div>
        {source === 'swarmflow' && <small>会向配置的模型发送参数标识、范围、步长、原值、路线目标、胜负得分和上轮同一局未改善的数值。并行调用可能超出预算，超额或用量未知时不采用。</small>}
      </>)}
    {error && <p role="alert">{error}</p>}
    {pending && <p role="status"><LoaderCircle className="spin" size={15}/> {({ read: '正在核对路线…', run: '正在隔离副本中试玩…', verify: '正在复跑原版、候选和回归基线…', apply: '正在记录版本…' })[pending]}</p>}
    {result && !pending && <section className="explore-results">
      <div className="explore-line"><strong>{statuses[result.status]} · {result.parameter.name}</strong>
        <small>{result.request.goal === 'win' ? '通关' : '提高得分'} · {result.route_name} · {result.device === 'mobile' ? '手机' : '桌面'} · 种子 {result.seed}
          {result.request.source === 'swarmflow' && (result.tokens === null ? ' · 用量未知' : ` · ${result.tokens} Token`)}</small></div>
      <p role="status">{result.detail}</p>
      {!!result.previous_failures.length && <small>上轮同一局未改善的数值已供提案参考 · {result.previous_failures.join('、')}</small>}
      <div className="explore-grid">
        {result.trials.map((trial, index) => <article key={trial.evidence_id} data-selected={trial.evidence_id === result.selected}>
          <div className="explore-line"><strong>{trial.sources.map(name => sourceNames[name] || name).join(' / ')} · {trial.value}{result.parameter.unit}</strong>
            <ResourceLink href={trial.report_url} target="_blank">报告 <ArrowUpRight size={12}/></ResourceLink></div>
          {trial.frame_url && <ResourceLink href={trial.frame_url} target="_blank"><ResourceImage src={trial.frame_url} alt={`参数 ${trial.value} 的终局`}/></ResourceLink>}
          <span>{trial.phase && (outcomes[trial.phase] || trial.phase)}{trial.score !== null && ` · ${result.metric === 'score' ? '得分' : result.metric} ${trial.score}`}</span>
          {trial.problem && <small>{trial.problem}</small>}
          {index > 0 && !trial.problem && (result.status === 'verified' && result.selected === trial.evidence_id
            ? <button className="primary explore-adopt" disabled={busy} onClick={() => void apply(trial.evidence_id, trial.value)}>采用此数值</button>
            : <button className="secondary explore-verify" disabled={busy} onClick={() => void run(trial.evidence_id)}>复验 · {2 + result.guard_count} 页</button>)}
        </article>)}
      </div>
      {result.excluded.map((reason, index) => <small key={index}>{reason}</small>)}
      {result.checks.map(check => <div className="explore-line" key={check.report_url}>
        <span>{check.name} · {check.problem || '通过'}</span><ResourceLink href={check.report_url} target="_blank">报告 <ArrowUpRight size={12}/></ResourceLink></div>)}
      <small>仅供选版。通关和提分不代表更好玩，正式交付仍需验收。</small>
    </section>}
  </Modal>
}
