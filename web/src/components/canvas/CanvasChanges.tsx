import { Check, LoaderCircle, Sparkles } from 'lucide-react'
import { NODE_SPECS, createNode, diffData, hasItems, nodeSummary } from '../../canvas'
import type { MergeChoices, MergeConflict, SaveState } from '../../canvas-reliability'
import type { CanvasNode, CanvasProposal } from '../../types'
import { DiffLine } from './CanvasSyncDialog'

const EXTRACT_TYPES = [
  ['entity', '角色与道具'], ['level', '场景与关卡'], ['params', '玩法数值'], ['rule', '规则与任务'], ['game', '游戏概况'],
] as const

export function ExtractionChanges({ nodes, added, updated }: { nodes: CanvasNode[]; added: string[]; updated: string[] }) {
  const newIds = new Set(added), changedIds = new Set(updated)
  const changes = nodes.filter(node => newIds.has(node.id) || changedIds.has(node.id))
  return <div className="cv-extract-changes">
    {EXTRACT_TYPES.map(([kind, label]) => {
      const group = changes.filter(node => node.type === kind)
      return group.length > 0 && <details key={kind}>
        <summary>{label} · {group.length}</summary>
        <ul>{group.map(node => {
          const file = node.source_key?.match(/^(?:json|code):([^:]+):/)?.[1]
            ?? (hasItems(node) ? node.data.items.find(item => item.binding)?.binding?.file : undefined)
          return <li key={node.id}>
            <span>{node.name}{file && <small>{file}</small>}</span>
            <small>{newIds.has(node.id) ? '新增' : '更新'}</small>
          </li>
        })}</ul>
      </details>
    })}
  </div>
}

export function SaveBadge({ state }: { state: SaveState }) {
  const label = { saved: '已保存', pending: '未保存', saving: '保存中', error: '保存失败', conflict: '已停止保存' }[state]
  return <span className={`cv-save cv-save-${state}`} role="status">{state === 'saving' ? <LoaderCircle size={12} className="spin" /> : state === 'saved' ? <Check size={12} /> : <i />}{label}</span>
}

export function ConflictFields({ conflicts, choices, onChoice, incomingLabel, nodes }: { conflicts: MergeConflict[]; choices: MergeChoices; onChoice: (path: string, value: 'local' | 'incoming') => void; incomingLabel: string; nodes: CanvasNode[] }) {
  const show = (value: unknown) => value === undefined ? '（已删除）' : typeof value === 'string' ? value : JSON.stringify(value)
  const label = (path: string) => {
    const parts = path.split('.').filter(p => !['nodes', 'data', 'items'].includes(p))
    const node = nodes.find(n => n.id === parts[0])
    const names: Record<string, string> = { name: '名称', when: '触发条件', then: '结果', enabled: '启用状态', summary: '核心玩法', goal: '胜负条件', description: '说明', value: '数值', min: '最小值', max: '最大值', label: '显示名称', binding: '源码关联', x: '横向位置', y: '纵向位置', viewport: '视图', removed: '待删除节点', exec: '执行配置', synced: '已生效内容' }
    if (node) {
      names[node.id] = node.name
      if (hasItems(node)) for (const item of node.data.items) names[item.id] = item.label
    }
    return parts.map(p => names[p] ?? p).join(' / ')
  }
  return <div className="cv-merge-fields">{conflicts.length ? <p role="alert">有 {conflicts.length} 处冲突，请选择要保留的内容。</p> : <p>没有字段冲突，可直接合并。</p>}
    {conflicts.map(c => <fieldset key={c.path}><legend>{label(c.path)}</legend>
      <small>修改前：{show(c.base)}</small>
      <label><input type="radio" name={c.path} checked={choices[c.path] === 'local'} onChange={() => onChoice(c.path, 'local')} /><span>保留本地：<code>{show(c.local)}</code></span></label>
      <label><input type="radio" name={c.path} checked={choices[c.path] === 'incoming'} onChange={() => onChoice(c.path, 'incoming')} /><span>{incomingLabel}：<code>{show(c.incoming)}</code></span></label>
    </fieldset>)}
  </div>
}

export function ProposalView({ proposal, conflicts, choices, onChoice, onAccept, onDiscard, selected, onToggle, busy }: {
  proposal: CanvasProposal & { base: Record<string, CanvasNode> }; conflicts: MergeConflict[]; choices: MergeChoices
  onChoice: (path: string, value: 'local' | 'incoming') => void; onAccept: () => void; onDiscard: () => void
  selected: Set<string>; onToggle: (key: string) => void; busy: boolean
}) {
  return (
    <div className="cv-proposal">
      <p className="cv-side-lead"><Sparkles size={14} />AI 建议</p>
      {proposal.summary && <p className="cv-proposal-summary">{proposal.summary}</p>}
      <p className="cv-hint">涉及 {proposal.changes.length} 个已有节点、{proposal.new_nodes.length} 个新节点。勾选后只采纳所选建议，其余保留。</p>
      {proposal.usage && <p className="cv-hint">
        模型 {proposal.usage.model || '默认'} · {((proposal.usage.prompt_tokens ?? 0) + (proposal.usage.completion_tokens ?? 0))} tokens · {(proposal.usage.elapsed_ms / 1000).toFixed(1)} 秒
      </p>}
      <ul className="cv-pending">
        {proposal.changes.map(c => {
          const base = proposal.base[c.id]
          if (!base) return null
          const diffs = diffData(base.data, c.data)
          return <li key={c.id}><label className="cv-check"><input type="checkbox" aria-label={`采纳${base.name}`} disabled={busy} checked={selected.has(c.id)} onChange={() => onToggle(c.id)} /><strong>{c.name !== base.name ? `${base.name} → ${c.name}` : base.name}</strong></label>
            {diffs.length ? <ul className="cv-diff">{diffs.map((d, i) => <DiffLine key={i} d={d} />)}</ul> : <p className="cv-hint">只调整了显示信息</p>}</li>
        })}
        {proposal.new_nodes.map((n, i) => <li key={'n' + i}><label className="cv-check"><input type="checkbox" aria-label={`采纳新节点${n.name}`} disabled={busy} checked={selected.has(`new:${i}`)} onChange={() => onToggle(`new:${i}`)} /><strong>新增{NODE_SPECS[n.type].label}「{n.name}」</strong></label>
          <p className="cv-hint">{nodeSummary({ ...createNode(n.type, 0, 0, n.name, n.data) }).replace(/^\[[^\]]+\] [^：]+：/, '')}</p></li>)}
      </ul>
      {!!conflicts.length && <ConflictFields conflicts={conflicts} choices={choices} onChoice={onChoice} nodes={Object.values(proposal.base)} incomingLabel="采用 AI 建议" />}
      <div className="cv-proposal-actions">
        <button className="btn" disabled={busy} onClick={onDiscard}>放弃剩余建议</button>
        <button className="btn primary" disabled={busy || !selected.size || conflicts.some(c => !choices[c.path])} onClick={onAccept}><Check size={15} />采纳到画布（{selected.size}）</button>
      </div>
    </div>
  )
}
