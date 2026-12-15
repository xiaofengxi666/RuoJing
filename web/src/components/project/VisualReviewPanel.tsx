import { useRef, useState, type UIEvent } from 'react'
import { api, errMsg } from '../../api'
import type { ArtAspect, PlaytestEvidence, VisualFrame, SteeringInput } from '../../types'
import { artScores, visualIssues, previousVisualFrame, matchingPixelComparison, RECHECK_VERDICT_LABEL, unreferencedAssets, drawingFactsSummary, lpipsSummary, formatRange, temporalFlags, temporalStrip } from '../../visual-review'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { fmtRelative } from '../../ui'

type Props = { evidence: PlaytestEvidence; previous?: PlaytestEvidence; runId?: string; feedbackEnabled?: boolean; decisions?: SteeringInput[] }
const ownerLabels: Record<string, string> = { designer: '策划', ux_designer: '游戏交互设计师', level_designer: '关卡设计师', artist: '美术', modeler: '建模师', web_engineer: '网页工程师', vfx_engineer: '特效工程师', motion_designer: '动作设计师' }

export default function VisualReviewPanel({ evidence, previous, runId, feedbackEnabled, decisions = [] }: Props) {
  const review = evidence.visual_review
  const frames = review?.frames?.length ? review.frames : evidence.screenshots
  const scores = artScores(review)
  const focus = scores.find(item => item.gap)
  const [frameName, setFrameName] = useState(focus?.frame ?? frames[0]?.file ?? '')
  const [referenceIndex, setReferenceIndex] = useState(0)
  const [comparison, setComparison] = useState<'reference' | 'previous'>('reference')
  const [zoom, setZoom] = useState(1)
  const [overlay, setOverlay] = useState(false)
  const [opacity, setOpacity] = useState(50)
  const [showDifference, setShowDifference] = useState(false)
  const [highlight, setHighlight] = useState<string | { art: ArtAspect }>(focus ? { art: focus.key } : '')
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)
  const [reason, setReason] = useState('')
  const [savedDecisions, setSavedDecisions] = useState<SteeringInput[]>([])
  const allDecisions = [...new Map([...savedDecisions, ...decisions].map(item => [item.id, item])).values()].sort((a, b) => a.seq - b.seq)
  const left = useRef<HTMLDivElement>(null), right = useRef<HTMLDivElement>(null)
  const frame = frames.find(item => item.file === frameName) ?? frames[0]
  const reference = review?.references?.[referenceIndex] ?? review?.references?.[0]
  const oldFrame = previousVisualFrame(frame, previous)
  const example = !reference && scores.length ? review?.art_reference?.snapshot : undefined
  const baseline = comparison === 'previous' ? oldFrame : reference ?? example
  const pixelDifference = comparison === 'previous' ? matchingPixelComparison(evidence, frame, previous) : undefined
  const issues = visualIssues(evidence)
  const selected = typeof highlight === 'object' ? scores.find(item => item.key === highlight.art && item.frame === frame?.file) : undefined
  const marked = selected?.region ?? issues.find(item => item.id === highlight && item.frame === frame?.file)?.region
  const canOverlay = !!baseline && baseline !== example && baseline.width === frame?.width && baseline.height === frame?.height && !!frame?.width

  const sync = (event: UIEvent<HTMLDivElement>, target: HTMLDivElement | null) => {
    if (!target) return
    const from = event.currentTarget
    const x = from.scrollLeft / Math.max(1, from.scrollWidth - from.clientWidth)
    const y = from.scrollTop / Math.max(1, from.scrollHeight - from.clientHeight)
    const nextX = x * (target.scrollWidth - target.clientWidth), nextY = y * (target.scrollHeight - target.clientHeight)
    if (Math.abs(target.scrollLeft - nextX) > 1) target.scrollLeft = nextX
    if (Math.abs(target.scrollTop - nextY) > 1) target.scrollTop = nextY
  }
  const sendFeedback = async (action: 'accept_difference' | 'request_change') => {
    const issue = issues.find(item => item.id === highlight)
    if (!runId || !issue || busy) return
    setBusy(true); setFeedback('')
    try {
      const decision = action === 'accept_difference' ? '我接受这处差异' : '这处差异需要修改'
      const explanation = reason.trim() || decision
      const saved = await api.steerRun(runId, `视觉反馈：${decision}。理由：${explanation}。问题 ${issue.id}，证据 ${evidence.id}，截图 ${issue.frame || '见报告'}：${issue.detail}。请按此反馈安排处理；需要修改验收标准时保留修订记录，修改后重新截图验证。`, crypto.randomUUID(),
        { evidence_id: evidence.id, issue_id: issue.id, action, reason: explanation })
      setSavedDecisions(items => [...items, saved]); setReason('')
      setFeedback('已发送补充要求，等待重新安排与复验。')
    } catch (error) { setFeedback(errMsg(error)) }
    finally { setBusy(false) }
  }
  const picture = (item: VisualFrame, current = false) => <div className="visual-image" style={{ width: `${zoom * 100}%` }}>
    <ResourceImage src={item.url} alt={current ? `当前：${item.label || item.file}` : '对照图片'} loading="lazy"/>
    {current && marked && <span className="visual-region" aria-label="问题所在区域" style={{ left: `${marked.x * 100}%`, top: `${marked.y * 100}%`, width: `${marked.width * 100}%`, height: `${marked.height * 100}%` }}/>}
  </div>

  if (!review) return null
  return <section className="visual-review" aria-label="视觉对照与问题" onClick={event => event.stopPropagation()}>
    <p>{review.observations}</p>
    {!!frames.length && <>
      {!!scores.length && <section className="visual-art" aria-label="局内美术评审">
        <strong>局内美术 {scores.reduce((sum, item) => sum + item.score, 0)} / 20</strong>
        {review.art_reference && <span className="muted"> · 对照《{review.art_reference.titles.join('》《')}》</span>}
        <div className="visual-art-scores">
          {scores.map(item => <button type="button" key={item.key} aria-pressed={item === selected}
            onClick={() => { setHighlight({ art: item.key }); setFrameName(item.frame) }}>
            {item.label} <b>{item.score}/4</b>
          </button>)}
        </div>
        <div aria-live="polite">
          {selected ? <p>{selected.reason}</p> : <p className="muted">点选分项查看评分依据和对应画面。</p>}
          {selected?.gap && <><p>{selected.gap.contrast}</p><p><b>建议改法</b>　{selected.gap.fix}</p></>}
        </div>
      </section>}
      <div className="visual-controls">
        <label>当前画面<select value={frame?.file ?? ''} onChange={event => { setFrameName(event.target.value); setHighlight('') }}>
          {frames.map(item => <option key={item.file} value={item.file}>{item.label || item.file}</option>)}
        </select></label>
        {!!previous && <label>对照来源<select value={comparison} onChange={event => setComparison(event.target.value as 'reference' | 'previous')}>
          <option value="reference">{example ? '美术标杆' : '参考图'}</option><option value="previous">上一轮同场景</option>
        </select></label>}
        {comparison === 'reference' && (review.references?.length ?? 0) > 1 && <label>参考目标<select value={referenceIndex} onChange={event => setReferenceIndex(Number(event.target.value))}>
          {review.references?.map((item, index) => <option key={item.criterion_id} value={index}>{item.purpose}</option>)}
        </select></label>}
        <label>同步缩放 {zoom}×<input aria-label="同步缩放" type="range" min="1" max="4" step="0.5" value={zoom} onChange={event => setZoom(Number(event.target.value))}/></label>
        {canOverlay && <label className="visual-check"><input type="checkbox" checked={overlay} onChange={event => setOverlay(event.target.checked)}/>叠加对照</label>}
      </div>
      {comparison === 'reference' && reference && <p className="muted small">{reference.purpose} · 必须匹配：{reference.must_match.join('；')}{reference.allowed_differences.length ? ` · 允许变化：${reference.allowed_differences.join('；')}` : ''}</p>}
      {overlay && canOverlay && baseline ? <>
        <label className="visual-opacity">当前画面透明度 {opacity}%<input type="range" min="0" max="100" value={opacity} onChange={event => setOpacity(Number(event.target.value))}/></label>
        <div className="visual-scroll"><div className="visual-image" style={{ width: `${zoom * 100}%` }}>
          <ResourceImage src={baseline.url} alt="对照底图"/>
          <ResourceImage className="visual-overlay" style={{ opacity: opacity / 100 }} src={frame.url} alt="当前画面叠加"/>
          {marked && <span className="visual-region" aria-label="问题所在区域" style={{ left: `${marked.x * 100}%`, top: `${marked.y * 100}%`, width: `${marked.width * 100}%`, height: `${marked.height * 100}%` }}/>}
        </div></div>
      </> : <div className={'visual-pair' + (baseline ? '' : ' visual-single')}>
        {baseline && <div><strong>{comparison === 'previous' ? '早期对照画面' : example ? '美术标杆' : '参考图'}</strong><div className="visual-scroll" ref={left} onScroll={event => sync(event, right.current)}>{picture(baseline)}</div></div>}
        <div><strong>当前画面</strong><div className="visual-scroll" ref={right} onScroll={event => sync(event, left.current)}>{picture(frame, true)}</div></div>
      </div>}
      {comparison === 'previous' && !oldFrame && <p className="muted small">上一轮没有同标签截图，无法对照此画面。</p>}
      {pixelDifference?.heatmap && <div className="visual-pixel-diff">
        <label className="visual-check"><input type="checkbox" checked={showDifference} onChange={event => setShowDifference(event.target.checked)}/>查看像素变化图</label>
        <p className="muted small">同条件画面中 {((pixelDifference.changed_ratio ?? 0) * 100).toFixed(2)}% 的像素发生变化（通道差值阈值 {pixelDifference.threshold}/255）。红色仅标出变化，不代表问题或改善。</p>
        {pixelDifference.ssim_luma !== undefined && <p className="muted small">亮度 SSIM {pixelDifference.ssim_luma.toFixed(4)}</p>}
        {pixelDifference.lpips && <p className="muted small visual-lpips">{lpipsSummary(pixelDifference.lpips)}</p>}
        {showDifference && <div className="visual-scroll"><div className="visual-image" style={{ width: `${zoom * 100}%` }}><ResourceImage src={pixelDifference.heatmap.url} alt="像素变化区域"/></div></div>}
      </div>}
      <p className="muted small">当前版本 {evidence.revision.slice(0, 12)}{comparison === 'previous' && previous ? ` · 早期记录 ${previous.revision.slice(0, 12)}` : ''}</p>
      {frame && <ResourceLink href={frame.url} target="_blank">打开当前原图</ResourceLink>}
    </>}
    {!!issues.length && <ul className="visual-issues">{issues.map(issue => <li key={issue.id} className={issue.status === 'dismissed' ? 'visual-dismissed' : undefined}>
      <button type="button" className="visual-issue-button" aria-pressed={highlight === issue.id} onClick={() => { setHighlight(issue.id); if (issue.frame && frames.some(item => item.file === issue.frame)) setFrameName(issue.frame) }}>
        <b>{issue.status === 'fixed' ? '已复验修复' : issue.status === 'dismissed' ? '已驳回' : issue.kind === 'suggestion' ? '审美建议' : { blocker: '阻断', major: '主要问题', minor: '轻微问题' }[issue.severity]}</b> · {issue.detail}
      </button>
      <p className="muted small">负责人：{ownerLabels[issue.owner] ?? issue.owner}{issue.start_ms != null && ` · 录制时间 ${formatRange(issue.start_ms, issue.end_ms)}`}</p>
      {issue.expected && <p>预期：{issue.expected}</p>}{issue.fix && <p>建议：{issue.fix}</p>}
      {issue.resolution && <p>复查理由：{issue.resolution.reason}</p>}
      {allDecisions.filter(item => item.visual_decision?.issue_id === issue.id).map(item => <p className="muted small" key={item.id}>
        用户{item.visual_decision?.action === 'accept_difference' ? '接受差异' : '要求修改'} · {item.visual_decision?.reason}
        {' · '}{item.status === 'withdrawn' ? '已撤回' : item.status === 'scheduled' ? '已安排复验' : '待处理'} · <time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString()}>{fmtRelative(item.created_at)}</time>
      </p>)}
    </li>)}</ul>}
    {typeof highlight === 'string' && !!highlight && runId && feedbackEnabled && <div className="visual-feedback">
      <label>决定理由（可选）<input value={reason} maxLength={1000} onChange={event => setReason(event.target.value)} placeholder="说明可接受的变化或希望如何修改"/></label>
      <button type="button" disabled={busy} onClick={() => void sendFeedback('accept_difference')}>接受差异并反馈</button>
      <button type="button" disabled={busy} onClick={() => void sendFeedback('request_change')}>要求修改</button>
      <small>决定会保存并交给专家处理；操作故障和必需验收项仍需复验。</small>
    </div>}
    {feedback && <p role="status">{feedback}</p>}
    {!!review.recheck_verdicts?.length && (
      <section className="visual-recheck" aria-label="历史问题复核五态">
        <span className="section-eyebrow">历史视觉问题复核</span>
        <ul>
          {review.recheck_verdicts.map(item => (
            <li key={item.issue_id}>
              <b>{RECHECK_VERDICT_LABEL[item.verdict] ?? item.verdict}</b> · <code>{item.issue_id}</code>
              {item.attempted === true && ' · 本轮已安排修复'}
              {item.attempted === false && ' · 本轮未安排修复'}
              {item.frame && ` · ${item.frame}`}
              ：{item.reason}
            </li>
          ))}
        </ul>
      </section>
    )}
    {evidence.recording && (() => {
      const recording = evidence.recording
      const raf = review.temporal?.facts.raf ?? {}
      const flags = temporalFlags(evidence)
      const strip = temporalStrip(evidence)
      return (
        <section className="visual-temporal" aria-label="录制时序">
          <span className="section-eyebrow">录制时序（客观事实，非缺陷判决）</span>
          <p className="muted small">
            {recording.frames.length} 帧 · {(recording.duration_ms / 1000).toFixed(1)} s · 上限 {recording.fps} 帧/秒
            {recording.truncated && ' · 已达录制上限'}
            {raf.sample_count ? ` · 帧时间 p95 ${raf.p95_frame_ms?.toFixed(1)} ms，最长 ${raf.max_frame_ms?.toFixed(1)} ms，长帧 ${raf.long_frame_count ?? 0} 次` : ''}
            {review.temporal ? ' · 已做时序评审' : ' · 尚未做时序评审'}
          </p>
          {recording.error && <p className="muted small">录制提示：{recording.error}</p>}
          {!!flags.length && <ul className="visual-temporal-flags">{flags.map(flag => <li key={flag.kind + flag.start_ms}>
            <button type="button" className="visual-temporal-flag" onClick={() => { const target = flag.frames[1] ?? flag.frames[0]; if (frames.some(item => item.file === target)) { setFrameName(target); setHighlight('') } }}>
              {formatRange(flag.start_ms, flag.end_ms)} · {flag.label}
            </button>
          </li>)}</ul>}
          {!!strip.length && <ol className="visual-temporal-strip" aria-label="录制帧">{strip.map(item => {
            const flagged = flags.some(flag => flag.frames.includes(item.file))
            const reviewed = frames.some(frame => frame.file === item.file)
            return <li key={item.file} className={flagged ? 'visual-temporal-flagged' : undefined}>
              <button type="button" disabled={!reviewed} title={reviewed ? '在上方查看此帧' : '此帧未发给视觉模型'} onClick={() => { setFrameName(item.file); setHighlight('') }}>
                <ResourceImage src={item.url} alt={`录制帧 ${item.elapsed_ms} ms`} loading="lazy"/>
                <span>{(item.elapsed_ms / 1000).toFixed(2)} s · {item.label}</span>
              </button>
            </li>
          })}</ol>}
          {recording.facts?.limitation && <p className="muted small">{recording.facts.limitation}</p>}
        </section>
      )
    })()}
    {(() => {
      const unused = unreferencedAssets(review.static_facts)
      const drawing = drawingFactsSummary(review.static_facts)
      if (!unused.length && !drawing) return null
      return (
        <section className="visual-static-facts" aria-label="静态资产与绘制统计">
          <span className="section-eyebrow">工程静态客观计数（非缺陷判决）</span>
          {unused.map(row => (
            <p className="muted small" key={row.kind}>
              磁盘未引用{row.kind}：{row.count}/{row.total}（{row.samples.slice(0, 6).join('、')}{row.count > 6 ? ' 等' : ''}）
            </p>
          ))}
          {drawing && <p className="muted small">{drawing}</p>}
        </section>
      )
    })()}
    {!!review.assessments?.length && <ul>{review.assessments.map(item => <li key={item.criterion_id}>{item.criterion_id} · {{ passed: '通过', failed: '未通过', unverified: '未验证' }[item.status]}：{item.detail}</li>)}</ul>}
    <p className="muted small">{review.limitations}</p>
  </section>
}
