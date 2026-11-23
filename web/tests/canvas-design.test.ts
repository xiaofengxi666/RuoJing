import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  characterRoleOf, characterTagline, designProgress, linkQuest, questBoard, questIssues, questPlaces, questRoute, questStatusOf, recipeTiers,
  relationLayout, relationTone, roleOf,
} from '../src/canvas-design.ts'
import type { CanvasNode, CanvasQuest } from '../src/types.ts'

type Rule = Extract<CanvasNode, { type: 'rule' }>
type Level = Extract<CanvasNode, { type: 'level' }>

const quest = (id: string, lane: CanvasQuest['lane'], next: string[] = [], when = '条件', then = '结果'): Rule => ({
  id, type: 'rule', name: id, x: 0, y: 0, data: { when, then, enabled: true, quest: { lane, next } },
} as unknown as Rule)
const place = (id: string, quest_id: string | null, x: number, y: number): Level => ({
  id, type: 'level', name: id, x: 0, y: 0, data: { description: '', items: [], location: { x, y, quest_id } },
} as unknown as Level)

test('old cards and quests fall back to supporting role and draft status', () => {
  assert.equal(roleOf({}), 'supporting')
  assert.equal(questStatusOf({}), 'draft')
  assert.equal(questStatusOf({ status: 'implemented' }), 'implemented')
})

test('imported role text maps onto character roles', () => {
  assert.equal(characterRoleOf('女主角'), 'protagonist')
  assert.equal(characterRoleOf('第二主角'), 'deuteragonist')
  assert.equal(characterRoleOf('最终 BOSS'), 'antagonist')
  assert.equal(characterRoleOf('星航公会'), 'faction')
  assert.equal(characterRoleOf('NPC'), 'npc')
  assert.equal(characterRoleOf('导师'), 'mentor')
  assert.equal(characterRoleOf('旅伴（小狗）'), 'ally')
  assert.equal(characterRoleOf(''), 'supporting')
  assert.equal(characterRoleOf('未知'), 'supporting')
})

test('questBoard lays quests out by story depth across lanes', () => {
  const quests = [
    quest('prologue', 'main', ['ch1']),
    quest('ch1', 'main', ['ch2', 'dango']),
    quest('ch2', 'main'),
    quest('dango', 'side', ['secret']),
    quest('secret', 'hidden'),
    quest('loose', 'side'),
  ]
  const board = questBoard(quests)
  const at = Object.fromEntries(board.placements.map((p) => [p.id, [p.lane, p.column, p.row]]))
  assert.deepEqual(at.prologue, ['main', 0, 0])
  assert.deepEqual(at.ch1, ['main', 1, 0])
  assert.deepEqual(at.ch2, ['main', 2, 0])
  assert.deepEqual(at.dango, ['side', 2, 0])
  assert.deepEqual(at.secret, ['hidden', 3, 0])
  assert.deepEqual(at.loose, ['side', 0, 0])
  assert.equal(board.columns, 4)
  assert.deepEqual(board.previous.get('dango'), ['ch1'])
  assert.equal(board.cyclic.size, 0)
})

test('questBoard stacks quests sharing a column and survives cycles', () => {
  const board = questBoard([quest('a', 'side', ['b', 'c']), quest('b', 'side', ['a']), quest('c', 'side')])
  assert.deepEqual([...board.cyclic].sort(), ['a', 'b'])
  assert.ok(board.placements.every((p) => Number.isFinite(p.column)))
  const stacked = questBoard([quest('root', 'main', ['x', 'y']), quest('x', 'side'), quest('y', 'side')])
  assert.equal(stacked.laneRows.side, 2)
  assert.deepEqual(stacked.placements.filter((p) => p.lane === 'side').map((p) => p.row), [0, 1])
})

test('questIssues flags blanks, loops and unlinked quests', () => {
  const quests = [quest('a', 'main', ['b']), quest('b', 'main', ['a'], ''), quest('lonely', 'side', [], '条件', '')]
  const texts = questIssues(quests).map((i) => i.id + ':' + i.text)
  assert.ok(texts.includes('b:未填写触发条件'))
  assert.ok(texts.includes('lonely:未填写任务结果'))
  assert.ok(texts.includes('lonely:尚未接入任何任务链'))
  assert.ok(texts.some((t) => t.startsWith('a:后续任务绕回了自己')))
  assert.deepEqual(questIssues([quest('solo', 'main')]), [])
})

test('questRoute follows the lane order through linked places', () => {
  const quests = [quest('q1', 'main', ['q2']), quest('q2', 'main', ['q3']), quest('q3', 'main'), quest('s', 'side')]
  const levels = [place('port', 'q2', 70, 30), place('city', 'q1', 10, 80), place('gate', 'q3', 90, 10), place('farm', 's', 5, 5)]
  assert.deepEqual(questRoute(quests, levels).map((p) => p.id), ['city', 'port', 'gate'])
  assert.deepEqual(questRoute(quests, levels, 'side').map((p) => p.id), ['farm'])
  assert.deepEqual(questPlaces(levels).get('q2'), ['port'])
})

test('relationLayout centres the selected character and keeps everyone inside the view', () => {
  const ids = Array.from({ length: 14 }, (_, i) => 'c' + i)
  const pos = relationLayout(ids, 'c3')
  assert.deepEqual(pos.get('c3'), { x: 50, y: 50 })
  assert.equal(pos.size, 14)
  for (const { x, y } of pos.values()) assert.ok(x >= 0 && x <= 100 && y >= 0 && y <= 100)
  assert.equal(new Set([...pos.values()].map((p) => p.x + ',' + p.y)).size, 14)
  assert.deepEqual(relationLayout(['solo']).get('solo'), { x: 50, y: 50 })
})

