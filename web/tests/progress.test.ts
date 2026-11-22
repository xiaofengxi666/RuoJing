import assert from 'node:assert/strict'
import { test } from 'node:test'
import { progressOf, projectStatus, taskProgress } from '../src/progress.ts'
import type { Project, Run, Task } from '../src/types.ts'

const project = (preview_url: string | null = null) => ({ preview_url } as Project)
const task = (id: string, role: string, status: Task['status'], superseded = false) => ({ id, role, status, title: id, superseded } as Task)
const run = (status: Run['status'], tasks: Task[] = [], extra: Partial<Run> = {}) => ({ status, tasks, prompt: '做一个游戏', ...extra } as Run)

test('production steps follow the run through planning, experts and QA', () => {
  assert.equal(projectStatus(run('queued'), project()).label, '排队中')
  assert.ok(progressOf(run('queued'), project()).title.includes('排队'))
  assert.deepEqual([progressOf(null, project()).current, progressOf(null, project()).tone], [0, 'idle'])
  assert.equal(progressOf(run('planning'), project()).current, 1)
  const making = progressOf(run('running', [task('a', 'designer', 'completed'), task('b', 'web_engineer', 'running')]), project())
  assert.equal(making.current, 2)
  assert.ok(making.title.includes('1 / 2'))
  assert.ok(making.desc.includes('b'))
  assert.equal(progressOf(run('running', [task('qa', 'qa', 'running')]), project()).current, 3)
})

test('single-agent progress describes independent creation without claiming separate QA', () => {
  const active = progressOf(run('running', [task('make', 'agent', 'running')], { mode: 'agent' }), project())
  assert.match(active.title, /智能体制作中/)
  assert.doesNotMatch(active.title, /专家团/)
  const done = progressOf(run('completed', [], { mode: 'agent', summary: '已修改代码，尚未运行 Unreal。' }), project())
  assert.equal(done.desc, '已修改代码，尚未运行 Unreal。')
  assert.doesNotMatch(done.title, /验收|试玩/)
})

test('completion only claims the playtest step when there is a game to play', () => {
  assert.equal(progressOf(run('completed'), project('/play/p/index.html')).done, 5)
  assert.equal(progressOf(run('completed'), project()).done, 4)
  const asset = run('completed', [], { acceptance: { goal: '换图', scope: 'asset', criteria: [] } })
  assert.equal(progressOf(asset, project('/play/p/index.html')).title, '本轮制作完成')
})

test('a completed Unreal project points to its Windows package when it has no web preview', () => {
  const unreal: Project = { ...project(), engine: 'unreal' }
  assert.deepEqual(projectStatus(run('completed'), unreal), { label: '制作完成', tone: 'good' })
  assert.match(progressOf(run('completed'), unreal).desc, /试玩页.*Windows/)
})

test('replacement tasks count toward progress while the original attempt stays in history', () => {
  const original = task('original', 'agent', 'incomplete', true)
  const delivered = task('delivery', 'agent', 'completed')
  const checked = task('verification', 'agent', 'completed')
  const tasks = [original, delivered, checked]
  assert.deepEqual(taskProgress(tasks), { currentTasks: [delivered, checked], done: 2, total: 2 })
  assert.equal(tasks.length, 3)

  const inProgress = run('running', [
    task('old-done', 'agent', 'completed', true), task('old-qa', 'qa', 'running', true),
    delivered, task('verification', 'agent', 'running'),
  ])
  const progress = progressOf(inProgress, project())
  assert.match(progress.title, /1 \/ 2/)
  assert.equal(progress.current, 2)
  assert.equal(progress.desc, '正在进行：verification')
  assert.equal(projectStatus(inProgress, project()).label, '制作中 1/2')
})

test('project status names the state that needs the creator', () => {
  assert.equal(projectStatus(null, project()).label, '待开始')
  assert.deepEqual(projectStatus(null, project('/play/p/index.html')), { label: '可试玩', tone: 'good' })
  assert.deepEqual(projectStatus(run('awaiting_approval'), project()), { label: '待确认计划', tone: 'warn' })
  // 被补救计划替代的任务不计入进度
  const tasks = [task('a', 'designer', 'completed'), task('b', 'web_engineer', 'failed', true), task('c', 'web_engineer', 'running')]
  assert.deepEqual(projectStatus(run('running', tasks), project()), { label: '制作中 1/2', tone: 'busy' })
  assert.equal(projectStatus(run('interrupted'), project('/play/p/index.html')).label, '待恢复')
  assert.equal(projectStatus(run('failed'), project()).label, '待继续')
})
