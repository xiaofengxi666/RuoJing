import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowUpRight, Code2, Plus } from 'lucide-react'
import type { DevelopmentKind } from '../../development'
import type { Role, Skill, TeamProfile } from '../../types'
import { marketView, type CapabilityView, type ExpertSection, type SkillLibraryView } from '../../workspace-routes'
import CatalogToolbar from './CatalogToolbar'
import ExpertLibrary from './ExpertLibrary'
import { InstalledNavigation } from './ExtensionNavigation'
import SkillsSettings from '../settings/SkillsSettings'
import SkillMarket from '../settings/SkillMarket'
import ExtensionsPage from './ExtensionsPage'
import '../settings/settings.css'
import '../settings/settings-center.css'
import './capabilities.css'

type Props = {
  view: CapabilityView
  onNavigate: (view: CapabilityView) => void
  onUseTeam: (team: TeamProfile) => void
  onUseSkill: (prompt: string, skill?: Skill, expert?: Role, engine?: string) => void
  onEffects: () => void
  onDevelop: (kind: DevelopmentKind) => void
}

function ExpertTeams({ section, onNavigate, onUseTeam, onDevelop }: Pick<Props, 'onNavigate' | 'onUseTeam' | 'onDevelop'> & { section: ExpertSection }) {
  const [query, setQuery] = useState('')
  const inLibrary = section === 'mine' || section === 'create'
  const searchLabel = section === 'roles' ? '搜索专家角色' : inLibrary ? '搜索专家团' : '搜索团队模板'
  const open = (next: ExpertSection) => onNavigate({ kind: 'experts', section: next })
  return <div className="store-layout">
    <header className="store-heading capability-heading">
      <div><h1 id="capability-title">专家团队</h1><p>从团队模板开始，选择成员、分配职责并绑定技能。</p></div>
      <div className="store-heading-actions">
        <button className="store-button" onClick={() => onNavigate(marketView('experts'))}>发现专家<ArrowUpRight size={14}/></button>
        {inLibrary ? <button className="store-button" onClick={() => onDevelop('expert')}><Code2 size={15}/>开发专家预设</button>
          : <button className="store-button solid" onClick={() => open('create')}><Plus size={15}/>创建专家团</button>}
      </div>
    </header>
    <CatalogToolbar searchLabel={searchLabel} query={query} onQuery={setQuery}>
      <nav className="store-tabs capability-tabs" aria-label="专家团队">
        <button aria-current={section === 'square' ? 'page' : undefined} onClick={() => open('square')}>团队模板</button>
        <button aria-current={section === 'roles' ? 'page' : undefined} onClick={() => open('roles')}>专家角色</button>
        <button aria-current={inLibrary ? 'page' : undefined} onClick={() => open('mine')}>我的专家团</button>
      </nav>
    </CatalogToolbar>
    <ExpertLibrary section={section} query={query} onClearSearch={() => setQuery('')} onUse={onUseTeam}
      onSkills={roleFilter => onNavigate({ kind: 'extensions', section: 'installed-skills', roleFilter })}/>
  </div>
}

function SkillLibrary({ view, onNavigate, onUseSkill, onDevelop }: Pick<Props, 'onNavigate' | 'onUseSkill' | 'onDevelop'> & {
  view: SkillLibraryView
}) {
  const [query, setQuery] = useState('')
  return <div className="store-layout">
    <InstalledNavigation tab="installed-skills" onNavigate={onNavigate} search={{ query, onQuery: setQuery }}>
      <button className="store-button" onClick={() => onDevelop('skill')}><Code2 size={15}/>开发 Skill</button>
    </InstalledNavigation>
    <div className="capability-content"><SkillsSettings query={query} onClearSearch={() => setQuery('')}
      startCreating={view.createSkill} role={view.roleFilter} source={view.skillSource}
      onScope={(roleFilter, skillSource) => onNavigate({ kind: 'extensions', section: 'installed-skills', roleFilter, skillSource })}
      onUse={(skill, role, engine) => onUseSkill('', skill, role, engine)}/></div>
  </div>
}

export default function CapabilityPage({ view, onNavigate, onUseTeam, onUseSkill, onEffects, onDevelop }: Props) {
  const page = useRef<HTMLElement>(null)
  const marketKind = view.section === 'market' ? view.marketKind : undefined
  useLayoutEffect(() => {
    if (page.current) page.current.scrollTop = 0
  }, [view.kind, view.section, marketKind])
  const library = view.kind === 'experts' || view.section === 'installed-skills'
  return <section ref={page} className={'preferences-page capability-page ' + (library ? 'capability-hub-page' : 'extension-store')} aria-labelledby="capability-title">
    {view.kind === 'experts'
      ? <ExpertTeams key={view.section ?? 'square'} section={view.section ?? 'square'} onNavigate={onNavigate} onUseTeam={onUseTeam} onDevelop={onDevelop}/>
      : view.section === 'installed-skills'
        ? <SkillLibrary view={view} onNavigate={onNavigate} onUseSkill={onUseSkill} onDevelop={onDevelop}/>
        : view.section === 'market'
          ? <SkillMarket key={view.marketKind} scope={view.marketKind} onNavigate={onNavigate}/>
          : <ExtensionsPage tab={view.section ?? 'featured'} onNavigate={onNavigate} onUseSkill={onUseSkill} onEffects={onEffects} onDevelop={() => onDevelop('plugin')}/>}
  </section>
}
