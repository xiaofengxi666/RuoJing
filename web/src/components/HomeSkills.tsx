import { useState, type KeyboardEvent } from 'react'
import { Blocks, Box, Check, ClipboardCheck, Gamepad2, Globe, LoaderCircle, Palette, Search, Settings2, Sparkles, type LucideIcon } from 'lucide-react'
import type { Role, Skill } from '../types'
import { engineShort } from '../ui'

const presets: Record<string, { icon: LucideIcon; sample: string }> = {
  'game-design': { icon: Gamepad2, sample: '为一个像素风横版跳跃游戏设计最小可玩版本：主角是一只会二段跳的猫，收集星星、躲避尖刺。请先输出核心循环、三关设计和验收标准。' },
  'web-game': { icon: Globe, sample: '做一个浏览器即开即玩的躲避方块小游戏：方向键移动、按时间计分，包含开始、失败与重新开始界面，并适配手机屏幕。' },
  'godot-game': { icon: Box, sample: '用 Godot 做一个俯视角射击小游戏：WASD 移动、鼠标瞄准射击，敌人一波波刷新，坚持 3 分钟获胜。' },
  'game-art': { icon: Palette, sample: '为一款蒸汽朋克横版游戏设计统一的美术规范，制作主角、3 种敌人、关卡背景和 UI 按钮，列出尺寸、命名和导入方式。' },
  'game-modeling': { icon: Box, sample: '建模一组低多边形地牢道具：木质宝箱、火把、石柱和铁门，检查比例与材质，导出 glb 供游戏使用。' },
  'game-qa': { icon: ClipboardCheck, sample: '为一个横版跳跃小游戏制定验收计划，覆盖移动、二段跳、碰撞、计分、失败和重开流程，列出测试步骤与通过标准。' },
}

export const skillIcon = (skill: Skill): LucideIcon => skill.builtin ? presets[skill.id]?.icon ?? Blocks : Blocks
export const skillSample = (skill: Skill) => skill.builtin ? presets[skill.id]?.sample ?? '' : ''
export const matchesSkill = (skill: Skill, query: string) => `${skill.name} ${skill.description} ${skill.id}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())

type CatalogProps = {
  skills: Skill[] | null
  loading: boolean
  error: string
  selectedId: string | null
  busy: boolean
  onSelect: (skill: Skill) => void
  onRetry: () => void
}

function CatalogState({ loading, error, onRetry }: Pick<CatalogProps, 'loading' | 'error' | 'onRetry'>) {
  if (error) return <div className="home-skills-state" role="alert"><span>Skill 加载失败：{error}</span><button type="button" className="btn small" onClick={onRetry}>重试</button></div>
  if (loading) return <div className="home-skills-state" role="status"><LoaderCircle size={17} className="spin"/>正在读取 Skill…</div>
  return null
}

export function HomeSkillMenu({ skills, loading, error, selectedId, busy, onSelect, onRetry, query, index, onQuery, onIndex, onKeys, onAuto, onManage }: CatalogProps & {
  query: string
  index: number
  onQuery: (query: string) => void
  onIndex: (index: number) => void
  onKeys: (event: KeyboardEvent<HTMLInputElement>) => void
  onAuto: () => void
  onManage: () => void
}) {
  return <div className="home-skill-menu">
    <label className="home-skill-search"><Search size={15}/><input aria-label="搜索 Skill" placeholder="搜索技能名称或描述…" value={query} onChange={e => onQuery(e.target.value)} onKeyDown={onKeys} aria-controls="home-skill-options" aria-activedescendant={skills?.length ? `home-skill-option-${skills[index]?.id}` : undefined}/></label>
    <div className="home-skill-menu-head"><span>选择本次使用的 Skill</span><small>↑↓ 选择 · Enter 使用</small></div>
    <CatalogState loading={loading} error={error} onRetry={onRetry}/>
    <div className="home-skill-options" id="home-skill-options" role="listbox" aria-label="选择 Skill">
      {!loading && !error && skills?.map((skill, i) => {
        const Icon = skillIcon(skill)
        return <button type="button" role="option" id={`home-skill-option-${skill.id}`} aria-selected={selectedId === skill.id} tabIndex={-1} disabled={busy} key={skill.id} className={'home-skill-option' + (i === index ? ' active' : '')} onMouseEnter={() => onIndex(i)} onMouseDown={e => e.preventDefault()} onClick={() => onSelect(skill)}>
          <span className="starter-icon"><Icon size={18}/></span><span className="home-skill-option-text"><strong>{skill.name}</strong><small>{skill.description}</small></span>{selectedId === skill.id && <Check size={15}/>}
        </button>
      })}
    </div>
    {!loading && !error && !skills?.length && <p className="home-skills-empty">{query ? `没有匹配“${query}”的 Skill` : '暂无已启用的 Skill，可在管理中添加或启用。'}</p>}
    <div className="home-skill-menu-foot"><button type="button" disabled={busy} onClick={onAuto}><Sparkles size={14}/>自动匹配{!selectedId && <Check size={13}/>}</button><button type="button" onClick={onManage}><Settings2 size={14}/>管理 Skill</button></div>
  </div>
}

export function HomeSkillCards({ skills, loading, error, selectedId, busy, onSelect, onRetry, roles }: CatalogProps & { roles: Role[] }) {
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState(false)
  const matching = skills?.filter(skill => skill.enabled && matchesSkill(skill, query)) ?? []
  const visible = expanded || query ? matching : matching.slice(0, 6)
  return <>
    <div className="home-skill-catalog-bar"><p>选一个 Skill，让专家按你的方法开始。内置技能可填入示例需求。</p><label className="home-skill-search"><Search size={14}/><input aria-label="搜索首页 Skill" placeholder="搜索 Skill…" value={query} onChange={e => setQuery(e.target.value)}/></label></div>
    <CatalogState loading={loading} error={error} onRetry={onRetry}/>
    {!loading && !error && <div className="starter-grid home-skill-grid">{visible.map(skill => {
      const Icon = skillIcon(skill)
      return <button type="button" key={skill.id} className={'starter-card home-skill-card' + (skill.id === selectedId ? ' active' : '')} disabled={busy} aria-pressed={skill.id === selectedId} onClick={() => onSelect(skill)}>
        <span className="starter-icon"><Icon size={18}/></span><strong>{skill.name}</strong><small>{skill.description}</small><em>{skill.roles.length ? skill.roles.map(id => roles.find(r => r.id === id)?.name || id).join('、') : '所有专家'}</em><span className="home-skill-card-meta"><span>{skill.builtin ? '内置' : '自定义'}</span><span>{skill.engines.length ? skill.engines.map(engineShort).join(' · ') : '所有引擎'}</span>{skill.id === selectedId && <Check size={13}/>}</span>
      </button>
    })}</div>}
    {!loading && !error && !visible.length && <div className="home-skills-empty"><Blocks size={23}/><span>{query ? '没有匹配的 Skill，试试其他关键词。' : '暂无已启用的 Skill，点击「管理 Skill」添加或启用。'}</span></div>}
    {!loading && !error && !query && matching.length > 6 && <button type="button" className="home-skills-more" onClick={() => setExpanded(value => !value)}>{expanded ? '收起技能' : `查看全部 ${matching.length} 个 Skill`}</button>}
  </>
}
