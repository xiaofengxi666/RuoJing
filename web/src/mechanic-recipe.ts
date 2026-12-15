import type { components } from './generated/creator-api'

export type Recipe = Required<components['schemas']['MechanicRequest']>
type Gene = Pick<components['schemas']['Gene'], 'id' | 'families'>
type PortableRecipe = {
  format: 'ruojing.mechanics.v1'
  gameplay_revision: string
  recipe: Omit<Recipe, 'expected_revision'>
}

export const maxRecipeBytes = 16384

export function exportRecipe(values: Recipe, gameplay_revision: string) {
  // Explicit allow-list keeps project identifiers and temporary URLs out of the file.
  const { mode, family, intent, genes, seed, limit, period, delay, seconds } = values
  const recipe: PortableRecipe = {
    format: 'ruojing.mechanics.v1', gameplay_revision,
    recipe: { mode, family, intent, genes, seed, limit, period, delay, seconds },
  }
  return JSON.stringify(recipe, null, 2) + '\n'
}

function exactFields(value: unknown, keys: string[]) {
  return !!value && typeof value === 'object' && !Array.isArray(value)
    && keys.length === Object.keys(value).length && keys.every(k => Object.hasOwn(value, k))
}

export function readRecipe(text: string, teaching: boolean, catalog: Gene[]): PortableRecipe {
  if (new TextEncoder().encode(text).length > maxRecipeBytes) throw Error('玩法配方不能超过 16 KiB。')
  let data: PortableRecipe
  try { data = JSON.parse(text) } catch { throw Error('无法读取 JSON，请使用若境导出的玩法配方。') }
  if (!exactFields(data, ['format', 'gameplay_revision', 'recipe']) || data.format !== 'ruojing.mechanics.v1'
      || typeof data.gameplay_revision !== 'string' || !/^[0-9a-f]{64}$/.test(data.gameplay_revision)
      || !exactFields(data.recipe, ['mode', 'family', 'intent', 'genes', 'seed', 'limit', 'period', 'delay', 'seconds']))
    throw Error('配方格式或版本不匹配，请使用若境导出的玩法配方。')
  const { mode, family, intent, genes, seed, limit, period, delay, seconds } = data.recipe
  if (!['invent', 'compose', 'teach'].includes(mode) || !['ice', 'trail', 'lights', 'pulse'].includes(family)
      || typeof intent !== 'string' || intent.length > 600 || (mode === 'compose' ? !!intent : !intent.trim())
      || !Array.isArray(genes) || genes.length > 10 || new Set(genes).size !== genes.length
      || (mode !== 'compose' && genes.length > 0)
      || genes.some(id => !catalog.some(g => g.id === id && g.families.includes(family)))
      || ![seed, limit, period, delay, seconds].every(Number.isInteger)
      || seed < 0 || seed > 4294967295 || limit < 4 || limit > 14 || period < 2 || period > 4
      || delay < 1 || delay > 4 || seconds < 5 || seconds > 120)
    throw Error('请检查配方的玩法、机制兼容性、目标和数值范围。')
  if ((mode === 'teach') !== teaching)
    throw Error('请在「' + (teaching ? '玩法基因库' : '逆向关卡') + '」中导入这份配方。')
  return data
}

export function matchingIdea(ideas: { gameplay_revision: string }[], expected?: string) {
  return expected ? ideas.findIndex(idea => idea.gameplay_revision === expected) : -1
}
