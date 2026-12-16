import { useEffect, useState } from 'react'
import { api, errMsg, type CloudRunCharges } from '../../api'
import { useMeta } from '../../meta'
import type { ReviewCost, Run, RunSummary } from '../../types'
import { deliveryFindings, experimentDiff, experimentFields, mindUsage, phaseUsage, usageRecords } from '../../run-efficiency'
import { PlayerObserverReview } from './PlayerObserverReview'

const chargesPageSize = 30
const count = (value: number) => value.toLocaleString('zh-CN')

function RunPointCharges({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  const [offset, setOffset] = useState(0)
  const [charges, setCharges] = useState<CloudRunCharges | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setCharges(null)
    setError('')
    api.cloudRunCharges(run.id, offset, chargesPageSize, controller.signal).then(result => {
      if (!controller.signal.aborted) setCharges(result)
    }).catch(cause => {
      if (!controller.signal.aborted) setError(errMsg(cause))
    })
    return () => controller.abort()
  }, [open, run.id, run.status, offset])

  return <details className="run-block run-efficiency" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>若境云模型扣费{charges ? ` · ${count(charges.spent)} 积分` : ''}</summary>
    {open && error && <p role="alert">{error}</p>}
    {open && !error && !charges && <p role="status">正在读取扣费明细…</p>}
    {open && charges?.calls === 0 && <p className="muted">这次任务暂无若境云模型扣费。</p>}
    {open && charges && charges.calls > 0 && <>
        <div className="phase-table-scroll"><table>
          <thead><tr><th>模型</th><th>结算时间</th><th>输入 Token</th><th>缓存命中</th><th>输出 Token</th><th>积分</th></tr></thead>
          <tbody>{charges.entries.map(entry => <tr key={entry.reference}>
            <td>{entry.model}</td>
            <td>{new Date(entry.at * 1000).toLocaleString('zh-CN')}</td>
            {entry.prompt_tokens == null ? <td colSpan={3}>未取得用量，预留已释放</td>
              : <><td>{count(entry.prompt_tokens)}</td><td>{count(entry.cached_tokens ?? 0)}</td><td>{count(entry.completion_tokens ?? 0)}</td></>}
            <td>{count(-entry.points)}</td>
          </tr>)}</tbody>
        </table></div>
        {charges.calls > chargesPageSize && <div>
          <button type="button" className="btn small" disabled={offset === 0}
            onClick={() => setOffset(offset - chargesPageSize)}>上一页</button>
          <button type="button" className="btn small" disabled={offset + chargesPageSize >= charges.calls}
            onClick={() => setOffset(offset + chargesPageSize)}>下一页</button>
        </div>}
    </>}
  </details>
}

function MotionReview({ run }: { run: Run }) {
  const shots = run.tasks.flatMap(task => [
    ...(task.diagnostics?.mind_draft?.previews ?? []).map(item => ({ ...item, phase: '起稿试拍' })),
    ...(task.playtests ?? []).map(item => ({ ...item, phase: '工程试玩' })),
  ]).filter(item => item.motion_sampling)
  if (!shots.length) return null
  const timings = { sampled: '按动画时长采样', estimated: '按等待时长估算', missed: '未覆盖预期时机' }
  return <details className="run-block run-efficiency">
    <summary>GameMind 动作连拍 · {shots.length} 组</summary>
    <div className="phase-table-scroll"><table>
      <thead><tr><th>工程版本</th><th>操作</th><th>采样依据</th><th>四帧相对时刻（毫秒）</th></tr></thead>
      <tbody>{shots.map((item, i) => {
        const shot = item.motion_sampling!
        return <tr key={item.id + i}>
          <td title={item.revision}>{item.revision.slice(0, 10)}</td>
          <td>{item.phase} · {item.device === 'mobile' ? '手机' : '桌面'} · 第 {shot.step_index + 1} 步</td>
          <td>{timings[shot.coverage]}</td><td>{shot.samples_ms.join(' / ')}</td>
        </tr>
      })}</tbody>
    </table></div>
    <p className="muted">时刻相对第一帧的截图请求。交接是否清楚需结合原图判断，采样时刻无法证明精确的显示延迟。</p>
  </details>
}

