import assert from 'node:assert/strict'
import test from 'node:test'
import { CompletionReceipts } from '../src/runtime-overview.ts'

test('only new completions are unread, and marking them survives reopening and other open tabs', () => {
  const values = new Map<string, string>()
  const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value) } }
  const open = () => new CompletionReceipts('core1', () => storage)
  const first = open()
  assert.deepEqual([...first.observe(['old'])], [])
  assert.deepEqual([...first.observe(['other-project', 'new', 'old'])], ['other-project', 'new'])
  const second = open()
  assert.deepEqual([...second.unread()], ['other-project', 'new'])
  first.markRead(['new'])
  assert.deepEqual([...second.observe(['new', 'other-project', 'old'])], ['other-project'])
  second.markRead([...second.unread()])
  assert.deepEqual([...first.observe(['new', 'other-project', 'old'])], [])
  assert.deepEqual([...new CompletionReceipts('core2', () => storage).observe(['fresh'])], [])
})

test('storage write failures preserve the in-memory unread state over later snapshots', () => {
  const stored = JSON.stringify({ known: ['old'], unread: [] })
  const receipts = new CompletionReceipts('core', () => ({ getItem: () => stored, setItem: () => { throw Error('quota') } }))
  assert.deepEqual([...receipts.observe(['new', 'old'])], ['new'])
  receipts.markRead(['new'])
  assert.deepEqual([...receipts.observe(['new', 'old'])], [])
})
