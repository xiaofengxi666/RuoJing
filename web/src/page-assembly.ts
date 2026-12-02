import { createNode, newId } from './canvas.ts'
import type { CanvasNode, CanvasNodeData, ComponentParam, ComponentPreview, PageSlotFit, ComponentParamValues, InstalledGameComponent, PageLayout, PageScreen, PageSlot } from './types'

/** Design screens offered by the page assembly editor; sizes are CSS pixels of the target device. */
export const SCREEN_PRESETS = [
  { id: 'phone-portrait', label: '手机竖屏', width: 375, height: 667 },
  { id: 'phone-tall', label: '全面屏竖屏', width: 390, height: 844 },
  { id: 'phone-landscape', label: '手机横屏', width: 667, height: 375 },
  { id: 'tablet', label: '平板竖屏', width: 768, height: 1024 },
  { id: 'desktop', label: '桌面 720p', width: 1280, height: 720 },
  { id: 'desktop-hd', label: '桌面 1080p', width: 1920, height: 1080 },
] as const
export const MAX_SLOTS = 24
export const GRID = 8
export const SNAP = 6
export const MIN_SLOT = 16
export const COMPONENT_GROUP = '游戏组件'

export type Rect = { x: number; y: number; width: number; height: number }
export type Guides = { x: number[]; y: number[] }
export type Handle = 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw'

export const hasPreview = (component: InstalledGameComponent) => !!component.preview

/** The value a parameter takes: the override when present (null included), otherwise the component default. */
export function paramValue(param: ComponentParam, values: ComponentParamValues): unknown {
  return Object.hasOwn(values, param.key) ? values[param.key] : param.default ?? null
}

export function overriddenCount(component: InstalledGameComponent | undefined, values: ComponentParamValues) {
  const keys = new Set(component?.preview?.params?.map(param => param.key) ?? [])
  return Object.keys(values).filter(key => keys.has(key)).length
}

/** Parse a JSON parameter typed by the creator. */
export function parseJsonParam(text: string): { value: unknown } | { error: string } {
  if (!text.trim()) return { value: null }
  try { return { value: JSON.parse(text) } } catch { return { error: 'JSON 格式不正确' } }
}

/** Strip editor-only fields; this is what the preview and export endpoints accept. */
export function layoutOf(data: CanvasNodeData['page']): PageLayout {
  return { slug: data.slug, title: data.title, screen: data.screen, background: data.background, slots: data.slots }
}

const round = (value: number) => Math.round(value * 100) / 100

/** Keep a rect inside the screen, shrinking it first when it is larger than the screen. */
export function clampRect(rect: Rect, screen: PageScreen): Rect {
  const width = Math.max(MIN_SLOT, Math.min(rect.width, screen.width))
  const height = Math.max(MIN_SLOT, Math.min(rect.height, screen.height))
  return {
    x: round(Math.min(Math.max(rect.x, 0), screen.width - width)),
    y: round(Math.min(Math.max(rect.y, 0), screen.height - height)),
    width: round(width), height: round(height),
  }
}

/** Default slot size: the component's own preview size, scaled down to fit the screen. */
export function defaultSlotRect(component: InstalledGameComponent, screen: PageScreen, center?: { x: number; y: number }): Rect {
  const width = component.preview?.width ?? screen.width, height = component.preview?.height ?? screen.height
  const scale = Math.min(1, screen.width / width, screen.height / height)
  const w = width * scale, h = height * scale
  const c = center ?? { x: screen.width / 2, y: screen.height / 2 }
  return clampRect({ x: c.x - w / 2, y: c.y - h / 2, width: w, height: h }, screen)
}

export function createSlot(component: InstalledGameComponent, screen: PageScreen, at?: { x: number; y: number }, params: ComponentParamValues = {}): PageSlot {
  return { id: newId('s'), name: Array.from(component.name).slice(0, 40).join(''), component_id: component.id,
    ...defaultSlotRect(component, screen, at), params: structuredClone(params) }
}

/** The fit in effect for a slot: its own choice, else the component's default (mirrors slot_fit in core). */
export function slotFit(slot: Pick<PageSlot, 'fit'>, preview: Pick<ComponentPreview, 'fit'> | null | undefined): PageSlotFit {
  return slot.fit ?? preview?.fit ?? 'scale'
}

/** The size a slot's component is laid out at and the scale onto the slot (mirrors slot_layout in core). */
export function slotLayout(slot: Pick<PageSlot, 'width' | 'height' | 'fit'>, preview: Pick<ComponentPreview, 'width' | 'height' | 'fit'> | null | undefined) {
  const scale = slotFit(slot, preview) === 'scale' && preview
    ? Math.min(1, slot.width / (preview.width ?? slot.width), slot.height / (preview.height ?? slot.height)) : 1
  return { width: Math.round(slot.width / scale), height: Math.round(slot.height / scale), scale }
}