function MakerReview({ run }: { run: Run }) {
  const review = mindUsage(run)
  if (!review) return null
  const diag = run.tasks.find(t => t.diagnostics?.mind_draft)?.diagnostics
  const polish = diag?.visual_polish
  const firstEdit = diag?.mind_draft?.first_edit_step
  return <details className="run-block run-efficiency">
    <summary>GameMind 制作复盘{review.percent && ' · 交稿后只读请求用量占 ' + review.percent}</summary>
    <p>{diag?.mind_draft?.status === 'submitted'
      ? <>第 {diag.mind_draft.handoff_step} 步结束起稿。{firstEdit ? <>第 {firstEdit} 步首次成功写入。</> : '交稿后尚无成功写入记录。'}</>
      : '未记录完整交稿。'}
      {review.indexed > 0 ? <>有 {review.indexed} 次请求附带文件索引，单次最多 {review.maxFiles} 个文件。</> : '本轮未附带交稿文件索引。'}
      {(review.reads > 0 || review.projects > 0) && <>首次写入前的请求发起过 {review.reads} 次读文件、{review.projects} 次读项目。</>}</p>
    <div className="phase-table-scroll"><table>
      <thead><tr><th>制作过程</th><th>请求</th><th>已知 Token</th><th>累计等待</th></tr></thead>
      <tbody>{review.rows.map(row => <tr key={row.phase}><td>{row.phase}</td><td>{row.requests}</td>
        <td>{count(row.tokens)}{row.unknown > 0 && <small>（{row.unknown} 次用量不完整）</small>}</td>
        <td>{(row.elapsedMs / 1000).toFixed(1)} 秒</td></tr>)}</tbody>
    </table></div>
    {review.failed > 0 && <p>有 {review.failed} 次请求未正常完成，详见运行记录。</p>}
    {polish?.reason === 'page_budget' && <p>视觉精修需要 {polish.pages_needed} 页试玩，当时剩余 {polish.pages_available} 页，本轮已跳过精修。</p>}
    <p className="muted">仅统计有阶段记录的主制作请求。只读指模型仅发起读取文件或项目的调用，包含上下文开销，不能直接换算成可节省费用。缺少用量时不计算占比。</p>
  </details>
}

function DeliveryReview({ run }: { run: Run }) {
  const [role, setRole] = useState('')
  const entries = usageRecords(run)
  const { notes } = deliveryFindings(run, entries)
  const rows = phaseUsage(run, role)
  if (!rows.length && !notes.length && !role) return null
  const total = rows.reduce((sum, row) => sum + row.tokens, 0)
  const hasUsage = rows.some(row => row.tokens > 0 || row.unknown < row.requests)
  const visual = rows.find(row => row.phase === '视觉评审')
  return <details className="run-block run-efficiency">
    <summary>交付复盘 · 各阶段模型消耗{rows.length > 0 && <> · {rows.reduce((sum, row) => sum + row.requests, 0)} 条记录</>}</summary>
    {notes.map(note => <p key={note}>{note}</p>)}
    {entries.roles.length > 1 && <label>按角色查看用量 <select value={role} onChange={e => setRole(e.target.value)}>
      <option value="">所有角色</option>
      {entries.roles.map(name => <option key={name} value={name}>{name}</option>)}
    </select></label>}
    {rows.length > 0 && <>
      <p>{hasUsage ? <>已知用量合计 {count(total)} Token。</> : '未取得用量。'}{visual && total > 0 && (visual.tokens > 0 || visual.unknown < visual.requests) &&
        <>视觉评审占已知用量的 {(visual.tokens * 100 / total).toFixed(1)}%。</>}</p>
      <div className="phase-table-scroll"><table><thead><tr><th>阶段</th><th>记录</th><th>已知 Token</th><th>累计等待</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.phase}><td>{row.phase}</td><td>{row.requests}</td>
          <td>{row.unknown === row.requests && !row.tokens ? '未知' : count(row.tokens)}
            {row.unknown > 0 && <small>{row.unknown} 条用量不完整</small>}</td>
          <td>{(row.elapsedMs / 1000).toFixed(1)} 秒</td></tr>)}</tbody></table></div>
      <p className="muted">{entries.replayed > 0 && <>本次运行已按请求编号合并 {entries.replayed} 条重复记录。</>}
        {entries.observer > 0 && <>本次运行的 {entries.observer} 条玩家观察归入试玩与验收。</>}
        记录含失败及预算拒绝。等待时间可能重叠，统计不含素材生成服务费用。</p>
    </>}
  </details>
}

