import { useEffect, useState } from 'react'
import { errMsg, resourceBlob } from '../../api'

const PAGE_LENGTH = 32_000

async function readTextAsset(src: string, signal: AbortSignal) {
  const blob = await resourceBlob(src, signal)
  const bytes = new Uint8Array(await blob.arrayBuffer())
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes)
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder('utf-16be').decode(bytes)
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('gb18030').decode(bytes)
  }
}

export default function AssetTextPreview({ src }: { src: string }) {
  const [text, setText] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [visibleLength, setVisibleLength] = useState(PAGE_LENGTH)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    void readTextAsset(src, signal).then(content => {
      if (!signal.aborted) setText(content)
    }).catch(e => {
      if (!signal.aborted) setError(errMsg(e))
    })
    return () => controller.abort()
  }, [src, attempt])

  if (error) return <div className="error-banner" role="alert">
    <span>读取文本失败 · {error}</span>
    <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1) }}>重试</button>
  </div>
  if (text === null) return <p className="muted" role="status">正在读取文本…</p>
  if (!text) return <p className="muted">文件内容为空。</p>
  return <>
    <pre className="asset-text-preview">{text.slice(0, visibleLength)}</pre>
    {visibleLength < text.length && (
      <button type="button" className="secondary" onClick={() => setVisibleLength(length => length + PAGE_LENGTH)}>
        显示更多文本
      </button>
    )}
  </>
}
