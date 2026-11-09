import { ArrowRight } from 'lucide-react'
import { EFFECTS } from '../pixel-effects'
import PixelEffectCanvas from './PixelEffectCanvas'
import './game-effects.css'

const examples = EFFECTS.filter(effect => ['arcane/portal', 'ice/frost-nova', 'fire/campfire'].includes(effect.id))

export default function GameEffectsPage({ onOpenPixel }: { onOpenPixel: () => void }) {
  return <section className="game-effects-page">
    <header className="game-effects-heading">
      <h1>游戏特效</h1>
      <p>选择特效类别，预览效果并加入游戏项目。</p>
    </header>
    <section aria-labelledby="effect-families-title">
      <h2 id="effect-families-title">特效分类</h2>
      <button type="button" className="effect-family" aria-label="进入像素特效分类" onClick={onOpenPixel}>
        <span className="effect-family-copy">
          <span className="effect-family-title"><strong>像素特效</strong><small>{EFFECTS.length} 款</small></span>
          <span className="effect-family-description">传送、命中、拾取与环境动画。调整配色和播放速度，导出透明精灵图。</span>
          <span className="effect-family-link">进入分类 <ArrowRight size={15} /></span>
        </span>
        <span className="effect-family-art" aria-hidden="true">
          {examples.map(effect => <span className="effect-sample" key={effect.id}>
            <PixelEffectCanvas effect={effect} active={false} thumbnail />
            <span>{effect.name}</span>
          </span>)}
        </span>
      </button>
    </section>
  </section>
}
