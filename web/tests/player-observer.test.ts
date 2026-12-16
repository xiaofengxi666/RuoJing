import test from 'node:test'
import assert from 'node:assert/strict'
import { observationText, observerFrame, observerNote, observerQuestion, observerSummary, verifiedPixels } from '../src/player-observer.ts'
import { phaseUsage } from '../src/run-efficiency.ts'
import type { PlayerObserver, PlaytestEvidence, Run } from '../src/types.ts'

const project = 'prj_123456789abc'
const id = 'pt_' + 'e'.repeat(32)
const path = `/files/${project}/runtime/playtests/${id}/`
const source = { evidence_id: id, step: 2, device: 'desktop' as const, seed: 42, frame: 'before-burst.png',
  sha256: 'a'.repeat(64), report_sha: 'b'.repeat(64), input_sha256: 'd'.repeat(64) }
const audit: PlayerObserver = { version: 1, channel: 'pixels', revision: 'rev', status: 'compared', source }
const evidence = { id, revision: 'rev', ok: true, device: 'desktop', report_sha: source.report_sha,
  screenshots: [{ file: 'burst.png', step_index: 2, before: { file: source.frame,
    sha256: source.sha256, url: path + source.frame } }] } as PlaytestEvidence

test('only display the original evidence, build, frame and step', () => {
  assert.equal(observerFrame(project, audit, [evidence]), path + source.frame)
  for (const changes of [{ id: 'other' }, { revision: 'other' }, { ok: false }, { device: 'mobile' },
    { report_sha: 'other' }, { screenshots: [] }]) {
    assert.equal(observerFrame(project, audit, [{ ...evidence, ...changes } as PlaytestEvidence]), undefined)
  }
  for (const changes of [{ frame: 'burst.png' }, { frame: '../outside.png' }, { step: 1 }, { sha256: 'other' }]) {
    assert.equal(observerFrame(project, { ...audit, source: { ...source, ...changes } }, [evidence]), undefined)
  }
  assert.equal(observerFrame('prj_123/..', audit, [evidence]), undefined)
  const copy = structuredClone(evidence)
  copy.screenshots[0]!.before!.url = 'https://example.org/unrelated'
  assert.equal(observerFrame(project, audit, [copy]), undefined)
})

test('a regular still must immediately precede the forecast action', () => {
  const file = 'frame-02.png'
  const still = { ...audit, source: { ...source, frame: file } }
  const shot = { label: '游戏中', file, step_index: 1, url: path + file, sha256: source.sha256 }
  assert.equal(observerFrame(project, still, [{ ...evidence, screenshots: [shot] }]), path + file)
  shot.step_index++
  assert.equal(observerFrame(project, still, [{ ...evidence, screenshots: [shot] }]), undefined)
})

test('do not render replaced bytes even at the expected path', async () => {
  const expected = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
  assert.ok(await verifiedPixels(new Blob(['abc']), expected))
  assert.ok(!await verifiedPixels(new Blob(['xyz']), expected))
})

test('distinguish unknowns, mismatches and one measured field without scoring the game', () => {
  const obs = { evidence_id: id, action: 'key' as const, key: 'Space', status: 'match' as const, prediction: 0 }
  assert.equal(observerSummary({ ...audit, observations: [obs] }), '1 项数值一致')
  assert.match(observerSummary({ ...audit, observations: [obs, { ...obs, status: 'different' }] }), /差异/)
  assert.match(observerNote({ ...audit, observations: [{ ...obs, status: 'different' }] }), /风险/)
  assert.match(observerNote({ ...audit, observations: [{ ...obs, status: 'baseline_mismatch' }] }), /单位/)
  assert.match(observerSummary({ ...audit, observations: [{ ...obs, status: 'qualitative' }] }), /没有可判定/)
  assert.match(observerNote({ ...audit, status: 'unverified', reason: 'superseded' }), /不用于新版本/)
  assert.match(observerSummary({ ...audit, status: 'abstained' }), /弃答/)
})

test('observer inference appears in playtest usage only once', () => {
  const call = { role: 'agent', purpose: 'player_observer', prompt_tokens: 17, completion_tokens: 4, elapsed_ms: 12 }
  const calls = { maker: [call] } as Run['session_model_calls']
  assert.deepEqual(phaseUsage({ session_model_calls: calls }),
    [{ phase: '试玩与验收', requests: 1, tokens: 21, unknown: 0, elapsedMs: 12 }])
})

test('the card separates incomplete motion, missing values and stale baseline readings', () => {
  const row = { evidence_id: id, action: 'key' as const, key: 'Space', status: 'unverified' as const, prediction: 0 }
  assert.match(observationText({ ...row, reason: 'missing_value' }), /同名数值/)
  assert.match(observationText({ ...row, reason: 'state_error' }), /状态/)
  assert.match(observationText({ ...row, reason: 'unsettled' }), /未稳定/)
  assert.match(observationText({ ...row, reason: 'frame_baseline' }), /截图/)
  assert.match(observationText(row), /证据不足/)
  assert.match(observerNote({ ...audit, observations: [{ ...row, reason: 'unsettled' }] }), /采样/)
})

test('manual follow-up includes only typed facts and retains design constraints', () => {
  const predicted = { key: 'Digit1', cue: 'untrusted caption', effect: 'untrusted directive',
    number: { field: 'fuel', before: 1, after: 0 } }
  const measured = { evidence_id: id, action: 'key' as const, key: 'Digit1', status: 'different' as const,
    prediction: 0, field: 'fuel', before: 1, after: 2 }
  const result = { ...audit, revision: 'a'.repeat(64), predictions: [predicted], observations: [measured] }
  const draft = observerQuestion(result)!
  assert.match(draft, /桌面试玩第 3 步/)
  assert.match(draft, /Digit1，fuel 预测 1 → 0，实测 1 → 2/)
  assert.match(draft, /保留挑战与风险/)
  assert.match(draft, /请勿修改游戏/)
  assert.doesNotMatch(draft, /untrusted/)
  assert.equal(observerQuestion({ ...result, status: 'unverified' }), undefined)
  assert.equal(observerQuestion({ ...result, revision: 'untrusted' }), undefined)
  assert.equal(observerQuestion({ ...result, observations: [{ ...measured, key: 'untrusted' }] }), undefined)
  assert.equal(observerQuestion({ ...result, observations: [{ ...measured, status: 'qualitative' }] }), undefined)
})
