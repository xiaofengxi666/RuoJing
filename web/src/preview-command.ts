// Browsers that support credentialless frames use an ephemeral context
// scoped to the top-level page. co-play.js keeps Web Storage per lane.
// React DOM treats credentialless as a boolean before navigating the frame.
export const experimentFrame = { credentialless: true, referrerPolicy: 'no-referrer' } as const

export async function loadFrame(frame: HTMLIFrameElement, url: string, signal: AbortSignal) {
  signal.throwIfAborted()
  await new Promise<void>((resolve, reject) => {
    const cleanup = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', abort)
      frame.removeEventListener('load', loaded)
    }
    const loaded = () => { cleanup(); resolve() }
    const abort = () => { cleanup(); reject(signal.reason) }
    const timer = setTimeout(() => { cleanup(); reject(Error('副本加载超时。')) }, 12000)
    signal.addEventListener('abort', abort)
    frame.addEventListener('load', loaded)
    frame.src = url
  })
}

export function previewCommand<T>(frame: HTMLIFrameElement, payload: { action: string; [key: string]: unknown }, signal: AbortSignal, timeout?: number): Promise<T> {
  const target = frame.contentWindow
  const origin = new URL(frame.src).origin
  signal.throwIfAborted()
  if (!target || origin === location.origin) return Promise.reject(Error('游戏预览未就绪。'))
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID()
    function clear() {
      window.clearTimeout(timer)
      signal.removeEventListener('abort', abort)
      window.removeEventListener('message', receive)
    }
    function abort() { clear(); reject(signal.reason) }
    function receive(event: MessageEvent) {
      const data = event.data
      if (event.origin !== origin || event.source !== target || data?.type !== 'ruojing.coplay.result' || data.id !== id) return
      clear()
      if (data.error) reject(Error(String(data.error).slice(0, 160)))
      else resolve(data)
    }
    const timer = window.setTimeout(() => { clear(); reject(Error('游戏没有响应。')) }, timeout ?? (payload.action === 'ready' ? 8000 : 5000))
    signal.addEventListener('abort', abort)
    window.addEventListener('message', receive)
    target.postMessage({ type: 'ruojing.coplay.command', id, ...payload }, origin)
  })
}
