import { ResourceImage, ResourceLink } from './Resource'
import type { ExperienceReport, PlaytestEvidence } from '../types'
import './experience.css'

export default function ExperienceDetails({ report, attempts }: { report?: ExperienceReport; attempts?: PlaytestEvidence[] }) {
  const evidence = report?.evidence.length ? report.evidence : attempts ?? []
  if (!report && !evidence.length) return null
  return <section className="experience-details" aria-label="实际试玩记录">
    <strong>{report ? report.passed ? '基础体验验收通过' : '体验问题待修复' : '已执行的试玩'}</strong>
    {report && <>
      <p>{report.summary}</p>
      {report.issues.length > 0 && <ul>{report.issues.map((issue, index) => <li key={index}><b>{issue.severity === 'blocker' ? '阻断' : issue.severity === 'major' ? '主要问题' : '建议修复'}</b> · {issue.detail}</li>)}</ul>}
      {report.suggestions.length > 0 && <details><summary>体验建议</summary><ul>{report.suggestions.map((text, index) => <li key={index}>{text}</li>)}</ul></details>}
      {report.unverified.length > 0 && <details open><summary>尚未验证</summary><ul>{report.unverified.map((text, index) => <li key={index}>{text}</li>)}</ul></details>}
    </>}
    {evidence.map(item => <details key={item.id} className="playtest-record">
      <summary>{item.device === 'mobile' ? '手机' : '桌面'} · {item.name} · {item.ok ? '检查完成' : '存在失败项'}</summary>
      <p>{item.checks.filter(check => check.passed).length} / {item.checks.length} 项操作断言通过</p>
      {item.checks.some(check => !check.passed) && <ul>{item.checks.filter(check => !check.passed).map((check, index) => <li key={index}>{check.label}：实际值 {JSON.stringify(check.actual)}</li>)}</ul>}
      {item.errors.length > 0 && <ul>{item.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
      <div className="playtest-shots">{item.screenshots.map(frame => <ResourceLink href={frame.url} key={frame.file} target="_blank" rel="noreferrer"><ResourceImage src={frame.url} alt={frame.label} loading="lazy"/><span>{frame.label}</span></ResourceLink>)}</div>
      {item.visual_review && <><p>{item.visual_review.observations}</p><p className="muted small">{item.visual_review.limitations}</p></>}
      <ResourceLink href={item.report_url + '?download=true'} target="_blank" rel="noreferrer">下载完整操作记录</ResourceLink>
    </details>)}
    <small className="muted">以上是本轮覆盖范围内的试玩证据，趣味性与长期手感仍需真人体验。</small>
  </section>
}
