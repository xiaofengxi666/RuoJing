import type { CanvasDoc, CanvasNode, CanvasRecipe } from './types.ts'

export type DesignDoc = Pick<CanvasDoc, 'nodes' | 'edges' | 'removed'>
export type DesignEditor = (change: (doc: DesignDoc) => DesignDoc, key?: string) => void

/** Keep design links pointing at their copied nodes, or remove links outside the retained graph. */
export function remapDesign(node: CanvasNode, resolve: (id: string) => string | undefined): CanvasNode {
  if (node.type === 'level' && node.data.location?.quest_id) {
    const location = node.data.location, quest_id = resolve(location.quest_id!) ?? null
    return quest_id === location.quest_id ? node : { ...node, data:{ ...node.data, location:{ ...location, quest_id } } }
  }
  if (node.type === 'rule' && node.data.quest) {
    const quest = node.data.quest
    const next = quest.next.flatMap((id) => resolve(id) ?? [])
    if (next.length === quest.next.length && next.every((id, i) => id === quest.next[i])) return node
    return { ...node, data: { ...node.data, quest: { ...quest, next } } }
  }
  if (node.type !== 'entity' || !node.data.character) return node
  const card = node.data.character
  const portrait = card.portrait ? (resolve(card.portrait) ?? null) : null
  const relations = card.relations.flatMap((r) => {
    const target = resolve(r.target)
    return target ? [{ ...r, target }] : []
  })
  if (
    portrait === card.portrait &&
    relations.length === card.relations.length &&
    relations.every((r, i) => r.target === card.relations[i].target)
  )
    return node
  return { ...node, data: { ...node.data, character: { ...card, portrait, relations } } }
}

export function recipeText(recipe: CanvasRecipe) {
  const amount = (i: CanvasRecipe['product']) => i.quantity + ' × ' + i.name
  return recipe.ingredients.map(amount).join(' + ') + ' → ' + amount(recipe.product)
}

export const questLanes = { main: '主线', side: '支线', hidden: '隐藏' } as const

export function reconcilePortraits(before: DesignDoc, after: DesignDoc): DesignDoc {
  if (before.edges === after.edges) return after
  const images = new Set(after.nodes.filter((n) => n.type === 'image').map((n) => n.id))
  const previous = new Set(before.edges.filter((e) => e.kind !== 'dependency').map((e) => e.from + ':' + e.to))
  const inputs = new Map<string, string[]>()
  for (const edge of after.edges)
    if (edge.kind !== 'dependency' && images.has(edge.from)) {
      const list = inputs.get(edge.to) ?? []
      list.push(edge.from)
      inputs.set(edge.to, list)
    }
  return {
    ...after,
    nodes: after.nodes.map((n) => {
      if (n.type !== 'entity' || !n.data.character) return n
      const card = n.data.character,
        sources = inputs.get(n.id) ?? []
      const portrait =
        card.portrait && sources.includes(card.portrait)
          ? card.portrait
          : (sources.find((id) => !previous.has(id + ':' + n.id)) ?? null)
      return portrait === card.portrait ? n : { ...n, data: { ...n.data, character: { ...card, portrait } } }
    })
  }
}
