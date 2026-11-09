import assert from 'node:assert/strict'
import { test } from 'node:test'
import { connectionError, createNode, emptyDoc, estimateHeight, isGenerationNode, pendingChanges } from '../src/canvas.ts'
import { creationGraph, generationInputs, generationInputStates, generationResult, latestGenerationJob, mediaNodeForAsset, recoverGenerationJob } from '../src/canvas-generation.ts'
import { appendGraph } from '../src/canvas-workbench.ts'
import type { Asset, CanvasDoc, CanvasGenerationJob, CanvasGenerationNode } from '../src/types.ts'

const fixtureAsset: Asset = { id: 'ast_fixture', kind: 'image', name: 'isolated test image', path: 'assets/images/fixture.png', url: '/files/fixture.png', preview_url: null, source: 'test_fixture', prompt: '', meta: {}, created_at: '2026-11-04T00:00:00Z' }
function job(node: CanvasGenerationNode): CanvasGenerationJob { return { id: 'gen_fixture', node_id: node.id, type: node.type, status: 'completed', assets: [fixtureAsset], text: 'Isolated fixture output', created_at: '', updated_at: '', error: '' } }

test('creation graph has four usable generation nodes with valid input connections', () => {
  const graph = creationGraph(600, 400)
  assert.deepEqual(graph.nodes.map(n => n.type), ['text', 'image', 'video', 'model3d'])
  for (const node of graph.nodes) assert.ok(Number.isFinite(estimateHeight(node)) && estimateHeight(node) > 300)
  for (const edge of graph.edges) assert.equal(connectionError(graph.nodes, [], edge.from, edge.to, edge.kind), null)
  assert.deepEqual(pendingChanges({ ...emptyDoc(), ...graph }), [])
  const [text, image, video, model] = graph.nodes
  assert.match(connectionError(graph.nodes, [], model.id, text.id)!, /文本或图片/)
  assert.equal(connectionError(graph.nodes, [], image.id, video.id), null)
})

test('job completion preserves the prompt and is only applied to the exact submitted node once', () => {
  const node = createNode('image', 0, 0) as CanvasGenerationNode
  node.data.prompt = 'User has edited this prompt while waiting'
  node.data.job_id = 'gen_fixture'
  node.data.candidates = ['previous_asset']
  const patch = generationResult(node, job(node))!
  assert.equal(patch.asset_id, fixtureAsset.id)
  assert.deepEqual(patch.candidates, [fixtureAsset.id, 'previous_asset'])
  assert.ok(!('prompt' in patch))
  const complete = { ...node, data: { ...node.data, ...patch } } as CanvasGenerationNode
  assert.equal(generationResult(complete, job(node)), null)
  assert.equal(generationResult({ ...node, data: { ...node.data, job_id: 'a_newer_job' } } as CanvasGenerationNode, job(node)), null)
  assert.equal(generationResult(node, { ...job(node), status: 'failed' }), null)
  assert.equal(generationResult(node, { ...job(node), node_id: 'deleted_node' }), null)
})

test('text outputs and imported media remain typed and reusable', () => {
  const text = createNode('text', 0, 0) as CanvasGenerationNode
  text.data.job_id = 'gen_fixture'
  assert.equal(generationResult(text, job(text))?.output_text, 'Isolated fixture output')
  assert.equal(mediaNodeForAsset(fixtureAsset, 10, 20)?.data.asset_id, fixtureAsset.id)
  assert.equal(mediaNodeForAsset({ ...fixtureAsset, kind: 'video', path: 'assets/videos/fixture.webm' }, 0, 0)?.type, 'video')
  assert.equal(mediaNodeForAsset({ ...fixtureAsset, kind: 'model', path: 'assets/models/fixture.glb' }, 0, 0)?.type, 'model3d')
  assert.equal(mediaNodeForAsset({ ...fixtureAsset, kind: 'model', path: 'assets/models/fixture.obj' }, 0, 0), null)
})

test('copying a generation graph retains assets without subscribing copies to the original jobs', () => {
  const node = mediaNodeForAsset(fixtureAsset, 0, 0)!
  node.data.job_id = 'gen_fixture'; node.data.applied_job_id = 'gen_fixture'
  const result = appendGraph(emptyDoc(), { ...emptyDoc(), nodes: [node] }, { x: 100, y: 200 })
  const copy = result.nodes[0]
  assert.ok(isGenerationNode(copy))
  assert.notEqual(copy.id, node.id)
  assert.equal(copy.data.asset_id, fixtureAsset.id)
  assert.equal(copy.data.job_id, null)
  assert.equal(copy.data.applied_job_id, null)
})

