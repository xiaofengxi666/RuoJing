import { useState, type ReactNode } from 'react'
import type { ProjectMemory, Run } from '../../types'
import { roleName, useMeta } from '../../meta'
import { ResourceLink } from '../shared/Resource'

export function DecisionDetails({ memory, projectId, summary, children }: {
  memory: ProjectMemory; projectId: string; summary: string; children?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const { roles } = useMeta()
  const links = memory.decision_links ?? []
  const source = memory.source === 'user' && memory.run_id === 'manual'
    ? '手动记录' : [memory.run_id, memory.task_id].filter(Boolean).join(' / ')
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{summary}</summary>
    {open && <div className="decision-evidence">
      <small>{memory.id} · 记忆修订 {memory.revision ?? 1}{memory.stale && ' · 来源版本已撤回，待核对'}</small>
      {!links.some(link => link.relation === 'source' && !link.merged_from) && <p>来源　{source}</p>}
      {links.map((link, index) => <div className="decision-reference" key={index}>
        <p><strong>{link.relation === 'source' ? '决定来源' : '记录采用的任务'}</strong>　{link.role && roleName(roles, link.role) + ' · '}{link.title}</p>
        {link.decision_text && link.decision_text !== memory.text && <p>当时约定　{link.decision_text}</p>}
        {(link.relation === 'adopted' || link.reason !== memory.text) && <p>{link.reason}</p>}
        <small>{link.run_id}{link.task_id && ' / ' + link.task_id} · 引用修订 {link.decision_revision}{link.version_id && ' · ' + link.version_id}</small>
        {link.merged_from && <p><small>归并自 <code>{link.merged_from}</code></small></p>}
        {link.files.map(file => <p key={file.path}><code>{file.path}</code> · 文件版本 <code title={file.revision}>{file.revision.slice(0, 12)}</code></p>)}
        {link.criteria.map(row => <div key={row.id}>
          <p>验收项　{row.description} <code>{row.id}</code></p>
          {row.scenarios.map(scene => {
            const report = `/files/${projectId}/runtime/playtests/${scene.id}/report.json`
            return <p key={scene.id}>复测参考　{scene.name}（{scene.device === 'mobile' ? '手机' : '桌面'}）
              <small> · {scene.id}</small>{/^pt_[0-9a-f]{32}$/.test(scene.id) && scene.report_url === report &&
                <> · <ResourceLink href={report + '?download=true'} target="_blank">下载试玩报告</ResourceLink></>}
            </p>
          })}
        </div>)}
      </div>)}
      {(memory.link_count ?? 0) > links.length && <small>本轮节选 {links.length} 条，共 {memory.link_count} 条。完整记录见项目记忆。</small>}
    </div>}
    {open && children}
  </details>
}

export default function DecisionTrace({ run }: { run: Run }) {
  const { roles } = useMeta()
  const proposal = run.status === 'awaiting_approval' ? run.plan_proposal : null
  const tasks = proposal?.tasks ?? run.tasks.filter(task => !task.superseded)
  const memories = (run.context?.project_memories ?? []).filter(memory => memory.kind === 'decision'
    && (memory.matches_request || tasks.some(task => task.decision_ids?.includes(memory.id))))
  if (!memories.length) return null
  return <section className="run-block decision-trace" aria-label="本轮涉及的历史决定">
    <strong>本轮涉及的历史决定</strong>
    {memories.map(memory => <DecisionDetails key={memory.id} memory={memory} projectId={run.project_id} summary={memory.text}>
      {tasks.filter(task => task.decision_ids?.includes(memory.id)).map(task =>
        <div className="decision-reference" key={task.id}><p><strong>{proposal ? '待确认计划' : '本轮计划'}</strong>　{roleName(roles, task.role)} · {task.title}</p>
          <p>{task.instructions}</p></div>)}
    </DecisionDetails>)}
  </section>
}
