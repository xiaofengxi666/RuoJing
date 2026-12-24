import { useState } from 'react'
import type { WorldModel } from '../../types'
import { worldActionSummary, worldContext, worldOutcomes, worldSources } from '../../world-model'
import { ResourceLink } from '../shared/Resource'

type Route = WorldModel['routes'][number]
const coordinate = (value: number) => Number(value.toFixed(2))

export function WorldAttempts({ stats, routes }: {
  stats: WorldModel['action_stats'][string]
  routes: Map<string, Route>
}) {
  const deltas = Object.entries(stats.numeric_deltas ?? {})
  const outcomes = Object.entries(worldOutcomes).flatMap(([key, label]) => {
    const count = stats.outcome_counts?.[key] ?? 0
    return count && stats.attempt_count ? [{ key, label, count, share: count / stats.attempt_count }] : []
  })
  return <section className="world-attempts" aria-label="操作统计">
    <h4>操作结果 · 尝试 {stats.attempt_count} 次</h4>
    <div className="world-distribution" role="img" aria-label={worldActionSummary(stats)}>
      {outcomes.map(({ key, count }) => <i key={key} data-outcome={key} style={{ flexGrow: count }}/>)}
    </div>
    <ul>{outcomes.map(({ key, label, count, share }) => <li key={key} data-outcome={key}>
      {label} <b>{count} 次</b> · {coordinate(share * 100)}%
    </li>)}</ul>
    <small>仅统计已收录报告中的操作。未见变化不能判为未命中。</small>
    <details>
      <summary>按结果查看代表步骤</summary>
      {stats.samples?.map(sample => {
        const route = routes.get(sample.route)!
        const context = worldContext(sample)
        return <div key={sample.outcome_type}>
          <b>{worldOutcomes[sample.outcome_type]}</b> · {worldSources[route.source]} ·{' '}
          <ResourceLink href={route.report_url} target="_blank">{route.name} · 第 {sample.step} 步</ResourceLink>
          <small>输入 {sample.duration_ms}ms{context && ` · 操作前 ${context}`}</small>
        </div>
      })}
    </details>
    {!!deltas.length && <details>
      <summary>数值变化分布 · {deltas.length} 个字段</summary>
      <small>只计入前后可比较的数值，0 表示该字段未变。</small>
      {deltas.map(([path, counts]) => <div key={path}><b>{path}</b>　{Object.entries(counts)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([delta, count]) => `${Number(delta) > 0 ? '+' : ''}${delta}（${count} 次）`).join(' · ')}</div>)}
    </details>}
  </section>
}

export function WorldObservations({ routes }: { routes: Route[] }) {
  const [expanded, setExpanded] = useState(false)
  const entries = routes.filter(route => route.observations?.length)
  if (!entries.length) return null
  const clipped = entries.some(route => route.observations?.some(item => item.truncated))
  return <details className="world-observations" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>{clipped ? '查看裁剪路径和集合摘要' : '查看观测详情'} · {entries.length} 份报告</summary>
    {expanded && entries.map(route => <section key={route.id}>
      <ResourceLink href={route.report_url} target="_blank">{worldSources[route.source]} · {route.name}</ResourceLink>
      {route.observations?.map(item => <div key={item.step}>
        <b>{item.step ? `第 ${item.step} 步` : '初始状态'}</b>
        {item.error && <span> · {item.error}</span>}
        {item.truncated && <span className="world-clipped"> · 已裁剪 {item.dropped_paths.join('、')}</span>}
        {Object.entries(item.collections).map(([path, group]) => <small key={path}>
          {path} 共 {group.count} 个{Object.entries(group.states).map(([name, count]) => ` · ${name} ${count} 个`)}
          {group.nearest.map(target => <span key={target.index} title={`距离 ${target.distance}，Δx ${target.dx}，Δy ${target.dy}`}>
            {' · '}[{target.index}] 距离 {coordinate(target.distance)}（Δx {coordinate(target.dx)}，Δy {coordinate(target.dy)}）
          </span>)}
        </small>)}
      </div>)}
    </section>)}
  </details>
}