test('a completed regeneration recovers from the previously saved job without losing later prompt edits', () => {
  const node = mediaNodeForAsset(fixtureAsset, 0, 0)!
  node.data.job_id = node.data.applied_job_id = 'gen_previous'
  node.data.prompt = 'A later edit while the new job was running'
  const next = { ...job(node), previous_job_id: 'gen_previous', assets: [{ ...fixtureAsset, id: 'ast_new' }] }
  const recovered = { ...node, data: { ...node.data, ...recoverGenerationJob(node, next) } } as CanvasGenerationNode
  const result = { ...recovered, data: { ...recovered.data, ...generationResult(recovered, next) } } as CanvasGenerationNode
  assert.equal(result.data.job_id, next.id)
  assert.equal(result.data.asset_id, 'ast_new')
  assert.equal(result.data.prompt, node.data.prompt)
  assert.deepEqual(result.data.candidates, ['ast_new', fixtureAsset.id])
  // Choosing an older candidate after delivery is not undone by polling or reload.
  result.data.asset_id = fixtureAsset.id
  assert.equal(recoverGenerationJob(result, next), null)
  assert.equal(generationResult(result, next), null)
  assert.equal(recoverGenerationJob(result, { ...next, id: 'gen_previous', previous_job_id: null }), null)
  assert.equal(recoverGenerationJob(result, { ...next, node_id: 'another_node' }), null)
})

test('lost submission responses recover a completed job even when the node already contains an uploaded asset', () => {
  const node = mediaNodeForAsset(fixtureAsset, 0, 0)!
  assert.deepEqual(recoverGenerationJob(node, { ...job(node), previous_job_id: null }), { job_id: 'gen_fixture' })
  assert.deepEqual(recoverGenerationJob(node, { ...job(node), previous_job_id: null, status: 'interrupted' }), { job_id: 'gen_fixture' })
  // Old job records lack lineage, so preserve an existing manually chosen output.
  assert.equal(recoverGenerationJob(node, job(node)), null)
})

test('late polls and submit responses cannot roll back job identity or completed status', () => {
  const node = createNode('text', 0, 0) as CanvasGenerationNode
  const older = { ...job(node), id: 'gen_previous', previous_job_id: null, created_at: '2026-11-04T00:00:00Z', created_ns: 1 }
  const newer = { ...older, id: 'gen_new', previous_job_id: older.id, created_ns: 2 }
  assert.equal(latestGenerationJob(newer, older), newer)
  assert.equal(latestGenerationJob(older, newer), newer)
  assert.equal(latestGenerationJob(newer, { ...newer, status: 'queued' }), newer)
  assert.equal(latestGenerationJob({ ...newer, status: 'running' }, newer), newer)
  assert.equal(latestGenerationJob({ ...newer, previous_job_id: undefined }, { ...older, previous_job_id: undefined }).id, newer.id)
})

test('resumed jobs advance by persisted version and ignore stale terminal polls', () => {
  const node = createNode('video', 0, 0) as CanvasGenerationNode
  const interrupted: CanvasGenerationJob = { ...job(node), status: 'interrupted', resumable: true, version: 4 }
  const resumed: CanvasGenerationJob = { ...interrupted, status: 'queued', resumable: false, version: 5 }
  const completed: CanvasGenerationJob = { ...resumed, status: 'completed', version: 7 }
  assert.equal(latestGenerationJob(interrupted, resumed), resumed)
  assert.equal(latestGenerationJob(resumed, interrupted), resumed)
  assert.equal(latestGenerationJob(resumed, completed), completed)
  assert.equal(latestGenerationJob(completed, resumed), completed)
  assert.equal(latestGenerationJob(completed, { ...interrupted, version: undefined }), completed)
})

test('incomplete text is retained in the job without replacing a completed node output', () => {
  const node = createNode('text', 0, 0) as CanvasGenerationNode
  node.data.job_id = 'gen_fixture'; node.data.output_text = 'Prior complete synthetic output'
  const incomplete: CanvasGenerationJob = { ...job(node), status: 'incomplete', text: 'Synthetic partial output', finish_reason: 'length' }
  assert.equal(generationResult(node, incomplete), null)
  assert.equal(node.data.output_text, 'Prior complete synthetic output')
  assert.equal(incomplete.text, 'Synthetic partial output')
})

function linkedFixture() {
  const text = createNode('text', 0, 0) as Extract<CanvasGenerationNode, { type: 'text' }>
  const image = createNode('image', 400, 0) as Extract<CanvasGenerationNode, { type: 'image' }>
  const video = createNode('video', 800, 0) as Extract<CanvasGenerationNode, { type: 'video' }>
  text.data.prompt = 'Write a fixture brief'; text.data.output_text = 'A fixture floating island'
  image.data.prompt = 'Concept illustration'; image.data.asset_id = fixtureAsset.id
  video.data.prompt = 'A slow camera move'; video.data.asset_id = 'ast_video'
  const doc: CanvasDoc = { ...emptyDoc(), nodes: [text, image, video], edges: [
    { id: 'text_image', from: text.id, to: image.id }, { id: 'image_video', from: image.id, to: video.id },
  ] }
  text.data.result_input = generationInputs(doc, text)
  const assets: Asset[] = [
    { ...fixtureAsset, meta: { canvas_generation_input: generationInputs(doc, image) } },
    { ...fixtureAsset, id: video.data.asset_id, kind: 'video', meta: { canvas_generation_input: generationInputs(doc, video) } },
  ]
  return { text, image, video, doc, assets }
}

