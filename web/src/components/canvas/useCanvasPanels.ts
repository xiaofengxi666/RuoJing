import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { SIDE_DEFAULT, SIDE_WIDE, clampSide } from '../../canvas'
import { LEFT_DEFAULT, resolveLeftSplitDrag } from '../../canvas-blueprint'

const SIDE_KEY = 'ruojing.canvasSideWidth'
const LEFT_KEY = 'ruojing.canvasLeftWidth'

export function useCanvasPanels(setFocusMode: (value: boolean) => void) {
  const [mobileCommands, setMobileCommands] = useState(() => window.matchMedia('(max-width: 760px)').matches)
  const [compactCommands, setCompactCommands] = useState(() => window.matchMedia('(max-width: 1100px)').matches)
  const [canvasCollapsed, setCanvasCollapsed] = useState(false)
  // 只按上下限恢复；窗口变窄时由 CSS 临时让位，不改写用户选的宽度。
  const [sideW, setSideW] = useState(() => clampSide(Number(localStorage.getItem(SIDE_KEY)) || SIDE_DEFAULT, Infinity))
  const [leftW, setLeftW] = useState(() => Math.max(220, Math.min(560, Number(localStorage.getItem(LEFT_KEY)) || LEFT_DEFAULT)))
  const [leftDragFade, setLeftDragFade] = useState(0)
  const [snapFullscreenHint, setSnapFullscreenHint] = useState(false)
  const editorRef = useRef<HTMLDivElement>(null)
  const [resizing, setResizing] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const side = useRef<HTMLElement>(null)

  useEffect(() => {
    const mobile = window.matchMedia('(max-width: 760px)')
    const narrow = window.matchMedia('(max-width: 1100px)')
    const change = () => {
      setMobileCommands(mobile.matches)
      setCompactCommands(narrow.matches)
      if (mobile.matches) setCanvasCollapsed(false)
    }
    mobile.addEventListener('change', change)
    narrow.addEventListener('change', change)
    return () => {
      mobile.removeEventListener('change', change)
      narrow.removeEventListener('change', change)
    }
  }, [])

  // 窗口变窄时 CSS 会让侧栏暂时窄于 sideW，交互一律从实际宽度算起。
  const shownSide = () => side.current?.offsetWidth ?? sideW
  const sideRoom = () => stage.current!.getBoundingClientRect().width + shownSide()
  const resizeSide = (w: number) => setSideW(clampSide(w, sideRoom()))
  useEffect(() => { localStorage.setItem(SIDE_KEY, String(sideW)) }, [sideW])
  function startResize(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const handle = e.currentTarget, x0 = e.clientX, w0 = shownSide(), room = sideRoom()
    handle.setPointerCapture(e.pointerId)
    setResizing(true)
    const move = (ev: PointerEvent) => setSideW(clampSide(w0 + x0 - ev.clientX, room))
    const end = () => {
      handle.removeEventListener('pointermove', move)
      handle.removeEventListener('pointerup', end)
      handle.removeEventListener('pointercancel', end)
      setResizing(false)
    }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', end)
    handle.addEventListener('pointercancel', end)
  }
  function resizeKey(e: ReactKeyboardEvent) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); resizeSide(shownSide() + (e.key === 'ArrowLeft' ? 24 : -24)) }
    else if (e.key === 'Home') { e.preventDefault(); resizeSide(SIDE_DEFAULT) }
  }
  function startLeftResize(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const x = e.clientX, start = leftW
    const total = editorRef.current?.clientWidth || window.innerWidth
    setResizing(true)
    let lastSnapFull = false, lastSnapCollapse = false
    const move = (ev: PointerEvent) => {
      const raw = start + ev.clientX - x
      const res = resolveLeftSplitDrag(raw, total)
      lastSnapFull = res.snapFullscreen
      lastSnapCollapse = res.snapCanvasCollapsed
      setLeftDragFade(res.fadeProgress)
      setSnapFullscreenHint(res.snapFullscreen)
      if (!res.snapFullscreen) {
        setLeftW(res.width)
        localStorage.setItem(LEFT_KEY, String(res.width))
      }
    }
    const end = () => {
      setResizing(false)
      setLeftDragFade(0)
      setSnapFullscreenHint(false)
      if (lastSnapFull) setFocusMode(true)
      else if (lastSnapCollapse) setCanvasCollapsed(true)
      else setCanvasCollapsed(false)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
      window.removeEventListener('pointercancel', end)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
  }
  function leftResizeKey(e: ReactKeyboardEvent) {
    if (e.key === 'ArrowRight') { e.preventDefault(); const w = Math.min(560, leftW + 24); setLeftW(w); localStorage.setItem(LEFT_KEY, String(w)) }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); const w = Math.max(220, leftW - 24); setLeftW(w); localStorage.setItem(LEFT_KEY, String(w)) }
    else if (e.key === 'Home') { e.preventDefault(); setLeftW(LEFT_DEFAULT); localStorage.setItem(LEFT_KEY, String(LEFT_DEFAULT)) }
  }
  const wide = sideW > (SIDE_DEFAULT + SIDE_WIDE) / 2

  function resetLeftWidth() {
    setLeftW(LEFT_DEFAULT)
    localStorage.setItem(LEFT_KEY, String(LEFT_DEFAULT))
  }

  return {
    editorRef, stage, side, mobileCommands, compactCommands, canvasCollapsed, setCanvasCollapsed,
    leftW, sideW, resizing, wide, leftDragFade, snapFullscreenHint,
    startResize, resizeKey, startLeftResize, leftResizeKey, resetLeftWidth,
    resetSideWidth: () => resizeSide(SIDE_DEFAULT),
    toggleSideWidth: () => resizeSide(wide ? SIDE_DEFAULT : SIDE_WIDE),
  }
}
