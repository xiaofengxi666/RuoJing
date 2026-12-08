import { ArrowRight, ChevronRight, WandSparkles } from 'lucide-react'
import { ARENA_SKILLS, EFFECT_FAMILIES, type EffectFamily } from '../../pixel-effects'
import StudioPageHeading from '../shared/StudioPageHeading'
import './game-effects.css'

// 分类封面取自下列特效的实际渲染帧，训练场封面取自场内释放的「紫电斩」。
const COVER_EFFECT: Record<EffectFamily, string> = {
  pixel: 'arcane/portal',
  '2d': 'ruojing/shield-hit',
  '3d': 'ruojing/frost-spikes',
  own: 'ruojing/meteor-strike',
}

export default function GameEffectsPage({ onOpen, onArena }: { onOpen: (family: EffectFamily) => void; onArena: () => void }) {
  return <section className="game-effects-page">
    <StudioPageHeading className="game-effects-heading" icon={WandSparkles} title="游戏特效" description="预览和调整特效，保存到项目或导出透明精灵图。"/>
    <section aria-labelledby="effect-families-title">
      <h2 id="effect-families-title">特效分类</h2>
      <div className="effect-families">
        {(Object.keys(EFFECT_FAMILIES) as EffectFamily[]).map(family => {
          const { name, summary, effects } = EFFECT_FAMILIES[family]
          const example = effects.find(effect => effect.id === COVER_EFFECT[family])
          return <button key={family} type="button" className={`effect-family family-${family}`} aria-label={`进入${name}分类`} onClick={() => onOpen(family)}>
            <span className="effect-family-art" aria-hidden="true">
              <img src={`/effect-previews/${family}.webp`} alt="" />
              <span className="effect-sample-name">{example?.name}</span>
            </span>
            <span className="effect-family-copy">
              <span className="effect-family-title"><strong>{name}</strong><small>{effects.length} 款</small><ChevronRight size={16} aria-hidden="true"/></span>
              <span className="effect-family-description">{summary}</span>
            </span>
          </button>
        })}
      </div>
    </section>
    <section className="effect-arena-promo" aria-labelledby="effect-arena-title">
      <img className="effect-arena-cover" src="/effect-previews/arena.webp" alt="" />
      <div className="effect-arena-copy">
        <h2 id="effect-arena-title">特效训练场</h2>
        <p>在 3D 场景中试放 {ARENA_SKILLS.length} 招攻击特效，慢放连招，调整镜头震动与命中反馈。</p>
        <button type="button" className="family-arena" aria-label="进入特效训练场" onClick={onArena}>进入训练场 <ArrowRight size={15} aria-hidden="true"/></button>
      </div>
    </section>
  </section>
}
