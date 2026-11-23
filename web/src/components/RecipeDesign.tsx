import { useState } from 'react'
import type { CanvasDraftNode, CanvasNode, CanvasRecipe } from '../types'
import { recipeText, recipeTiers, type DesignDoc, type DesignEditor } from '../canvas-design'
import DesignGames from './DesignGames'

type Props = { doc: DesignDoc; mutate: DesignEditor; add: (draft: CanvasDraftNode) => CanvasNode }
type Rule = Extract<CanvasNode, { type: 'rule' }>
type Amount = CanvasRecipe['product']
export default function RecipeDesign(props: Props) {
  const recipes = props.doc.nodes.filter((n): n is Rule => n.type === 'rule' && !!n.data.recipe)
  const [id, select] = useState(recipes[0]?.id ?? '')
  const node = recipes.find((n) => n.id === id)
  return (
    <section className="cv-design-fields">
      {!!recipes.length && <RecipeTree recipes={recipes} selected={node?.id} select={select} />}
      <label>
        选择配方
        <select value={node?.id ?? ''} onChange={(e) => select(e.target.value)}>
          <option value="">新配方</option>
          {recipes.map((n) => (
            <option key={n.id} value={n.id}>
              {n.name}
            </option>
          ))}
        </select>
      </label>
      <RecipeForm key={node?.id ?? 'new'} {...props} node={node} select={select} />
    </section>
  )
}
function RecipeForm({ node, doc, mutate, add, select }: Props & { node?: Rule; select: (id: string) => void }) {
  const saved = node?.data.recipe
  const [ingredients, setIngredients] = useState<Amount[]>(saved?.ingredients ?? [{ name: '', quantity: 1 }])
  const [product, setProduct] = useState<Amount>(saved?.product ?? { name: '', quantity: 1 })
  const valid = [...ingredients, product].every(
    (v) => v.name.trim() && Number.isSafeInteger(v.quantity) && v.quantity > 0 && v.quantity <= 1000000
  )
  function save() {
    const recipe = {
      ingredients: ingredients.map((v) => ({ ...v, name: v.name.trim() })),
      product: { ...product, name: product.name.trim() }
    }
    if (node)
      mutate((d) => ({
        ...d,
        nodes: d.nodes.map((n) =>
          n.id === node.id && n.type === 'rule' ? { ...n, data: { ...n.data, recipe } } : n
        )
      }))
    else
      select(
        add({
          type: 'rule',
          name: recipe.product.name.slice(0, 38) + '配方',
          data: { when: '执行合成', then: '按配方消耗材料并获得产物', enabled: true, recipe }
        }).id
      )
  }
  function amount(v: Amount, change: (a: Amount) => void, label: string) {
    return (
      <>
        <label>
          {label}
          <input
            list="cv-recipe-items"
            value={v.name}
            maxLength={60}
            onChange={(e) => change({ ...v, name: e.target.value })}
          />
        </label>
        <label>
          数量
          <input
            aria-label={label + '数量'}
            type="number"
            min={1}
            max={1000000}
            step={1}
            value={Number.isFinite(v.quantity) ? v.quantity : ''}
            onChange={(e) => change({ ...v, quantity: e.target.valueAsNumber })}
          />
        </label>
      </>
    )
  }
  return (
    <>
      <datalist id="cv-recipe-items">
        {doc.nodes
          .filter((n) => n.type === 'entity' && !n.data.character)
          .map((n) => (
            <option key={n.id} value={n.name} />
          ))}
      </datalist>
      <fieldset>
        <legend>材料</legend>
        {ingredients.map((v, i) => (
          <div className="cv-recipe-amount" key={i}>
            {amount(
              v,
              (a) => setIngredients((all) => all.map((old, j) => (j === i ? a : old))),
              '材料 ' + (i + 1)
            )}
            <button
              className="btn"
              aria-label={'移除材料 ' + (i + 1)}
              disabled={ingredients.length === 1}
              onClick={() => setIngredients((all) => all.filter((_, j) => i !== j))}
            >
              移除
            </button>
          </div>
        ))}
        <button
          className="btn"
          disabled={ingredients.length >= 60}
          onClick={() => setIngredients((all) => [...all, { name: '', quantity: 1 }])}
        >
          添加材料
        </button>
      </fieldset>
      <fieldset>
        <legend>产物</legend>
        <div className="cv-recipe-amount">{amount(product, setProduct, '产物名称')}</div>
      </fieldset>
      <div>
        <button className="btn primary" disabled={!valid} onClick={save}>
          保存配方
        </button>
      </div>
      {node && <DesignGames doc={doc} id={node.id} mutate={mutate} />}
    </>
  )
}

const TIERS = [
  ['raw', '原材料', '只作为材料，需要采集或购买'],
  ['intermediate', '中间产物', '由配方产出，再用于其他配方'],
  ['final', '最终产物', '合成链的终点']
] as const

/** 三栏合成树：点击产物查看并编辑产出它的配方。 */
function RecipeTree({ recipes, selected, select }: { recipes: Rule[]; selected?: string; select: (id: string) => void }) {
  const tiers = recipeTiers(recipes)
  const byId = new Map(recipes.map((r) => [r.id, r]))
  return (
    <div className="cv-recipe-tree" role="group" aria-label="合成配方树">
      {TIERS.map(([tier, title, hint]) => (
        <section key={tier} data-tier={tier}>
          <header>
            <strong>{title}</strong>
            <small>{hint}</small>
          </header>
          {!tiers[tier].length && <p className="cv-design-hint">暂无</p>}
          {tiers[tier].map((item) => {
            const makers = (tiers.makers.get(item) ?? []).flatMap((id) => byId.get(id) ?? [])
            const uses = tiers.uses.get(item)?.length ?? 0
            const usage = uses ? `用于 ${uses} 个配方` : ''
            if (!makers.length)
              return (
                <div key={item} className="cv-recipe-item" data-tier={tier}>
                  <strong>{item}</strong>
                  {usage && <small>{usage}</small>}
                </div>
              )
            return makers.map((r) => (
              <button
                key={item + ':' + r.id}
                type="button"
                className="cv-recipe-item"
                data-tier={tier}
                aria-pressed={r.id === selected}
                aria-label={'查看配方：' + r.name}
                onClick={() => select(r.id)}
              >
                <strong>{item}</strong>
                <small>{recipeText(r.data.recipe!)}</small>
                {usage && <small>{usage}</small>}
              </button>
            ))
          })}
        </section>
      ))}
    </div>
  )
}
