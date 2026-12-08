import type { HandoffReview, Task } from '../../types'
import { fmtTime } from '../../api'
import { roleName, useMeta } from '../../meta'

const outcome = {
  advice: '发现交接冲突', no_finding: '所查片段未发现冲突', unverified: '未取得可核对的结论',
  stale: '检查期间文件已修改或删除', budget_skipped: '剩余预算不足，已跳过',
}

export default function HandoffReviews({ reviews, tasks }: { reviews?: HandoffReview[]; tasks: Task[] }) {
  const { roles } = useMeta()
  if (!reviews?.length) return null
  const titles = new Map(tasks.map(task => [task.id, task.title]))
  const title = (id: string) => titles.get(id) ?? id
  return <section className="run-block handoff-reviews" aria-label="制作人交接复核">
    <strong>制作人交接复核</strong>
    {reviews.map(review => <article key={review.id}>
      <p className="muted small">{title(review.task_id)} · {outcome[review.status]}
        {' · '}<time dateTime={review.finished_at ?? review.started_at}>{fmtTime(review.finished_at ?? review.started_at)}</time>
        {review.tokens != null ? ` · ${review.tokens.toLocaleString()} Tokens` : review.tokens === null ? ' · 用量未知' : ''}
      </p>
      {review.findings.map((finding, index) => <div className="handoff-finding" key={index}>
        <p><strong>{finding.detail}</strong></p>
        <p>影响任务　{finding.affected_task_ids.map(title).join('、')}</p>
        <p>制作人建议　{finding.recommendation}</p>
        <details><summary>查看两份交接原文</summary>
          {finding.evidence.map(ref => <blockquote key={ref.task_id}>
            <p>{ref.quote}</p>
            <small>{roleName(roles, ref.role)} · {title(ref.task_id)} · {ref.path} 第 {ref.line} 行 · 版本 <code title={ref.revision}>{ref.revision.slice(0, 12)}</code></small>
          </blockquote>)}
        </details>
      </div>)}
    </article>)}
  </section>
}
