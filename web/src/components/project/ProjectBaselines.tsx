import { useState } from 'react'
import { BookmarkPlus, Replace } from 'lucide-react'
import type { ProjectBaseline, VersionDetail } from '../../types'
import { ResourceLink } from '../shared/Resource'

export function BaselineEditor({ version, items, limit, busy, save }: {
  version: VersionDetail; items: ProjectBaseline[]; limit: number; busy: boolean
  save: (evidenceId: string, target?: ProjectBaseline) => Promise<void>
}) {
  const [source, setSource] = useState('')
  const [target, setTarget] = useState('')
  const revision = version.evidence_revision ?? version.revision
  const records = [...new Map(version.evidence.tasks.flatMap(task => [...(task.experience?.evidence ?? []), ...(task.playtests ?? [])])
    .filter(item => item.ok && item.revision === revision && item.scenario && !item.scenario.visual_setup && !item.capture_environment?.visual_setup &&
      item.input_actions?.some(action => item.device === 'mobile' ? action === 'touch' : ['click', 'key'].includes(action)) &&
      item.checks.length && item.checks.every(check => check.passed) && item.scenario.steps.some(step => step.expect))
    .map(item => [item.id, item])).values()]
  if (!records.length) return null
  const record = records.find(item => item.id === source)
  const replacement = items.find(item => `${item.id}:${item.revision}` === target)
  const pinned = items.some(item => item.evidence_id === source)
  return <details className="baseline-editor"><summary>从此版本保留或替换回归基线</summary>
    <form className="workspace-form" onSubmit={event => { event.preventDefault(); if (record && (!target || replacement)) void save(record.id, replacement) }}>
      <label>已通过的试玩<select value={source} onChange={event => setSource(event.target.value)}>
        <option value="">选择试玩记录</option>{records.map(item => <option key={item.id} value={item.id}>{item.name} · {item.device === 'mobile' ? '手机' : '桌面'} · {item.checks.length} 项断言</option>)}
      </select></label>
      {record && <ol>{record.scenario?.steps.map((step, index) => <li key={index}>{step.label}{step.expect && <small>
        {' · '}{step.expect.path} {step.expect.operator} {JSON.stringify(step.expect.value)}
        {step.expect.tolerance != null && <> ± {step.expect.tolerance}</>}
        {step.expect.win_guard && <> · 同步确认获胜{Object.entries(step.expect.win_guard).map(([path, value]) =>
          <span key={path}> · {path} equals {JSON.stringify(value)}</span>)}</>}
      </small>}</li>)}</ol>}
      <label>保存方式<select value={target} onChange={event => setTarget(event.target.value)}><option value="">保留为新基线</option>
        {items.map(item => <option key={item.id} value={`${item.id}:${item.revision}`}>替换：{item.scenario.name} · {item.scenario.device === 'mobile' ? '手机' : '桌面'} · 修订 {item.revision}</option>)}
      </select></label>
      <button type="submit" disabled={busy || !record || pinned || (target ? !replacement : items.length >= limit)}>
        {target ? <Replace size={14}/> : <BookmarkPlus size={14}/>}{pinned ? '此记录已保留' : target ? '确认替换基线' : '保留为项目基线'}
      </button>
    </form>
  </details>
}

export function BaselineResults({ version }: { version: VersionDetail }) {
  if (!version.evidence.project_baselines?.length) return null
  return <section aria-label="本版本基线重放"><h4>本版本基线重放</h4>
    {version.evidence.project_baselines.map(item => {
      const result = version.evidence.baseline_results?.[item.id]
      const current = result?.revision === (version.evidence_revision ?? version.revision) && result.baseline_revision === item.revision && result.run_id === version.run_id
      return <div key={item.id} className="version-change"><b>{item.scenario.name}</b> · {item.scenario.device === 'mobile' ? '手机' : '桌面'} · 修订 {item.revision}
        <p>{current ? `${({ passed: '通过', failed: '失败', unverified: '未验证' })[result.status]}：${result.detail}` : '未验证：没有对应本版本的重放结果。'}</p>
        {current && result.report_url && <ResourceLink href={result.report_url} target="_blank" rel="noreferrer">查看本次重放报告</ResourceLink>}
      </div>
    })}
  </section>
}
