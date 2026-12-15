import { displayValue, isDifferent, orderedPaths, type Fields } from '../../parallel-play'

export function LaneOutcome({ fields }: { fields?: Fields }) {
  const phase = fields?.phase
  if (phase !== 'won' && phase !== 'lost' && phase !== 'playing') return null
  return <span className="parallel-outcome" data-phase={phase} title={`phase = "${phase}"`}>
    {phase === 'won' ? '通关' : phase === 'lost' ? '失败' : '进行中'}
  </span>
}

export default function ParallelReadings({ states, step, independent = false, focus }: {
  states: Fields[]; step: number; independent?: boolean; focus?: string
}) {
  const ordered = orderedPaths(states)
  const paths = focus ? [focus, ...ordered.filter(path => path !== focus)] : ordered
  if (!paths.length) return null
  return <div className="parallel-readings" key={focus} tabIndex={0} role="region" aria-label="状态字段对照">
    <table>
      <thead><tr><th scope="col">{independent ? '各自当前' : step ? `第 ${step} 步` : '初始状态'}</th>
        {states.map((_, i) => <th scope="col" key={i}>{'ABCD'[i]}{i === 0 ? ' · 原版' : i === 3 ? ' · 融合' : ''}</th>)}</tr></thead>
      <tbody>{paths.map(path => <tr key={path} data-changed={!independent && isDifferent(states, path)}>
        <th scope="row">{path}</th>{states.map((state, index) => <td key={index} data-diff={!independent && index > 0
          && displayValue(state, path) !== displayValue(states[0], path)}>{displayValue(state, path)}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}
