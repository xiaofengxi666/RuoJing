import { useEffect, useState } from 'react'
import type { MotionPeak, MotionReport, MotionReviewer } from '../../motion-review'

function describe(peak: MotionPeak) {
  return peak.signals.map(signal => {
    if (signal.kind === 'torso') return `进入躯干估算区 · ${signal.bone}（${signal.inside}/${signal.tested} 个采样点）`
    const { kind, bone, vertex, mesh, count } = signal
    if (vertex !== undefined) return `局部拉伸 · ${mesh} 顶点 #${vertex} 附近 ${count} 条边超过 2.5× · ${bone}`
    const metric = kind === 'stretch' ? `拉伸 P99 ${peak.p99.toFixed(2)}×，${peak.stretched.toLocaleString()} 条边超过 1.5×`
      : kind === 'compression' ? `压缩 P01 ${peak.p01.toFixed(2)}×` : `低于静止底面 ${peak.below_floor_pct?.toFixed(1)}% 身高`
    return `${metric} · ${bone}`
  }).join('；')
}

export default function MotionCheck({ review, index, seek }: { review: MotionReviewer; index: number; seek: (seconds: number) => void }) {
  const [open, setOpen] = useState(false), [progress, setProgress] = useState(0)
  const [result, setResult] = useState<MotionReport | null>(null)
  useEffect(() => {
    if (!open || result) return
    const controller = new AbortController()
    review(index, controller.signal, setProgress).then(report => {
      if (!controller.signal.aborted) setResult(report)
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ available: false, reason: '无法采样，请检查模型的骨架与动画轨道' })
    })
    return () => controller.abort()
  }, [open, result, review, index])

  return <>
    <button type="button" className="model-check-toggle" aria-expanded={open} onClick={() => { setProgress(0); setOpen(!open) }}>
      {!open ? (result ? '查看体检' : '动作体检') : result ? '收起体检' : `取消 ${progress}%`}
    </button>
    {open && result && <section className="model-motion-check" aria-label="动作体检结果" aria-live="polite">
      {!result.available ? <span>未完成体检：{result.reason}</span> : <>
        <strong>{result.samples} 个时点 · {result.edges.toLocaleString()} 条蒙皮边 · {result.torso_checked ? '已估算手臂穿插' : '未估算手臂穿插'}</strong>
        {result.peaks.length === 0 ? <span>本次采样没有触发复看提示。</span> : <>
          <span>点击时间暂停复看，可打开骨架检查绑定。</span>
          {result.peaks.map(peak => <button type="button" key={peak.column} onClick={() => { seek(peak.time_seconds); setOpen(false) }}>
            <strong>{peak.time_seconds.toFixed(3)} s</strong><span>{describe(peak)}</span>
          </button>)}
        </>}
        <small>相对静止姿势测量，骨名仅供定位。穿模、错绑和刻意夸张需目视确认。</small>
      </>}
    </section>}
  </>
}
