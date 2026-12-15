import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Check, Download, FolderOpen, Heart, Pause, Play, Plus, RotateCcw, Search, Swords } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useToast } from '../../ui'
import type { Asset, Project } from '../../types'
import { EFFECT_FAMILIES, FX_PALETTES, DEFAULT_EFFECT_OPTIONS, DEFAULT_SHIELD_FEEDBACK, blobBase64, PITCH, canRender3D, canvasBlob, describeSheet, downloadBlob, matchesEffectSearch, renderSheet, sheetJson, type EffectFamily, type EffectOptions, type GameEffect, type PixelEffectSheet, type ShieldFeedback } from '../../pixel-effects'
import PixelEffectCanvas from './PixelEffectCanvas'
import ShieldFeedbackSettings from './ShieldFeedbackSettings'
import { SMALL_MAGIC_SOURCE } from '../../effects/3d/small-magic/index'
import './pixel-effects.css'

type Props = { family: EffectFamily; projects: Project[]; initialPid: string | null; onBack: () => void; onArena: () => void; onOpenAssets: (pid: string) => void; onCreate: () => void }
function readDraft(EFFECTS: GameEffect[], storageKey: string) {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) || '{}')
    return {
      selected: EFFECTS.find(item => item.id === value.selected)?.id || EFFECTS[0].id,
      favorites: EFFECTS.filter(item => value.favorites?.includes(item.id)).map(item => item.id),
      options: { palette: value.options?.palette in FX_PALETTES ? value.options.palette : 'original',
        speed: [.5, 1, 1.5, 2].includes(value.options?.speed) ? value.options.speed : 1,
        mirror: value.options?.mirror === true, seed: Number.isInteger(value.options?.seed) && value.options.seed >= 0 && value.options.seed <= 2147483647 ? value.options.seed : 4 } as EffectOptions,
    }
  } catch { return { selected: EFFECTS[0].id, favorites: [] as string[], options: DEFAULT_EFFECT_OPTIONS } }
}

