import assert from 'node:assert/strict'
import test from 'node:test'
import { mindDiscussion, mindDraft, selectMindPlan } from '../src/game-mind.ts'
import type { GameMind, MindPlan } from '../src/types.ts'

const makePlan = (id: MindPlan['id']): MindPlan => ({
  id, title: `方向 ${id}`, basis: '本地推荐依据', check: '检查资源收支', steps: [{ role: '策划', task: '检查边界' }],
})
const plans = [makePlan('direction'), makePlan('systems'), makePlan('art')]
const mind: GameMind = {
  revision: 'source-id', canvas_revision: 'canvas-id', stage: '验证玩法', question: '', plans,
  sections: [{ kind: 'memory', count: 2, items: [{ id: 'private-id', label: '个人的项目记忆' }] }],
  browser_ready: false, browser_note: '暂无入口', warnings: [],
}

test('goals can suggest a direction without overriding an explicit selection or decision', () => {
  assert.equal(selectMindPlan(plans, undefined, ''), plans[0])
  assert.equal(selectMindPlan(plans, undefined, '增加宠物系统，保留经济'), plans[1])
  assert.equal(selectMindPlan(plans, undefined, '统一 UI 配色'), plans[2])
  assert.equal(selectMindPlan(plans, 'direction', '统一画面'), plans[0])
  const confirmed = { ...makePlan('iteration'), feedback_id: 'review-id' }
  assert.equal(selectMindPlan([confirmed, ...plans], undefined, '宠物'), confirmed)
  assert.equal(selectMindPlan([makePlan('rethink')], 'systems', '宠物').id, 'rethink')
})

test('drafts preserve goals, roles, checks and version context without copying private samples', () => {
  const text = mindDraft(mind, plans[1], '  保持经济平衡  ', '引用的反馈草稿')
  for (const expected of ['保持经济平衡', '引用的反馈草稿', 'source-id', 'canvas-id', '有效记忆 2', '策划：检查边界', '检查资源收支',
    'read_project(game_mind=true)', 'read_project(world_focus="*")']) assert.ok(text.includes(expected), expected)
  assert.doesNotMatch(text, /private-id|个人的项目记忆|本地推荐依据/)
  assert.match(mindDraft(mind, makePlan('rethink'), '新方向'), /只提交新提案，不改工程/)
})

test('GameMind excerpts expose only previewed summary fields, with no notes, drafts or memory', () => {
  const overview: GameMind = {
    ...mind, question: '宠物能否自己经营？', plans: [{ ...makePlan('iteration'), basis: '已确认首局三分钟' }],
    sections: [...mind.sections,
      { kind: 'design', count: 1, items: [{ id: 'a', label: '入住规则' }] },
      { kind: 'knowledge', count: 1, items: [{ id: 'b', label: '已发布的策划案' }] },
      { kind: 'drafts', count: 1, items: [{ id: 'c', label: '未发布的文档' }] },
      { kind: 'notes', count: 1, items: [{ id: 'd', label: '尚未决定' }] },
      { kind: 'files', count: 1, items: [{ id: 'e', label: 'internal.ts' }] }],
  }
  const text = mindDiscussion({ name: '雨巷旅馆', description: '🌟'.repeat(801) }, overview)
  for (const word of ['雨巷旅馆', '验证玩法', '入住规则', '已发布的策划案', '已确认首局三分钟', '宠物能否自己经营？', '🌟'.repeat(800) + '…']) {
    assert.ok(text.includes(word), word)
  }
  assert.doesNotMatch(text, /未发布|尚未决定|internal|private-id|个人的项目记忆|canvas-id|source-id/)
  assert.doesNotMatch(mindDraft(overview, plans[0], ''), /知识草稿|画布便签|尚未决定|未发布/)
})
