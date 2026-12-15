import { useEffect, useRef, useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import { loadFrame, previewCommand } from '../../preview-command'
import { checkpoint } from '../../timeline'
import { routeSteps } from '../../lesson-replay'

export type Demonstration = {
  lesson: components['schemas']['Lesson']; number: number; label: string; route: string
  win?: components['schemas']['Solution']; negative?: boolean
}

export default function LessonReplay({ demo, reset }: { demo: Demonstration; reset: () => void }) {
  const [progress, setProgress] = useState(0)
  const [message, setMessage] = useState('正在载入本关副本…')
  const [error, setError] = useState('')
  const frame = useRef<HTMLIFrameElement>(null)
  const { lesson, route, number, label, win, negative } = demo

  useEffect(() => {
    setProgress(0); setMessage('正在载入本关副本…'); setError('')
    const controller = new AbortController()
    const { signal } = controller
    const id = crypto.randomUUID()
    const node = frame.current!
    const { events, checkpoints } = routeSteps(route, lesson.beat_ms ?? 0)
    let timer = 0
    async function run() {
      const url = new URL(lesson.demo_url!)
      url.searchParams.set('__ruojing_coplay', '123')
      url.searchParams.set('__ruojing_timeline', '1')
      await loadFrame(node, url.href, signal)
      await previewCommand(node, { action: 'seek', at: 0, events, context: id }, signal)
      setMessage('从本关起点按步演示')
      for (const [i, at] of checkpoints.entries()) {
        await new Promise(resolve => { timer = window.setTimeout(resolve, 420) })
        signal.throwIfAborted()
        const response = await previewCommand<Parameters<typeof checkpoint>[0]>(node, { action: 'forward', at, context: id }, signal)
        const state = checkpoint(response, at).samples.at(-1)!.fields
        setProgress(i + 1)
        setMessage('第 ' + (i + 1) + ' 步 · ' + ({ won: '通关', lost: '失败' }[String(state.phase)] ?? '游戏中') + ' · ' + state.score + ' 分')
        if (i === checkpoints.length - 1) {
          if (win && (state.phase !== 'won' || state.score !== win.score
              || (lesson.family === 'pulse' ? state.swapped : state.turn) !== win.cost)) throw Error('浏览器与求解器结果不同，请重新检查。')
          if (negative && state.phase === 'won') throw Error('反例实际通关，请重新检查。')
          if (win) setMessage('实测通关 · ' + win.score + ' 分 · 已核对操作成本')
          if (negative) setMessage('改一步后未通关 · 已核对结局')
        }
      }
    }
    void run().catch(reason => { if (!signal.aborted) setError(errMsg(reason)) })
    return () => { clearTimeout(timer); controller.abort() }
  }, [lesson, route, negative, win, demo])

  return <>
    <div className="studio-row">
      <strong>第 {number} 关 · {label} · {progress}/{route.length}</strong>
      <button className="secondary small" onClick={reset}><RotateCcw size={13}/> 返回手动试玩</button>
    </div>
    <div inert><iframe className="mechanic-preview" ref={frame} title="验证路线演示" sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/></div>
    {error ? <p role="alert">{error}</p> : <p role="status" className="replay-reading">{message}</p>}
    <small>仅载入本关，使用与发布版相同的游戏逻辑。每步间隔约 0.42 秒，换轨以虚拟节拍重放。</small>
  </>
}
