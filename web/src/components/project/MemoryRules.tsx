import { useState } from 'react'
import type { MemoryRevision, MemoryRuleChange, MemoryRulePatch, ProjectMemory } from '../../types'

type Controls = {
  busy: boolean
  save: (item: ProjectMemory, patch: MemoryRulePatch, notice: string) => Promise<void>
}

export function RuleOrigin({ origin }: { origin: MemoryRevision['rule_origin'] }) {
  if (!origin) return null
  return <small className="rule-origin">{new Date(origin.effective_at).toLocaleString()} · {origin.action === 'replace' ? '确认替换' : '撤回规则'} · {origin.run_id} / {origin.source === 'prompt' ? '原始需求' : origin.source}</small>
}

export function TrackRule({ item, busy, save }: Controls & { item: ProjectMemory }) {
  const [editing, setEditing] = useState(false)
  const [topic, setTopic] = useState('')
  if (item.kind !== 'decision' && item.kind !== 'correction') return null
  if (!editing) return <button className="text-button track-rule" disabled={busy} onClick={() => setEditing(true)}>
    {item.rule_key ? '停止追踪' : '追踪为规则'}
  </button>
  return <form className="workspace-form rule-track" onSubmit={event => {
    event.preventDefault()
    void save(item, { rule_key: item.rule_key ? '' : topic.trim() }, item.rule_key ? '已停止追踪，原记忆仍可参考。' : '已开始追踪此主题，后续变更请在项目记忆中审核。')
  }}>
    {item.rule_key ? <span>停止追踪「{item.rule_key}」将关闭此规则的待审提案，不会停用原记忆。</span> : <>
      <label>追踪主题<input required minLength={2} maxLength={48} value={topic} disabled={busy}
        onChange={event => setTopic(event.target.value)} placeholder="从正文摘取，例如：跳跃高度"/></label>
      <small>选取正文中的连续词组，不含要修改的数值。之后的需求或项目级补充提到这个词组时，会按原话提示可能的变更。</small>
    </>}
    <div className="workspace-actions">
      <button className="primary" type="submit" disabled={busy || (!item.rule_key && topic.trim().length < 2)}>{item.rule_key ? '确认停止追踪' : '开始追踪'}</button>
      <button type="button" disabled={busy} onClick={() => setEditing(false)}>取消</button>
    </div>
  </form>
}

function Proposal({ item, proposal, busy, save }: Controls & { item: ProjectMemory; proposal: MemoryRuleChange }) {
  const [confirming, setConfirming] = useState(false)
  const quote = proposal.source_quote
  const [replacement, setReplacement] = useState(quote ?? '')
  const valid = quote && replacement.trim() && quote.includes(replacement.trim()) && Array.from(replacement.trim()).length <= 1200 &&
    replacement.toLowerCase().includes(item.rule_key!.toLowerCase())
  const review = (action: 'replace' | 'withdraw' | 'ignore') => {
    const notice = { replace: '已替换规则，新运行将参考新修订。', withdraw: '已撤回原规则，没有启用新规则。', ignore: '已忽略提案，原规则不变。' }
    void save(item, { rule_change: { proposal_id: proposal.id, action, source_quote: quote,
      ...(action === 'replace' ? { replacement: replacement.trim() } : {}) } }, notice[action])
  }
  return <article className="rule-proposal" aria-label={`审核${item.rule_key}`}>
    <strong>{item.rule_key}</strong>
    <small>{new Date(proposal.created_at).toLocaleString()} · {proposal.run_id} / {proposal.source === 'prompt' ? '原始需求' : proposal.source}</small>
    {proposal.rule_revision !== item.revision && <p className="muted">提案提出后原规则有变动，请核对当前修订。</p>}
    <div className="rule-comparison">
      <div><small>当前规则 · 修订 {item.revision}</small><p>{item.text}</p></div>
      <div><small>用户原话</small><p>{quote ?? '来源已变化或不可用，无法确认本次变更。'}</p></div>
    </div>
    {quote && <details><summary>仅采用原话中的一段</summary>
      <label>保留包含主题的连续原文，最多 1200 字<textarea value={replacement} disabled={busy} onChange={event => setReplacement(event.target.value)}/></label>
    </details>}
    {quote && !valid && <small role="alert">请保留包含「{item.rule_key}」的连续原文，最多 1200 字。</small>}
    {valid && replacement.trim() !== quote && <p>将采用：{replacement.trim()}</p>}
    {confirming && <p>只撤回原规则，不采用这条新要求，同时关闭该规则的其他提案。</p>}
    <div className="workspace-actions">
      {confirming ? <>
        <button disabled={busy} onClick={() => review('withdraw')}>确认撤回规则</button>
        <button disabled={busy} onClick={() => setConfirming(false)}>取消</button>
      </> : <>
        <button className="primary" disabled={busy || !valid} onClick={() => review('replace')}>替换规则</button>
        <button disabled={busy || !quote} onClick={() => setConfirming(true)}>仅撤回旧规则</button>
        <button className="text-button" disabled={busy} onClick={() => review('ignore')}>忽略提案</button>
      </>}
    </div>
  </article>
}

export function PendingRules({ items, proposals, ...controls }: Controls & { items: ProjectMemory[]; proposals: MemoryRuleChange[] }) {
  if (!proposals.length) return null
  const rules = new Map(items.map(item => [item.id, item]))
  return <section className="rule-queue" aria-label="待审规则变更">
    <strong>待审规则变更 · {proposals.length}</strong>
    <p className="muted">确认前仍参考旧规则。审核只影响后续运行，不会修改游戏文件或已经开始的任务。</p>
    {proposals.map(proposal => {
      const item = rules.get(proposal.rule_id)
      return item?.rule_key && <Proposal key={`${proposal.id}:${item.revision}:${!!proposal.source_quote}`} proposal={proposal} item={item} {...controls}/>
    })}
  </section>
}
