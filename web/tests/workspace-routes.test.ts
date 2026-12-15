import test from 'node:test'
import assert from 'node:assert/strict'
import { ecosystemArea, legacyWorkspaceRoute, libraryView, marketView, readWorkspaceRoute, workspaceHref } from '../src/workspace-routes.ts'

test('canvas conversation routes keep the selected project, node and run across reloads', () => {
  const view = { kind: 'canvas' as const, pid: 'project-1', nodeId: 'rule-1', runId: 'run-1' }

  assert.equal(workspaceHref(view), '#/canvas/project-1/rule-1?run=run-1')
  assert.deepEqual(readWorkspaceRoute(workspaceHref(view)), view)
  assert.deepEqual(readWorkspaceRoute('#/canvas/project-1/rule-1'), {
    kind: 'canvas', pid: 'project-1', nodeId: 'rule-1', runId: undefined,
  })
})

test('GameMind has its own reloadable project tab, independent of play', () => {
  const view = { kind: 'project', pid: 'new-project', tab: 'gamemind' } as const
  assert.equal(workspaceHref(view), '#/projects/new-project/gamemind')
  assert.deepEqual(readWorkspaceRoute(workspaceHref(view)), { ...view, runId: undefined, source: undefined })
})

test('templates and assets routes round-trip cleanly', () => {
  assert.equal(workspaceHref({ kind: 'templates' }), '#/templates')
  assert.deepEqual(readWorkspaceRoute('#/templates'), { kind: 'templates' })
  assert.equal(workspaceHref({ kind: 'assets' }), '#/assets')
  assert.deepEqual(readWorkspaceRoute('#/assets'), { kind: 'assets' })
})

test('old settings, gallery, library and saved skill pages converge on the same installed skill library', () => {
  const library = libraryView('skill')
  assert.equal(workspaceHref(library), '#/ecosystem/extensions/installed-skills')
  for (const link of ['#/settings/skills', '#/ecosystem/skills', '#/ecosystem/skills/square', '#/ecosystem/skills/mine', workspaceHref(library)]) {
    assert.deepEqual(readWorkspaceRoute(link), library)
  }
  assert.deepEqual(legacyWorkspaceRoute({ getItem: () => 'skills' } as Storage), library)
  assert.deepEqual(readWorkspaceRoute('#/ecosystem/skills?role=qa'), { ...library, roleFilter: 'qa' })
  const create = readWorkspaceRoute('#/ecosystem/skills/create')
  assert.deepEqual(create, { ...library, createSkill: true })
  assert.deepEqual(readWorkspaceRoute(workspaceHref(create)), create)
})

test('expert roles and scoped plugin or pack libraries survive a reload', () => {
  const roles = { kind: 'experts', section: 'roles' } as const
  assert.deepEqual(readWorkspaceRoute(workspaceHref(roles)), roles)
  for (const skillSource of ['plugin:my plugin', 'pack:studio', 'category:studio:quality']) {
    const view = { kind: 'extensions', section: 'installed-skills', roleFilter: 'qa', skillSource } as const
    assert.deepEqual(readWorkspaceRoute(workspaceHref(view)), view)
  }
  assert.deepEqual(readWorkspaceRoute('#/ecosystem/extensions/skills?role=qa'), marketView('skills'))
})

test('market and installed tabs remain distinct after navigation and refresh', () => {
  assert.equal(workspaceHref(readWorkspaceRoute('#/ecosystem')), '#/ecosystem/extensions')
  assert.equal(workspaceHref(readWorkspaceRoute('#/ecosystem/development')), '#/ecosystem/development')
  for (const section of ['featured', 'plugins', 'skills', 'experts', 'mcp'] as const) {
    const view = readWorkspaceRoute(workspaceHref(marketView(section)))
    assert.equal(ecosystemArea(view), 'market')
  }
  assert.equal(workspaceHref(marketView('featured')), '#/ecosystem/extensions')
  assert.equal(workspaceHref(marketView('plugins')), '#/ecosystem/extensions/plugins')
  assert.equal(workspaceHref(marketView('experts')), '#/ecosystem/extensions/market/expert')
  assert.equal(workspaceHref(marketView('skills', true)), '#/ecosystem/extensions/market/skill')
  assert.deepEqual(marketView('mcp', true), marketView('mcp'))
  for (const section of ['manage', 'installed-skills', 'connections', 'builtins'] as const) {
    const view = { kind: 'extensions', section } as const
    assert.deepEqual(readWorkspaceRoute(workspaceHref(view)), view)
    assert.equal(ecosystemArea(view), 'installed')
  }
  assert.equal(ecosystemArea(libraryView('expert')), 'experts')
  assert.equal(ecosystemArea(libraryView('plugin')), 'installed')
  assert.equal(ecosystemArea({ kind: 'development', resource: 'skill' }), 'development')
  assert.equal(ecosystemArea({ kind: 'home' }), undefined)
})

test('all online market links open the matching category in the extension market', () => {
  const base = '#/ecosystem/extensions/market'
  for (const [oldLink, marketKind, href] of [
    ['#/ecosystem/skills/market', 'skill', base + '/skill'],
    ['#/ecosystem/experts/market', 'expert', base + '/expert'],
    [base, 'plugin', base],
  ] as const) {
    const view = { kind: 'extensions', section: 'market', marketKind } as const
    assert.deepEqual(readWorkspaceRoute(oldLink), view)
    assert.equal(workspaceHref(view), href)
    assert.deepEqual(readWorkspaceRoute(href), view)
  }
  assert.equal(workspaceHref(readWorkspaceRoute(base + '/unknown')), base)
})
