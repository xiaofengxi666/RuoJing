import type { Asset, CanvasEffectData, CanvasEffectRecipe } from './types.ts'
import type { EffectOptions } from './pixel-effects.ts'
import { CUSTOM_EFFECT_ID, readEffectComposition } from './effect-composition.ts'

export const DEFAULT_CANVAS_EFFECT: CanvasEffectData = {
  effect_id: 'impacts/hit-spark', options: { palette: 'original', speed: 1, mirror: false, seed: 4 },
  description: '', asset_id: null, rendered: null, workbench: { background: 'dark' },
}

export function effectRecipeKey(recipe: CanvasEffectRecipe): string {
  const { palette, speed, mirror, seed } = recipe.options
  return JSON.stringify([recipe.effect_id, palette, speed, mirror, seed,
    recipe.effect_id === CUSTOM_EFFECT_ID ? readEffectComposition(recipe.composition) : null])
}

export function effectResultIsCurrent(data: CanvasEffectData): boolean {
  return !!data.asset_id && !!data.rendered && effectRecipeKey(data) === effectRecipeKey(data.rendered)
}

/** Only restore assets with complete, supported rendering parameters. */
export function effectDataFromAsset(asset: Asset): Pick<CanvasEffectData, 'effect_id' | 'options' | 'composition' | 'asset_id' | 'rendered'> | null {
  const sheet = asset.meta.pixel_effect as Record<string, unknown> | undefined
  if (asset.kind !== 'image' || !sheet || sheet.format !== 'pixelfx-spritesheet' || sheet.version !== 1
    || typeof sheet.effect_id !== 'string' || !/^[a-z-]+\/[a-z-]+$/.test(sheet.effect_id) || sheet.effect_id.length > 80) return null
  const options = sheet.options as EffectOptions | undefined
  if (!options || !['original', 'violet', 'frost', 'gold'].includes(options.palette)
    || ![.5, 1, 1.5, 2].includes(options.speed) || typeof options.mirror !== 'boolean'
    || !Number.isInteger(options.seed) || options.seed < 0 || options.seed > 2147483647) return null
  const composition = sheet.composition == null ? null : readEffectComposition(sheet.composition)
  if ((sheet.effect_id === CUSTOM_EFFECT_ID) !== !!composition || (sheet.composition != null && !composition)) return null
  if (composition && (sheet.style !== composition.style || sheet.dimension !== composition.dimension)) return null
  const recipe = { effect_id: sheet.effect_id, options: { palette: options.palette, speed: options.speed, mirror: options.mirror, seed: options.seed },
    ...(composition ? { composition } : {}) }
  return { ...recipe, composition, asset_id: asset.id, rendered: structuredClone(recipe) }
}
