import { useState, type KeyboardEvent } from 'react'
import { Blocks, Box, Check, ClipboardCheck, Gamepad2, Globe, LoaderCircle, Palette, Search, Settings2, Sparkles, type LucideIcon } from 'lucide-react'
import type { Role, Skill } from '../../types'
import { engineShort } from '../../ui'

const presets: Record<string, { icon: LucideIcon; sample: string }> = {
  'game-design': { icon: Gamepad2, sample: '设计一个三封信的邮局短篇。玩家今天只能亲自送一封：让不同的决定在同一场谢幕戏里留下可辨认的变化。给我第一天可照玩的路线。' },
  'web-game': { icon: Globe, sample: '做一个能在手机和桌面玩的蓄力投球游戏。按下就看见蓄力，松手才出球；篮筐前先有一段容易读懂的弧线，投偏后能立刻再试。' },
  'godot-game': { icon: Box, sample: '用 Godot 做一小段屋顶送信关。第一个屋顶安全学会起跳，第二处要看落点，绕远可以拿到额外邮票。先做能跑通的灰盒。' },
  'game-art': { icon: Palette, sample: '给夜港游戏做一组实际镜头里的美术样板：玩家要一眼分清航标、目的码头和远处窗灯。保留夜景氛围，别让背景抢走主角。' },
  'game-modeling': { icon: Box, sample: '做一扇能升起的旧闸门。远处看得出开启方向，近处能看到配重；按角色通行宽度留净空。交付 GLB，标清可动部件和枢轴。' },
  'game-qa': { icon: ClipboardCheck, sample: '试玩现有谜题，分别走一次正确路线和一种合理的错解。玩家在操作前能看到哪些线索，走错后靠什么修正？把有证据的问题和个人感受分开。' },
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
