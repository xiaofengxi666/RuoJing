import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { Crosshair } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import type { CanvasNode } from '../../types'
import './runtime-entity-trace.css'

export type SourceLocation = components['schemas']['SourceLocation']
type EntityMap = components['schemas']['CanvasEntityMap']
type Pick = { entityType: string; entityId: number }

type Options = {
  pid: string
  frame: RefObject<HTMLIFrameElement | null>
  src: string
  sourceRevision?: string
  sourceSignal?: string | number
  canvasRevision?: string | null
  selectedNode?: string | null
  onPickNode?: (nodeId: string) => void
}

export function useRuntimeEntityTrace({ pid, frame, src, sourceRevision, sourceSignal, canvasRevision, selectedNode, onPickNode }: Options) {
  const [enabled, setEnabled] = useState(false)
  const [loaded, setLoaded] = useState<{ src: string } | null>(null)
  const [ready, setReady] = useState('')
  const [pick, setPick] = useState<{ src: string; hit: Pick } | null>(null)
  const [result, setResult] = useState<{ key: string; map?: EntityMap; error?: string } | null>(null)
  const located = useRef<Pick | null>(null)
  const canInspect = Boolean(src && sourceRevision)
  const origin = src ? new URL(src, window.location.href).origin : ''
  const inspect = canInspect && enabled
  const needsMap = canInspect && (inspect || Boolean(selectedNode))
  const key = JSON.stringify([pid, src, sourceRevision, sourceSignal, canvasRevision])
  const response = result?.key === key ? result : null
  const map = response?.map?.source_revision === sourceRevision ? response?.map : undefined
  const hit = inspect && pick?.src === src ? pick.hit : null
  const entry = hit ? map?.entities.find(entity => entity.entity_type === hit.entityType) : undefined
  const types = selectedNode && map ? map.by_node[selectedNode] ?? [] : []
  const highlight = hit && types.includes(hit.entityType) ? hit.entityType : types[0] ?? null

  useEffect(() => {
    if (!needsMap) return
    const controller = new AbortController()
    void api.canvasEntityMap(pid, controller.signal).then(map => {
      if (!controller.signal.aborted) setResult({ key, map })
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ key, error: errMsg(error) })
    })
    return () => controller.abort()
  }, [pid, key, needsMap])

  useEffect(() => {
    if (!canInspect) return
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== origin) return
      const data = event.data
      if (data?.type === 'ruojing:trace-ready') setReady(src)
      if (inspect && data?.type === 'ruojing:entity-picked' && typeof data.entityType === 'string' && data.entityType
        && Number.isSafeInteger(data.entityId) && data.entityId > 0 && Number.isFinite(data.x) && Number.isFinite(data.y)) {
        setPick({ src, hit: { entityType: data.entityType, entityId: data.entityId } })
      }
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [canInspect, frame, inspect, origin, src])

  useEffect(() => {
    if (canInspect && loaded?.src === src) {
      frame.current?.contentWindow?.postMessage({ type: 'ruojing:set-inspect', enabled: inspect }, origin)
    }
  }, [canInspect, frame, inspect, loaded, origin, src])

  useEffect(() => {
    if (canInspect && loaded?.src === src) {
      frame.current?.contentWindow?.postMessage({ type: 'ruojing:highlight-entity', entityType: highlight }, origin)
    }
  }, [canInspect, frame, highlight, loaded, origin, src])

  useEffect(() => {
    const nodeId = entry?.node_ids[0]
    if (!hit || !nodeId || !onPickNode || located.current === hit) return
    located.current = hit
    onPickNode(nodeId)
  }, [entry, hit, onPickNode])

  const status = response?.error ? `读取实体映射失败。${response.error}`
    : response?.map && !map ? '试玩对应旧版源码。请生成并加载当前版本后再检视。'
    : loaded?.src !== src ? '正在加载试玩…'
    : ready !== src ? '等待检视接口。旧版试玩需重新生成 Web 版本。'
    : !map ? '正在读取实体映射…'
    : hit ? '' : '点击游戏中的实体以定位画布与源码。'

  return {
    canInspect, inspect, hit, entry, status,
    toggle() { setEnabled(value => !value); setPick(null) },
    onLoad() {
      if (!canInspect) return
      setLoaded({ src }); setReady(''); setPick(null)
    },
  }
}

type RuntimeTrace = ReturnType<typeof useRuntimeEntityTrace>

export function RuntimeTraceToggle({ trace, className, children, size = 14 }: {
  trace: RuntimeTrace; className?: string; children?: ReactNode; size?: number
}) {
  return <button type="button" className={className ? `${className} entity-trace-toggle` : 'entity-trace-toggle'} disabled={!trace.canInspect}
    aria-label="检视实体" title="检视实体" aria-pressed={trace.inspect} onClick={trace.toggle}>
    <Crosshair size={size} />{children}
  </button>
}

export function RuntimeTraceDetails({ trace, nodes, onLocateNode, onOpenSource }: {
  trace: RuntimeTrace; nodes?: CanvasNode[]; onLocateNode: (id: string) => void; onOpenSource: (source: SourceLocation) => void
}) {
  if (!trace.inspect) return null
  const { entry, hit, status } = trace
  return <div className="entity-trace">
    {status ? <p role="status">{status}</p> : hit && <>
      <p role="status"><strong>{hit.entityType}</strong> <small>#{hit.entityId}</small></p>
      <div className="entity-trace-links">
        {entry?.node_ids.map(id => {
          const label = nodes?.find(node => node.id === id)?.name ?? (entry.node_ids.length > 1 ? id : '')
          return <button key={id} type="button" className="text-button"
            onClick={() => onLocateNode(id)}>定位画布{label && ` · ${label}`}</button>
        })}
        {entry?.sources.map(source => <button key={`${source.file}:${source.line}:${source.column}:${source.symbol}`}
          type="button" className="text-button" onClick={() => onOpenSource(source)} title={`打开源码 ${source.symbol}`}>
          {source.file}:{source.line}:{source.column}
        </button>)}
      </div>
      {!entry?.node_ids.length && <p>此实体暂无关联的画布节点。</p>}
      {!entry?.sources.length && <p>此实体暂无可定位的源码。</p>}
    </>}
  </div>
}
