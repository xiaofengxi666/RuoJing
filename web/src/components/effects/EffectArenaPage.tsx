import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, RotateCcw } from 'lucide-react'
import { ARENA_SKILLS, FX_PALETTES } from '../../pixel-effects'
import { ARENA_DEFAULTS, createArena, mountArena, type Arena, type ArenaSettings, type ArenaStats } from '../../effects-arena'
import './effect-arena.css'

type Palette = keyof typeof FX_PALETTES
type Draft = { settings: ArenaSettings; palette: Palette; seed: number }
type Level = 'shake' | 'hitstop' | 'punch' | 'flash' | 'knockback'
type Switch = 'lines' | 'numbers' | 'target' | 'drift' | 'auto'
const STORAGE = 'ruojing.effects-arena'
// 打击反馈的强度滑块：0 为关闭，1 为默认，最高 2 倍
const FEEDBACK: [Level, string, string][] = [
  ['shake', '镜头震动', '命中时镜头的抖动幅度'], ['hitstop', '顿帧', '命中瞬间画面停顿的时长'], ['punch', '镜头推近', '命中时镜头向前一冲再弹回'],
  ['flash', '全屏闪光', '命中时整屏泛起的亮光'], ['knockback', '靶子击退', '靶子被击退的距离与旋转'],
]
const EFFECTS: [Switch, string][] = [['lines', '速度线'], ['numbers', '伤害数字']]
const SCENE: [Switch, string][] = [['target', '显示靶子'], ['drift', '镜头漂移'], ['auto', '自动演示']]
const SPEEDS = [.1, .3, .5, 1]

function readDraft(): Draft {
  const draft: Draft = { settings: { ...ARENA_DEFAULTS }, palette: 'original', seed: 4 }
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE) || '{}')
    for (const [key] of FEEDBACK) if (typeof value.settings?.[key] === 'number' && value.settings[key] >= 0 && value.settings[key] <= 2) draft.settings[key] = value.settings[key]
    for (const [key] of [...EFFECTS, ...SCENE]) if (typeof value.settings?.[key] === 'boolean') draft.settings[key] = value.settings[key]
    if (SPEEDS.includes(value.settings?.speed)) draft.settings.speed = value.settings.speed
    if (value.palette in FX_PALETTES) draft.palette = value.palette
    if (Number.isInteger(value.seed) && value.seed >= 0 && value.seed <= 2147483647) draft.seed = value.seed
  } catch { /* 草稿损坏时用默认值 */ }
  return draft
}