const costNames = { tokens: '总 Token', output: '输出 Token', ms: '累计等待' }
function ReviewForecasts({ run }: { run: Run }) {
  const forecasts = run.tasks.flatMap(t => t.diagnostics?.review_forecasts ?? [])
  if (!forecasts.length) return null
  const reason = { evidence: '评审未完成或报告不匹配', usage: '缺少完整用量或计时', configuration: '两端配置或请求不匹配' }
  return <details className="run-block run-efficiency">
    <summary>双端视觉评审预算 · {forecasts.length} 组</summary>
    {forecasts.map((f, index) => <section key={index}>
      <p>版本 <code title={f.revision}>{f.revision.slice(0, 10)}</code> · {f.method === 'history'
        ? <>历史 {f.samples} 组中有 {f.covered} 组三项均在估算内。</>
        : <>同配置样本 {f.samples} 组，沿用固定估算。</>}</p>
      <div className="phase-table-scroll"><table>
        <thead><tr><th>两端合计</th><th>固定值</th><th>预测</th><th>实测</th><th>超出预测</th></tr></thead>
        <tbody>{(Object.keys(costNames) as (keyof ReviewCost)[]).map(k => {
          const format = (n: number) => k !== 'ms' ? count(n) : n < 1000 ? count(n) + ' 毫秒' : (n / 1000).toFixed(1) + ' 秒'
          return <tr key={k}><td>{costNames[k]}</td><td>{format(f.baseline[k])}</td><td>{format(f.estimate[k])}</td>
            <td>{f.actual ? format(f.actual[k]) : '未知'}</td>
            <td>{!f.actual ? '—' : f.actual[k] > f.estimate[k] ? '+' + format(f.actual[k] - f.estimate[k]) : '无'}</td></tr>
        })}</tbody>
      </table></div>
      {!f.actual && <p>{f.ineligible ? reason[f.ineligible] : '尚未取得两端完整结果'}，本组暂不计入历史样本。</p>}
      {f.cache_unavailable && <p>本地历史读写受限，评审仍按原有规则执行。</p>}
    </section>)}
    <p className="muted">预测仅供复盘，不改变额度和验收条件。历史覆盖率只反映已用样本，输出 Token 已含在总量内。</p>
  </details>
}

const shortValue = (value: string) => /^[0-9a-f]{64}$/i.test(value) ? value.slice(0, 12) + '…' : value

function ExperimentReview({ run, runs }: { run: Run; runs: RunSummary[] }) {
  const [selected, setSelected] = useState('')
  const [earlier, setEarlier] = useState<Run | null>(null)
  const [error, setError] = useState('')
  const candidates = runs.filter(r => r.project_id === run.project_id && r.id !== run.id)
  const id = candidates.find(r => r.id === selected)?.id ?? ''
  useEffect(() => {
    if (!id) return
    let active = true
    api.run(id).then(row => {
      if (row.project_id !== run.project_id || row.id !== id) throw new Error('对照记录与所选运行不一致。')
      if (active) setEarlier(row)
    }).catch(cause => { if (active) setError(errMsg(cause)) })
    return () => { active = false }
  }, [id, run.project_id])
  const fields = experimentFields(run)
  if (!Object.keys(fields).length && !candidates.length) return null
  const comparison = id && earlier?.id === id ? earlier : null
  const rows = comparison ? experimentDiff(run, comparison)
    : Object.entries(fields).map(([key, current]) => ({ key, current, earlier: '' }))
  return <details className="run-block run-efficiency">
    <summary>运行配置与对照</summary>
    {candidates.length > 0 && <label>选择对照运行 <select value={id} onChange={e => {
      setSelected(e.target.value)
      setEarlier(null)
      setError('')
    }}>
      <option value="">仅看本次配置</option>
      {candidates.map(r => <option key={r.id} value={r.id}>{new Date(r.created_at).toLocaleString('zh-CN')} · {r.prompt.slice(0, 30)} · {r.id.slice(-6)}</option>)}
    </select></label>}
    {id && !comparison && (error ? <p role="alert">{error}</p> : <p role="status">读取对照记录中…</p>)}
    {(!id || comparison) && <>
      {(!run.experiment_config || (comparison && !comparison.experiment_config)) &&
        <p>部分记录缺少启动配置，无法核对当时的全部设置。</p>}
      {comparison && <p>{rows.length ? <>发现 {rows.length} 项差异或缺失，仅列出这些项目。</> : '已记录字段中未发现差异。'}</p>}
      {rows.length > 0 && <div className="phase-table-scroll"><table className="run-config-table">
        <thead><tr><th>配置项</th><th>本次</th>{comparison && <th>对照</th>}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.key}><td>{r.key}</td><td title={r.current}>{shortValue(r.current)}</td>
          {comparison && <td title={r.earlier}>{shortValue(r.earlier)}</td>}</tr>)}</tbody>
      </table></div>}
    </>}
    <p className="muted">可对照本聊天已加载的其他运行。配置相同也可能有不同的任务输入、模型输出和试玩结果。</p>
  </details>
}

export default function RunEfficiency({ run, runs = [], onReviewDraft }: { run: Run; runs?: RunSummary[]; onReviewDraft?: (text: string) => void }) {
  const { cloudModel } = useMeta()
  return <>
    <DeliveryReview run={run}/>
    <ReviewForecasts run={run}/>
    <MakerReview run={run}/>
    {run.tasks.map(task => task.diagnostics?.player_observer &&
      <PlayerObserverReview key={task.id} projectId={run.project_id} task={task} audit={task.diagnostics.player_observer}
        onReviewDraft={!task.superseded ? onReviewDraft : undefined}/>)}
    <MotionReview run={run}/>
    <ExperimentReview run={run} runs={runs}/>
    {cloudModel?.signed_in && (run.runtime ?? 'native') === 'native' && <RunPointCharges key={`${cloudModel.username}:${run.id}`} run={run}/>}
  </>
}