const recipe = (id: string, ingredients: [string, number][], product: string): Rule => ({
  id, type: 'rule', name: id, x: 0, y: 0, data: { when: '合成', then: '得到', enabled: true,
    recipe: { ingredients: ingredients.map(([name, quantity]) => ({ name, quantity })), product: { name: product, quantity: 1 } } },
} as unknown as Rule)

test('recipeTiers sorts items into raw materials, intermediates and final products', () => {
  const tiers = recipeTiers([
    recipe('tool', [['木板', 2], [' 铁锭', 1]], '工具'),
    recipe('plank', [['原木', 1]], '木板'),
    recipe('ingot', [['铁矿', 2]], '铁锭'),
    recipe('ignored', [], ''),
  ])
  assert.deepEqual(tiers.raw, ['原木', '铁矿'])
  assert.deepEqual(tiers.intermediate, ['木板', '铁锭'])
  assert.deepEqual(tiers.final, ['工具'])
  assert.deepEqual(tiers.makers.get('木板'), ['plank'])
  assert.deepEqual(tiers.uses.get('铁锭'), ['tool'])
})

test('recipeTiers treats a crafting loop as intermediates rather than looping', () => {
  const tiers = recipeTiers([recipe('a', [['水', 1]], '冰'), recipe('b', [['冰', 1]], '水')])
  assert.deepEqual(tiers.raw, [])
  assert.deepEqual(tiers.intermediate, ['水', '冰'])
  assert.deepEqual(tiers.final, [])
})

test('designProgress scores quests, characters and places and lists what is missing', () => {
  const done = quest('done', 'main', ['mid'])
  done.data.quest!.status = 'implemented'
  const mid = quest('mid', 'side', [], '', '有结果')
  mid.data.quest!.status = 'writing'
  const hero = { id: 'hero', type: 'entity', name: '米诺', x: 0, y: 0, data: { description: '', items: [],
    character: { identity: '星航员', personality: '倔强', motivation: '寻父', portrait: 'img', relations: [] } } }
  const npc = { id: 'npc', type: 'entity', name: '商人', x: 0, y: 0, data: { description: '', items: [],
    character: { identity: '商人', motivation: '', portrait: null, relations: [] } } }
  const map = { id: 'map', type: 'level', name: '地图', x: 0, y: 0, data: { description: '', items: [],
    tilemap: { cols: 8, rows: 8, tiles: 'g'.repeat(64), stamps: [] } } }
  const nodes = [done, mid, hero, npc, place('port', 'done', 10, 10), place('cave', null, 50, 50), map,
    recipe('tool', [['木板', 1]], '工具')] as unknown as CanvasNode[]
  const p = designProgress({ nodes })
  assert.equal(p.quests.total, 2)
  assert.deepEqual(p.quests.byStatus, { draft: 0, writing: 1, implemented: 1 })
  assert.deepEqual(p.quests.byLane.main, { total: 1, implemented: 1 })
  assert.equal(p.questScore, 0.75)
  assert.equal(p.characterScore, 5 / 8)
  assert.deepEqual(p.characters, { total: 2, complete: 1 })
  assert.deepEqual(p.places, { total: 2, linked: 1 })
  assert.equal(p.placeScore, 0.5)
  assert.equal(p.percent, Math.round((100 * (0.75 + 5 / 8 + 0.5)) / 3))
  assert.equal(p.maps, 1)
  assert.equal(p.recipes, 1)
  const todo = p.todo.map((t) => `${t.area}:${t.name}:${t.text}`)
  assert.ok(todo.includes('quest:mid:未填写触发条件'))
  assert.ok(todo.includes('character:商人:待补充性格、动机、立绘'))
  assert.ok(todo.includes('place:cave:尚未关联任务'))
  assert.ok(!todo.some((t) => t.startsWith('character:米诺')))
})

test('designProgress reports no percentage for a canvas without design content', () => {
  const p = designProgress({ nodes: [] })
  assert.equal(p.percent, null)
  assert.equal(p.questScore, null)
  assert.deepEqual(p.todo, [])
})

test('relationTone colours kin, bonds and rivals, keeping 师父 out of kin', () => {
  assert.equal(relationTone('父亲'), 'kin')
  assert.equal(relationTone('故乡'), 'kin')
  assert.equal(relationTone('搭档'), 'bond')
  assert.equal(relationTone('师父'), 'bond')
  assert.equal(relationTone('宿敌'), 'rival')
  assert.equal(relationTone('首席领航员'), 'other')
})

test('characterTagline falls back from identity to motivation to description', () => {
  assert.equal(characterTagline({ identity: ' 云海港最老的船长\n退休', motivation: '守护港口' }), '云海港最老的船长')
  assert.equal(characterTagline({ identity: '', motivation: '找到父亲' }), '找到父亲')
  assert.equal(characterTagline({ identity: '', motivation: '' }, '能闻出风向的小狗'), '能闻出风向的小狗')
  assert.equal(characterTagline({ identity: '', motivation: '' }), '')
})

test('linkQuest appends a successor once and leaves invalid links as the same doc', () => {
  const doc = { nodes: [quest('a', 'main'), quest('b', 'side'), place('port', null, 0, 0)] as CanvasNode[] }
  const linked = linkQuest(doc, 'a', 'b')
  assert.deepEqual((linked.nodes[0] as Rule).data.quest!.next, ['b'])
  assert.equal((doc.nodes[0] as Rule).data.quest!.next.length, 0)
  assert.equal(linkQuest(linked, 'a', 'b'), linked)
  assert.equal(linkQuest(doc, 'a', 'a'), doc)
  assert.equal(linkQuest(doc, 'a', 'port'), doc)
  assert.equal(linkQuest(doc, 'port', 'a'), doc)
  assert.equal(linkQuest(doc, 'a', 'missing'), doc)
})
