import assert from 'node:assert/strict'
import test from 'node:test'
import {
  compareVersions, componentReferenceNode, hasComponentReference, matchesComponentQuery, mergeCatalog, sameSelection,
  withComponentReference,
} from '../src/game-components.ts'
import { emptyDoc } from '../src/canvas.ts'
import type { GameComponent, InstalledGameComponent } from '../src/types.ts'

const component: InstalledGameComponent = {
  id: 'rpg-lobby-ui', name: 'RPG Lobby', version: '1.0.0', engines: ['web'], category: 'ui',
  license: 'Apache-2.0', description: 'Lobby UI', tags: [], features: [], interfaces: ['mountRpgLobby'],
  dependencies: [],
  canvas_summary: 'Character lobby', agent_instructions: 'Reuse the project state.', files: [{ path: 'ruojing-components/rpg-lobby-ui/1.0.0/rpg-lobby.js', size: 10 }],
  manifest_path: 'ruojing-components/rpg-lobby-ui/1.0.0/component.json', effect_asset_ids: ['ast_fx'], installed_at: '2026-12-01',
}

test('component canvas reference carries identity, interface, files, and effect links', () => {
  const node = componentReferenceNode(component)
  assert.equal(node.type, 'note')
  if (node.type !== 'note') return
  assert.match(node.data.text, /ruojing-component:\/\/rpg-lobby-ui@1\.0\.0/)
  assert.match(node.data.text, /mountRpgLobby/)
  assert.match(node.data.text, /ast_fx/)
  assert.equal(node.layout_group, '游戏组件')
  assert.equal(hasComponentReference({ ...emptyDoc(), nodes: [node] }, component), true)
  assert.equal(hasComponentReference(emptyDoc(), component), false)
})

const manifest = (id: string, version: string, extra: Partial<GameComponent> = {}): GameComponent => ({
  id, name: id, version, engines: ['web'], category: 'ui', license: 'MIT', description: '', tags: [], features: [],
  dependencies: [], interfaces: [], canvas_summary: '', agent_instructions: '', files: [], ...extra,
})

test('compareVersions orders numeric parts, prereleases, and ignores build metadata', () => {
  assert.equal(compareVersions('1.0.0', '1.0.0'), 0)
  assert.ok(compareVersions('1.10.0', '1.9.3') > 0)
  assert.ok(compareVersions('1.0.0', '2.0.0') < 0)
  assert.ok(compareVersions('1.0.0-beta.2', '1.0.0') < 0)
  assert.ok(compareVersions('1.0.0-beta.10', '1.0.0-beta.2') > 0)
  assert.equal(compareVersions('1.0.0+build.5', '1.0.0'), 0)
})

test('mergeCatalog keeps the newest copy and returns the same array when nothing changes', () => {
  const current = [manifest('a', '1.0.0'), manifest('b', '2.0.0')]
  assert.equal(mergeCatalog(current, [manifest('a', '1.0.0'), manifest('b', '1.5.0')]), current)
  const merged = mergeCatalog(current, [manifest('a', '1.1.0'), manifest('c', '0.1.0')])
  assert.deepEqual(merged.map(item => `${item.id}@${item.version}`), ['a@1.1.0', 'b@2.0.0', 'c@0.1.0'])
})

test('matchesComponentQuery searches name, id, tags, and features case-insensitively', () => {
  const lobby = manifest('rpg-lobby-ui', '1.0.0', { name: 'RPG 主界面', tags: ['二次元'], features: ['Daily Quests'] })
  assert.equal(matchesComponentQuery(lobby, ''), true)
  assert.equal(matchesComponentQuery(lobby, 'LOBBY'), true)
  assert.equal(matchesComponentQuery(lobby, '二次元'), true)
  assert.equal(matchesComponentQuery(lobby, 'daily'), true)
  assert.equal(matchesComponentQuery(lobby, 'gacha'), false)
})

test('sameSelection ignores order', () => {
  assert.equal(sameSelection(['a', 'b'], ['b', 'a']), true)
  assert.equal(sameSelection(['a'], ['a', 'b']), false)
  assert.equal(sameSelection(['a', 'c'], ['a', 'b']), false)
})

test('withComponentReference places a new note right of existing nodes and stacks later ones', () => {
  const doc = emptyDoc()
  const first = withComponentReference(doc, component)!
  assert.equal(first.nodes.length, 1)
  assert.ok(hasComponentReference(first, component))
  const other = { ...component, id: 'mini-game-lobby', name: 'Mini Lobby' }
  const second = withComponentReference(first, other)!
  assert.equal(second.nodes.length, 2)
  assert.equal(second.nodes[1].x, second.nodes[0].x)
  assert.ok(second.nodes[1].y > second.nodes[0].y)
  assert.equal(withComponentReference(second, component), null)
})

test('withComponentReference refreshes the note of an older version instead of adding one', () => {
  const doc = withComponentReference(emptyDoc(), component)!
  const updated = withComponentReference(doc, { ...component, version: '1.1.0' })!
  assert.equal(updated.nodes.length, 1)
  assert.equal(updated.nodes[0].id, doc.nodes[0].id)
  assert.ok(hasComponentReference(updated, { id: component.id, version: '1.1.0' }))
})

test('a UI component with a preview goes on the canvas as a component node next to its old note', () => {
  const ui = { ...component, version: '1.1.0', preview: { entry: 'rpg-lobby.js', mount: 'mountRpgLobby', stylesheets: [], width: 1280, height: 720, params: [] } }
  const withNote = withComponentReference(emptyDoc(), component)!
  const next = withComponentReference(withNote, ui)!
  assert.deepEqual(next.nodes.map(node => node.type), ['note', 'component'])
  const node = next.nodes[1]
  assert.equal(node.type === 'component' && node.data.component_id, 'rpg-lobby-ui')
  assert.ok(node.y > next.nodes[0].y)
  assert.ok(hasComponentReference(next, ui))
  assert.equal(withComponentReference(next, ui), null)
})
