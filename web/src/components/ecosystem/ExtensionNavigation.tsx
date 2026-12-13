import type { ReactNode } from 'react'
import { ArrowUpRight, Globe, Library } from 'lucide-react'
import { libraryView, marketView, type CapabilityView, type CatalogSection, type InstalledSection } from '../../workspace-routes'
import CatalogToolbar from './CatalogToolbar'

type Navigation = { onNavigate: (view: CapabilityView) => void; children?: ReactNode }
type Search = { query: string; onQuery: (value: string) => void }
const marketTabs = { featured: '推荐', plugins: '插件', skills: '技能', experts: '专家与专家团', mcp: 'MCP' }
const installedTabs = { manage: '已安装插件', 'installed-skills': '技能库', connections: 'MCP 服务', builtins: '内置扩展' }
const installedDescriptions = {
  manage: '管理插件包及其提供的技能、面板、项目类型和工具。',
  'installed-skills': '按来源、专家和引擎筛选技能，管理启用状态和自定义指令。',
  connections: '添加外部工具，测试连接并指定允许调用的专家。',
  builtins: '使用首局观察台、像素特效与 Blender 实时建模工具。',
}

type MarketProps = Navigation & { tab: CatalogSection | 'experts'; description: string; disabled?: boolean; search?: Search }

export function MarketNavigation({ tab, description, disabled, search, onNavigate, children }: MarketProps) {
  const online = !search
  const tabs = <nav className="store-tabs market-tabs" aria-label="扩展分类">
    {(Object.keys(marketTabs) as (keyof typeof marketTabs)[]).map(key => <button key={key} disabled={disabled}
      aria-current={tab === key ? 'page' : undefined} onClick={() => { if (tab !== key) onNavigate(marketView(key, online)) }}>
      {marketTabs[key]}{key === 'experts' && <Globe size={13} aria-label="在线"/>}
    </button>)}
  </nav>
  return <>
    <header className="store-heading">
      <div><h1 id="capability-title">扩展市场</h1><p>{online && 'Agentic Hub · '}{description}</p></div>
      <div className="store-heading-actions">
        {tab === 'featured' && <button className="store-button" onClick={() => onNavigate(marketView('plugins', true))}><Globe size={15}/>在线市场</button>}
        {(tab === 'plugins' || tab === 'skills') && <div className="store-source" role="group" aria-label="市场来源">
          <button aria-pressed={!online} disabled={disabled} onClick={() => onNavigate(marketView(tab))}>本地目录</button>
          <button aria-pressed={online} disabled={disabled} onClick={() => onNavigate(marketView(tab, true))}><Globe size={14}/>在线市场</button>
        </div>}
        {children}
      </div>
    </header>
    {search ? <CatalogToolbar {...search} searchLabel={tab === 'featured' ? '搜索插件、技能或 MCP' : '搜索' + marketTabs[tab]}>{tabs}</CatalogToolbar>
      : <div className="store-toolbar">{tabs}
        <button className="store-button" onClick={() => onNavigate(libraryView(tab === 'experts' ? 'expert' : tab === 'skills' ? 'skill' : 'plugin'))}>
          {tab === 'experts' ? '我的专家团' : tab === 'skills' ? '技能库' : '已安装插件'}<ArrowUpRight size={14}/>
        </button>
      </div>}
  </>
}

export function InstalledNavigation({ tab, onNavigate, search, children }: Navigation & { tab: InstalledSection; search?: Search }) {
  const tabs = <nav className="store-tabs extensions-tabs" aria-label="我的扩展分类">
    {(Object.keys(installedTabs) as InstalledSection[]).map(key => <button key={key} aria-current={tab === key ? 'page' : undefined}
      onClick={() => { if (tab !== key) onNavigate({ kind: 'extensions', section: key }) }}>{installedTabs[key]}</button>)}
  </nav>
  return <>
    <header className="store-heading">
      <div><h1 id="capability-title">我的扩展</h1><p>{installedDescriptions[tab]}</p></div>
      {tab !== 'builtins' && <div className="store-heading-actions">
        <button className="store-button" onClick={() => onNavigate(marketView(tab === 'connections' ? 'mcp' : tab === 'manage' ? 'plugins' : 'skills'))}>
          <Library size={15}/>{tab === 'connections' ? '发现 MCP' : tab === 'manage' ? '发现插件' : '发现技能'}
        </button>
        {children}
      </div>}
    </header>
    {search ? <CatalogToolbar {...search} searchLabel={tab === 'installed-skills' ? '搜索 Skill' : '搜索' + installedTabs[tab]}
      placeholder={tab === 'installed-skills' ? '搜索技能、ID、来源或描述' : undefined}>{tabs}</CatalogToolbar> : <div className="store-toolbar">{tabs}</div>}
  </>
}
