import assert from 'node:assert/strict'
import { test } from 'node:test'
import { discussionContext, discussionPerspective, discussionRequest, productionDraft } from '../src/creation-discussion.ts'
import type { TeamProfile } from '../src/types.ts'
import { nameFromPrompt } from '../src/ui.ts'

test('discussion sends a recent contiguous window of complete question/answer pairs', () => {
  const turns = Array.from({ length: 15 }, (_, index) => ({ question: `问题 ${index}`, answer: '答复' }))
  assert.deepEqual(discussionContext(turns), turns.slice(3))
  const full = { question: '问'.repeat(8000), answer: '🌟'.repeat(8000) }
  assert.deepEqual(discussionContext([...turns, full, full]), [full, full])
  assert.deepEqual(discussionContext([turns[0], full, full, turns[1]]), [full, turns[1]])
  assert.equal(turns.length, 15)
})

test('organizing a long discussion carries earlier user decisions without old suggestions or extra chat cost', () => {
  const first = { question: '不做装饰，首版只在白天营业。', answer: '建议增加许多装饰。' }
  const changed = { question: '每局从十分钟改为三分钟。', answer: '明白。' }
  const recent = Array.from({ length: 12 }, (_, index) => ({ question: `讨论第 ${index} 天`, answer: '回顾营收。' }))
  const turns = [first, changed, ...recent]
  assert.deepEqual(discussionRequest('chat', '下一天呢？', turns), { action: 'chat', history: recent, prompt: '下一天呢？' })
  for (const action of ['design', 'handoff'] as const) {
    assert.deepEqual(discussionRequest(action, '未发送', turns), {
      action, history: recent, earlier_questions: [first.question, changed.question],
    })
  }
  const large = { question: '🌟'.repeat(8000), answer: '文'.repeat(8000) }
  assert.deepEqual(discussionRequest('handoff', '', [first, large, large]), { action: 'handoff', history: [large, large] })
  assert.deepEqual(discussionRequest('design', '', [first, large, ...recent]).earlier_questions, [large.question])
  const many = Array.from({ length: 75 }, (_, i) => ({ question: '第' + i + '次调整', answer: '已记录' }))
  assert.deepEqual(discussionRequest('handoff', '', many).earlier_questions, many.slice(-60, -12).map(turn => turn.question))
})

test('only an explicit chat submission includes the unsent draft, even for application commands', () => {
  const history = [{ question: '小游戏', answer: '经营旅馆' }]
  const prompt = '@Computer use 开始制作'
  assert.deepEqual(discussionRequest('chat', ` ${prompt} `, history), { action: 'chat', prompt, history })
  assert.deepEqual(discussionRequest('design', prompt, history), { action: 'design', history })
  assert.deepEqual(discussionRequest('handoff', prompt, history), { action: 'handoff', history })
  assert.equal(productionDraft(prompt), '制作需求：\n' + prompt)
  assert.throws(() => productionDraft('字'.repeat(8000)), /超过/)
})

test('discussion uses the selected perspective without sending team instructions or production settings', () => {
  const team: TeamProfile = {
    id: 'secret-id', version: 1, name: '私有团队', description: '仅供制作', updated_at: '',
    engine: 'web', members: ['producer', 'qa', 'web_engineer', 'artist'].map(role => ({ role, instructions: '制作指令' })),
    instructions: '内部指令', skill_ids: ['internal'], enabled: true,
  }
  assert.deepEqual(discussionPerspective('agent', 'artist', ['designer'], team), {})
  assert.deepEqual(discussionPerspective('expert', 'artist', ['designer'], team), { mode: 'expert', expert_roles: ['artist'] })
  assert.deepEqual(discussionPerspective('auto', 'artist', ['designer']), { mode: 'auto', expert_roles: ['designer'] })
  assert.deepEqual(discussionPerspective('team', 'artist'), { mode: 'team' })
  const perspective = discussionPerspective('team', 'artist', ['designer'], team)
  const history = [{ question: '小游戏', answer: '经营旅馆' }]
  assert.deepEqual(discussionRequest('handoff', '未发送', history, perspective), {
    action: 'handoff', history, mode: 'team', expert_roles: ['qa', 'web_engineer', 'artist'],
  })
})

test('project names come from the editable task title or goal, not the handoff label', () => {
  assert.equal(nameFromPrompt(productionDraft('雨巷旅馆\n已确认需求：接待三位客人。')), '雨巷旅馆')
  assert.equal(nameFromPrompt(productionDraft('# **猫咪旅店**\n目标：接待客人。')), '猫咪旅店')
  assert.equal(nameFromPrompt(productionDraft('项目目标：做一款雨天经营游戏。')), '雨天经营游戏')
  assert.equal(nameFromPrompt('帮我做一个像素游戏，收集星星'), '像素游戏')
})
