import { useEffect, useRef, useState } from 'react'
import { ScanLine } from 'lucide-react'
import { api, errMsg } from '../../api'
import { loadFrame, previewCommand } from '../../preview-command'
import { measureError, motionSteps, type MeasureConfig, type MeasuredPair, type Measurement } from '../../motion-measure'
import { refineMotion } from '../../motion-refinement'
import type { Ink, Target } from '../../trajectory'
import type { GameTuningParameter } from '../../types'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'

const keys = { Space: '空格', Enter: '回车', ArrowRight: '向右', ArrowUp: '向上', ArrowLeft: '向左', ArrowDown: '向下',
  KeyW: 'W', KeyA: 'A', KeyD: 'D', KeyZ: 'Z', KeyX: 'X', KeyJ: 'J' }
const keyOptions = Object.entries(keys).map(([key, name]) => <option key={key} value={key}>{name}</option>)

export default function MotionMeasure({ pid, revision, target, parameters, values, disabled, onBusy, measured, onChange, demoUrl }: {
  pid: string; revision: string; demoUrl?: string; target: Target; values: Record<string, number>; measured?: MeasuredPair
  parameters: GameTuningParameter[]
  onChange: (pair?: MeasuredPair) => void
} & Pick<StudioProps, 'disabled' | 'onBusy'>) {
  const [options, setOptions] = useStudioDraft<MeasureConfig>((demoUrl ? 'demo-' : 'project-') + target.mode, () => ({
    axes: demoUrl && target.mode === 'follow' ? ['camera.x', 'camera.y'] : ['player.x', 'player.y'],
    opening: '', key: demoUrl && target.mode === 'follow' ? 'Enter' : 'Space', hold: 180, yUp: false,
  }))
  const [pending, setPending] = useState('')
  const refinement = measured?.refinement
  const best = refinement?.best
  const [error, setError] = useState('')
  const stage = useRef<HTMLDivElement>(null)
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])

  function change(next: Partial<MeasureConfig>) {
    setOptions({ ...options, ...next }); setError(''); onChange()
  }
  async function measure(refine = false) {
    if (disabled || pending || !stage.current) return
    const frames = Array.from(stage.current.querySelectorAll('iframe'))
    const controller = new AbortController(), { signal } = controller
    request.current = controller
    setPending(refine ? '正在准备微调…' : '正在测量…')
    onBusy(true); setError('')
    if (!refine) onChange()
    try {
      const snapshot = demoUrl ? { snapshot: true, revision, url: demoUrl } : await api.preview(pid, true)
      if (!snapshot.snapshot || snapshot.revision !== revision) throw Error('工程已变化，请刷新后重测。')
      const url = new URL(snapshot.url)
      url.searchParams.set('__ruojing_coplay', '123')
      url.searchParams.set('__ruojing_timeline', '1')
      const { start, events } = motionSteps(options)
      async function sample(frame: HTMLIFrameElement, tuning: Record<string, number>) {
        const context = crypto.randomUUID()
        await loadFrame(frame, url.href, signal)
        await previewCommand(frame, { context, action: 'seek', at: 0, events }, signal)
        const raw = await previewCommand<{ points: Ink[] }>(frame, { action: 'measure', context, axes: options.axes,
          start, length: Math.round(target.seconds * 1000), values: tuning }, signal, 20000)
        return measureError(target, raw.points, options.yUp)
      }
      if (refine && measured) {
        let count = 0
        const result = await refineMotion(parameters, values, measured.original, measured.candidate, async choices => {
          const results: Measurement[] = []
          // Reuse no more than the original three isolated preview slots.
          for (let i = 0; i < choices.length; i += frames.length) {
            signal.throwIfAborted()
            const batch = choices.slice(i, i + frames.length)
            setPending('实测微调 · 已运行 ' + count + ' 份副本')
            results.push(...await Promise.all(batch.map((v, j) => sample(frames[j], v))))
            count += batch.length
          }
          return results
        })
        if (!signal.aborted) onChange({ ...measured, refinement: result })
        return
      }
      const paths = await Promise.all(frames.map((frame, i) => sample(frame, i === 1 ? values : {})))
      if (JSON.stringify(paths[0].path) !== JSON.stringify(paths[2].path)) throw Error('原参数两次实测的轨迹不同，无法稳定比较。')
      if (!paths.some(item => item.path.some(p => p.x !== item.path[0].x || p.y !== item.path[0].y)))
        throw Error('两版未测到位移，请检查开局输入或坐标字段。')
      if (!signal.aborted) onChange({ original: paths[0], candidate: paths[1] })
    } catch (reason) { if (!signal.aborted) setError(errMsg(reason)) }
    finally {
      controller.abort()
      for (const frame of frames) frame.removeAttribute('src')
      setPending(''); onBusy(false)
    }
  }

  return <details className="motion-measure">
    <summary>在游戏副本中实测轨迹</summary>
    <fieldset disabled={disabled || !!pending}>
      <small>游戏需支持实时调参与 __ruojingInspect。用同一按键和种子 123 运行三份副本，按 60 Hz 读取坐标。按起点对齐位移。</small>
      <div className="studio-fields">
        {options.axes.map((path, i) => <label key={i}>{i ? '纵坐标字段' : '横坐标字段'}
          <input value={path} maxLength={120} onChange={e => change({ axes: i ? [options.axes[0], e.target.value] : [e.target.value, options.axes[1]] })}/>
        </label>)}
      </div>
      <div className="studio-fields">
        <label>提前 0.5 秒开局<select value={options.opening} onChange={e => change({ opening: e.target.value })}><option value="">无需</option>{keyOptions}</select></label>
        <label>动作<select value={options.key} onChange={e => change({ key: e.target.value })}><option value="">自然运动</option>{keyOptions}</select></label>
        <label>按住 (ms)<input type="number" min="60" max="5000" value={options.hold} onChange={e => change({ hold: +e.target.value })}/></label>
      </div>
      <label className="studio-check"><input type="checkbox" checked={options.yUp} onChange={e => change({ yUp: e.target.checked })}/>纵坐标向上增大</label>
      <button className="secondary measure-motion" disabled={options.axes.some(k => !k.trim()) || options.axes[0] === options.axes[1]
        || !Number.isInteger(options.hold) || options.hold < 60 || options.hold > 5000} onClick={() => void measure()}>
        <ScanLine size={14}/> {pending || '测量原版与候选'}</button>
    </fieldset>
    {pending && <button type="button" className="text-button" onClick={() => request.current?.abort()}>停止测量</button>}
    {error && <p role="alert">{error}</p>}
    {measured && <p role="status">原版复跑一致。实测均方根误差 {measured.original.error.toFixed(1)} → {measured.candidate.error.toFixed(1)} px，
      候选终点偏差 {measured.candidate.landingError.toFixed(1)} px。{measured.candidate.error >= measured.original.error && '实测未改善，请核对参数与输入。'}</p>}
    {measured && !refinement && !pending && <div className="motion-refine">
      <small>用游戏实际反馈试探拟合值附近的刻度，最多试 18 组。仅推荐能复现、轨迹误差更小且终点偏差不增加的结果。</small>
      <button type="button" className="secondary small refine-motion" disabled={disabled} onClick={() => void measure(true)}>用实测微调</button>
    </div>}
    {measured && refinement && <div className="motion-refine">
      <strong>实测微调 · 试过 {refinement.tested} 组</strong>
      {best ? <>
        <span>已复验。轨迹误差 {measured.candidate.error.toFixed(2)} → {best.result.error.toFixed(2)} px，终点偏差 {measured.candidate.landingError.toFixed(2)} → {best.result.landingError.toFixed(2)} px。</span>
        {parameters.filter(p => Object.hasOwn(values, p.id) && values[p.id] !== best.values[p.id]).map(p =>
          <span key={p.id}>{p.name}　{values[p.id]} → {best.values[p.id]} {p.unit}</span>)}
        <button type="button" className="secondary small select-refinement" disabled={disabled} aria-pressed={!!refinement.selected}
          onClick={() => onChange({ ...measured, refinement: { ...refinement, selected: !refinement.selected } })}>
          {refinement.selected ? '已选微调值 · 切回拟合值' : '改用微调值'}</button>
      </> : <small>附近未找到更好的参数组合，仍使用模型拟合值。</small>}
    </div>}
    <div ref={stage} className="motion-copies" inert aria-hidden="true">
      {[0, 1, 2].map(i => <iframe key={i} title={'轨迹测量副本 ' + (i + 1)} width="800" height="640" sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/>)}
    </div>
  </details>
}
