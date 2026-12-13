import test from 'node:test'
import assert from 'node:assert/strict'
import { createNode, emptyDoc, newItem } from '../src/canvas.ts'
import {
  applyInferredSemantics,
  buildBlueprintFromDoc,
  buildBlueprintFromPlan,
  buildExpertCursors,
  buildProcessTrail,
  inferItemSemantics,
  isUnbuiltDraft,
  resolveLeftSplitDrag,
} from '../src/canvas-blueprint.ts'

test('inferItemSemantics detects percent, seconds, boolean and asset fields', () => {
  assert.equal(inferItemSemantics('暴击概率')?.tag, 'percent')
  assert.equal(inferItemSemantics('暴击概率')?.unit, '%')
  assert.equal(inferItemSemantics('技能冷却')?.tag, 'seconds')
  assert.equal(inferItemSemantics('技能冷却')?.unit, '秒')
  assert.equal(inferItemSemantics('是否无敌开关')?.tag, 'boolean')
  assert.equal(inferItemSemantics('主角立绘')?.tag, 'asset')

  const item = newItem('number')
  const { item: next, inferred } = applyInferredSemantics(item, '闪避概率')
  assert.equal(inferred?.tag, 'percent')
  assert.equal(next.unit, '%')
  assert.equal(next.max, 100)

  const bound = { ...newItem('number'), binding: { file: 'game.js', anchor: 'const RATE = 1' } }
  assert.equal(applyInferredSemantics(bound, '暴击概率').inferred, null)
})

test('resolveLeftSplitDrag computes snap fullscreen, canvas collapse and fade', () => {
  const full = resolveLeftSplitDrag(120, 1280)
  assert.equal(full.snapFullscreen, true)
  assert.equal(full.fadeProgress, 1)

  const mid = resolveLeftSplitDrag(340, 1280)
  assert.equal(mid.snapFullscreen, false)
  assert.equal(mid.snapCanvasCollapsed, false)
  assert.equal(mid.width, 340)

  const collapse = resolveLeftSplitDrag(1150, 1280)
  assert.equal(collapse.snapCanvasCollapsed, true)
})

test('buildExpertCursors and buildProcessTrail summarize multi-expert drawing', () => {
  const entity = createNode('entity', 100, 100, '主角')
  const params = createNode('params', 500, 100, '战斗数值')
  const cursors = buildExpertCursors([entity, params], [entity.id, params.id])
  assert.equal(cursors.length, 2)
  assert.equal(cursors[0].label, '策划')
  assert.equal(cursors[1].label, '数值')
  assert.ok(buildProcessTrail(['entity', 'params', 'rule']).includes('角色与数值'))
})

test('buildBlueprintFromDoc and buildBlueprintFromPlan build 3 swimlanes and 3 UI cards', () => {
  const doc = emptyDoc()
  const game = createNode('game', 0, 0, '星海突围')
  if (game.type === 'game') game.data.goal = '击败 Boss 通关'
  const rule = createNode('rule', 300, 0, '击败Boss结算')
  doc.nodes.push(game, rule)
  const bp = buildBlueprintFromDoc('星海突围', doc)
  assert.equal(bp.phases.length, 3)
  assert.equal(bp.uiCards.length, 3)
  assert.equal(bp.phases[2].items[0].title, '胜负判定')
  assert.equal(bp.phases[2].items[1].title, '击败Boss结算')

  const planBp = buildBlueprintFromPlan('塔防原型', {
    summary: '放置防御塔抵御波次',
    tasks: [
      { id: 't1', role: '策划', title: '开局引导与波次配置', depends_on: [] },
      { id: 't2', role: '工程师', title: '核心战斗循环', depends_on: ['t1'] },
    ],
  })
  assert.equal(planBp.phases[0].items.length, 1)
  assert.equal(planBp.phases[1].items.length, 1)
})

test('isUnbuiltDraft identifies projects without preview or workspace', () => {
  assert.equal(isUnbuiltDraft({ preview_url: null, source: 'prompt', workspace_path: null }), true)
  assert.equal(isUnbuiltDraft({ preview_url: '/preview/1', source: 'prompt', workspace_path: null }), false)
  assert.equal(isUnbuiltDraft({ preview_url: null, source: 'existing', workspace_path: 'E:/g' }), false)
})
