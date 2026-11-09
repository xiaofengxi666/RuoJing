export type EffectModule = { meta: { size: [number, number]; origin: [number, number]; duration: number; loop: boolean; fps: number } }
export type Frame = { w: number; h: number; color: Uint32Array; light: Uint32Array }
export type EffectInstance = { readonly t: number; update(dt: number): void; draw(frame: Frame): void }
export function createFrame(width: number, height: number): Frame
export function clearFrame(frame: Frame): void
export function composite(frame: Frame, output: Uint8ClampedArray, background: null): void
export function createFx(module: EffectModule, options: { x: number; y: number; seed: number; flip: boolean; palette?: string[] }): EffectInstance
export const portal: EffectModule, rune: EffectModule, heal: EffectModule, campfire: EffectModule, frost: EffectModule,
  slash: EffectModule, hit: EffectModule, collect: EffectModule, lightning: EffectModule, feather: EffectModule,
  blackhole: EffectModule, fireflies: EffectModule
