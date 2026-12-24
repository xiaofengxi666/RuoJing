import { useState } from 'react'
import { ArrowUpRight, FlaskConical } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import type { WorldModel } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import { ResourceLink } from '../shared/Resource'

type Plan = components['schemas']['WorldExperimentPlan']
type Result = components['schemas']['WorldExperimentResult']
type Trial = components['schemas']['WorldTrial']
type Props = {
  pid: string
  data: components['schemas']['WorldBindings']
  plans: Plan[]
  routes: Map<string, WorldModel['routes'][number]>
  onOpenSource: (source: SourceLocation) => void
}

const conclusions: Record<Result['status'], string> = {
  changed: '两次对照一致，判定与目标值均发生变化',
  same: '判定改变，两组的目标值相同',
  not_reached: '至少一组没有执行该条件，无法比较',
  not_crossed: '两组未稳定地落在条件两侧，无法归因',
  unstable: '重复回放有差异，请检查隐藏状态、随机性和时机',
}

const idleConclusions: Record<NonNullable<Result['idle']>['status'], string> = {
  supported: '在这条路线中，改变条件值影响了操作后的目标。两组仅等待时目标均保持原值。',
  counterexample: '反例 · 判定已翻转，两组操作后的目标仍相同。',
  also_idle: '仅等待时目标也发生了变化，无法把变化归因于这次操作。',
  unstable: '同组复跑不一致，无法判断操作的影响。',
  inconclusive: '未能把这次判定与操作单独对应，暂不归因。',
}

function Counts({ trial }: { trial: Trial }) {
  const module = trial.rule
  return <>{module && '入口 '}真 {trial.true_count} / 假 {trial.false_count}
    {module && (module.true_count || module.false_count
      ? ` · 规则 真 ${module.true_count} / 假 ${module.false_count}`
      : ' · 规则比较未执行')}</>
}

function Outcome({ plan, result }: { plan: Plan; result: Result }) {
  return <div className="world-experiment-result" data-status={result.status} role="status">
    <strong>{result.idle ? idleConclusions[result.idle.status] : conclusions[result.status]}</strong>
    {result.idle && <small data-idle={result.idle.status}>
      {conclusions[result.status]}。操作前 {plan.target}={JSON.stringify(result.idle.before)}。
    </small>}
    {(['control', 'variant'] as const).map(group => {
      const trials = result[group]
      const waiting = result.idle?.[group]
      const value = group === 'control' ? plan.control_value : plan.test_value
      return <div key={group} className="world-experiment-group">
        <b>{group === 'control' ? '对照组' : '实验组'}{waiting && ' · 操作'}</b>
        <code>{plan.field}={value} → {plan.target}={JSON.stringify(trials[0].after)}</code>
        <small>{trials.map((trial, index) => <span key={index}>
          第 {index + 1} 次 · <Counts trial={trial}/>
          {result.status === 'unstable' && ' · ' + JSON.stringify(trial.after)}
        </span>)}</small>
        {waiting && <small className="world-experiment-idle">
          <b>仅等待</b>
          {waiting.map((trial, index) => <span key={index}>
            第 {index + 1} 次 · {plan.target}={JSON.stringify(trial.after)} · <Counts trial={trial}/>
          </span>)}
        </small>}
      </div>
    })}
    <small>只说明该输入窗口内的表现。测试值能否通过正常操作到达，仍需试玩确认。</small>
  </div>
}

export default function WorldExperiment({ pid, data, plans, routes, onOpenSource }: Props) {
  const [id, setId] = useState(() => plans.find(p => p.result)?.id ?? plans[0].id)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [completed, setCompleted] = useState<Record<string, Result>>({})
  const plan = plans.find(item => item.id === id) ?? plans[0]
  const rule = plan.rule
  const route = routes.get(plan.route)
  const result = completed[plan.id] ?? plan.result
  const [compareIdle, setCompareIdle] = useState<boolean | undefined>()
  const withIdle = compareIdle ?? !!result?.idle
  async function run() {
    setRunning(true)
    setError('')
    try {
      const outcome = await api.worldExperiment(pid, { node_id: data.node_id, expected_revision: data.revision,
        expected_canvas_revision: data.canvas_revision, plan_id: plan.id, compare_idle: withIdle })
      setCompleted(current => ({ ...current, [outcome.plan_id]: outcome }))
    } catch (reason) {
      setError(errMsg(reason))
    } finally {
      setRunning(false)
    }
  }
  return <section className="world-experiment" aria-label="自动边界对照">
    <h4><FlaskConical size={15}/>自动边界对照 <small>各跑 2 次 · 仅诊断</small></h4>
    <select aria-label="选择边界对照" value={plan.id} disabled={running}
      onChange={event => { setId(event.target.value); setCompareIdle(undefined); setError('') }}>
      {plans.map((item, index) => <option key={item.id} value={item.id}>
        {index + 1}. {item.condition}{item.limit_field && `（${item.limit_value}）`} · {item.action} · 第 {item.step} 步{(item.result || completed[item.id]) && ' ✓'}
      </option>)}
    </select>
    <div className="world-experiment-source">
      <span>{plan.device === 'mobile' ? '手机' : '桌面'} · 种子 {plan.seed} · {plan.action} {plan.duration_ms} ms</span>
      {route && <ResourceLink target="_blank" href={route.report_url}>{route.name} · 第 {plan.step} 步</ResourceLink>}
      <button type="button" className="text-button" onClick={() => onOpenSource({
        file: plan.path, line: plan.line, column: plan.column, symbol: '',
      })}>{plan.path}:{plan.line}:{plan.column}<ArrowUpRight size={13}/></button>
    </div>
    {rule && <div className="world-experiment-source">
      <span>规则动作 <code>{rule.action}</code> · 单独统计此处判定</span>
      <button type="button" className="text-button" onClick={() => onOpenSource({
        file: rule.path, line: rule.line, column: rule.column, symbol: '',
      })}>{rule.path}:{rule.line}:{rule.column}<ArrowUpRight size={13}/></button>
    </div>}
    <p>在临时副本中重放相同操作，输入前只将 <b>{plan.field}</b> 从 <b>{plan.control_value}</b> 调到 <b>{plan.test_value}</b>。
      检查 <code>{plan.condition}</code>{plan.limit_field && <>（本步 {plan.limit_field}={plan.limit_value}）</>} 和 <b>{plan.target}</b> 的结果，不计入验收或操作统计。</p>
    <label className="world-experiment-option">
      <input type="checkbox" checked={withIdle} disabled={running} onChange={event => setCompareIdle(event.target.checked)}/>
      两组都用等时等待替换最后一次操作，再各跑 2 次（共 8 页）
    </label>
    <button type="button" className="secondary small world-experiment-run" disabled={running || !route} onClick={run}>
      {running ? `正在独立回放 ${withIdle ? 8 : 4} 次…` : result ? '重新对照' : '运行边界对照'}
    </button>
    {error && <p role="alert">{error}</p>}
    {!running && !error && result && <Outcome plan={plan} result={result}/>}
  </section>
}
