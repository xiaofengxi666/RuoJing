import { useEffect, useState } from 'react'
import { resourceUrl } from '../../api'

export default function TemplateCover({ path, fallback }: { path?: string; fallback?: string }) {
  const [src, setSrc] = useState(fallback)
  useEffect(() => {
    if (!path) {
      setSrc(fallback)
      return
    }
    let active = true
    void resourceUrl(path).then(result => {
      if (active) setSrc(result.url)
    }).catch(() => {
      if (active) setSrc(fallback)
    })
    return () => { active = false }
  }, [path, fallback])

  if (!src) return null
  return <img key={src} src={src} alt="" onError={event => { event.currentTarget.hidden = true }}/>
}
