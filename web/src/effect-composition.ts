/** Editable effect projects contain data only. The same project drives preview, baking and AI drafts. */
export const EFFECT_LAYER_TYPES = { particles: '粒子', ring: '光环', glow: '辉光', arc: '弧光', lightning: '闪电' } as const
export type EffectLayerType = keyof typeof EFFECT_LAYER_TYPES
export type EffectLayer = {
  id: string; name: string; type: EffectLayerType; enabled: boolean
  start: number; duration: number; x: number; y: number; z: number
  color: string; end_color: string; opacity: number; blend: 'add' | 'normal'
  count: number; emission: 'burst' | 'continuous'; size: number; end_size: number
  speed: number; direction: number; spread: number; gravity: number; rotation: number
}
export type EffectComposition = {
  version: 1; name: string; dimension: '2d' | '3d'; style: 'pixel' | 'smooth'
  duration: number; loop: boolean; layers: EffectLayer[]
}
export type EffectDraft = { composition: EffectComposition; summary: string; prompt: string }
export const CUSTOM_EFFECT_ID = 'custom/composed'
export const MAX_EFFECT_LAYERS = 12
export const MAX_EFFECT_PARTICLES = 640
export const LAYER_NUMBER_LIMITS = {
  start: [0, 6], duration: [.1, 6], x: [-100, 100], y: [-100, 100], z: [-100, 100],
  opacity: [0, 1], count: [1, 120], size: [1, 64], end_size: [0, 128], speed: [0, 180],
  direction: [-180, 180], spread: [0, 360], gravity: [-240, 240], rotation: [-720, 720],
} as const

export function newEffectLayer(type: EffectLayerType, id: string): EffectLayer {
  return { id, name: EFFECT_LAYER_TYPES[type], type, enabled: true, start: 0, duration: 1.5,
    x: 0, y: 0, z: 0, color: '#c69bff', end_color: '#ffcde9', opacity: .9, blend: 'add',
    count: 32, emission: 'burst', size: type === 'particles' ? 5 : type === 'lightning' ? 3 : 16,
    end_size: type === 'particles' ? 0 : type === 'lightning' ? 1 : 80,
    speed: 70, direction: -90, spread: 360, gravity: 20, rotation: type === 'arc' ? 160 : 0 }
}
export function newEffectComposition(): EffectComposition {
  return { version: 1, name: '我的特效', dimension: '2d', style: 'smooth', duration: 2, loop: false,
    layers: [newEffectLayer('particles', 'particles'), { ...newEffectLayer('ring', 'ring'), duration: .8, opacity: .65 }] }
}

/** Validate imported / stored projects before allocating any canvases or GPU objects. */
export function readEffectComposition(raw: unknown): EffectComposition | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const c = raw as Record<string, unknown>
  if (c.version !== 1 || typeof c.name !== 'string' || !c.name.trim() || c.name.length > 60
    || !['2d', '3d'].includes(c.dimension as string) || !['pixel', 'smooth'].includes(c.style as string)
    || (c.dimension === '3d' && c.style !== 'smooth') || typeof c.loop !== 'boolean'
    || typeof c.duration !== 'number' || !Number.isFinite(c.duration) || c.duration < .5 || c.duration > 6
    || !Array.isArray(c.layers) || c.layers.length > MAX_EFFECT_LAYERS) return null
  const layers: EffectLayer[] = [], ids = new Set<string>()
  let particles = 0
  for (const rawLayer of c.layers) {
    if (!rawLayer || typeof rawLayer !== 'object' || Array.isArray(rawLayer)) return null
    const l = rawLayer as EffectLayer
    if (typeof l.id !== 'string' || !/^[A-Za-z0-9_-]{1,48}$/.test(l.id) || ids.has(l.id)
      || typeof l.name !== 'string' || !l.name.trim() || l.name.length > 40
      || !Object.hasOwn(EFFECT_LAYER_TYPES, l.type) || typeof l.enabled !== 'boolean'
      || !['add', 'normal'].includes(l.blend) || !['burst', 'continuous'].includes(l.emission)
      || typeof l.color !== 'string' || !/^#[\da-f]{6}$/i.test(l.color)
      || typeof l.end_color !== 'string' || !/^#[\da-f]{6}$/i.test(l.end_color)) return null
    for (const [key, [min, max]] of Object.entries(LAYER_NUMBER_LIMITS)) {
      const v = l[key as keyof typeof LAYER_NUMBER_LIMITS]
      if (typeof v !== 'number' || !Number.isFinite(v) || v < min || v > max) return null
    }
    if (!Number.isInteger(l.count) || l.start + l.duration > c.duration + .00001) return null
    if (l.type === 'particles') particles += l.count
    if (particles > MAX_EFFECT_PARTICLES) return null
    ids.add(l.id)
    // Fixed field order makes saved recipe comparisons independent of JSON property order.
    layers.push({ id: l.id, name: l.name.trim(), type: l.type, enabled: l.enabled, start: l.start, duration: l.duration,
      x: l.x, y: l.y, z: l.z, color: l.color.toLowerCase(), end_color: l.end_color.toLowerCase(),
      opacity: l.opacity, blend: l.blend, count: l.count, emission: l.emission, size: l.size,
      end_size: l.end_size, speed: l.speed, direction: l.direction, spread: l.spread, gravity: l.gravity, rotation: l.rotation })
  }
  return { version: 1, name: c.name.trim(), dimension: c.dimension as '2d' | '3d', style: c.style as 'pixel' | 'smooth',
    duration: c.duration, loop: c.loop, layers }
}