// 特效训练场：在可转动镜头的立体场地里连续释放 3D 攻击特效，并调节命中时的震动、顿帧、闪光等打击反馈。
export default function EffectArenaPage({ onBack, onOpenEffects }: { onBack: () => void; onOpenEffects: () => void }) {
  const [draft] = useState(readDraft)
  const [settings, setSettings] = useState(draft.settings), [palette, setPalette] = useState(draft.palette), [seed, setSeed] = useState(draft.seed)
  const [stats, setStats] = useState<ArenaStats>({ combo: 0, total: 0 }), [supported, setSupported] = useState(true)
  const host = useRef<HTMLDivElement>(null), arena = useRef<Arena | null>(null)
  const current = useRef({ settings, palette, seed }); current.current = { settings, palette, seed }
  useEffect(() => {
    const { settings, palette, seed } = current.current
    const instance = createArena(ARENA_SKILLS, settings)
    instance.restyle({ palette: FX_PALETTES[palette].colors, seed }); instance.onStats = setStats
    const mounted = mountArena(host.current!, instance)
    setSupported(!!mounted)
    if (mounted) arena.current = instance
    return () => { arena.current = null; mounted?.dispose(); instance.dispose() }
  }, [])
  useEffect(() => { if (arena.current) arena.current.settings = settings }, [settings])
  useEffect(() => { arena.current?.restyle({ palette: FX_PALETTES[palette].colors, seed }) }, [palette, seed])
  useEffect(() => { try { localStorage.setItem(STORAGE, JSON.stringify({ settings, palette, seed })) } catch { /* 本次会话仍可调节 */ } }, [settings, palette, seed])
  const set = (patch: Partial<ArenaSettings>) => setSettings(value => ({ ...value, ...patch }))
  const cast = (index: number) => { const skill = ARENA_SKILLS[index]; if (skill) arena.current?.cast(skill) }
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // 正在输入框里打字时不抢按键
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat || (event.target instanceof Element && event.target.closest('input,select,textarea,[contenteditable]'))) return
      if (/^[1-9]$/.test(event.key)) cast(Number(event.key) - 1)
      else if (event.key.toLowerCase() === 's') setSettings(value => ({ ...value, speed: value.speed === 1 ? .3 : 1 }))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const reset = () => { setSettings({ ...ARENA_DEFAULTS }); setPalette('original'); setSeed(4) }
  const switches = (items: [Switch, string][]) => <div className="arena-switches">{items.map(([key, label]) =>
    <label key={key}><input type="checkbox" checked={settings[key]} onChange={event => set({ [key]: event.target.checked })}/>{label}</label>)}</div>
  return <section className="effect-arena-page">
    <header className="arena-heading"><div>
      <button className="arena-back" type="button" onClick={onBack}><ArrowLeft size={14}/>返回游戏特效</button>
      <h1>特效训练场</h1><p>对着靶子释放 3D 攻击特效，调节命中时的震动、顿帧与闪光，看清一招放进游戏后的观感。</p>
    </div><button className="btn" type="button" onClick={onOpenEffects}>去 3D 特效导出精灵图<ArrowRight size={14}/></button></header>
    <div className="arena-workspace">
      <div className="arena-stage">
        <div ref={host} className="arena-view" role="img" aria-label="特效训练场实时画面"/>
        {supported ? <>
          <div className="arena-hud">
            {stats.combo > 0 && <strong key={stats.combo} className="arena-combo">{stats.combo}<small>HIT</small></strong>}
            <span>总伤害 {stats.total.toLocaleString('zh-CN')}</span>
          </div>
          <div className="arena-dock">
            <p className="arena-hint">拖动旋转视角 · 滚轮或双指缩放 · 数字键释放招式 · S 慢动作</p>
            <div className="arena-skills" role="group" aria-label="释放招式">{ARENA_SKILLS.map((skill, index) =>
              <button key={skill.id} type="button" onClick={() => cast(index)}>{index < 9 && <kbd>{index + 1}</kbd>}{skill.name}</button>)}</div>
          </div>
        </> : <p className="arena-unsupported" role="alert">当前环境无法使用 WebGL，特效训练场不能显示。</p>}
      </div>
      <aside className="arena-panel" aria-label="训练场参数">
        <fieldset disabled={!supported}><legend>打击反馈</legend>
          {FEEDBACK.map(([key, label, hint]) => <label key={key} className="arena-slider" title={hint}>
            <span>{label}</span><input type="range" min={0} max={2} step={.05} value={settings[key]} onChange={event => set({ [key]: Number(event.target.value) })}/>
            <output>{settings[key] === 0 ? '关' : `${Math.round(settings[key] * 100)}%`}</output>
          </label>)}
          {switches(EFFECTS)}
        </fieldset>
        <fieldset disabled={!supported}><legend>场地与镜头</legend>
          <div className="arena-row"><span>时间流速</span><div className="arena-speeds">{SPEEDS.map(value => <button key={value} type="button" aria-pressed={settings.speed === value} onClick={() => set({ speed: value })}>{value}×</button>)}</div></div>
          {switches(SCENE)}
        </fieldset>
        <fieldset disabled={!supported}><legend>特效外观</legend>
          <div className="arena-palettes">{Object.entries(FX_PALETTES).map(([key, value]) => <button key={key} type="button" aria-label={`${value.label}特效配色`} aria-pressed={palette === key} onClick={() => setPalette(key as Palette)}><span style={{ background: value.swatch }}>{palette === key && <Check size={13}/>}</span><small>{value.label}</small></button>)}</div>
          <div className="arena-row"><span>粒子变化</span><button className="btn small" type="button" onClick={() => setSeed(value => value >= 2147483647 ? 0 : value + 1)}><RotateCcw size={13}/>换一组</button></div>
          <p className="arena-note">配色与粒子变化对之后释放的招式生效，与 3D 特效页里导出精灵图用的是同一组参数。</p>
        </fieldset>
        <div className="arena-actions"><button className="btn small" type="button" disabled={!supported} onClick={() => arena.current?.resetStats()}>清空伤害统计</button><button className="btn small" type="button" onClick={reset}>恢复默认</button></div>
        <p className="arena-note">震动、顿帧、闪光、速度线与伤害数字属于游戏的镜头和界面，不会烘进精灵图；接入游戏时按每款特效的命中时刻另行实现。</p>
      </aside>
    </div>
  </section>
}
