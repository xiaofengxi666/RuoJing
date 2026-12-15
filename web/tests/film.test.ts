import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sceneAt, offlineFilm, editFilm, reusedShots, fileTitle, timecode, type Film } from '../src/film.ts'

const film: Film = {
  revision: 'a'.repeat(64), versions: 3, project: '演示</script><script>doBad()</script>',
  chapters: [
    { kind: 'idea', title: '创意', source: '项目', caption: '原始私人记录', seconds: 4, images: [] },
    { kind: 'experiment', title: '实验', source: '判定', caption: '获得进展', seconds: 6,
      images: ['first', 'second'], comparison: true },
    { kind: 'showcase', title: '试玩', source: '游戏', caption: '结果', seconds: 5, images: ['a', 'b', 'c'] },
  ], diagnostics: [{ title: '回归', detail: '原始私人记录', next_step: '复验' }], warnings: [],
}
test('clocks align with cuts, compare both versions and hold the last frame', () => {
  assert.equal(sceneAt(film, -2).cursor, 0)
  assert.deepEqual(sceneAt(film, 4).frames, ['first', 'second'])
  assert.equal(sceneAt(film, 10).index, 2)
  assert.deepEqual(sceneAt(film, 12).frames, ['b'])
  assert.deepEqual(sceneAt(film, 15).frames, ['c'])
  assert.equal(timecode(69.99), '01:09')
})
test('a cleared caption stays empty and edits update the reading time of the cut', () => {
  const revised = editFilm(film, [], { 0: '   ', 1: '字'.repeat(130) })
  assert(!offlineFilm(revised).includes('原始私人记录'))
  assert.equal(revised.chapters[0].caption, '')
  assert.equal(revised.chapters[1].seconds, 12)
  assert.equal(sceneAt(revised, 15.9).index, 1)
  assert.equal(sceneAt(revised, 16).index, 2)
  assert.equal(film.chapters[1].seconds, 6)
})

test('editing a reused failure still flags every other appearance in the cut', () => {
  const source: Film = { ...film, chapters: [...film.chapters,
    { kind: 'failure', title: '失误', source: '历史版复跑', caption: '失败', seconds: 4, images: ['first'] },
    { kind: 'play', title: '回放', source: '现场', caption: '片段', seconds: 5, images: ['third', 'first'] },
  ] }
  assert.deepEqual(reusedShots(source, []), [])
  assert.deepEqual(reusedShots(source, [0]), [])
  assert.deepEqual(reusedShots(source, [3]), [1, 4])
  assert.deepEqual(reusedShots(source, [1, 4]), [3])
  const omitted = [3, ...reusedShots(source, [3])]
  assert.deepEqual(reusedShots(source, omitted), [])
  assert(!offlineFilm(editFilm(source, omitted, {})).includes('"first"'))
})

test('offline report treats text as data and excludes removed personal material', () => {
  const original = offlineFilm(film)
  assert(!original.includes('</script><script>doBad()'))
  assert(!fileTitle(film).includes('/'))
  assert(original.includes('原始私人记录'))
  const safe = offlineFilm(editFilm(film, [0], { 1: '新字幕' }))
  assert(!safe.includes('原始私人记录') && !safe.includes('获得进展'))
  assert(safe.includes('新字幕'))
  assert(!safe.includes('https://'))
  assert.equal(film.chapters[1].caption, '获得进展')
})
