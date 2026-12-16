import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowUpRight, ChevronUp, CornerDownLeft, Layers, Sparkles } from 'lucide-react'
import { RUN_STATUS_LABEL } from '../../feed'
import type { Project, ProjectConversation, Run, RunSummary } from '../../types'
import Markdown from '../shared/Markdown'
import Modal from '../shared/Modal'
import { ResourceLink } from '../shared/Resource'
import RunContextDetails from '../settings/RunContextDetails'

/** The history page already contains prompts and answers. Only the selected turn needs its full event stream. */
export function EarlierTurns({ runs, selected, onSelect, onHistory, onLoadMore, loading }: {
  runs: RunSummary[]; selected: string; onSelect: (id: string) => void; onHistory: () => void
  onLoadMore?: () => Promise<void>; loading: boolean
}) {
  const [limit, setLimit] = useState(4)
  const start = runs.findIndex(item => item.id === selected)
  const earlier = start < 0 ? [] : runs.slice(start + 1, start + 1 + limit).reverse()
  const more = start >= 0 && (runs.length > start + 1 + limit || !!onLoadMore)
  const container = useRef<HTMLDivElement>(null)
  const oldHeight = useRef(0)
  // Re-measure after wrapping changes (window resize, opening the inspector).
  useLayoutEffect(() => {
    const el = container.current
    if (!el) return
    const observer = new ResizeObserver(() => { oldHeight.current = el.offsetHeight })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  // The transcript disables native scroll anchoring to support streaming messages.
  useLayoutEffect(() => {
    const el = container.current
    if (!el?.parentElement) return
    el.parentElement.scrollTop += el.offsetHeight - oldHeight.current
    oldHeight.current = el.offsetHeight
  }, [earlier.length, more])
  const reveal = () => {
    const next = earlier.length + 6
    setLimit(next)
    if (start + 1 + next > runs.length) void onLoadMore?.()
  }
  return <div className="earlier-turns" ref={container}>
    {more
      ? <button className="text-button" disabled={loading} onClick={reveal}><ChevronUp size={15}/>{loading ? '正在读取对话…' : '显示更早的对话'}</button>
      : !!earlier.length && <button className="text-button" onClick={onHistory}>搜索聊天记录</button>}
    {earlier.map(item => <article className="earlier-turn" key={item.id}>
      <div className="earlier-prompt"><Markdown content={item.prompt} className="run-markdown"/></div>
      <div className="chat-author"><Sparkles size={18}/>若境</div>
      {(item.summary || item.error) && <Markdown className="run-markdown" content={item.summary || item.error}/>}
      <button className="text-button" onClick={() => onSelect(item.id)}>
        {RUN_STATUS_LABEL[item.status]} · 查看这一轮<ArrowUpRight size={14}/>
      </button>
    </article>)}
  </div>
}

export function ProjectContext({ project, chat, run, onClose, onWorkspace }: {
  project: Project; chat?: ProjectConversation; run: Run | null; onClose: () => void; onWorkspace: () => void
}) {
  const history = run?.context?.conversation
  const contract = run?.tuning_contract
  return <Modal className="chat-context-dialog" title={<><Layers size={18}/>项目上下文</>} onClose={onClose}
    footer={<button className="secondary" onClick={onWorkspace}>打开工作空间<ArrowUpRight size={15}/></button>}>
    <h3>{project.name}</h3>
    {project.description && <p>{project.description}</p>}
    {chat && <><h3>{chat.title}</h3>
      <p>本聊天共 {chat.run_count} 轮{chat.inherited_from && `，已继承「${chat.inherited_from}」的交接摘要`}。</p></>}
    {run && <><h3>所选轮次的参考内容</h3>
      {history && <p>本轮引用了 {history.source_run_ids.length} / {history.total_turns} 轮历史{history.truncated && '，部分内容已节选'}。</p>}
      {contract && <p>{contract.parameter.name} {contract.parameter.value} → {contract.target} {contract.parameter.unit} · {contract.baseline_count} 条必测路线</p>}
      {contract && <p>{Object.keys(contract.owners).join('、')}</p>}
      {!run.context && <p>本轮暂无保存的上下文。</p>}
      <RunContextDetails context={run.context} tasks={run.tasks} loads={run.skill_loads} reads={run.knowledge_reads} wikiSearches={run.game_wiki_searches} calls={run.session_model_calls}/>
    </>}
  </Modal>
}

// Only translate an unambiguous phase check. Keep other diagnostics and the original evidence intact.
function phaseDifference(detail: string) {
  const check = /^([^；\n]+)：phase equals "(lost|won)"，实际 "(lost|won)"$/.exec(detail)
  if (!check || check[2] === check[3]) return
  const outcome = (value: string) => value === 'lost' ? '失败' : '获胜'
  return `${check[1]}时，原有规则要求玩家${outcome(check[2])}，实际结果却是${outcome(check[3])}。`
}

/** Integration and gameplay acceptance are different checks. Only a publication receipt confirms release. */
export function TuningOutcome({ run, onDraft }: { run: Run; onDraft?: (text: string) => void }) {
  const contract = run.tuning_contract
  if (!contract || run.tuning_publication || !['incomplete', 'failed'].includes(run.status)) return null
  const issue = run.project_baselines?.find(item => run.baseline_results?.[item.id]?.status === 'failed')
  const result = issue && run.baseline_results?.[issue.id]
  const { parameter, target } = contract
  const change = `${parameter.name} ${parameter.value} → ${target} ${parameter.unit}`
  const latest = run.tuning_checks?.at(-1)
  const difference = result && phaseDifference(result.detail)
  return <section className="chat-tuning-outcome">
    <strong>{issue ? `「${issue.scenario.name}」验收未通过` : '本轮调参未完成'}，改动未发布。</strong>
    <p>{change}{latest?.task_id === run.tuning_gate_id && latest?.status === 'passed' && '，文件集成已通过'}。</p>
    {(result?.detail || run.error) && <p>{difference || result?.detail || run.error}</p>}
    {result && (difference || result.report_url) && <details>
      <summary>查看判定差异</summary>
      {difference && <p>{result.detail}</p>}
      {result.report_url && <ResourceLink href={result.report_url} target="_blank" rel="noreferrer">查看原始报告<ArrowUpRight size={13}/></ResourceLink>}
    </details>}
    {onDraft && issue && <div className="chat-retest">
      <strong>建议先保留原有验收条件</strong>
      <p>用相同的操作分别复测原值和目标值，确认哪一步改变了结果，再决定是否调整{parameter.name}。</p>
      <button className="secondary" onClick={() => onDraft(
        `请保留「${issue.scenario.name}」的原有验收条件，复查${change} 对玩法的影响，给出兼容方案和复测步骤，等我确认再修改。`
      )}><CornerDownLeft size={15}/>起草复测要求</button>
    </div>}
  </section>
}
