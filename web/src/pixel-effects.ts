import {
  portal, rune, heal, campfire, frost, slash, hit, collect, lightning, feather, blackhole, fireflies,
  createFrame, clearFrame, createFx, composite, type EffectModule,
} from './vendor/pixelfx/library.js'

export type PixelEffect = { id: string; name: string; category: string; module: EffectModule; description: string }
export const EFFECTS: PixelEffect[] = [
  { id: 'arcane/portal', name: '星环传送门', category: '魔法', module: portal, description: '旋转的光环与粒子向中心聚拢，为场景出口或传送点增加清晰的视觉提示。' },
  { id: 'arcane/rune-circle', name: '秘法符文阵', category: '魔法', module: rune, description: '沿地面缓慢旋转的符文，适合传送、召唤或持续生效的区域。' },
  { id: 'ice/frost-nova', name: '冰霜新星', category: '战斗', module: frost, description: '蓄力后向四周展开冰晶与霜环，适合角色的范围攻击。' },
  { id: 'fire/campfire', name: '温暖营火', category: '环境', module: campfire, description: '木柴、火舌、余烬与轻烟组成的循环营火，用于营地和休息区域。' },
  { id: 'melee/sword-slash', name: '月弧斩击', category: '战斗', module: slash, description: '快速掠过的弧形刀光与细小火花，用于近战出手瞬间。' },
  { id: 'holy/heal', name: '治愈微光', category: '魔法', module: heal, description: '柔和的光芒从角色脚下升起，表达恢复生命与获得祝福。' },
  { id: 'pickups/collect-burst', name: '星光拾取', category: '反馈', module: collect, description: '短促的闪光、光环和散开的星点，用于宝石、金币和奖励拾取。' },
  { id: 'impacts/hit-spark', name: '命中火花', category: '战斗', module: hit, description: '紧凑的瞬时火花，增强接触点的辨识度与命中反馈。' },
  { id: 'lightning/lightning-strike', name: '落雷', category: '战斗', module: lightning, description: '从上方落下的闪电和地面余光，用于雷击技能或天气事件。' },
  { id: 'holy/feather-burst', name: '飞羽祝福', category: '魔法', module: feather, description: '散开的羽毛与柔光，适合复苏、获得力量或完成重要目标。' },
  { id: 'shadow/black-hole', name: '虚空漩涡', category: '魔法', module: blackhole, description: '持续旋转的暗色涡流，适合异界入口与引力区域。' },
  { id: 'weather/fireflies', name: '林间萤火', category: '环境', module: fireflies, description: '轻盈漂浮的萤火光点，为安静的夜晚场景增加层次。' },
]
export const FX_PALETTES = {
  original: { label: '原始', colors: undefined, swatch: '#b3a1dc' },
  violet: { label: '月紫', colors: ['#181327', '#362349', '#594379', '#8970ba', '#b6a0e5', '#e2d1fa', '#fff6ff'], swatch: '#a68ad4' },
  frost: { label: '冰蓝', colors: ['#101c33', '#20345c', '#326a95', '#5ba3c1', '#91d9e8', '#c5f6f8', '#ffffff'], swatch: '#80bfd3' },
  gold: { label: '暖金', colors: ['#281723', '#58314a', '#895155', '#c58b5b', '#e9bd78', '#ffe3a8', '#fffae5'], swatch: '#dbb77c' },
}
export type EffectOptions = { palette: keyof typeof FX_PALETTES; speed: .5 | 1 | 1.5 | 2; mirror: boolean; seed: number }
export const DEFAULT_EFFECT_OPTIONS: EffectOptions = { palette: 'original', speed: 1, mirror: false, seed: 4 }
export type PixelEffectSheet = {
  format: 'pixelfx-spritesheet'; version: 1; effect_id: string; name: string;
  frame_width: number; frame_height: number; frames: number; columns: number;
  fps: 30; loop: boolean; origin: [number, number]; options: EffectOptions;
}

export function describeSheet(effect: PixelEffect, options: EffectOptions): PixelEffectSheet {
  const [width, height] = effect.module.meta.size
  const frames = Math.ceil(effect.module.meta.duration * 30 / options.speed)
  return { format: 'pixelfx-spritesheet', version: 1, effect_id: effect.id, name: effect.name,
    frame_width: width, frame_height: height, frames, columns: Math.ceil(Math.sqrt(frames * height / width)),
    fps: 30, loop: effect.module.meta.loop,
    origin: [options.mirror ? width - effect.module.meta.origin[0] : effect.module.meta.origin[0], effect.module.meta.origin[1]], options: { ...options } }
}

export function instantiateEffect(effect: PixelEffect, options: EffectOptions = DEFAULT_EFFECT_OPTIONS) {
  const { size, origin } = effect.module.meta
  const palette = FX_PALETTES[options.palette].colors
  return createFx(effect.module, { x: options.mirror ? size[0] - origin[0] : origin[0], y: origin[1],
    seed: options.seed, flip: options.mirror, ...(palette ? { palette } : {}) })
}

export function makePlayer(effect: PixelEffect, options: EffectOptions = DEFAULT_EFFECT_OPTIONS) {
  const frame = createFrame(...effect.module.meta.size), image = new ImageData(...effect.module.meta.size)
  const fx = instantiateEffect(effect, options)
  return { fx, draw(ctx: CanvasRenderingContext2D, x = 0, y = 0) {
    clearFrame(frame); fx.draw(frame); composite(frame, image.data, null); ctx.putImageData(image, x, y)
  } }
}

export async function renderSheet(effect: PixelEffect, options: EffectOptions, signal: AbortSignal, progress: (value: number) => void) {
  const meta = describeSheet(effect, options), canvas = document.createElement('canvas')
  canvas.width = meta.columns * meta.frame_width; canvas.height = Math.ceil(meta.frames / meta.columns) * meta.frame_height
  const context = canvas.getContext('2d')!
  const player = makePlayer(effect, options)
  try {
    for (let i = 0; i < meta.frames; i++) {
      signal.throwIfAborted()
      player.draw(context, i % meta.columns * meta.frame_width, Math.floor(i / meta.columns) * meta.frame_height)
      player.fx.update(options.speed / meta.fps)
      if (i % 10 === 0) { progress(Math.round(i / meta.frames * 100)); await new Promise<void>(resolve => requestAnimationFrame(() => resolve())) }
    }
    signal.throwIfAborted()
    const png = await canvasBlob(canvas)
    progress(100)
    return { png, meta }
  } finally { canvas.width = 0; canvas.height = 0 }
}

export function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('浏览器无法导出 PNG，请重试。')), 'image/png'))
}
export function blobBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('无法读取导出的 PNG'))
    reader.readAsDataURL(blob)
  })
}
export function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 3000)
}
export function sheetJson(meta: PixelEffectSheet, image: string) {
  return JSON.stringify({ ...meta, image, source: 'https://github.com/patch-gg/pixelfx', library_version: '0.3.0', license: 'MIT',
    attribution: 'Copyright (c) 2026 Patch; Copyright (c) 2026 Hugo Duprez' }, null, 2)
}
