import { useEffect, useRef, useState } from 'react'
import { Film, LoaderCircle } from 'lucide-react'
import { errMsg } from '../../api'
import { getTrailerRoutes, recordTrailer, type TrailerRoutes } from '../../publishing'

export default function PromoTrailer({ pid, revision, disabled }: { pid: string; revision: string; disabled: boolean }) {
  const [info, setInfo] = useState<TrailerRoutes | null>(null)
  const [route, setRoute] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [attempt, setAttempt] = useState(0)
  const capture = useRef<AbortController | null>(null)

  useEffect(() => {
    let current = true
    setInfo(null)
    setError('')
    void getTrailerRoutes(pid).then(result => {
      if (!current) return
      setInfo(result)
      setRoute((result.routes.find(item => item.device === 'desktop') ?? result.routes[0])?.id ?? '')
    }).catch(error => { if (current) setError(errMsg(error)) })
    return () => {
      current = false
      capture.current?.abort()
    }
  }, [pid, revision, attempt])

  async function download() {
    if (capture.current || !info || info.revision !== revision || !route) return
    const controller = new AbortController()
    capture.current = controller
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const blob = await recordTrailer(pid, revision, route, controller.signal)
      if (controller.signal.aborted) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${pid}-${revision.slice(0, 12)}-trailer.mp4`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
      setNotice('预告片已下载。')
    } catch (error) {
      if (controller.signal.aborted) setNotice('录制已取消。')
      else setError(errMsg(error))
    } finally {
      capture.current = null
      setBusy(false)
    }
  }

  const stale = info && info.revision !== revision
  return <div className="promo-poster">
    {info && stale && <p role="alert">工程版本已改变，请关闭后重新打开发布页。</p>}
    {info && !stale && <>
      {info.routes.length === 0 ? <p>当前版本需要一条已通过验收的短试玩路线，包含真实操作和玩法断言。</p> :
        <label className="form-stack">试玩路线
          <select value={route} disabled={busy || disabled} onChange={event => setRoute(event.target.value)}>
            {info.routes.map(item => <option key={item.id} value={item.id}>
              {item.name} · {item.device === 'desktop' ? '桌面' : '手机'}
            </option>)}
          </select>
        </label>}
      {!!info.missing_tools.length && <p>请在「设置 → 引擎与工具」配置 {info.missing_tools.join('、')}。</p>}
      <div className="promo-actions">
        <button className="secondary" type="button" disabled={busy || disabled || !route || !!info.missing_tools.length}
          onClick={() => void download()}>
          {busy ? <LoaderCircle className="spin" size={15}/> : <Film size={15}/>}
          {busy ? '正在录制和核验…' : '录制并下载 MP4'}
        </button>
        {busy && <button className="text-button" type="button" onClick={() => capture.current?.abort()}>取消录制</button>}
      </div>
    </>}
    {!info && !error && <p role="status">正在读取可录制路线…</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p className="job-error" role="alert">{error}</p>}
    {!busy && (error || !!info?.missing_tools.length) &&
      <button className="text-button" type="button" onClick={() => setAttempt(value => value + 1)}>重新检查</button>}
  </div>
}
