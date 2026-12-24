import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { NODE_SPECS, WHEEL_STEP, estimateHeight, fitBounds, unionRects, zoomAt } from '../../canvas'
import type { Rect } from '../../canvas'
import type { CanvasNode, CanvasViewport } from '../../types'
import type { createCanvasDocumentStore, createCanvasViewStore, CanvasDocument as Doc } from './canvas-stores'

export const DETAIL_ZOOM = 0.55

function fitCanvas(bounds: Rect | null, width: number, height: number, focused: boolean) {
  const left = width < 680 ? 66 : 96
  const top = width < 680 ? 54 : 80
  const bottom = focused && width < 1300 ? 140 : 80
  const fitted = fitBounds(bounds, { x: left, y: top, w: Math.max(1, width - left - 24), h: Math.max(1, height - top - bottom) })
  if (bounds && width < 680) fitted.x = Math.max(fitted.x, left - bounds.x * fitted.zoom)
  return fitted
}

type Options = {
  stage: RefObject<HTMLDivElement | null>
  documentStore: ReturnType<typeof createCanvasDocumentStore>
  viewStore: ReturnType<typeof createCanvasViewStore>
  doc: Doc
  interactionNodes: () => CanvasNode[]
}

export function useCanvasViewport({ stage, documentStore, viewStore, doc, interactionNodes }: Options) {
  const { setViewport } = documentStore.getState()
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 })
  const lastFit = useRef<{ bounds: Rect | null; viewport: CanvasViewport } | null>(null)
  const [sizes, setSizes] = useState<Record<string, number>>({})
  const observers = useRef(new Map<string, ResizeObserver>())
  const measurementRefs = useRef(new Map<string, (el: HTMLElement | null) => void>())
  // 几何
  const rectOf = (n: CanvasNode): Rect => ({ x: n.x, y: n.y, w: n.frame?.width ?? NODE_SPECS[n.type].width, h: n.frame ? (n.collapsed ? 48 : n.frame.height) : sizes[n.id] || estimateHeight(n) })
  const stageRect = () => stage.current!.getBoundingClientRect()
  const local = (e: { clientX: number; clientY: number }) => { const r = stageRect(); return { x: e.clientX - r.left, y: e.clientY - r.top } }
  const measure = useCallback((id: string) => {
    if (!measurementRefs.current.has(id)) measurementRefs.current.set(id, (el: HTMLElement | null) => {
      observers.current.get(id)?.disconnect()
      observers.current.delete(id)
      if (!el) return
      const observer = new ResizeObserver(() => setSizes(s => s[id] === el.offsetHeight ? s : { ...s, [id]: el.offsetHeight }))
      observer.observe(el)
      observers.current.set(id, observer)
    })
    return measurementRefs.current.get(id)!
  }, [])
  useEffect(() => {
    const ids = new Set(doc.nodes.map(n => n.id))
    for (const id of measurementRefs.current.keys()) if (!ids.has(id)) measurementRefs.current.delete(id)
  }, [doc.nodes])
  function frameCanvas(bounds: Rect | null) {
    const { width, height } = stageRect()
    const fitted = fitCanvas(bounds, width, height, viewStore.getState().focusMode)
    lastFit.current = { bounds, viewport: fitted }
    setViewport(fitted)
  }
  function fit(ids?: Set<string>, nodes = interactionNodes()) {
    if (!stage.current) return
    const chosen = nodes.filter(n => !ids?.size || ids.has(n.id))
    const bounds = unionRects(chosen.map(rectOf))
    frameCanvas(bounds)
    if (chosen.length !== 1 || !bounds) return
    requestAnimationFrame(() => {
      const fit = lastFit.current
      if (!stage.current || fit?.bounds !== bounds || fit.viewport !== documentStore.getState().viewport || fit.viewport.zoom < DETAIL_ZOOM) return
      const card = stage.current.querySelector<HTMLElement>(`.cv-node[data-node="${CSS.escape(chosen[0].id)}"]`)
      if (card?.offsetHeight && card.offsetHeight !== bounds.h) frameCanvas({ ...bounds, h: card.offsetHeight })
    })
  }
  function zoomBy(factor: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, v.zoom * factor, r.width / 2, r.height / 2))
  }
  function zoomTo(zoom: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, zoom, r.width / 2, r.height / 2))
  }

  // 滚轮围绕光标缩放；需非被动监听才能阻止页面滚动。
  useEffect(() => {
    const el = stage.current!
    const wheel = (e: WheelEvent) => {
      const target = e.target as HTMLElement
      if (target.closest('.cv-ui') || (target.tagName === 'TEXTAREA' && target.scrollHeight > target.clientHeight)) return
      e.preventDefault()
      const p = local(e)
      const factor = e.ctrlKey ? Math.exp(-e.deltaY * 0.01) : e.deltaY > 0 ? 1 / WHEEL_STEP : WHEEL_STEP
      setViewport(v => zoomAt(v, v.zoom * factor, p.x, p.y))
    }
    // 焦点移到视野外节点里的输入框时，浏览器会滚动这个 overflow:hidden 的容器，
    // 让工具栏与点阵错位；改为等量平移画布，容器始终保持在原点。
    const scroll = () => {
      const dx = el.scrollLeft, dy = el.scrollTop
      if (!dx && !dy) return
      el.scrollLeft = 0; el.scrollTop = 0
      setViewport(v => ({ ...v, x: v.x - dx, y: v.y - dy }))
    }
    el.addEventListener('wheel', wheel, { passive: false })
    el.addEventListener('scroll', scroll)
    return () => { el.removeEventListener('wheel', wheel); el.removeEventListener('scroll', scroll) }
  }, [])
  // 画布尺寸：菜单收边与小地图的视野框都要用。
  useEffect(() => {
    const el = stage.current!
    let previous = { w: el.clientWidth, h: el.clientHeight }
    setStageSize(previous)
    const observer = new ResizeObserver(() => {
      const next = { w: el.clientWidth, h: el.clientHeight }
      // Keep the same world point in the centre when a dock opens or the window narrows.
      if (previous.w && previous.h && next.w && next.h && (next.w !== previous.w || next.h !== previous.h)) {
        const dx = (next.w - previous.w) / 2, dy = (next.h - previous.h) / 2
        const fit = lastFit.current
        if (fit && fit.viewport === documentStore.getState().viewport) {
          frameCanvas(fit.bounds)
        } else {
          setViewport(current => ({ ...current, x: current.x + dx, y: current.y + dy }))
        }
      }
      previous = next
      setStageSize(next)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  useEffect(() => () => {
    observers.current.forEach(o => o.disconnect())
  }, [])

  return { stageSize, sizes, lastFit, rectOf, stageRect, local, measure, fit, zoomBy, zoomTo }
}