export function resizeEffectDuration(composition: EffectComposition, duration: number): EffectComposition {
  duration = Math.max(.5, Math.min(6, duration))
  return { ...composition, duration, layers: composition.layers.map(layer => {
    const start = Math.min(layer.start, duration - .1)
    return { ...layer, start, duration: Math.max(.1, Math.min(layer.duration, duration - start)) }
  }) }
}

export function updateEffectLayer(composition: EffectComposition, id: string, patch: Partial<EffectLayer>): EffectComposition {
  return { ...composition, layers: composition.layers.map(layer => {
    if (layer.id !== id) return layer
    const next = { ...layer, ...patch }
    next.start = Math.max(0, Math.min(composition.duration - .1, next.start))
    next.duration = Math.max(.1, Math.min(composition.duration - next.start, next.duration))
    return next
  }) }
}

function hash(seed: number, n: number) {
  let v = Math.imul(seed ^ n, 0x45d9f3b)
  v = Math.imul(v ^ v >>> 16, 0x45d9f3b)
  return ((v ^ v >>> 16) >>> 0) / 4294967296
}
export function layerSeed(seed: number, id: string): number {
  for (const ch of id) seed = Math.imul(seed ^ ch.charCodeAt(0), 16777619)
  return seed >>> 0
}
export function layerProgress(layer: EffectLayer, time: number): number | null {
  if (!layer.enabled || time < layer.start || time >= layer.start + layer.duration) return null
  return (time - layer.start) / layer.duration
}
export const layerAlpha = (progress: number) => Math.min(1, progress / .08) * Math.max(0, 1 - progress) ** .7

/** Time is absolute: scrubbing and baking give the same deterministic particle positions. */
export function sampleEffectParticle(layer: EffectLayer, index: number, time: number, seed: number) {
  const progress = layerProgress(layer, time)
  if (progress === null) return null
  const r = (n: number) => hash(seed, index * 11 + n)
  const birth = layer.emission === 'continuous' ? index / layer.count * layer.duration : r(0) * .06 * layer.duration
  let age = time - layer.start - birth
  const life = layer.duration * (layer.emission === 'continuous' ? .45 : .85 + r(1) * .09)
  if (layer.emission === 'continuous') age = (age % layer.duration + layer.duration) % layer.duration
  if (age < 0 || age >= life) return null
  const p = age / life, angle = (layer.direction + (r(2) - .5) * layer.spread) * Math.PI / 180
  const speed = layer.speed * (.55 + r(3) * .45)
  return { x: layer.x + Math.cos(angle) * speed * age,
    y: layer.y + Math.sin(angle) * speed * age + .5 * layer.gravity * age * age,
    z: layer.z + (r(4) - .5) * speed * age, progress: p,
    size: layer.size + (layer.end_size - layer.size) * p,
    alpha: layer.opacity * Math.min(1, p / .05) * (1 - p) ** 1.4 }
}