/** Scale every slot when the design screen changes so the arrangement keeps its proportions. */
export function rescaleSlots(slots: PageSlot[], from: PageScreen, to: PageScreen): PageSlot[] {
  const sx = to.width / from.width, sy = to.height / from.height
  return slots.map(slot => ({ ...slot, ...clampRect({ x: slot.x * sx, y: slot.y * sy, width: slot.width * sx, height: slot.height * sy }, to) }))
}

function snapValue(value: number, targets: number[], threshold: number): { value: number; guide: number | null } {
  let best: number | null = null
  for (const target of targets) if (Math.abs(target - value) <= threshold && (best === null || Math.abs(target - value) < Math.abs(best - value))) best = target
  return best === null ? { value: Math.round(value / GRID) * GRID, guide: null } : { value: best, guide: best }
}

function targets(others: Rect[], screen: PageScreen) {
  return {
    x: [0, screen.width / 2, screen.width, ...others.flatMap(o => [o.x, o.x + o.width / 2, o.x + o.width])],
    y: [0, screen.height / 2, screen.height, ...others.flatMap(o => [o.y, o.y + o.height / 2, o.y + o.height])],
  }
}

/** Snap a moved rect to the screen, the other slots' edges and centres, or else the grid. */
export function snapMove(rect: Rect, others: Rect[], screen: PageScreen, threshold = SNAP): { rect: Rect; guides: Guides } {
  const t = targets(others, screen)
  const axis = (start: number, size: number, list: number[]) => {
    let best: { offset: number; guide: number } | null = null
    for (const anchor of [0, size / 2, size]) {
      const snapped = snapValue(start + anchor, list, threshold)
      if (snapped.guide !== null && (!best || Math.abs(snapped.value - start - anchor) < Math.abs(best.offset))) best = { offset: snapped.value - start - anchor, guide: snapped.guide }
    }
    return best ? { start: start + best.offset, guide: [best.guide] } : { start: Math.round(start / GRID) * GRID, guide: [] }
  }
  const x = axis(rect.x, rect.width, t.x), y = axis(rect.y, rect.height, t.y)
  return { rect: clampRect({ ...rect, x: x.start, y: y.start }, screen), guides: { x: x.guide, y: y.guide } }
}

/** Resize from a handle by (dx, dy) design pixels, snapping only the edges that move. */
export function resizeRect(start: Rect, handle: Handle, dx: number, dy: number, others: Rect[], screen: PageScreen, snap = true): { rect: Rect; guides: Guides } {
  const t = targets(others, screen)
  let left = start.x, top = start.y, right = start.x + start.width, bottom = start.y + start.height
  const guides: Guides = { x: [], y: [] }
  const move = (value: number, list: number[], axis: 'x' | 'y') => {
    if (!snap) return value
    const snapped = snapValue(value, list, SNAP)
    if (snapped.guide !== null) guides[axis].push(snapped.guide)
    return snapped.value
  }
  if (handle.includes('w')) left = Math.min(move(left + dx, t.x, 'x'), right - MIN_SLOT)
  if (handle.includes('e')) right = Math.max(move(right + dx, t.x, 'x'), left + MIN_SLOT)
  if (handle.includes('n')) top = Math.min(move(top + dy, t.y, 'y'), bottom - MIN_SLOT)
  if (handle.includes('s')) bottom = Math.max(move(bottom + dy, t.y, 'y'), top + MIN_SLOT)
  left = Math.max(0, left); top = Math.max(0, top); right = Math.min(screen.width, right); bottom = Math.min(screen.height, bottom)
  return { rect: clampRect({ x: left, y: top, width: right - left, height: bottom - top }, screen), guides }
}

export function componentNode(component: InstalledGameComponent, x = 0, y = 0): CanvasNode {
  const node = createNode('component', x, y, component.name, { component_id: component.id, params: {} })
  node.layout_group = COMPONENT_GROUP
  return node
}

/** The files the export refused to overwrite, when the error is that conflict. */
export function exportConflicts(error: unknown): string[] | null {
  const failure = error as { status?: unknown; message?: unknown } | null
  if (!failure || failure.status !== 409 || typeof failure.message !== 'string') return null
  try {
    const detail = JSON.parse(failure.message) as { conflicts?: unknown }
    return Array.isArray(detail.conflicts) ? detail.conflicts.filter((item): item is string => typeof item === 'string') : null
  } catch { return null }
}

/** Keys the generated page uses for each slot (mirrors _slot_keys in core/ruojing/page_layout.py). */
export function slotKeys(slots: Pick<PageSlot, 'name'>[]): string[] {
  const used = new Set<string>()
  return slots.map((slot, index) => {
    const base = slot.name.trim().replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').toLowerCase() || `slot-${index + 1}`
    let key = base, n = 2
    while (used.has(key)) key = `${base}-${n++}`
    used.add(key)
    return key
  })
}

export const validSlug = (slug: string) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(slug)
