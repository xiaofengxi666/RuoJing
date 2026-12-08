import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, coreUrl, errMsg } from '../../api'
import type { McpAppRequest, McpAppResource, McpAppSummary } from '../../types'
import './mcp-app.css'

type Pending = { request: McpAppRequest; reply: (result: Record<string, unknown>) => void; fail: (message: string) => void }

export default function McpAppCard({ runId, app }: { runId: string; app: McpAppSummary }) {
  const [open, setOpen] = useState(false)
  return <section className="mcp-app-card" aria-label={app.title}>
    <header><div><strong>{app.title}</strong><small>{app.server} · {app.tool}</small></div>
      <button type="button" className="secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? '关闭工具界面' : '打开工具界面'}
      </button>
    </header>
    {open && <McpAppLoader runId={runId} app={app}/>}
  </section>
}

function McpAppLoader({ runId, app }: { runId: string; app: McpAppSummary }) {
  const [resource, setResource] = useState<McpAppResource | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    setError('')
    api.mcpApp(runId, app.id).then(data => { if (active) setResource(data) })
      .catch(reason => { if (active) setError(errMsg(reason)) })
    return () => { active = false }
  }, [runId, app.id, attempt])
  if (error) return <div role="alert">{error} <button onClick={() => setAttempt(attempt + 1)}>重新读取</button></div>
  return resource ? <McpAppView runId={runId} app={app} resource={resource}/> : <p role="status">正在读取工具界面…</p>
}

function McpAppView({ runId, app, resource }: { runId: string; app: McpAppSummary; resource: McpAppResource }) {
  const frame = useRef<HTMLIFrameElement>(null)
  const [pending, setPending] = useState<Pending | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [height, setHeight] = useState(360)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const deciding = useRef(false)
  useLayoutEffect(() => {
    let active = true, initialized = false, delivered = false
    const outstanding = new Set<string>()
    const approvals = new Map<string, Pending>()
    const post = (message: Record<string, unknown>) => {
      if (active) frame.current?.contentWindow?.postMessage({ jsonrpc: '2.0', ...message }, '*')
    }
    const timer = window.setTimeout(() => {
      if (!delivered) setError('工具页面未完成 MCP Apps 初始化。可关闭后重新打开。')
    }, 12000)
    const receive = async (event: MessageEvent) => {
      if (!frame.current || event.source !== frame.current.contentWindow || event.origin !== 'null') return
      const message = event.data
      if (message?.type === 'ruojing.mcp.sandbox-ready' && !initialized) {
        frame.current.contentWindow?.postMessage({ type: 'ruojing.mcp.load', html: resource.html }, '*')
        return
      }
      if (!message || message.jsonrpc !== '2.0' || typeof message.method !== 'string') return
      const { id, method, params } = message
      const request = typeof id === 'string' || (typeof id === 'number' && Number.isSafeInteger(id))
      const reply = (result: Record<string, unknown>) => post({ id, result })
      const fail = (message: string, code = -32000) => post({ id, error: { code, message } })
      if (method === 'ui/initialize' && request) {
        if (params?.protocolVersion !== '2026-01-26') return fail('不支持该 MCP Apps 协议版本。', -32602)
        initialized = true
        reply({ protocolVersion: '2026-01-26', hostInfo: { name: '若境', version: '1' }, hostCapabilities: { serverTools: {} },
          hostContext: { displayMode: 'inline', availableDisplayModes: ['inline'], theme: document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light' } })
      } else if (!initialized) {
        if (request) fail('请先初始化工具界面。')
      } else if (method === 'ui/notifications/initialized' && !request && !delivered) {
        delivered = true
        window.clearTimeout(timer)
        setError('')
        setReady(true)
        post({ method: 'ui/notifications/tool-input', params: { arguments: resource.arguments } })
        post({ method: 'ui/notifications/tool-result', params: resource.result })
      } else if (method === 'ui/request-display-mode' && request) {
        reply({ mode: 'inline' })
      } else if (method === 'ui/notifications/size-changed' && !request && Number.isFinite(params?.height)) {
        setHeight(Math.min(640, Math.max(240, Math.ceil(params.height))))
      } else if (method === 'tools/call' && request && delivered) {
        const args = params?.arguments ?? {}
        if (!params || typeof params.name !== 'string' || !params.name || typeof args !== 'object' || Array.isArray(args)) {
          return fail('工具名称或参数无效。', -32602)
        }
        const identity = JSON.stringify([params.name, args])
        if (outstanding.has(identity)) return fail('同一工具请求正在等待处理。')
        if (outstanding.size >= 8) return fail('请先处理已有工具请求。')
        outstanding.add(identity)
        const finish = () => {
          outstanding.delete(identity)
          approvals.delete(identity)
          if (active) setPending(approvals.values().next().value ?? null)
        }
        try {
          const proposal = await api.prepareAppTool(runId, app.id, params.name, args)
          if (active) {
            const entry = { request: proposal, reply: (result: Record<string, unknown>) => { finish(); reply(result) },
              fail: (message: string) => { finish(); fail(message) } }
            approvals.set(identity, entry)
            setPending(current => current ?? entry)
          }
        } catch (reason) { finish(); fail(errMsg(reason)) }
      } else if (request) fail('宿主不支持该操作。', -32601)
    }
    window.addEventListener('message', receive)
    return () => { active = false; window.removeEventListener('message', receive); window.clearTimeout(timer) }
  }, [app.id, runId, resource])

  async function decide(approve: boolean) {
    if (!pending || deciding.current) return
    deciding.current = true
    setSubmitting(true)
    setError('')
    try {
      const { result } = await api.decideAppTool(runId, app.id, pending.request.id, approve)
      pending.reply(result)
    } catch (reason) {
      const message = errMsg(reason)
      setError(message)
      pending.fail(message)
    } finally {
      deciding.current = false
      setSubmitting(false)
    }
  }
  return <>
    {error && <p className="job-error" role="alert">{error}</p>}
    <iframe ref={frame} title={app.title} sandbox="allow-scripts" referrerPolicy="no-referrer"
      allow="camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'"
      src={coreUrl('/mcp-app-sandbox.html')} style={{ height }} data-ready={ready}/>
    {pending && <div className="mcp-app-approval" role="group" aria-label="工具操作确认">
      <strong>允许 {pending.request.server} 调用 {pending.request.name}？</strong>
      <pre>{JSON.stringify(pending.request.arguments, null, 2)}</pre>
      <div><button className="secondary" disabled={submitting} onClick={() => void decide(false)}>拒绝本次调用</button>
        <button className="primary" disabled={submitting} onClick={() => void decide(true)}>允许本次调用</button></div>
    </div>}
  </>
}
