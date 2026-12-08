import { useState } from 'react'
import { API_BASE } from '../../api'
import type { CanvasDraftNode, CanvasNode, CanvasRecipe } from '../../types'
import { recipeText, recipeTiers, type DesignDoc, type DesignEditor } from '../../canvas-design'
import { draftKey, sameDraftValue } from '../../drafts'
import { useDraft } from '../../useDraft'
import { useUnsavedWorkspace } from '../../useWorkspaceRouter'
import { useConfirm } from '../shared/ConfirmDialog'
import DesignGames from './DesignGames'

type Props = { pid: string; doc: DesignDoc; mutate: DesignEditor; add: (draft: CanvasDraftNode) => CanvasNode }
type Rule = Extract<CanvasNode, { type: 'rule' }>
type Amount = { name: string; quantity: number | null }
type RecipeFields = { ingredients: Amount[]; product: Amount }
type RecipeDraft = RecipeFields & { base: unknown }
const blankDraft = () => null
const blankAmount = () => ({ name: '', quantity: 1 })
const blankRecipe = { ingredients: [blankAmount()], product: blankAmount() }
function isAmount(value: unknown): value is Amount {
  if (!value || typeof value !== 'object') return false
  const amount = value as Partial<Amount>
  return typeof amount.name === 'string' && (amount.quantity === null || Number.isFinite(amount.quantity))
}
function isRecipeDraft(value: unknown): value is RecipeDraft {
  if (!value || typeof value !== 'object') return false
  const draft = value as Partial<RecipeDraft>
  return 'base' in draft && isAmount(draft.product) && Array.isArray(draft.ingredients)
    && draft.ingredients.length > 0 && draft.ingredients.length <= 60 && draft.ingredients.every(isAmount)
}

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
function RecipeForm({ pid, node, doc, mutate, add, select }: Props & { node?: Rule; select: (id: string) => void }) {
  const saved = node?.data.recipe ?? null
  const confirm = useConfirm()
  const local = useDraft<RecipeDraft | null>(draftKey(API_BASE || location.origin, pid, 'canvas', 'recipe:' + (node?.id ?? 'new')), blankDraft, isRecipeDraft)
  const { ingredients, product } = local.value ?? saved ?? blankRecipe
  const changed = !!local.value && !sameDraftValue({ ingredients, product }, saved ?? blankRecipe)
  const remoteChanged = changed && !sameDraftValue(local.value?.base, saved)
  useUnsavedWorkspace(changed && !!local.warning)
  const canvasFull = !node && doc.nodes.length >= 400
  const valid = [...ingredients, product].every(
    v => v.name.trim() && v.quantity !== null && Number.isSafeInteger(v.quantity) && v.quantity > 0 && v.quantity <= 1000000
  )
  function edit(fields: RecipeFields) {
    const existing = local.capture()
    if (sameDraftValue(fields, saved ?? blankRecipe)) local.clearIfUnchanged(existing)
    else local.setValue({ ...fields, base: existing ? existing.value?.base : saved })
  }
  async function save() {
    const draft = local.capture()
    if (!valid || !changed || !draft || canvasFull) return
    if (remoteChanged && !await confirm('画布中的配方有更新。确定用本机草稿覆盖当前配方吗？')) return
    if (local.capture()?.id !== draft.id) return
    const clean = (v: Amount): CanvasRecipe['product'] => ({ name: v.name.trim(), quantity: v.quantity ?? 0 })
    const recipe: CanvasRecipe = {
      ingredients: ingredients.map(clean),
      product: clean(product),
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
    local.clearIfUnchanged(draft)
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
            value={v.quantity ?? ''}
            onChange={e => change({ ...v, quantity: e.target.value === '' ? null : e.target.valueAsNumber })}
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
      <fieldset disabled={!local.ready}>
        <legend>材料</legend>
        {ingredients.map((v, i) => (
          <div className="cv-recipe-amount" key={i}>
            {amount(
              v,
              a => edit({ ingredients: ingredients.map((old, j) => j === i ? a : old), product }),
              '材料 ' + (i + 1)
            )}
            <button
              className="btn"
              aria-label={'移除材料 ' + (i + 1)}
              disabled={ingredients.length === 1}
              onClick={() => edit({ ingredients: ingredients.filter((_, j) => i !== j), product })}
            >
              移除
            </button>
          </div>
        ))}
        <button
          className="btn"
          disabled={ingredients.length >= 60}
          onClick={() => edit({ ingredients: [...ingredients, blankAmount()], product })}
        >
          添加材料
        </button>
      </fieldset>
      <fieldset disabled={!local.ready}>
        <legend>产物</legend>
        <div className="cv-recipe-amount">{amount(product, value => edit({ ingredients, product: value }), '产物名称')}</div>
      </fieldset>
      {changed && <p className="cv-design-hint" role="status">{local.warning || (local.writing ? '正在保存本机草稿…' : remoteChanged
        ? '画布中的配方已更新，本机仍保留草稿。' : '本机草稿会保留，保存配方后写入画布。')}</p>}
      {canvasFull && <p className="cv-design-hint">画布已有 400 个节点，请移除节点后再创建配方。</p>}
      <div>
        <button className="btn primary" disabled={!local.ready || !valid || !changed || canvasFull} onClick={() => void save()}>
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
