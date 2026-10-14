import { useEffect, useState } from 'react'
import type { RefObject } from 'react'
import { api } from './api'
import { addIssue, issueSource, type PreviewIssue } from './preview-issues'

/**
 * 收集预览 iframe 经 console hook 用 postMessage 回传的错误与警告：全部转发到后端日志供专家读取，
 * 错误按位置合并后交给界面显示。只认当前 iframe 与预览来源的消息；重新加载（src / nonce 变化）时清空。
 */
export function usePreviewIssues(pid: string, src: string, nonce: number, frame: RefObject<HTMLIFrameElement | null>) {
  const [issues, setIssues] = useState<PreviewIssue[]>([])

  useEffect(() => { setIssues([]) }, [src, nonce])

  useEffect(() => {
    if (!src) return
    let count = 0
    const origin = new URL(src).origin
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== origin) return
      const data = event.data
      if (!data || data.type !== 'ruojing.preview.console' || !['error', 'warn'].includes(data.level)) return
      if (typeof data.message !== 'string' || count++ >= 200) return
      const entry = {
        level: data.level, message: data.message.slice(0, 2000),
        source: typeof data.source === 'string' ? data.source.slice(0, 500) : '',
        line: Number.isSafeInteger(data.line) && data.line >= 0 ? Math.min(data.line, 10_000_000) : 0,
      }
      void api.previewConsole(pid, entry).catch(() => {})
      if (entry.level !== 'error') return
      setIssues((list) => addIssue(list, entry.message, issueSource(entry.source, src), entry.line))
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [src, pid, nonce, frame])

  return [issues, setIssues] as const
}
