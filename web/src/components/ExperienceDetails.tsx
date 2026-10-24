import { ResourceImage, ResourceLink } from './Resource'
import type { ExperienceReport, PlaytestEvidence, SteeringInput } from '../types'
import { previousVisualEvidence } from '../visual-review'
import VisualReviewPanel from './VisualReviewPanel'
import './experience.css'

export default function ExperienceDetails({ report, attempts, earlier = [], runId, feedbackEnabled, decisions }: {
  report?: ExperienceReport; attempts?: PlaytestEvidence[]; earlier?: PlaytestEvidence[]; runId?: string; feedbackEnabled?: boolean
  decisions?: SteeringInput[]
}) {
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
      {item.scenario?.visual_setup && <p className="muted small">预设视觉场景 · {item.scenario.visual_setup.scene} / {item.scenario.visual_setup.state} · 镜头 {item.scenario.visual_setup.camera} · {item.scenario.visual_setup.time_ms} ms。用于画面对照，真实操作另行验收。</p>}
      <p>{item.checks.filter(check => check.passed).length} / {item.checks.length} 项{item.scenario?.visual_setup ? '预设状态检查' : '操作断言'}通过</p>
      {item.checks.some(check => !check.passed) && <ul>{item.checks.filter(check => !check.passed).map((check, index) => <li key={index}>{check.label}：实际值 {JSON.stringify(check.actual)}</li>)}</ul>}
      {item.errors.length > 0 && <ul>{item.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
      <div className="playtest-shots">{item.screenshots.map(frame => <ResourceLink href={frame.url} key={frame.file} target="_blank" rel="noreferrer"><ResourceImage src={frame.url} alt={frame.label} loading="lazy"/><span>{frame.label}</span></ResourceLink>)}</div>
      <VisualReviewPanel evidence={item} previous={previousVisualEvidence(item, earlier)} runId={runId} feedbackEnabled={feedbackEnabled} decisions={decisions}/>
      <ResourceLink href={item.report_url + '?download=true'} target="_blank" rel="noreferrer">下载完整操作记录</ResourceLink>
    </details>)}
    <small className="muted">以上是本轮覆盖范围内的试玩证据，趣味性与长期手感仍需真人体验。</small>
  </section>
}
