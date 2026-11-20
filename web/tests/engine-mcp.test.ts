import assert from 'node:assert/strict'
import test from 'node:test'
import { engineMcpDraft } from '../src/engine-mcp.ts'

test('engine MCP drafts are opt-in, untrusted and limited to the character and engine roles', () => {
  for (const engine of ['ue', 'unity'] as const) {
    const draft = engineMcpDraft(engine)
    assert.equal(draft.enabled, false)
    assert.equal(draft.trusted, false)
    assert.deepEqual(draft.roles, ['modeler', 'motion_designer', 'engine_engineer'])
    assert.deepEqual([draft.args, draft.headers, draft.env], [[], {}, {}])
    draft.roles.length = 0
    assert.equal(engineMcpDraft(engine).roles.length, 3)
  }
  assert.equal(new URL(engineMcpDraft('ue').url).hostname, '127.0.0.1')
  assert.equal(engineMcpDraft('unity').command, '')
})
