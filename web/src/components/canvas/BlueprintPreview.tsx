import type { BlueprintPreview as BlueprintPreviewData } from '../../canvas-blueprint'
import './blueprint-preview.css'

type Props = {
  blueprint: BlueprintPreviewData
  compact?: boolean
  onSelectNode?: (nodeId: string) => void
}

export default function BlueprintPreview({ blueprint, compact, onSelectNode }: Props) {
  return (
    <div className={'bp-preview' + (compact ? ' compact' : '')}>
      <div className="bp-head">
        <h3>{blueprint.gameTitle} · 蓝图预演</h3>
        <div className="bp-counts">
          <span>角色 {blueprint.counts.characters}</span>
          <span>关卡 {blueprint.counts.levels}</span>
          <span>规则 {blueprint.counts.rules}</span>
          <span>数值 {blueprint.counts.params}</span>
          <span>界面 {blueprint.counts.ui}</span>
        </div>
      </div>
      <div className="bp-lanes" role="region" aria-label="游戏主循环三栏泳道">
        {blueprint.phases.map(phase => (
          <section key={phase.id} className="bp-lane">
            <div className="bp-lane-head">
              <strong>{phase.title}</strong>
              <small>{phase.hint}</small>
            </div>
            <div className="bp-lane-list">
              {phase.items.map(item => {
                const clickable = !!(item.nodeId && onSelectNode)
                return clickable ? (
                  <button key={item.id} type="button" className="bp-item clickable" onClick={() => onSelectNode?.(item.nodeId!)}>
                    <div className="bp-item-top">
                      <strong>{item.title}</strong>
                      <em>{item.badge}</em>
                    </div>
                    <p>{item.subtitle}</p>
                  </button>
                ) : (
                  <div key={item.id} className="bp-item">
                    <div className="bp-item-top">
                      <strong>{item.title}</strong>
                      <em>{item.badge}</em>
                    </div>
                    <p>{item.subtitle}</p>
                  </div>
                )
              })}
            </div>
          </section>
        ))}
      </div>
      <div className="bp-ui-grid" role="region" aria-label="关键界面微缩草图">
        {blueprint.uiCards.map(card => (
          <article key={card.id} className="bp-ui-card">
            <header>
              <strong>{card.title}</strong>
              <span>{card.subtitle}</span>
            </header>
            <div className="bp-ui-wireframe">
              <ul>
                {card.elements.map((el, idx) => <li key={idx}>{el}</li>)}
              </ul>
              <span className="bp-ui-cta">{card.cta}</span>
            </div>
          </article>
        ))}
      </div>
    </div>
  )
}
