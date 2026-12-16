import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, ListChecks, LoaderCircle, PenLine, RefreshCw } from 'lucide-react'
import { api, ApiError, errMsg } from '../../api'
import { checkStudioFrame, studioDraft, topics, type StudioChecks } from '../../co-play-check'
import { experimentFrame } from '../../preview-command'
import Modal from '../shared/Modal'

type Props = {
  pid: string; revision: string; disabled: boolean; onClose: () => void; onAskFix: (text: string) => void
  onParallel: () => void; onRecord?: () => void
}
const labels = { observed: '已观测', declared: '已声明', missing: '未发现', uncertain: '待核对' }
const stale = '工程已更新或正在制作。请关闭检查，刷新概览后重试。'

export default function CoPlayCheckDialog({ pid, revision, disabled, onClose, onAskFix, onParallel, onRecord }: Props) {
  const [attempt, setAttempt] = useState(0)
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioChecks>()
  const frame = useRef<HTMLIFrameElement>(null)
  const draft = result && studioDraft(result, revision)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const game = frame.current!
    async function run() {
      setResult(undefined); setError(''); setProgress('正在核对工程版本…')
      const [snapshot, tuning] = await Promise.all([api.preview(pid, true, signal), api.gameTuning(pid, signal).catch(reason => {
        // A malformed parameter table must not hide the other four diagnostics.
        if (reason instanceof ApiError && reason.status === 409) return null
        throw reason
      })])
      signal.throwIfAborted()
      if (!snapshot.snapshot || snapshot.revision !== revision || tuning && tuning.current_revision !== revision) throw Error(stale)
      const checks = await checkStudioFrame(game, snapshot.url, tuning?.parameters.length ?? 0, signal, setProgress)
      signal.throwIfAborted()
      if ((await api.gameMind(pid, signal)).revision !== revision) throw Error(stale)
      if (!signal.aborted) setResult(checks)
    }
    if (!disabled) void run().catch(reason => {
      if (!signal.aborted) setError(errMsg(reason))
    }).finally(() => {
      if (!signal.aborted) { game.removeAttribute('src'); setProgress('') }
    })
    return () => { controller.abort(); game.removeAttribute('src') }
  }, [pid, revision, disabled, attempt])

  return <Modal portal className="co-play-check" title={<><ListChecks size={19}/> 共创接入检查</>} onClose={onClose}
    footer={!disabled && !progress && <>
      <button type="button" className="text-button" onClick={() => setAttempt(value => value + 1)}>
        <RefreshCw size={14}/>重新检查</button>
      {result && onRecord && result.rules.status === 'declared' &&
        <button type="button" className="secondary" onClick={onRecord}>录制推演<ArrowUpRight size={15}/></button>}
      {result?.tuning.status === 'declared' &&
        <button type="button" className={draft ? 'secondary' : 'primary'} onClick={onParallel}>平行试玩<ArrowUpRight size={15}/></button>}
      {draft && <button type="button" className="primary" onClick={() => onAskFix(draft)}><PenLine size={15}/>生成接入草稿</button>}
    </>}>
    <div className="co-play-check-frame" aria-hidden="true" inert>
      <iframe ref={frame} title="共创检查副本" tabIndex={-1} sandbox="allow-scripts allow-same-origin" {...experimentFrame}/>
    </div>
    <p>工程 {revision.slice(0, 10)} · 在本机副本检查启动状态。不会发送操作或修改工程。</p>
    {disabled || error ? <p role="alert">{disabled ? stale : error}</p>
      : progress ? <p role="status"><LoaderCircle className="spin" size={15}/> {progress}</p>
      : result && <>
        <dl>{(Object.keys(topics) as (keyof StudioChecks)[]).map(key => {
          const { status, detail } = result[key]
          return <div key={key} data-topic={key} data-status={status}>
            <dt>{topics[key]}<span>{labels[status]}</span></dt><dd>{detail}</dd>
          </div>
        })}</dl>
        <p role="status">检查完成。完整路线和调参效果仍需试玩验证。{draft && '草稿会在「创作」中打开，由你确认发送。'}</p>
      </>}
  </Modal>
}
