export type Vec3 = [number, number, number]
export type CameraPose = { position: Vec3; target: Vec3; up: Vec3; zoom: number }
export type SavedCamera = CameraPose & { view: string }
export function readCamera(value: string | null, view: string): SavedCamera | null {
  try {
    const camera = JSON.parse(value ?? 'null') as SavedCamera | null
    return camera?.view === view && Number.isFinite(camera.zoom) && camera.zoom > 0
      && [camera.position, camera.target, camera.up].every(v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite)) ? camera : null
  } catch { return null }
}
export type Playback = { clip: string | null; playing: boolean; speed: number; time: number; duration: number; started: number }
export type ProportionAdjustment = { part_names: string[]; scale: number; offset: Vec3; height_m: number }
export type PartTransform = { offset: Vec3; rotation: Vec3; scale: number }
export type PartInspection = { selected: string[]; hidden: string[]; solo: string | null; colors: boolean
  transforms: Record<string, PartTransform>; focus?: [Vec3, Vec3] }
export type ReferenceOverlay = { url: string; opacity: number; height_m: number; horizontal: number; floor: number }

const PART_COLORS = [0x59c7f0, 0xe8b86c, 0xcf9af5, 0x89d8a3, 0xf08b99, 0x9eaeff, 0x80d7c9, 0xe9ce6f]

export function partColor(id: string) { return PART_COLORS[Number(id.slice(5)) % PART_COLORS.length] ?? PART_COLORS[0] }

/** Shared clocks preserve animation phase when the compared clips have different durations. */
export function playbackTime(state: Playback, now: number, duration = state.duration) {
  if (state.duration <= 0 || duration <= 0) return 0
  const elapsed = state.time + (state.playing ? Math.max(0, now - state.started) / 1000 * state.speed : 0)
  const time = state.playing ? elapsed % state.duration : Math.max(0, Math.min(state.duration, elapsed))
  return time / state.duration * duration
}

type Change = 'camera' | 'playback' | 'bounds' | 'skeleton'
export class ModelViewerSync {
  camera: CameraPose | null = null
  playback: Playback | null = null
  skeleton = false
  private sizes = new Map<string, { size: Vec3; center?: Vec3 }>()
  private listeners = new Set<(source: string, kind: Change) => void>()

  subscribe(listener: (source: string, kind: Change) => void) {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }
  private emit(source: string, kind: Change) { this.listeners.forEach(listener => listener(source, kind)) }
  setCamera(source: string, pose: CameraPose) { this.camera = pose; this.emit(source, 'camera') }
  setPlayback(source: string, playback: Playback) { this.playback = playback; this.emit(source, 'playback') }
  setSkeleton(source: string, value: boolean) { this.skeleton = value; this.emit(source, 'skeleton') }
  setSize(source: string, size: Vec3, center?: Vec3) { this.sizes.set(source, { size, center }); this.emit(source, 'bounds') }
  remove(source: string) { this.sizes.delete(source); this.emit(source, 'bounds') }
  get size(): Vec3 {
    const sizes = [...this.sizes.values()]
    return this.worldBounds?.size ?? [0, 1, 2].map(axis => Math.max(.001, ...sizes.map(value => value.size[axis]))) as Vec3
  }
  get worldBounds() {
    const values = [...this.sizes.values()].filter(value => value.center !== undefined)
    if (!values.length) return undefined
    const low = [0, 1, 2].map(axis => Math.min(...values.map(value => value.center![axis] - value.size[axis] / 2)))
    const high = [0, 1, 2].map(axis => Math.max(...values.map(value => value.center![axis] + value.size[axis] / 2)))
    return { center: low.map((v, axis) => (v + high[axis]) / 2) as Vec3, size: low.map((v, axis) => high[axis] - v) as Vec3 }
  }
}

export function adjustmentHistory<T>(history: { values: T[]; index: number }, value: T) {
  const values = [...history.values.slice(0, history.index + 1), value].slice(-50)
  return { values, index: values.length - 1 }
}
