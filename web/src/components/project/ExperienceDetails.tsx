import { ResourceImage, ResourceLink } from '../shared/Resource'
import type { ExperienceReport, PlaytestEvidence, SteeringInput, StrategyComparison } from '../../types'
import { previousVisualEvidence, regressionLabel } from '../../visual-review'
import VisualReviewPanel from './VisualReviewPanel'
import './experience.css'

const framingLabels = { safe: '安全区内', edge: '靠近边缘', clipped: '部分越界', outside: '视锥外', unknown: '无法判断' }

function FramingDetails({ screenshots }: Pick<PlaytestEvidence, 'screenshots'>) {
  const frames = screenshots.flatMap(({ file, url, label, framing }) => framing ? [{ file, url, label, ...framing }] : [])
  if (!frames.length) return null
  const targets = frames.flatMap(frame => frame.targets)
  const pending = targets.filter(target => target.status !== 'safe').length
  return <details>
    <summary>镜头取景 · {pending ? `${pending} 项需核对` : '投影均在安全区内'}</summary>
    <p className="muted small">按视口四边各留 5% 检查游戏提供的投影点。实际绘制和遮挡请对照截图，取景不计入操作断言。</p>
    {frames.map(frame => <div key={frame.file}>
      <ResourceLink href={frame.url} target="_blank" rel="noreferrer">{frame.label} · {frame.width} × {frame.height}</ResourceLink>
      <ul>{frame.targets.map(target => <li key={target.id}>
        {target.id}：{framingLabels[target.status]}{target.reason && `（${target.reason}）`}
        {target.bounds_px && <span className="muted"> · 左上 ({target.bounds_px[0]}, {target.bounds_px[1]}) 至右下 ({target.bounds_px[2]}, {target.bounds_px[3]}) px</span>}
      </li>)}</ul>
    </div>)}
  </details>
}

export default function ExperienceDetails({ report, attempts, comparisons = [], earlier = [], runId, feedbackEnabled, decisions }: {
  report?: ExperienceReport; attempts?: PlaytestEvidence[]; earlier?: PlaytestEvidence[]; runId?: string; feedbackEnabled?: boolean
  decisions?: SteeringInput[]
  comparisons?: StrategyComparison[]
}) {
  const evidence = report?.evidence.length ? report.evidence : attempts ?? []
  if (!report && !evidence.length && !comparisons.length) return null
  return <section className="experience-details" aria-label="实际试玩记录">
    <strong>{report ? report.passed ? '基础体验验收通过' : '体验问题待修复' : '已执行的试玩'}</strong>
    {report && <>
      <p>{report.summary}</p>
      {report.issues.length > 0 && <ul>{report.issues.map((issue, index) => <li key={index}><b>{issue.severity === 'blocker' ? '阻断' : issue.severity === 'major' ? '主要问题' : '建议修复'}</b> · {issue.detail}</li>)}</ul>}
      {report.suggestions.length > 0 && <details><summary>体验建议</summary><ul>{report.suggestions.map((text, index) => <li key={index}>{text}</li>)}</ul></details>}
      {report.unverified.length > 0 && <details open><summary>尚未验证</summary><ul>{report.unverified.map((text, index) => <li key={index}>{text}</li>)}</ul></details>}
    </>}
    {comparisons.map(pair => <details key={pair.id} className="playtest-record" open>
      <summary>路线对照 · {pair.name} · {pair.device === 'mobile' ? '手机' : '桌面'}{!pair.comparable && ' · 不可比'}</summary>
      <p className="muted small">版本 {pair.revision.slice(0, 12)} · 种子 {pair.seed} · 目标 {pair.goal.path} = {JSON.stringify(pair.goal.value)} · 教学 {pair.tutorial.path} = {JSON.stringify(pair.tutorial.value)}</p>
      {!pair.comparable && <p>初始里程碑不一致，或路线缺乏完整观测。请分别查看原始记录。</p>}
      <div className="visual-pair">{pair.routes.map(route => <div key={route.policy}>
        <strong>{route.policy === 'first_screen' ? '只按首屏提示' : '已知目标路线'}</strong><p>{route.detail}</p>
        <details><summary>逐步操作与截图</summary>{route.trace.map(step => {
          const frame = route.screenshots.find(item => item.file === step.frame)
          const action = step.action
          return <div key={step.step}>
            <p>{step.step}. {action.label ?? '首屏'} {action.key || action.selector || (action.x != null ? `(${Math.round(action.x)}, ${Math.round(action.y ?? 0)})` : '')}<br/>
              <small>目标：{JSON.stringify(step.goal)} · 教学：{JSON.stringify(step.tutorial)}</small></p>
            {frame && <div className="playtest-shots"><ResourceLink href={frame.url} target="_blank" rel="noreferrer"><ResourceImage src={frame.url} alt={frame.label} loading="lazy"/></ResourceLink></div>}
          </div>
        })}</details>
        <ResourceLink href={route.report_url + '?download=true'} target="_blank" rel="noreferrer">完整操作记录</ResourceLink>
      </div>)}</div>
    </details>)}
    {evidence.map(item => <details key={item.id} className="playtest-record">
      <summary>{item.device === 'mobile' ? '手机' : '桌面'} · {item.name} · {item.ok ? '检查完成' : '存在失败项'}{regressionLabel(report?.regression_receipts, item.id)}</summary>
      {item.scenario?.visual_setup && <p className="muted small">预设视觉场景 · {item.scenario.visual_setup.scene} / {item.scenario.visual_setup.state} · 镜头 {item.scenario.visual_setup.camera} · {item.scenario.visual_setup.time_ms} ms。用于画面对照，真实操作另行验收。</p>}
      <p>{item.checks.filter(check => check.passed).length} / {item.checks.length} 项{item.scenario?.visual_setup ? '预设状态检查' : '操作断言'}通过</p>
      {item.checks.some(check => !check.passed) && <ul>{item.checks.filter(check => !check.passed).map((check, index) => <li key={index}>{check.label}：实际值 {JSON.stringify(check.actual)}</li>)}</ul>}
      {item.errors.length > 0 && <ul>{item.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
      <FramingDetails screenshots={item.screenshots}/>
      <div className="playtest-shots">{item.screenshots.map(frame => <ResourceLink href={frame.url} key={frame.file} target="_blank" rel="noreferrer">
        <ResourceImage src={frame.url} alt={frame.label} loading="lazy"/><span>{frame.label}</span>
        {!!frame.component_names?.length && <span>画面组件 · {frame.component_names.join('、')}</span>}
      </ResourceLink>)}</div>
      <VisualReviewPanel evidence={item} previous={previousVisualEvidence(item, earlier)} runId={runId} feedbackEnabled={feedbackEnabled} decisions={decisions}/>
      <ResourceLink href={item.report_url + '?download=true'} target="_blank" rel="noreferrer">下载完整操作记录</ResourceLink>
    </details>)}
    <small className="muted">以上是本轮覆盖范围内的试玩证据，趣味性与长期手感仍需真人体验。</small>
  </section>
}
