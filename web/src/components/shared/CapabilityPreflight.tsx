import { useEffect, useEffectEvent, useState } from 'react'
import { api, ApiError, errMsg } from '../../api'
import type { CapabilityCheck, CapabilitySettings, CreationCapabilityInput, GenerationOptions } from '../../types'
import './capability-preflight.css'

export function useCapabilityPreflight(key: string | null, load: (signal: AbortSignal) => Promise<CapabilityCheck[]>) {
  const [received, setReceived] = useState<{ key: string; checks: CapabilityCheck[]; error?: string; invalid?: boolean }>()
  const loadChecks = useEffectEvent(load)
  useEffect(() => {
    if (!key) return
    const controller = new AbortController()
    loadChecks(controller.signal)
      .then(checks => {
        if (!controller.signal.aborted) setReceived({ key, checks })
      }).catch(error => {
        if (!controller.signal.aborted) setReceived({ key, checks: [], error: errMsg(error), invalid: error instanceof ApiError && error.status === 422 })
      })
    return () => controller.abort()
  }, [key])
  const current = received?.key === key ? received : undefined
  const checks = current?.checks ?? []
  const pending = Boolean(key && !current)
  return { checks, pending, blocked: pending || !!current?.invalid || checks.some(check => check.status === 'blocked'), error: current?.error }
}

export function useCreationPreflight(input: CreationCapabilityInput | undefined) {
  return useCapabilityPreflight(input ? JSON.stringify(input) : null, signal => api.creationCapabilities(input!, signal))
}

export function CapabilityPreflight({ result, onConfigure, onEnable, onWorkspace }: {
  result: ReturnType<typeof useCapabilityPreflight>
  onConfigure: (section: CapabilitySettings) => void
  onEnable?: (id: keyof GenerationOptions) => void
  onWorkspace?: () => void
}) {
  if (result.pending) return <p className="muted small" role="status">正在检查生成能力…</p>
  if (result.error) return <p className="muted small" role="status">能力预检失败。{result.error}</p>
  if (!result.checks.length) return null
  return <section className="capability-checks" aria-label="本次生成能力" aria-live="polite">
    <ul>{result.checks.map(({ id, label, source, source_id, status, reason, message, fallback, settings_section }, index) =>
      <li key={`${source_id ?? source}:${id}:${index}`}>
        <div>
          <span className={`capability-check-status is-${status}`}>
            {status === 'ready' ? '可用' : status === 'fallback' ? '将使用替代方案' : '缺少必需能力'}
          </span>
          <strong>{label}</strong><small>{source}</small>
        </div>
        {message && <p>{message}{status === 'fallback' && ` 将使用${fallback}。`}</p>}
        {reason === 'configuration' && <button className="text-button" type="button" onClick={() => onConfigure(settings_section)}>
          {settings_section === 'extensions' ? '打开 MCP 扩展' : '前往配置'}
        </button>}
        {reason === 'workspace' && onWorkspace && <button className="text-button" type="button" onClick={onWorkspace}>打开工作空间</button>}
        {reason === 'disabled' && onEnable && id !== 'blender' && !id.startsWith('mcp:') &&
          <button className="text-button" type="button" onClick={() => onEnable(id as keyof GenerationOptions)}>开启{label}</button>}
      </li>)}</ul>
  </section>
}
