import { ArrowRight } from 'lucide-react'
import { ARENA_SKILLS, EFFECT_FAMILIES, type EffectFamily } from '../pixel-effects'
import PixelEffectCanvas from './PixelEffectCanvas'
import './game-effects.css'

const SAMPLES: Record<EffectFamily, string[]> = { pixel: ['arcane/portal', 'ice/frost-nova', 'fire/campfire'], '2d': ['ruojing/star-bloom', 'ruojing/moon-crystal', 'ruojing/shield-hit'], '3d': ['ruojing/frost-spikes', 'ruojing/spirit-crystal', 'ruojing/astral-orb'], own: ['ruojing/meteor-strike', 'ruojing/spirit-aura', 'ruojing/star-shield'] }

export default function GameEffectsPage({ onOpen, onArena }: { onOpen: (family: EffectFamily) => void; onArena: () => void }) {
  return <section className="game-effects-page">
    <header className="game-effects-heading">
      <h1>游戏特效</h1>
      <p>选择特效类别，预览效果并加入游戏项目。</p>
    </header>
    <section aria-labelledby="effect-families-title">
      <h2 id="effect-families-title">特效分类</h2>
      <div className="effect-families">
        {(Object.keys(EFFECT_FAMILIES) as EffectFamily[]).map(family => {
          const { name, summary, effects } = EFFECT_FAMILIES[family], examples = effects.filter(effect => SAMPLES[family].includes(effect.id))
          return <button key={family} type="button" className={`effect-family family-${family}`} aria-label={`进入${name}分类`} onClick={() => onOpen(family)}>
            <span className="effect-family-copy">
              <span className="effect-family-title"><strong>{name}</strong><small>{effects.length} 款</small></span>
              <span className="effect-family-description">{summary}</span>
              <span className="effect-family-link">进入分类 <ArrowRight size={15} /></span>
            </span>
            <span className="effect-family-art" aria-hidden="true">
              {examples.map(effect => <span className="effect-sample" key={effect.id}>
                <PixelEffectCanvas effect={effect} active={false} thumbnail />
                <span>{effect.name}</span>
              </span>)}
            </span>
          </button>
        })}
      </div>
    </section>
    <section aria-labelledby="effect-arena-title">
      <h2 id="effect-arena-title">试招</h2>
      <button type="button" className="effect-family family-arena" aria-label="进入特效训练场" onClick={onArena}>
        <span className="effect-family-copy">
          <span className="effect-family-title"><strong>特效训练场</strong><small>{ARENA_SKILLS.length} 招</small></span>
          <span className="effect-family-description">在可转动镜头的立体场地里对着靶子释放 3D 攻击特效，连招、慢放，并调节命中时的镜头震动、顿帧、闪光、速度线与伤害数字。</span>
          <span className="effect-family-link">进入训练场 <ArrowRight size={15} /></span>
        </span>
        <span className="effect-family-art" aria-hidden="true">
          {ARENA_SKILLS.slice(0, 3).map(effect => <span className="effect-sample" key={effect.id}>
            <PixelEffectCanvas effect={effect} active={false} thumbnail />
            <span>{effect.name}</span>
          </span>)}
        </span>
      </button>
    </section>
  </section>
}