test('effective input snapshots match the service contract and text results retain their submitted inputs', () => {
  const { text, image, doc } = linkedFixture()
  assert.deepEqual(generationInputs(doc, image), {
    version: 1, type: 'image', prompt: 'A fixture floating island\n\nConcept illustration', provider: '',
    size: '1024x1024', seconds: null, mode: null, images: [],
  })
  text.data.job_id = 'gen_fixture'
  const input = generationInputs(doc, text)
  assert.deepEqual(generationResult(text, { ...job(text), input })?.result_input, input)
})

test('pending upstream edits propagate through the chain, and reverting the input clears the stale state', () => {
  const { text, image, video, doc, assets } = linkedFixture()
  assert.ok([...generationInputStates(doc, assets).values()].every(state => !state.stale))
  text.data.prompt = 'A changed fixture brief'
  const changed = generationInputStates(doc, assets)
  assert.ok([text, image, video].every(node => changed.get(node.id)?.stale))
  assert.match(changed.get(image.id)!.reason, /上游/)
  text.data.prompt = 'Write a fixture brief'
  assert.ok([...generationInputStates(doc, assets).values()].every(state => !state.stale))
  text.data.output_text = 'An updated generated brief'
  const generated = generationInputStates(doc, assets)
  assert.equal(generated.get(text.id)?.stale, false)
  assert.equal(generated.get(image.id)?.stale, true)
  assert.equal(generated.get(video.id)?.stale, true)
})

test('renames and layout do not invalidate results, but settings and changed connections do', () => {
  const { text, image, doc, assets } = linkedFixture()
  image.name = 'Renamed result'; image.x = 123; image.collapsed = true; image.layout_group = 'A group'
  assert.equal(generationInputStates(doc, assets).get(image.id)?.stale, false)
  image.data.size = '1280x720'
  assert.equal(generationInputStates(doc, assets).get(image.id)?.stale, true)
  image.data.size = '1024x1024'; image.data.provider = 'openai'
  assert.equal(generationInputStates(doc, assets).get(image.id)?.stale, true)
  image.data.provider = ''; doc.edges = doc.edges.filter(edge => edge.from !== text.id)
  assert.equal(generationInputStates(doc, assets).get(image.id)?.stale, true)
})

test('explicit references and text-to-3D ignore unused image connections and model preview settings', () => {
  const { image, doc, assets } = linkedFixture()
  const model = createNode('model3d', 0, 0) as Extract<CanvasGenerationNode, { type: 'model3d' }>
  model.data.prompt = 'Fixture model'; model.data.asset_id = 'ast_model'; model.data.reference_asset_id = 'ast_explicit'
  doc.nodes.push(model); doc.edges.push({ id: 'image_model', from: image.id, to: model.id })
  const modelAsset: Asset = { ...fixtureAsset, id: 'ast_model', kind: 'model', meta: { canvas_generation_input: generationInputs(doc, model) } }
  assets.push(modelAsset)
  image.data.prompt = 'Changed unused upstream image'; image.data.asset_id = 'ast_other'
  model.data.workbench = { ...model.data.workbench, view: 'front', wireframe: true, exposure: 1.5 }
  assert.deepEqual(generationInputs(doc, model).images, ['ast_explicit'])
  assert.equal(generationInputStates(doc, assets).get(model.id)?.stale, false)
  model.data.mode = 'text'
  assert.deepEqual(generationInputs(doc, model).images, [])
  assert.equal(generationInputStates(doc, assets).get(model.id)?.stale, true)
  modelAsset.meta.canvas_generation_input = generationInputs(doc, model)
  model.data.reference_asset_id = 'another_unused_reference'
  assert.equal(generationInputStates(doc, assets).get(model.id)?.stale, false)
})

test('historical candidates use their own provenance, while imported and legacy results remain unknown', () => {
  const { image, doc, assets } = linkedFixture()
  const previousInput = generationInputs(doc, image)
  previousInput.prompt = 'An older prompt'
  assets.push({ ...fixtureAsset, id: 'ast_old', meta: { canvas_generation_input: previousInput } })
  image.data.asset_id = 'ast_old'
  const historical = generationInputStates(doc, assets).get(image.id)!
  assert.equal(historical.stale, true)
  assert.equal(historical.input?.prompt, 'An older prompt')
  assets.push({ ...fixtureAsset, id: 'ast_imported', source: 'upload', meta: {} })
  image.data.asset_id = 'ast_imported'
  assert.deepEqual(generationInputStates(doc, assets).get(image.id), { input: null, stale: false, reason: '' })
})
