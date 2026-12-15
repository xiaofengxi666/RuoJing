import type { SourceLocation } from './components/canvas/RuntimeEntityTrace'
import type { SettingsTab } from './components/settings/SettingsPage'
import type { DevelopmentKind } from './development'
import type { EffectFamily } from './pixel-effects'
import type { MarketKind } from './skill-market'
import type { Role, Skill, TeamProfile } from './types'
import type { Tab } from './ui'

export type ExpertSection = 'square' | 'mine' | 'create' | 'roles'
export type CatalogSection = 'featured' | 'plugins' | 'skills' | 'mcp'
export type InstalledSection = 'manage' | 'installed-skills' | 'connections' | 'builtins'
export type ExtensionSection = CatalogSection | InstalledSection
export type SkillLibraryView = { kind: 'extensions'; section: 'installed-skills'; roleFilter?: string; skillSource?: string; createSkill?: boolean }
export type CapabilityView =
  | { kind: 'experts'; section?: ExpertSection }
  | SkillLibraryView
  | { kind: 'extensions'; section?: Exclude<ExtensionSection, 'installed-skills'> }
  | { kind: 'extensions'; section: 'market'; marketKind: MarketKind }

export type View =
  | { kind: 'home'; team?: TeamProfile; skill?: Skill; expert?: Role; engine?: string }
  | { kind: 'projects' }
  | { kind: 'templates' }
  | { kind: 'assets' }
  | CapabilityView
  | { kind: 'project'; pid: string; tab: Tab; runId?: string; chatFocused?: boolean; source?: SourceLocation }
  | { kind: 'settings'; tab?: SettingsTab }
  | { kind: 'updates' }
  | { kind: 'guide' }
  | { kind: 'community'; projectId?: string; scope?: 'full' | 'trial' }
  | { kind: 'canvas'; pid?: string; nodeId?: string; runId?: string }
  | { kind: 'components'; pid?: string }
  | { kind: 'effects'; category?: EffectFamily | 'arena' }
  | { kind: 'development'; resource?: DevelopmentKind }

const projectTabs: readonly Tab[] = ['team', 'gamemind', 'assets', 'workspace', 'play', 'commerce', 'history', 'context']
const settingsTabs: readonly SettingsTab[] = ['overview', 'general', 'appearance', 'llm', 'image', 'video', 'tts',
  'game_audio', 'model3d', 'engines', 'agent', 'memory', 'knowledge', 'storage', 'data']
const effects: readonly (EffectFamily | 'arena')[] = ['pixel', '2d', '3d', 'own', 'arena']
const developmentKinds: readonly DevelopmentKind[] = ['skill', 'expert', 'plugin']
const expertSections: readonly ExpertSection[] = ['square', 'mine', 'create', 'roles']
const installedSections: readonly InstalledSection[] = ['manage', 'installed-skills', 'connections', 'builtins']
const extensionSections = ['featured', 'plugins', 'skills', 'mcp', 'manage', 'connections', 'builtins'] as const
const oneOf = <T extends string>(options: readonly T[], value: string | undefined): T | undefined => options.find(item => item === value)
export const LAST_PROJECT_KEY = 'ruojing.lastProject'

export function ecosystemArea(view: View) {
  if (view.kind === 'experts' || view.kind === 'development') return view.kind
  if (view.kind === 'extensions') return oneOf(installedSections, view.section) ? 'installed' : 'market'
}

export function libraryView(kind: DevelopmentKind): CapabilityView {
  if (kind === 'expert') return { kind: 'experts', section: 'mine' }
  return { kind: 'extensions', section: kind === 'skill' ? 'installed-skills' : 'manage' }
}

export function marketView(tab: CatalogSection | 'experts', online = false): CapabilityView {
  if (tab === 'experts') return { kind: 'extensions', section: 'market', marketKind: 'expert' }
  if (online && (tab === 'plugins' || tab === 'skills')) {
    return { kind: 'extensions', section: 'market', marketKind: tab === 'skills' ? 'skill' : 'plugin' }
  }
  return { kind: 'extensions', section: tab }
}

