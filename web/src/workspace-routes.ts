import type { CapabilitySection, ExtensionSection } from './components/ecosystem/CapabilityPage'
import type { SourceLocation } from './components/canvas/RuntimeEntityTrace'
import type { SettingsTab } from './components/settings/SettingsPage'
import type { DevelopmentKind } from './development'
import type { EffectFamily } from './pixel-effects'
import type { TeamProfile } from './types'
import type { Tab } from './ui'

export type View =
  | { kind: 'home'; team?: TeamProfile }
  | { kind: 'projects' }
  | { kind: 'experts' | 'skills'; section?: CapabilitySection }
  | { kind: 'extensions'; section?: ExtensionSection }
  | { kind: 'project'; pid: string; tab: Tab; runId?: string; chatFocused?: boolean; source?: SourceLocation }
  | { kind: 'settings'; tab?: SettingsTab }
  | { kind: 'updates' }
  | { kind: 'guide' }
  | { kind: 'community'; projectId?: string; scope?: 'full' | 'trial' }
  | { kind: 'canvas'; pid?: string; nodeId?: string }
  | { kind: 'components'; pid?: string }
  | { kind: 'effects'; category?: EffectFamily | 'arena' }
  | { kind: 'development'; resource?: DevelopmentKind }

const projectTabs: readonly Tab[] = ['team', 'assets', 'workspace', 'play', 'commerce', 'history', 'context']
const settingsTabs: readonly SettingsTab[] = ['overview', 'general', 'appearance', 'llm', 'image', 'video', 'tts',
  'game_audio', 'model3d', 'engines', 'agent', 'memory', 'knowledge', 'storage', 'data']
const effects: readonly (EffectFamily | 'arena')[] = ['pixel', '2d', '3d', 'own', 'arena']
const developmentKinds: readonly DevelopmentKind[] = ['skill', 'expert', 'plugin']
const capabilitySections: readonly CapabilitySection[] = ['square', 'mine', 'create', 'market']
const extensionSections: readonly ExtensionSection[] = ['plugins', 'market', 'mcp']
const oneOf = <T extends string>(options: readonly T[], value: string | undefined): T | undefined => options.find(item => item === value)
export const LAST_PROJECT_KEY = 'ruojing.lastProject'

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
  if (page === 'canvas' || page === 'components') return page === 'canvas'
    ? { kind: page, pid: a || undefined, nodeId: b || undefined }
    : { kind: page, pid: a || undefined }
  if (page === 'community') return { kind: page, projectId: a || undefined, scope: oneOf(['full', 'trial'], b) }
  if (page === 'settings') {
    if (a === 'skills') return { kind: 'skills', section: 'mine' }
    if (a === 'updates') return { kind: 'updates' }
    return { kind: page, tab: oneOf(settingsTabs, a) }
  }
  if (page === 'ecosystem') {
    if (a === 'skills' || a === 'experts') return { kind: a, section: oneOf(capabilitySections, b) }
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
    case 'canvas': return path('canvas', view.pid, view.pid ? view.nodeId : undefined)
    case 'components': return path('components', view.pid)
    case 'community': return path('community', view.projectId, view.projectId ? view.scope : undefined)
    case 'settings': return path('settings', view.tab)
    case 'updates': return path('settings', 'updates')
    case 'development': return path('ecosystem', 'development', view.resource)
    case 'experts':
    case 'skills': return path('ecosystem', view.kind, view.section === 'square' ? undefined : view.section)
    case 'extensions': return path('ecosystem', 'extensions', view.section === 'plugins' ? undefined : view.section)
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
  if (name === 'skills' || name === 'experts' || name === 'extensions' || name === 'development') return { kind: name }
  return readWorkspaceRoute('#/' + (name ?? ''))
}
