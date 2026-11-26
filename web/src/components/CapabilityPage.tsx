import { useState } from 'react'
import { Blocks, Code2, Compass, Globe, Plus, Puzzle, Users } from 'lucide-react'
import type { DevelopmentKind } from '../development'
import type { TeamProfile } from '../types'
import ExpertLibrary from './ExpertLibrary'
import SkillsSettings from './settings/SkillsSettings'
import SkillMarket from './settings/SkillMarket'
import ExtensionsPage from './ExtensionsPage'
import StudioPageHeading from './StudioPageHeading'
import './settings/settings.css'
import './settings/settings-center.css'
import './capabilities.css'

export type CapabilityKind = 'experts' | 'skills' | 'extensions'
export type CapabilitySection = 'square' | 'mine' | 'create' | 'market'

type Props = { kind: CapabilityKind; initialSection?: CapabilitySection; onUseTeam: (team: TeamProfile) => void; onEffects: () => void; onDevelop: (kind: DevelopmentKind) => void }

const centers = {
  experts: { title: '专家中心', icon: Users, description: '浏览专家角色，选择团队模板或组建自己的专家团。', action: '开发专家预设', resource: 'expert' },
  skills: { title: '技能中心', icon: Blocks, description: '查找、启用和定制专家在任务中使用的制作方法。', action: '开发 Skill', resource: 'skill' },
  extensions: { title: '扩展中心', icon: Puzzle, description: '管理工作室的插件，连接专家可以调用的 MCP 工具。', action: '开发插件包', resource: 'plugin' },
} as const

export default function CapabilityPage({ kind, initialSection = 'square', onUseTeam, onEffects, onDevelop }: Props) {
  const [section, setSection] = useState<CapabilitySection>(initialSection)
  const { title, icon: Icon, description, action, resource } = centers[kind]

  return <section className="preferences-page capability-page" aria-labelledby="capability-title">
    <StudioPageHeading id="capability-title" icon={Icon} title={title} description={description}>
      <button className="btn" title={`前往生态开发 · ${action}`} onClick={() => onDevelop(resource)}><Code2 size={15}/>{action}</button>
    </StudioPageHeading>
    <div className="capability-body">
      {kind === 'extensions' ? <ExtensionsPage onEffects={onEffects}/> : <>
        <nav className="capability-tabs" aria-label={title}>
          <button data-settings-tab aria-current={section === 'square' ? 'page' : undefined} onClick={() => setSection('square')}><Compass size={17}/>{kind === 'experts' ? '专家广场' : '技能广场'}</button>
          {kind === 'experts' && <button data-settings-tab aria-current={section === 'market' ? 'page' : undefined} onClick={() => setSection('market')}><Globe size={17}/>在线市场</button>}
          <button data-settings-tab aria-current={section === 'mine' ? 'page' : undefined} onClick={() => setSection('mine')}><Icon size={17}/>{kind === 'experts' ? '我的专家团' : '我的 Skill'}</button>
          <button data-settings-tab aria-current={section === 'create' ? 'page' : undefined} onClick={() => setSection('create')}><Plus size={17}/>{kind === 'experts' ? '创建专家团' : '创建 Skill'}</button>
        </nav>
        {kind === 'experts' ? section === 'market'
          ? <div className="capability-content"><SkillMarket scope="expert"/></div>
          : <ExpertLibrary key={section} section={section} onUse={onUseTeam}/>
          : <div className="capability-content"><SkillsSettings key={section} initialFilter={section === 'square' ? 'builtin' : 'custom'} startCreating={section === 'create'} gallery={section === 'square'}/></div>}
      </>}
    </div>
  </section>
}