export function readWorkspaceRoute(hash: string): View {
  const [pathname, search] = hash.replace(/^#\/?/, '').split('?', 2)
  let segments: string[]
  try { segments = pathname.split('/').map(decodeURIComponent) } catch { return { kind: 'home' } }
  const [page, a, b, c] = segments
  const query = new URLSearchParams(search)
  if (page === 'projects') {
    if (!a) return { kind: 'projects' }
    const tab = oneOf(projectTabs, b) ?? 'team'
    const file = query.get('file')
    const line = Number(query.get('line')), column = Number(query.get('column'))
    const source = tab === 'workspace' && file && Number.isSafeInteger(line) && line > 0 && Number.isSafeInteger(column) && column > 0
      ? { file, line, column, symbol: query.get('symbol') ?? '' } : undefined
    return { kind: 'project', pid: a, tab, runId: tab === 'team' ? c || undefined : undefined, source }
  }
  if (page === 'templates') return { kind: 'templates' }
  if (page === 'assets') return { kind: 'assets' }
  if (page === 'canvas' || page === 'components') return page === 'canvas'
    ? { kind: page, pid: a || undefined, nodeId: b || undefined, runId: query.get('run') || undefined }
    : { kind: page, pid: a || undefined }
  if (page === 'community') return { kind: page, projectId: a || undefined, scope: oneOf(['full', 'trial'], b) }
  if (page === 'settings') {
    if (a === 'skills') return libraryView('skill')
    if (a === 'updates') return { kind: 'updates' }
    return { kind: page, tab: oneOf(settingsTabs, a) }
  }
  if (page === 'ecosystem') {
    if (!a) return { kind: 'extensions' }
    if (b === 'market') {
      if (a === 'extensions') return { kind: a, section: 'market', marketKind: oneOf(['skill', 'expert', 'plugin'], c) ?? 'plugin' }
      if (a === 'skills' || a === 'experts') return { kind: 'extensions', section: 'market', marketKind: a === 'skills' ? 'skill' : 'expert' }
    }
    if (a === 'skills' || (a === 'extensions' && b === 'installed-skills')) {
      const roleFilter = query.get('role'), skillSource = query.get('source')
      const createSkill = (a === 'skills' ? b : c) === 'create'
      return { kind: 'extensions', section: 'installed-skills', ...(roleFilter && { roleFilter }),
        ...(skillSource && { skillSource }), ...(createSkill && { createSkill }) }
    }
    if (a === 'experts') return { kind: a, section: oneOf(expertSections, b) }
    if (a === 'extensions') return { kind: a, section: oneOf(extensionSections, b) }
    return { kind: 'development', resource: oneOf(developmentKinds, b) }
  }
  if (page === 'effects') return { kind: page, category: oneOf(effects, a) }
  if (page === 'guide' || page === 'updates') return { kind: page }
  return { kind: 'home' }
}

export function workspaceHref(view: View): string {
  const path = (...parts: (string | undefined)[]) => '#/' + parts.filter(Boolean).map(part => encodeURIComponent(part!)).join('/')
  switch (view.kind) {
    case 'home': return path()
    case 'project': {
      const href = path('projects', view.pid, view.tab, view.tab === 'team' ? view.runId : undefined)
      if (view.tab !== 'workspace' || !view.source) return href
      const { file, line, column, symbol } = view.source
      return href + '?' + new URLSearchParams({ file, line: String(line), column: String(column), symbol })
    }
    case 'canvas': {
      const href = path('canvas', view.pid, view.pid ? view.nodeId : undefined)
      return view.runId ? href + '?' + new URLSearchParams({ run: view.runId }) : href
    }
    case 'components': return path('components', view.pid)
    case 'community': return path('community', view.projectId, view.projectId ? view.scope : undefined)
    case 'settings': return path('settings', view.tab)
    case 'updates': return path('settings', 'updates')
    case 'development': return path('ecosystem', 'development', view.resource)
    case 'experts': return path('ecosystem', view.kind, view.section === 'square' ? undefined : view.section)
    case 'extensions': {
      if (view.section === 'market') return path('ecosystem', 'extensions', 'market', view.marketKind === 'plugin' ? undefined : view.marketKind)
      if (view.section !== 'installed-skills') return path('ecosystem', 'extensions', view.section === 'featured' ? undefined : view.section)
      const href = path('ecosystem', view.kind, view.section, view.createSkill ? 'create' : undefined)
      const query = new URLSearchParams()
      if (view.roleFilter) query.set('role', view.roleFilter)
      if (view.skillSource) query.set('source', view.skillSource)
      return query.size ? href + '?' + query : href
    }
    case 'effects': return path('effects', view.category)
    default: return path(view.kind)
  }
}

export function legacyWorkspaceRoute(storage: Storage): View {
  const name = storage.getItem('ruojing.view')
  if (name === 'project') {
    const pid = storage.getItem(LAST_PROJECT_KEY)
    return pid ? { kind: 'project', pid, tab: oneOf(projectTabs, storage.getItem('ruojing.tab') ?? undefined) ?? 'team' } : { kind: 'projects' }
  }
  if (name === 'canvas') return { kind: 'canvas', pid: storage.getItem('ruojing.canvasProject') || undefined }
  if (name === 'storage') return { kind: 'settings', tab: 'storage' }
  if (name === 'settings') return readWorkspaceRoute('#/settings/' + encodeURIComponent(storage.getItem('ruojing.settingsTab') ?? ''))
  if (name === 'skills') return libraryView('skill')
  if (name === 'extensions') return { kind: name }
  if (name === 'experts' || name === 'development' || name === 'templates' || name === 'assets') return { kind: name }
  return readWorkspaceRoute('#/' + (name ?? ''))
}
