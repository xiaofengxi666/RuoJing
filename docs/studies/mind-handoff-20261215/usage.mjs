// Reconstruct only the missing phase markers on analysis copies. No model or file writes.
import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { mindUsage, phaseUsage } from '../../../web/src/run-efficiency.ts'

const root = fileURLToPath(new URL('../../../.validation/', import.meta.url))
const read = async p => JSON.parse(await readFile(p, 'utf8'))
const only = async (folder, pattern) => {
  const matches = (await readdir(folder)).filter(x => pattern.test(x))
  assert.equal(matches.length, 1, folder)
  return path.join(folder, matches[0])
}
const edits = new Set(['edit_file', 'patch_files', 'write_file'])
const readOnly = names => !!names.length && names.every(name => ['read_file', 'read_project'].includes(name))
const known = calls => calls.reduce((n, r) => n + (r.prompt_tokens ?? 0) + (r.completion_tokens ?? 0), 0)

async function archive(name, branch) {
  const folder = path.join(root, name, 'trial', branch)
  const calls = await read(path.join(folder, 'calls.json'))
  const project = await only(path.join(folder, 'home/projects'), /^prj_/)
  const run = await read(await only(path.join(project, 'runs'), /^run_.*\.json$/))
  const rows = run.session_model_calls['task:task']
  assert.equal(rows.length, calls.length)
  assert.equal(Object.keys(run.session_model_calls).length, 1)
  for (const [i, call] of calls.entries()) {
    assert.equal(call.request, i + 1)
    for (const k of ['prompt_tokens', 'completion_tokens']) assert.equal(call.tokens?.[k] ?? null, rows[i][k] ?? null)
  }
  return { folder, calls, rows, project }
}

async function replay(name) {
  const { folder, calls, rows, project } = await archive(name, name === 'gm25' ? 'continued' : 'live')
  const handoff = (await read(path.join(folder, 'submission.json'))).calls
  const first = calls.findIndex((r, i) => i >= handoff && r.actions.some(action => edits.has(action)))
  assert.ok(first >= handoff)
  const session = await only(path.join(project, 'runtime/rollouts'), /./)
  const log = await readFile(await only(session, /\.jsonl$/), 'utf8')
  let history = [], confirmed = false
  for (const line of log.trim().split(/\r?\n/)) {
    const { type, data } = JSON.parse(line)
    if (type !== 'checkpoint') continue
    history = [...history.slice(0, data.base), ...data.tail]
    if (data.execution.mind_draft_done && data.execution.step === first + 2 && data.execution.phase === 'sample') {
      const lastModel = history.findLastIndex(m => m.role === 'assistant')
      confirmed = history.slice(lastModel + 1).some(m =>
        m.role === 'tool' && m._tool_receipt?.status === 'success' && edits.has(m._tool_receipt.tool_name))
      if (confirmed) break
    }
  }
  assert.ok(confirmed, 'first write requires a successful receipt')
  const marked = rows.map((r, i) => {
    if (r.purpose === 'review_playtest') return r
    assert.equal(r.purpose, 'task')
    const names = calls[i].actions
    return { ...r, mind_turn: { phase: i < handoff ? 'draft' : 'delivery', step: i + 1,
      before_first_edit: i <= first, read_only: readOnly(names),
      project_reads: names.filter(n => n === 'read_project').length,
      file_reads: names.filter(n => n === 'read_file').length } }
  })
  const replayed = calls.filter(c => c.offline_replay).length
  if (name === 'gm25') {
    const old = await archive(name, 'live')
    assert.equal(replayed, 4)
    assert.equal(old.calls.length, replayed + 1)
    for (let i = 0; i < replayed; i++) {
      assert.equal(calls[i].offline_replay, true)
      assert.deepEqual(calls[i].tokens, old.calls[i].tokens)
      assert.deepEqual(calls[i].actions, old.calls[i].actions)
    }
    const failed = old.rows.at(-1)
    assert.equal(failed.status, 'failed')
    assert.equal(failed.prompt_tokens, null)
    assert.equal(failed.completion_tokens, null)
    // Preserve this missing receipt exactly once. Never substitute a budget reservation.
    marked.splice(replayed, 0, { ...failed, mind_turn: { phase: 'draft', step: replayed + 1 } })
  } else {
    assert.equal(replayed, 0)
  }
  const run = { session_model_calls: { maker: marked } }
  const phases = phaseUsage(run), review = mindUsage(run)
  const delivery = rows.slice(handoff), maker = delivery.filter(r => r.purpose === 'task')
  const readTokens = known(rows.filter((r, i) => i >= handoff && readOnly(calls[i].actions)))
  const unknown = phases.reduce((n, x) => n + x.unknown, 0)
  assert.equal(unknown, Number(name === 'gm25'))
  assert.equal(review.failed, unknown)
  assert.equal(phases.reduce((n, x) => n + x.tokens, 0), known(rows))
  assert.equal(review.rows[1].tokens, known(rows.slice(handoff, first)))
  assert.equal(review.rows[1].tokens + review.rows[2].tokens, readTokens)
  assert.equal(review.rows.slice(1).reduce((n, x) => n + x.tokens, 0), known(maker))
  assert.equal(review.percent, (readTokens * 100 / known(maker)).toFixed(1) + '%')
  return { name, requests: marked.length, unknown, first_edit: first + 1, known: known(rows),
    delivery: known(delivery), maker: known(maker), initial_reads: review.rows[1].tokens,
    all_reads: readTokens, share: review.percent }
}

const results = []
for (const name of ['gm20', 'gm22', 'gm25']) results.push(await replay(name))
console.log(JSON.stringify(results, null, 2))
