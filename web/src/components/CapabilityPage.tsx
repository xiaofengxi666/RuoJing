import { useState } from 'react'
import { Blocks, Code2, Compass, Plus, Puzzle, Users } from 'lucide-react'
import type { DevelopmentKind } from '../development'
import type { TeamProfile } from '../types'
import ExpertLibrary from './ExpertLibrary'
import SkillsSettings from './settings/SkillsSettings'
import ExtensionsPage from './ExtensionsPage'
import './settings/settings.css'
import './settings/settings-center.css'
import './capabilities.css'

export type CapabilityKind = 'experts' | 'skills' | 'extensions'
export type CapabilitySection = 'square' | 'mine' | 'create'

type Props = { kind: CapabilityKind; initialSection?: CapabilitySection; onUseTeam: (team: TeamProfile) => void; onEffects: () => void; onDevelop: (kind: DevelopmentKind) => void }

export default function CapabilityPage({ kind, initialSection = 'square', onUseTeam, onEffects, onDevelop }: Props) {
  const [section, setSection] = useState<CapabilitySection>(initialSection)
  const Icon = kind === 'experts' ? Users : kind === 'skills' ? Blocks : Puzzle
  const title = kind === 'experts' ? '专家中心' : kind === 'skills' ? '技能中心' : '扩展中心'
  const description = kind === 'experts' ? '认识你的专家，组建适合自己工作方式的团队。' : kind === 'skills' ? '发现制作方法，把经验写成可以反复使用的 Skill。' : '安装技能包插件，连接 MCP 工具，为专家增添新的能力。'

  return <section className="preferences-page capability-page">
    <header className="preferences-header"><div className="preferences-eyebrow"><Icon size={15}/>若境 · 能力空间</div><h1>{title}</h1><p>{description}</p><button className="btn" style={{ marginTop: 16 }} onClick={() => onDevelop(kind === 'experts' ? 'expert' : kind === 'skills' ? 'skill' : 'plugin')}><Code2 size={15}/>去生态开发创建{kind === 'experts' ? '专家预设' : kind === 'skills' ? ' Skill' : '插件包'}</button></header>
    <div className="capability-body">
      {kind === 'extensions' ? <ExtensionsPage onEffects={onEffects}/> : <>
        <nav className="capability-tabs" aria-label={title}>
          <button data-settings-tab aria-current={section === 'square' ? 'page' : undefined} onClick={() => setSection('square')}><Compass size={17}/>{kind === 'experts' ? '专家广场' : '技能广场'}</button>
          <button data-settings-tab aria-current={section === 'mine' ? 'page' : undefined} onClick={() => setSection('mine')}><Icon size={17}/>{kind === 'experts' ? '我的专家团' : '我的 Skill'}</button>
          <button data-settings-tab aria-current={section === 'create' ? 'page' : undefined} onClick={() => setSection('create')}><Plus size={17}/>{kind === 'experts' ? '创建专家团' : '创建 Skill'}</button>
        </nav>
        {kind === 'experts' ? <ExpertLibrary key={section} section={section} onUse={onUseTeam}/> : <div className="capability-content"><SkillsSettings key={section} initialFilter={section === 'square' ? 'builtin' : 'custom'} startCreating={section === 'create'} gallery={section === 'square'}/></div>}
      </>}
    </div>
  </section>
}
