import assert from 'node:assert/strict'
import { test } from 'node:test'
import { continueCreation, type CreationAttempt } from '../src/creation-recovery.ts'
import type { Project, Run } from '../src/types.ts'

const project = { id: 'project_one', name: 'Original project' } as Project
const run = { id: 'original_run' } as Run
const attempt = (): CreationAttempt => ({ version: 1, id: 'stable_request', uploaded: {}, error: '', request: {
  prompt: 'Original game and constraints', engine: 'web', dimension: '2d', mode: 'agent', quality: 'low',
  generation_options: { image: false, model3d: false },
  attachments: [1, 2].map(number => ({ key: `upload_${number}`, name: `${number}.txt`, kind: 'upload', file: new File([String(number)], `${number}.txt`) })),
} })

test('a partial upload failure resumes the original project and only the unfinished attachment', async () => {
  let saved = attempt(), creates = 0, secondUploads = 0
  const uploads: string[] = []
  const deps = {
    save: async (value: CreationAttempt) => { saved = value },
    createProject: async () => { creates++; return project }, projectCreated: () => {},
    upload: async (_pid: string, item: { key: string }) => {
      uploads.push(item.key)
      if (item.key === 'upload_2' && secondUploads++ === 0) throw new Error('upload interrupted')
      return { kind: 'asset' as const, ref: item.key }
    },
    run: async (_pid: string, body: { attachments: { ref: string }[] }, requestId: string) => {
      assert.deepEqual(body.attachments.map(item => item.ref), ['upload_1', 'upload_2'])
      assert.equal(requestId, 'stable_request')
      return run
    },
  }
  await assert.rejects(continueCreation(saved, deps), /upload interrupted/)
  assert.equal(saved.project?.id, project.id)
  assert.deepEqual(Object.keys(saved.uploaded), ['upload_1'])
  assert.equal((await continueCreation(saved, deps)).run.id, run.id)
  assert.equal(creates, 1)
  assert.deepEqual(uploads, ['upload_1', 'upload_2', 'upload_2'])
})

test('a lost run response keeps the frozen settings, uploaded references and request identity after restart', async () => {
  let saved = attempt(), posts = 0
  const bodies: string[] = []
  const deps = {
    save: async (value: CreationAttempt) => { saved = value }, createProject: async () => project, projectCreated: () => {},
    upload: async (_pid: string, item: { key: string }) => ({ kind: 'asset' as const, ref: item.key }),
    run: async (_pid: string, body: object, id: string) => {
      bodies.push(JSON.stringify([body, id]))
      if (posts++ === 0) throw new TypeError('accepted response lost')
      return run
    },
  }
  await assert.rejects(continueCreation(saved, deps), /accepted response lost/)
  const restored = { ...saved, request: { ...saved.request, quality: 'high' as const } }
  await continueCreation(restored, { ...deps,
    createProject: async () => { throw Error('must not create another project') },
    upload: async () => { throw Error('must not upload again') },
  })
  assert.equal(bodies[0], bodies[1])
  assert.equal(saved.body?.quality, 'low')
  assert.deepEqual(saved.body?.generation_options, { image: false, model3d: false })
})

test('creation failures keep the original idea, settings and local files available to retry', async () => {
  let saved = attempt()
  await assert.rejects(continueCreation(saved, {
    save: async value => { saved = value }, createProject: async () => { throw Error('offline') }, projectCreated: () => {},
    upload: async () => { throw Error('not reached') }, run: async () => { throw Error('not reached') },
  }), /offline/)
  assert.equal(saved.project, undefined)
  assert.equal(saved.request.prompt, 'Original game and constraints')
  assert.equal(saved.request.attachments?.[0].kind, 'upload')
})
