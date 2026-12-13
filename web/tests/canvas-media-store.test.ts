import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createNode, emptyDoc } from '../src/canvas.ts'
import { generationInputs, generationSources, generationSourceIndex, recoverGenerationJob } from '../src/canvas-generation.ts'
import { CanvasMediaStore } from '../src/canvas-media-store.ts'
import type { Asset, CanvasDoc, CanvasGenerationJob, CanvasGenerationNode, CanvasWorkflow } from '../src/types.ts'

const asset: Asset = { id: 'ast_isolated', kind: 'image', name: 'Synthetic fixture', path: 'assets/images/fixture.png', url: '/files/fixture.png', preview_url: null, prompt: '', source: 'test_fixture', created_at: '', meta: {} }
function job(node: CanvasGenerationNode, status: CanvasGenerationJob['status'] = 'running'): CanvasGenerationJob {
  return { id: `gen_${node.id}`, node_id: node.id, type: node.type, status, created_at: '2026-11-04T00:00:00Z', updated_at: '', assets: [], text: '', error: '', previous_job_id: null }
}
function fixture() {
  const text = createNode('text', 0, 0) as Extract<CanvasGenerationNode, { type: 'text' }>
  const image = createNode('image', 400, 0) as Extract<CanvasGenerationNode, { type: 'image' }>
  const video = createNode('video', 800, 0) as Extract<CanvasGenerationNode, { type: 'video' }>
  const other = createNode('text', 0, 800) as Extract<CanvasGenerationNode, { type: 'text' }>
  const rule = createNode('rule', 400, 800)
  text.data.prompt = 'Synthetic brief'; text.data.output_text = 'Synthetic generated brief'
  image.data.asset_id = asset.id; video.data.asset_id = 'ast_video'
  const doc: CanvasDoc = { ...emptyDoc(), nodes: [text, image, video, other, rule], edges: [
    { id: 'text_image', from: text.id, to: image.id, kind: 'influence' }, { id: 'image_video', from: image.id, to: video.id, kind: 'influence' },
  ] }
  text.data.result_input = generationInputs(doc, text)
  const assets: Asset[] = [{ ...asset, meta: { canvas_generation_input: generationInputs(doc, image) } },
    { ...asset, id: 'ast_video', kind: 'video', meta: { canvas_generation_input: generationInputs(doc, video) } }]
  const store = new CanvasMediaStore(doc)
  store.rememberAssets(assets)
  const notifications: Record<string, number> = {}
  for (const node of doc.nodes) {
    notifications[node.id] = 0
    store.subscribeNode(node.id, () => notifications[node.id]++)
  }
  return { text, image, video, other, rule, doc, assets, store, notifications }
}

test('dragging, zooming and route handles never notify media subscribers', () => {
  const { doc, store, notifications } = fixture()
  let all = 0; store.subscribe(() => all++)
  const before = store.getSnapshot()
  const moved = { ...doc, viewport: { x: 80, y: 50, zoom: .8 }, nodes: doc.nodes.map(node => ({ ...node, x: node.x + 5 })), edges: doc.edges.map(edge => ({ ...edge, points: [{ x: 2, y: 4 }] })) }
  assert.equal(store.setDoc(moved), false)
  assert.equal(store.getSnapshot(), before)
  assert.equal(all, 0)
  assert.ok(Object.values(notifications).every(count => count === 0))
})

test('one job update notifies only its node; unchanged polls keep all identities', () => {
  const { text, image, doc, assets, store, notifications } = fixture()
  let ui = 0; store.subscribeUi(() => ui++)
  const record = { ...job(image, 'completed'), assets: [assets[0]] }
  assert.equal(store.receiveJobs([record]).length, 1)
  assert.equal(notifications[image.id], 1)
  assert.ok(doc.nodes.filter(node => node.id !== image.id).every(node => notifications[node.id] === 0))
  const before = store.getSnapshot(), snapshot = store.getNodeSnapshot(image.id)
  assert.equal(store.receiveJobs([JSON.parse(JSON.stringify(record))]).length, 0)
  assert.equal(store.getSnapshot(), before)
  assert.equal(store.getNodeSnapshot(image.id), snapshot)
  store.receiveJobs([{ ...record, status: 'queued', assets: [] }])
  assert.equal(store.getSnapshot(), before)
  assert.equal(notifications[text.id], 0)
  assert.equal(ui, 0)
})

