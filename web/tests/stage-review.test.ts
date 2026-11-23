import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isStageGate, stageReview } from '../src/stage-review.ts'
import type { Run, Task } from '../src/types.ts'

const task = (id: string, extra: Partial<Task> = {}) => ({ id, role: 'artist', title: id, instructions: '', depends_on: [], status: 'pending',
  result: '', error: '', artifacts: [], started_at: null, finished_at: null, ...extra }) as Task

const spec = { id: 'hero', role: 'artist', title: '主角立绘', instructions: '画主角', depends_on: [], result: '主角已完成',
  artifacts: ['hero.png', 'ast_0123456789ab', 'ast_ffffffffffff'], revision: 'a'.repeat(64) }
const pending = { session_id: 'review:hero', key: 'stage@approval:x', tool: 'approve_task_result', arguments: JSON.stringify(spec), reason: 'approval' as const,
  message: '阶段「主角立绘」已产出，请查看工程中的风格或操作手感，确认后下游才能开始。拒绝将结束本次运行。' }
const run = {
  id: 'run_1', project_id: 'prj 1', status: 'interrupted', pending_calls: [pending],
  tasks: [
    task('hero', { status: 'pending', changes: [{ path: 'assets/hero.png', deleted: false, size: 1, edits: 1 }, { path: 'src/main.js', deleted: false, size: 1, edits: 1 }, { path: 'old.png', deleted: true, size: 0, edits: 1 }] }),
    task('build', { role: 'web_engineer', title: '接入主角', depends_on: ['hero'] }),
    task('stale', { depends_on: ['hero'], superseded: true }),
    task('done', { depends_on: ['hero'], status: 'completed' }),
  ],
  skill_loads: [
    { skill_id: 'pixel', name: '像素风', version: 2, role: 'artist', task_id: 'hero', session_id: 's', ts: '' },
    { skill_id: 'pixel', name: '像素风', version: 2, role: 'artist', task_id: 'hero', session_id: 's', ts: '' },
    { skill_id: 'ui', name: '界面', version: 1, role: 'designer', task_id: 'other', session_id: 's', ts: '' },
  ],
  skill_reference_reads: [
    { task_id: 'hero', skill_id: 'pixel', path: 'references/palette.md', offset: 0 },
    { task_id: 'hero', skill_id: 'pixel', path: 'references/palette.md', offset: 1200 },
    { task_id: 'other', skill_id: 'ui', path: 'references/menus.md', offset: 0 },
  ],
  knowledge_reads: [
    { task_id: 'hero', title: '世界观设定', version: 3 },
    { task_id: 'other', title: '剧情节奏', version: 1 },
  ],
} as unknown as Run

test('only stage gates get a review card', () => {
  assert.equal(isStageGate(pending), true)
  assert.equal(isStageGate({ ...pending, tool: 'approve_task' }), true)
  assert.equal(isStageGate({ ...pending, tool: 'write_file' }), false)
  assert.equal(stageReview({ ...pending, tool: 'write_file' }, run), null)
  assert.equal(stageReview({ ...pending, arguments: 'not json' }, run), null)
})

test('result card shows what was delivered, what it unlocks and which skill versions were used', () => {
  const assets = [{ id: 'ast_0123456789ab', name: '主角概念', kind: 'image', url: '/files/p/assets/a.png', preview_url: null },
    { id: 'ast_ffffffffffff', name: '模型', kind: 'model', url: '/files/p/assets/a.glb', preview_url: null }]
  const review = stageReview(pending, run, assets)!
  assert.equal(review.after, true)
  assert.equal(review.changed, false)
  // 工程图片走受票据保护的 /files 路径，资产库只收录图片类，已删除文件不预览。
  assert.deepEqual(review.images.map(item => item.url), ['/files/prj%201/game/assets/hero.png', '/files/p/assets/a.png'])
  assert.deepEqual(review.downstream.map(item => item.id), ['build'])
  assert.deepEqual(review.skills, [{ name: '像素风', version: 2 }])
  assert.deepEqual(review.skillReferences, ['pixel/references/palette.md'])
  assert.deepEqual(review.references, ['世界观设定 v3'])
  assert.equal(review.files.length, 3)
})

test('before-work approval gives the stage to its expert even when later tasks depend on it', () => {
  const review = stageReview({ ...pending, tool: 'approve_task' }, run)!
  assert.equal(review.after, false)
  assert.deepEqual(review.downstream, [])
})

test('a re-issued gate after the project changed is flagged so the user knows why they are asked again', () => {
  const again = { ...pending, message: '阶段「主角立绘」的产出在等待确认期间有变化（工程版本或任务范围已更新），请重新查看后确认，下游才会开始。拒绝将结束本次运行。' }
  assert.equal(stageReview(again, run)!.changed, true)
  assert.equal(stageReview({ ...pending, tool: 'approve_task', message: '阶段「x」的任务范围已变化，请重新确认；拒绝此阶段将结束本次运行。' }, run)!.changed, true)
})
