import { useEffect, useState, type AnchorHTMLAttributes, type ImgHTMLAttributes } from 'react'
import { resourceUrl } from '../api'

export function useResourceUrl(path: string | null | undefined) {
  const [result, setResult] = useState({ path: '', url: '', error: '' })
  useEffect(() => {
    if (!path) return
    let alive = true, timer: number | undefined
    const refresh = async () => {
      try {
        const granted = await resourceUrl(path)
        if (!alive) return
        setResult({ path, url: granted.url, error: '' })
        timer = window.setTimeout(refresh, Math.max(10000, (granted.expires_in - 60) * 1000))
      } catch (e) {
        if (alive) setResult({ path, url: '', error: e instanceof Error ? e.message : String(e) })
      }
    }
    const visible = () => { if (!document.hidden) { window.clearTimeout(timer); void refresh() } }
    void refresh()
    document.addEventListener('visibilitychange', visible)
    return () => { alive = false; window.clearTimeout(timer); document.removeEventListener('visibilitychange', visible) }
  }, [path])
  return result.path === path ? result : { url: '', error: '' }
}

export function ResourceLink({ href, children, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const { url, error } = useResourceUrl(href)
  return <a {...props} href={url || undefined} aria-disabled={!url} title={error || props.title} rel="noopener noreferrer">{children}</a>
}

export function ResourceImage({ src, ...props }: ImgHTMLAttributes<HTMLImageElement>) {
  const { url, error } = useResourceUrl(src)
  return <img {...props} src={url || undefined} title={error || props.title} referrerPolicy="no-referrer" />
}