test('upstream input edits notify the affected chain and leave independent nodes alone', () => {
  const { text, image, video, other, rule, doc, store, notifications } = fixture()
  store.setDoc({ ...doc, nodes: doc.nodes.map(node => node.id === text.id ? { ...text, data: { ...text.data, prompt: 'Changed synthetic brief' } } : node) })
  for (const node of [text, image, video]) {
    assert.equal(notifications[node.id], 1)
    assert.equal(store.getNodeSnapshot(node.id).provenance?.stale, true)
  }
  assert.equal(notifications[other.id], 0)
  assert.equal(notifications[rule.id], 0)
  store.setDoc(doc)
  assert.ok([text, image, video].every(node => !store.getNodeSnapshot(node.id).provenance?.stale))
})

test('new library images update reference selectors without redrawing text or rule nodes', () => {
  const { text, image, video, rule, store, notifications } = fixture()
  store.rememberAssets([{ ...asset, id: 'ast_second_fixture' }, { ...asset, id: 'ast_third_fixture' }])
  assert.equal(notifications[video.id], 1)
  assert.equal(store.getNodeSnapshot(video.id).images.length, 3)
  assert.equal(notifications[text.id], 0)
  assert.equal(notifications[image.id], 1)
  assert.equal(store.getNodeSnapshot(image.id).images.length, 3)
  assert.equal(notifications[rule.id], 0)
})

test('source indexing deduplicates edges and preserves document order for prompt composition', () => {
  const { text, image, other, doc } = fixture()
  other.data.output_text = 'Second source'
  const connected = { ...doc, edges: [{ id: 'other_first', from: other.id, to: image.id }, ...doc.edges, { id: 'duplicate', from: text.id, to: image.id }] }
  const index = generationSourceIndex(connected)
  assert.deepEqual(generationSources(connected, image, index).map(node => node.id), [text.id, other.id])
  assert.equal(generationInputs(connected, image, index).prompt, 'Synthetic generated brief\n\nSecond source')
})

test('workflow reservations follow per-node progress and late polls cannot restore an old attempt', () => {
  const { text, image, other, store, notifications } = fixture()
  const workflow: CanvasWorkflow = { id: 'wf_fixture', status: 'running', created_at: '', updated_at: '', version: 1, attempt: 1, source_revision: 'fixture', error: '', uncertain: false,
    nodes: [text, image].map(node => ({ node_id: node.id, name: node.name, type: node.type, depends_on: [], status: 'pending', job_id: null, error: '' })) }
  store.receiveWorkflows([workflow])
  assert.equal(store.getNodeSnapshot(text.id).busy, true)
  assert.equal(store.getNodeSnapshot(image.id).workflowId, workflow.id)
  assert.equal(notifications[other.id], 0)
  store.receiveWorkflows([{ ...workflow, version: 2, nodes: workflow.nodes.map(node => ({ ...node, status: node.node_id === text.id ? 'completed' : 'running' })) }])
  assert.equal(store.getNodeSnapshot(text.id).busy, false)
  assert.equal(store.getNodeSnapshot(image.id).busy, true)
  const before = store.getSnapshot()
  store.receiveWorkflows([workflow])
  assert.equal(store.getSnapshot(), before)
  store.setBusy(text.id, true)
  store.receiveWorkflows([{ ...workflow, version: 3, status: 'completed', nodes: workflow.nodes.map(node => ({ ...node, status: 'completed' })) }])
  assert.equal(store.getNodeSnapshot(text.id).busy, true)
  assert.equal(store.getNodeSnapshot(image.id).busy, false)
  store.setBusy(text.id, false)
  assert.equal(store.getNodeSnapshot(text.id).busy, false)
})

test('load errors notify the status panel independently and retain unrelated asset errors', () => {
  const { store, notifications } = fixture()
  let updates = 0; store.subscribeUi(() => updates++)
  store.setLoadError('assets', 'Synthetic assets unavailable')
  store.setLoadError('generations', 'Synthetic poll unavailable')
  store.setLoadError('generations', '')
  assert.equal(store.getUiSnapshot().loadError, 'Synthetic assets unavailable')
  assert.equal(updates, 3)
  assert.ok(Object.values(notifications).every(value => value === 0))
})

test('offline workflow retries recover through intermediate jobs without replacing a later independent job', () => {
  const { image } = fixture()
  image.data.job_id = 'gen_saved_before_workflow'
  const record = { ...job(image, 'completed'), previous_job_id: 'gen_failed_attempt', previous_job_ids: ['gen_failed_attempt', 'gen_saved_before_workflow', null] }
  assert.deepEqual(recoverGenerationJob(image, record), { job_id: record.id })
  image.data.job_id = 'gen_later_independent'
  assert.equal(recoverGenerationJob(image, record), null)
})
