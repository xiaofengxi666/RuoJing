import { useCallback, useEffect, useRef, useState, type AnchorHTMLAttributes, type ImgHTMLAttributes, type MouseEvent } from 'react'
import { resourceUrl } from '../../api'

type Grant = { path: string; url: string; error: string }

/**
 * 换取一次性的资源地址。地址未就绪、过期或换取失败时都会保持可见的加载/错误状态，
 * 并暴露 retry，避免调用方渲染一个没有 href 却看起来能点的链接。
 */
export function useResourceUrl(path: string | null | undefined) {
  const [grant, setGrant] = useState<Grant>({ path: '', url: '', error: '' })
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const retry = useCallback(() => { setBusy(true); setAttempt((n) => n + 1) }, [])

  useEffect(() => {
    if (!path) return
    let alive = true, timer: number | undefined
    const refresh = async () => {
      try {
        const granted = await resourceUrl(path)
        if (!alive) return
        setGrant({ path, url: granted.url, error: '' })
        setBusy(false)
        timer = window.setTimeout(refresh, Math.max(10000, (granted.expires_in - 60) * 1000))
      } catch (e) {
        if (!alive) return
        setGrant({ path, url: '', error: e instanceof Error ? e.message : String(e) })
        setBusy(false)
        // 失败后自行重试：此前只在切换窗口时刷新，失败一次就再也点不动了。
        timer = window.setTimeout(refresh, 5000)
      }
    }
    const visible = () => { if (!document.hidden) { window.clearTimeout(timer); void refresh() } }
    void refresh()
    document.addEventListener('visibilitychange', visible)
    return () => { alive = false; window.clearTimeout(timer); document.removeEventListener('visibilitychange', visible) }
  }, [path, attempt])

  const granted = grant.path === path
  return {
    url: granted ? grant.url : '',
    error: granted ? grant.error : '',
    loading: Boolean(path) && (busy || !granted),
    retry,
  }
}

export function ResourceLink({ href, children, onClick, download, target, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const { url, error, loading, retry } = useResourceUrl(href)
  const pending = useRef(false)
  const link = useRef<HTMLAnchorElement>(null)

  const open = (value: string) => {
    const bridge = window.ruojing
    if (!download && bridge?.openUrl) {
      // 桌面壳直接唤起系统浏览器；IPC 失败再退回默认的新窗口行为。
      void bridge.openUrl(value).catch(() => window.open(value, target || '_blank', 'noopener,noreferrer'))
      return
    }
    window.open(value, target || '_blank', 'noopener,noreferrer')
  }

  // 用户点得比授权快时，地址一到就补一次打开，避免“点了没有任何反应”。
  useEffect(() => {
    if (!url || !pending.current) return
    pending.current = false
    if (download) link.current?.click()
    else open(url)
  }, [url, download, target])

  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event)
    if (event.defaultPrevented) return
    if (url) {
      pending.current = false
      if (!download && window.ruojing?.openUrl) {
        // 不再依赖 WebView2 的 target=_blank 新窗口事件，那条链路失败时没有任何反馈。
        event.preventDefault()
        open(url)
      }
      return
    }
    event.preventDefault()
    pending.current = true
    retry()
  }

  return (
    <a {...props} ref={link} download={download} target={target} href={url || undefined} aria-disabled={!url}
      title={error || (loading ? '正在准备地址…' : props.title)}
      onClick={handleClick} rel="noopener noreferrer">{children}</a>
  )
}

export function ResourceImage({ src, ...props }: ImgHTMLAttributes<HTMLImageElement>) {
  const { url, error } = useResourceUrl(src)
  return <img {...props} src={url || undefined} title={error || props.title} referrerPolicy="no-referrer" />
}

export function ResourceAudio({ src, name }: { src: string; name: string }) {
  const { url, error, retry } = useResourceUrl(src)
  if (error) return <p role="alert">{error} <button onClick={retry}>重试</button></p>
  return url ? <audio key={url} src={url} controls preload="metadata" aria-label={name} /> : <p>正在读取音频…</p>
}