// 像素特效、2D 特效、3D 特效与自制特效共用这一页：family 决定特效列表、文案和本地草稿的存储键。
export default function PixelEffectsPage({ family, projects, initialPid, onBack, onArena, onOpenAssets, onCreate }: Props) {
  const info = EFFECT_FAMILIES[family], { effects: EFFECTS, storage: storageKey } = info
  // 角标：自制分类里全是自制特效，改为标出画风
  const badge = (item: GameEffect) => family === 'own' ? item.kind === '2d' ? '2D' : item.kind === '3d' ? '3D' : '像素' : item.own ? '自制' : ''
  const [draft] = useState(() => readDraft(EFFECTS, storageKey))
  const [selected, setSelected] = useState(draft.selected), [options, setOptions] = useState(draft.options)
  const [favorites, setFavorites] = useState(draft.favorites)
  const [feedback, setFeedback] = useState<ShieldFeedback>(DEFAULT_SHIELD_FEEDBACK)
  const [shieldSlot, setShieldSlot] = useState<{ pid: string; available: boolean; revision: string } | null>(null)
  const [category, setCategory] = useState('全部'), [query, setQuery] = useState(''), [favoriteOnly, setFavoriteOnly] = useState(false)
  const [hovered, setHovered] = useState(''), [paused, setPaused] = useState(false), [restart, setRestart] = useState(0), [time, setTime] = useState(0)
  const [background, setBackground] = useState('dark'), [pid, setPid] = useState(initialPid || projects[0]?.id || '')
  const [assets, setAssets] = useState<Asset[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false), [progress, setProgress] = useState(0)
  const canvas = useRef<HTMLCanvasElement>(null), inspector = useRef<HTMLElement>(null), controller = useRef<AbortController | null>(null)
  const cache = useRef<{ key: string; png: Blob; meta: PixelEffectSheet } | null>(null)
  const notify = useToast(), effect = EFFECTS.find(item => item.id === selected)!
  const list = EFFECTS.filter(item => (category === '全部' || item.category === category || item.series === category)
    && (!favoriteOnly || favorites.includes(item.id)) && matchesEffectSearch(item, query))
  const series = [...new Set(EFFECTS.flatMap(item => item.series ? [item.series] : []))]
  const categories = ['全部', ...new Set(EFFECTS.map(item => item.category)), ...series]
  const currentProject = projects.find(item => item.id === pid)
  const isShield = effect.id === 'ruojing/shield-hit'
  const withFeedback = (meta: PixelEffectSheet) => isShield ? { ...meta, feedback } : meta
  useEffect(() => {
    let current = true
    setShieldSlot(null)
    if (isShield && currentProject?.engine === 'godot') {
      api.shieldSlot(pid).then(slot => { if (current) setShieldSlot({ pid, ...slot }) })
        .catch(e => { if (current) setError(errMsg(e)) })
    }
    return () => { current = false }
  }, [isShield, pid, currentProject?.engine])
  // 3D 特效依赖 WebGL；无法创建上下文时预览为空，也不能导出
  const unsupported = effect.kind === '3d' && !canRender3D()
  useEffect(() => {
    if (projects.length && !projects.some(item => item.id === pid)) setPid(projects.find(item => item.id === initialPid)?.id || projects[0].id)
  }, [projects, pid, initialPid])
  useEffect(() => { try { localStorage.setItem(storageKey, JSON.stringify({ selected, options, favorites })) } catch { /* Keep the current session editable. */ } }, [storageKey, selected, options, favorites])
  useEffect(() => {
    let current = true; setAssets([]); setError('')
    if (currentProject) api.assets(pid).then(items => { if (current) setAssets(items.filter(item => EFFECTS.some(effect => effect.id === (item.meta.pixel_effect as PixelEffectSheet | undefined)?.effect_id))) }).catch(e => { if (current) setError(errMsg(e)) })
    return () => { current = false }
  }, [pid, currentProject, EFFECTS])
  useEffect(() => () => controller.current?.abort(), [])
  const favorite = (id: string) => setFavorites(values => values.includes(id) ? values.filter(value => value !== id) : [...values, id])
  const update = (patch: Partial<EffectOptions>) => { setOptions(value => ({ ...value, ...patch })); setTime(0) }
  const choose = (id: string) => {
    setSelected(id); setTime(0); setPaused(false); setRestart(value => value + 1)
    if (window.innerWidth < 1100) requestAnimationFrame(() => inspector.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  const restore = (id: string) => {
    const meta = assets.find(item => item.id === id)?.meta.pixel_effect as PixelEffectSheet | undefined
    if (meta && EFFECTS.some(item => item.id === meta.effect_id)) {
      choose(meta.effect_id); setOptions(meta.options); setFeedback(meta.feedback || DEFAULT_SHIELD_FEEDBACK)
      notify('已恢复这份特效资产的参数。')
    }
  }
  const perform = async (action: 'save' | 'atlas' | 'frame' | 'apply') => {
    if (unsupported) { setError('当前环境无法使用 WebGL，3D 特效不能预览和导出。'); return }
    setBusy(true); setError(''); setProgress(0)
    const abort = new AbortController(); controller.current = abort
    try {
      if (action === 'frame') {
        if (canvas.current) downloadBlob(await canvasBlob(canvas.current), `${effect.name}_预览.png`)
      } else {
        const key = JSON.stringify([effect.id, options])
        if (cache.current?.key !== key) cache.current = { key, ...await renderSheet(effect, options, abort.signal, setProgress) }
        abort.signal.throwIfAborted()
        const { png, meta } = cache.current
        if (action === 'atlas') downloadBlob(png, `${effect.name}.png`)
        else {
          const saved = action === 'apply' && assets.find(item => {
            const sheet = item.meta.pixel_effect as PixelEffectSheet
            return sheet.effect_id === effect.id && sheet.feedback && Object.entries(feedback).every(([k, v]) => sheet.feedback![k as keyof ShieldFeedback] === v)
              && Object.entries(options).every(([k, v]) => sheet.options[k as keyof EffectOptions] === v)
          })
          const asset = saved || await api.uploadPixelEffect(pid, `${effect.name}.png`, await blobBase64(png), withFeedback(meta))
          if (!saved) setAssets(items => [asset, ...items])
          if (action === 'apply' && shieldSlot?.pid === pid) {
            try {
              setShieldSlot({ pid, ...await api.applyShield(pid, asset.id, shieldSlot.revision) })
              notify(`护盾反馈已应用到「${currentProject?.name}」。`)
            } catch (e) {
              setShieldSlot({ pid, ...await api.shieldSlot(pid) })
              throw new Error(`预设已存入项目资产。应用到游戏失败：${errMsg(e)}`)
            }
          } else notify(`「${effect.name}」已加入${currentProject?.name || '项目'}资产。`)
        }
      }
    } catch (e) { if (!abort.signal.aborted) setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <section className="pixel-effects-page">
    <header className="pfx-heading"><div>
      <button className="pfx-back" type="button" onClick={onBack}><ArrowLeft size={14}/>返回游戏特效</button>
      <h1>{info.name}</h1><p>{info.intro}</p>
    </div><div className="pfx-heading-side">{family === '3d' && <button className="btn small" type="button" onClick={onArena}><Swords size={13}/>特效训练场</button>}<span className="pfx-collection">{EFFECTS.length} 款 · 本地渲染</span></div></header>
    <div className="pfx-workspace"><section className="pfx-browser" aria-label="特效列表">
      <div className="pfx-search-row"><label className="pfx-search"><Search size={17}/><input type="search" placeholder={info.search} aria-label="搜索特效" value={query} onChange={e => setQuery(e.target.value)}/></label><button className="btn icon" aria-label="只看收藏" aria-pressed={favoriteOnly} onClick={() => setFavoriteOnly(value => !value)}><Heart size={17}/></button></div>
      <nav className="pfx-categories" aria-label={`${info.name}用途`}>{categories.map(value => <button key={value} aria-pressed={category === value} onClick={() => setCategory(value)}>
        {value}{value === '全部' && <small>{EFFECTS.length}</small>}{series.includes(value) && <small>{EFFECTS.filter(item => item.series === value).length}</small>}
      </button>)}</nav>
      <div className="pfx-results"><span>{favoriteOnly ? '我的收藏' : '精选特效'}<small>{list.length} 款</small></span><span>{info.collection}</span></div>
      {list.length ? <div className="pfx-grid">{list.map(item => <article key={item.id} className={`pfx-card ${selected === item.id ? 'selected' : ''}`} onMouseEnter={() => setHovered(item.id)} onMouseLeave={() => setHovered('')}>
        <button className="pfx-card-main" disabled={busy} aria-label={`选择${item.name}`} aria-pressed={selected === item.id} onClick={() => choose(item.id)} onFocus={() => setHovered(item.id)} onBlur={() => setHovered('')}><div className="pfx-card-art"><PixelEffectCanvas effect={item} active={hovered === item.id} thumbnail/><span>{item.module.meta.loop ? '循环' : `${item.module.meta.duration}s`}</span>{badge(item) && <i className="pfx-own">{badge(item)}</i>}</div><div className="pfx-card-text"><strong>{item.name}</strong><span>{item.category}</span></div></button>
        <button className="pfx-favorite" aria-label={`${favorites.includes(item.id) ? '取消收藏' : '收藏'}${item.name}`} aria-pressed={favorites.includes(item.id)} onClick={() => favorite(item.id)}><Heart size={14}/></button>
      </article>)}</div> : <div className="pfx-empty"><Search size={28}/><strong>暂时没有匹配的特效</strong><button className="btn" onClick={() => { setQuery(''); setCategory('全部'); setFavoriteOnly(false) }}>查看全部特效</button></div>}
      {family === 'pixel' ? <footer className="pfx-source"><span>pixelfx · v0.3.0 · MIT</span><a href="/licenses/pixelfx/LICENSE" target="_blank" rel="noreferrer">许可</a><a href="/licenses/pixelfx/NOTICE.md" target="_blank" rel="noreferrer">来源与署名<ArrowUpRight size={12}/></a></footer>
        : family === 'own' ? <footer className="pfx-source"><span>若境自制 · 2D 款为 Canvas 2D 绘制，3D 款为 three.js 渲染，像素款由 pixelfx 运行时渲染</span><a href="/licenses/pixelfx/LICENSE" target="_blank" rel="noreferrer">pixelfx 许可</a></footer>
        : family === '3d' ? <footer className="pfx-source"><span>three.js 实时渲染 · 俯角 {PITCH}°</span><a href={SMALL_MAGIC_SOURCE.source} target="_blank" rel="noreferrer">Small Magic · blendi<ArrowUpRight size={12}/></a></footer>
        : <footer className="pfx-source"><span>若境自制 · Canvas 2D 绘制</span></footer>}
    </section><aside ref={inspector} className="pfx-inspector" aria-label="所选特效详情">
      <div className="pfx-detail-heading"><div><span>{info.name} / {effect.category}{badge(effect) && ` · ${badge(effect)}`}</span><h2>{effect.name}</h2></div><button className="btn icon" aria-label="收藏当前特效" aria-pressed={favorites.includes(effect.id)} onClick={() => favorite(effect.id)}><Heart size={17}/></button></div>
      <div className={`pfx-preview bg-${background}`}><span className="pfx-preview-label"><i/>{paused ? '已暂停' : '实时预览'}</span><PixelEffectCanvas effect={effect} paused={paused} options={options} restart={restart} onTime={setTime} canvasRef={canvas}/><small>{effect.module.meta.size.join(' × ')} px</small></div>
      <div className="pfx-player"><button className="btn icon" aria-label={paused ? '播放特效' : '暂停特效'} onClick={() => setPaused(value => !value)}>{paused ? <Play size={16}/> : <Pause size={16}/>}</button><button className="btn icon" aria-label="重新播放特效" onClick={() => { setRestart(value => value + 1); setTime(0) }}><RotateCcw size={15}/></button><div className="pfx-progress"><span style={{ width: `${Math.min(100, time / effect.module.meta.duration * 100)}%` }}/></div><span>{time.toFixed(1)}s</span><select aria-label="特效播放速度" disabled={busy} value={options.speed} onChange={e => update({ speed: Number(e.target.value) as EffectOptions['speed'] })}>{[.5, 1, 1.5, 2].map(value => <option key={value} value={value}>{value}×</option>)}</select></div>
      <p className="pfx-description">{effect.description}</p><div className="pfx-tags"><span>{effect.module.meta.loop ? '循环播放' : '单次播放'}</span><span>30 FPS</span><span>透明背景</span>{effect.kind && <span>平滑边缘</span>}{effect.kind === '3d' && <span>立体渲染</span>}</div>
      {unsupported && <p className="pfx-error" role="alert">当前环境无法使用 WebGL，3D 特效不能预览和导出。</p>}
      <fieldset className="pfx-settings" disabled={busy}><legend>特效参数</legend><div className="pfx-property-label"><span>配色方案</span><span>{FX_PALETTES[options.palette].label}</span></div><div className="pfx-palettes">{Object.entries(FX_PALETTES).map(([key, value]) => <button key={key} aria-label={`${value.label}特效配色`} aria-pressed={options.palette === key} onClick={() => update({ palette: key as EffectOptions['palette'] })}><span style={{ background: value.swatch }}>{options.palette === key && <Check size={13}/>}</span><small>{value.label}</small></button>)}</div>
        <div className="pfx-setting-row"><span>预览背景</span><div className="pfx-backgrounds">{[['dark', '深色'], ['light', '浅色'], ['checker', '透明']].map(([value, label]) => <button key={value} className={`bg-${value}`} aria-label={`${label}预览背景`} aria-pressed={background === value} onClick={() => setBackground(value)}/>)}</div></div>
        <label className="pfx-setting-row"><span>水平镜像</span><input type="checkbox" checked={options.mirror} onChange={e => update({ mirror: e.target.checked })}/></label>
        <div className="pfx-setting-row"><span>粒子变化</span><button className="btn small" onClick={() => update({ seed: options.seed >= 2147483647 ? 0 : options.seed + 1 })}><RotateCcw size={13}/>换一组</button></div>
      </fieldset>
      {isShield && <ShieldFeedbackSettings value={feedback} onChange={setFeedback} busy={busy}/>}
      <div className="pfx-project"><label htmlFor="pfx-project">加入项目</label><select id="pfx-project" disabled={busy} value={pid} onChange={e => setPid(e.target.value)}><option value="" disabled>选择项目</option>{projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        {assets.length > 0 && <select aria-label="恢复已保存特效" disabled={busy} value="" onChange={e => restore(e.target.value)}><option value="">恢复已保存的特效 · {assets.length} 份</option>{assets.map(item => <option key={item.id} value={item.id}>{item.name} · {new Date(item.created_at).toLocaleString('zh-CN')}</option>)}</select>}
        {isShield && shieldSlot?.pid === pid && shieldSlot.available && <button className="btn primary" disabled={busy} onClick={() => void perform('apply')}><Play size={15}/>保存并应用到游戏</button>}
        {currentProject ? <><button className="btn primary" disabled={busy} onClick={() => void perform('save')}><Plus size={16}/>{busy ? `正在处理 ${progress}%` : '加入项目资产'}</button><button className="btn" disabled={busy} onClick={() => onOpenAssets(pid)}><FolderOpen size={15}/>查看项目资产</button></> : <button className="btn primary" onClick={onCreate}><Plus size={16}/>新建项目</button>}
      </div>
      {error && <p className="pfx-error" role="alert">{error}</p>}
      <div className="pfx-downloads"><button className="btn small" disabled={busy} onClick={() => void perform('frame')}><Download size={13}/>当前帧 PNG</button><button className="btn small" disabled={busy} onClick={() => void perform('atlas')}>精灵图 PNG</button><button className="btn small" disabled={busy} onClick={() => downloadBlob(new Blob([sheetJson(withFeedback(describeSheet(effect, options)), `${effect.name}.png`)], { type: 'application/json' }), `${effect.name}.json`)}>动画 JSON</button></div>
      <p className="pfx-export-note">精灵图和动画 JSON 配套使用；加入项目后会一并保存帧信息。</p>
    </aside></div>
  </section>
}
