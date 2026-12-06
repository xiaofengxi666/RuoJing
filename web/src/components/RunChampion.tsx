import type { Run } from '../types'
import { checkpointStatus } from '../run-champion'

export default function RunChampion({ run }: { run: Run }) {
  const champion = run.champion
  if (!champion?.checkpoints?.length) return null
  const restores = champion.restores ?? []
  const vetoes = champion.stop_vetoes ?? []
  const bestLabel = champion.best_id
    ? `${champion.best_id}（第 ${champion.best_round ?? 0} 轮）`
    : '暂无'
  return (
    <details className="run-block run-champion" open={!!champion.stopped_reason || restores.length > 0}>
      <summary>
        最佳检查点 · {bestLabel} · 共 {champion.checkpoints.length} 个检查点
        {restores.length > 0 && ` · 回退 ${restores.length} 次`}
        {champion.stopped_reason && ' · 饱和早停'}
      </summary>
      {champion.stopped_reason && <p className="muted">早停说明：{champion.stopped_reason}</p>}
      {restores.length > 0 && (
        <ul aria-label="最佳检查点回退记录">
          {restores.map((item, index) => (
            <li key={`${item.from_checkpoint}-${index}`}>
              回退 {item.from_checkpoint} → {item.to_checkpoint}（版本 {item.revision.slice(0, 8)}）：{item.reason}
            </li>
          ))}
        </ul>
      )}
      {vetoes.length > 0 && (
        <p className="muted small">
          早停否决：{vetoes.map(v => `${v.checkpoint_id}（${v.reason}）`).join('；')}
        </p>
      )}
      <div className="phase-table-scroll">
        <table>
          <thead>
            <tr>
              <th>检查点</th>
              <th>轮次</th>
              <th>版本</th>
              <th>校验</th>
              <th>阻断 / 主要</th>
              <th>判定</th>
            </tr>
          </thead>
          <tbody>
            {champion.checkpoints.map(cp => (
              <tr key={cp.id}>
                <td>{cp.id}{cp.id === champion.best_id && ' ★'}</td>
                <td>第 {cp.round} 轮</td>
                <td><code>{cp.revision.slice(0, 8)}</code></td>
                <td>{cp.metrics.engine_ok ? '通过' : '失败'}{!cp.metrics.baselines_ok && ' · 基线失败'}</td>
                <td>{cp.metrics.blocker_count} / {cp.metrics.major_count}</td>
                <td>{checkpointStatus(cp)}{cp.reasons?.length ? `（${cp.reasons.join('；')}）` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}
