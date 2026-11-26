import assert from 'node:assert/strict'
import { test } from 'node:test'
import { appendGraph, findCanvasNodes, mergeExtraction, ruleStructure, ruleText, verificationState, viewportNodes } from '../src/canvas-workbench.ts'
import { connectionError, createNode, emptyDoc, hasItems, insertOnEdge, pendingChanges, projectGameNode, syncPrompt } from '../src/canvas.ts'
import type { CanvasDoc, CanvasExtract, CanvasItem, Run } from '../src/types.ts'

const speed: CanvasItem = { id:'speed', key:'SPEED', label:'速度',kind:'number',value:10,binding:{file:'main.js',anchor:'const SPEED = 10'} }
function fixture() {
  const p = createNode('params',123,456,'参数',{items:[speed]})
  p.synced = structuredClone(p.data); p.exec = {group:'tuning',model:'chosen'}; p.layout_group='测试组'
  return { ...emptyDoc(), nodes:[p,createNode('note',20,30,'手工便签',{text:'保留设计'})] }
}
const extraction = (value:number):CanvasExtract => ({nodes:[{type:'params',name:'参数',data:{items:[{...speed,id:'new-extraction-id',value,binding:{file:'main.js',anchor:`const SPEED = ${value}`}}]}}],edges:[],warnings:[]})

test('incremental refresh updates source values while preserving layout, item IDs, config and manual nodes', () => {
  const doc=fixture(), original=structuredClone(doc)
  const result=mergeExtraction(doc,extraction(20))
  assert.equal(result.doc.nodes.length,2); assert.equal(result.conflicts.length,0)
  const p=result.doc.nodes[0]; assert.ok(hasItems(p)); assert.equal(p.data.items[0].id,'speed'); assert.equal(p.data.items[0].value,20)
  assert.equal(p.x,123); assert.equal(p.y,456); assert.deepEqual(p.exec,doc.nodes[0].exec); assert.equal(p.layout_group,'测试组')
  assert.equal(pendingChanges(result.doc).length,0); assert.deepEqual(doc,original)
  assert.equal(mergeExtraction(result.doc,extraction(30)).doc.nodes.length,2)
})

test('refresh conflicts are resolved per field and do not resurrect removed items', () => {
  const doc=fixture(), n=doc.nodes[0]; assert.ok(hasItems(n)); n.data.items[0].value=15
  const preview=mergeExtraction(doc,extraction(20)); assert.equal(preview.conflicts.length,1)
  const path=preview.conflicts[0].path
  const local=mergeExtraction(doc,extraction(20),{[path]:'local'}); assert.ok(hasItems(local.doc.nodes[0])); assert.equal(local.doc.nodes[0].data.items[0].value,15)
  assert.equal(pendingChanges(local.doc).length,1)
  const incoming=mergeExtraction(doc,extraction(20),{[path]:'incoming'}); assert.equal(pendingChanges(incoming.doc).length,0)
  n.data.items=[]
  const deletion=mergeExtraction(doc,extraction(10)); assert.ok(hasItems(deletion.doc.nodes[0])); assert.equal(deletion.doc.nodes[0].data.items.length,0)
})

test('refresh preserves omitted source items and nodes and ignores a deliberate source-node deletion', () => {
  const doc=fixture(); doc.removed=[{id:'deleted',name:'旧规则',type:'rule',summary:''}]
  const r=mergeExtraction(doc,{nodes:[{type:'rule',name:'旧规则',data:{when:'x',then:'y',enabled:true}}],edges:[],warnings:[]})
  assert.equal(r.added.length,0); assert.deepEqual(r.doc.nodes,doc.nodes)
  const x=extraction(20); if('items' in x.nodes[0].data)x.nodes[0].data.items=[]
  assert.deepEqual(mergeExtraction(doc,x).doc.nodes[0].data,doc.nodes[0].data)
})

test('game read can remove obsolete dependency tables without requesting a source edit', () => {
  const game = projectGameNode({ name: '山谷', description: '探索山谷' })
  const library = (file: string) => {
    const name = file.split('/').at(-1)!
    const table = createNode('params', 0, 0, name, { items: [{ ...speed, binding: { file, anchor: 'const SPEED = 10' } }] })
    return { ...table, synced: structuredClone(table.data), source_key: `params:${name}:${file}` }
  }
  const old = library('vendor/three/GLTFLoader.js')
  const edited = library('vendor/three/three.core.js')
  assert.ok(hasItems(edited))
  edited.data.items[0].value = 20
  const linked = library('vendor/three/OrbitControls.js')
  const link = (from: string, kind: 'influence' | 'dependency' = 'influence') => ({ id: from, from, to: game.id, kind })
  const doc = { ...emptyDoc(), nodes: [game, old, edited, linked], edges: [link(old.id), link(edited.id), link(linked.id, 'dependency')] }
  const incoming: CanvasExtract = { nodes: [], edges: [], source: 'scan', warning: '', dependency_dirs: ['vendor'] }
  const preview = mergeExtraction(doc, incoming)
  assert.deepEqual(preview.obsolete.map(n => n.id), [old.id])
  assert.deepEqual(preview.doc.nodes.map(n => n.id), [game.id, edited.id, linked.id])
  assert.deepEqual(preview.doc.edges, [link(edited.id), link(linked.id, 'dependency')])
  assert.deepEqual(preview.doc.removed, [])
  assert.deepEqual(mergeExtraction(doc, incoming, {}, undefined, false).doc, doc)
  assert.deepEqual(mergeExtraction(preview.doc, incoming).doc, preview.doc)
})

test('legacy read nodes migrate without duplication; text extraction cannot silently discard a structured rule', () => {
  const r=createNode('rule',1,2,'碰撞',{when:'碰撞',then:'扣分',enabled:true}); r.synced=structuredClone(r.data)
  const doc={...emptyDoc(),nodes:[r]}
  const x:CanvasExtract={nodes:[{type:'rule',name:'碰撞',data:{when:'碰撞',then:'扣分',enabled:true}}],edges:[],warnings:[]}
  assert.equal(mergeExtraction(doc,x).doc.nodes.length,1)
  r.data.structure=ruleStructure('碰撞','扣分'); r.synced=structuredClone(r.data)
  assert.deepEqual(mergeExtraction(doc,x).doc.nodes[0].data,r.data)
  if('then' in x.nodes[0].data)x.nodes[0].data.then='源码已变'
  const p=mergeExtraction(doc,x); assert.equal(p.conflicts.length,1)
  const kept=mergeExtraction(doc,x,{[p.conflicts[0].path]:'local'}); assert.deepEqual(kept.doc.nodes[0].data,r.data); assert.equal(pendingChanges(kept.doc).length,1)
  assert.deepEqual(mergeExtraction(doc,x,{[p.conflicts[0].path]:'incoming'}).doc.nodes[0].data,x.nodes[0].data)
})

test('reading source reuses the project game node and asks before replacing a different brief', () => {
  const game = projectGameNode({ name: '星舰守卫', description: '守护空间站' })
  const doc = { ...emptyDoc(), nodes: [game] }
  const source: CanvasExtract = {
    nodes: [{ type: 'game', name: '源码标题', data: { summary: '守护空间站', goal: '存活到最后' } }],
    edges: [], source: 'ai', warning: '',
  }
  const result = mergeExtraction(doc, source)
  assert.deepEqual(result.doc.nodes.map(n => n.id), [game.id])
  assert.deepEqual(result.conflicts, [])
  assert.deepEqual(result.doc.nodes[0].data, source.nodes[0].data)
  const changed = { ...source, nodes: [{ ...source.nodes[0], data: { summary: '修复飞船', goal: '存活到最后' } }] }
  const comparison = mergeExtraction(doc, changed)
  const path = game.id + '.data.summary'
  assert.deepEqual(comparison.conflicts.map(c => c.path), [path])
  assert.deepEqual(comparison.doc.nodes[0].data, { summary: '守护空间站', goal: '存活到最后' })
  assert.deepEqual(mergeExtraction(doc, changed, { [path]: 'incoming' }).doc.nodes[0].data, changed.nodes[0].data)
})

test('automatic production replaces the original project brief and compares authored edits against it', () => {
  const seed = projectGameNode({ name: '药谷', description: '寻找药草' })
  const graph: CanvasExtract = { nodes: [
    { type: 'game', id: 'source_game', name: '药谷', data: { summary: '采药并补充生命', goal: '到达营地' } },
    { type: 'entity', id: 'source_hero', name: '药师', data: { description: '主角', items: [] } },
  ], edges: [[1, 0]], source: 'ai', warning: '', source_revision: 'a'.repeat(64) }
  const current = { ...emptyDoc(), nodes: [seed] }
  const first = mergeExtraction(current, graph, {}, '寻找药草')
  assert.deepEqual(first.conflicts, [])
  assert.equal(first.doc.game_source_revision, graph.source_revision)
  assert.equal(first.doc.nodes[1].id, 'source_hero')
  assert.deepEqual(first.doc, mergeExtraction(current, graph, {}, '寻找药草').doc)
  assert.deepEqual(mergeExtraction(first.doc, graph, {}, '寻找药草').doc, first.doc)
  assert.equal(pendingChanges(first.doc).length, 0)
  const edited = { ...seed, x: 150, data: { summary: '由玩家决定是否采药', goal: '' } }
  const review = mergeExtraction({ ...current, nodes: [edited] }, graph, {}, '寻找药草')
  assert.equal(review.conflicts.length, 1)
  assert.equal(review.conflicts[0].local, edited.data.summary)
  assert.equal(review.doc.nodes[0].x, 150)
})

test('influence cycles do not create execution cycles, dependencies can target parameter nodes and split preserves type', () => {
  const a=createNode('params',0,0), b=createNode('rule',400,0)
  const influence={id:'i',from:a.id,to:b.id,kind:'influence' as const}
  assert.equal(connectionError([a,b],[influence],b.id,a.id,'dependency'),null)
  assert.equal(connectionError([a,b],[{...influence,kind:'dependency'}],b.id,a.id,'dependency')?.includes('循环'),true)
  assert.equal(connectionError([a,b],[influence],a.id,b.id,'dependency'),null)
  const split=insertOnEdge({nodes:[a,b],edges:[{...influence,kind:'dependency'}]},'i')!
  assert.deepEqual(split.edges.map(e=>e.kind),['dependency','dependency'])
})

test('template reuse remaps graph identity and removes project-specific state, with atomic size limits', () => {
  const source=fixture(); source.nodes[0].evidence={run_id:'run_old',task_ids:['old']}; source.nodes[0].source_key='old'
  source.edges=[{id:'edge',from:source.nodes[0].id,to:source.nodes[1].id,kind:'influence'}]
  const next=appendGraph(emptyDoc(),source,{x:100,y:200})
  assert.equal(next.edges[0].from,next.nodes[0].id); assert.notEqual(next.nodes[0].id,source.nodes[0].id)
  assert.equal(next.nodes[0].synced,null); assert.equal(next.nodes[0].evidence,null); assert.equal(next.nodes[0].source_key,null)
  assert.deepEqual(next.nodes[0].exec,{...source.nodes[0].exec,group:next.nodes[0].exec?.group}); assert.notEqual(next.nodes[0].exec?.group,source.nodes[0].exec?.group); assert.ok(hasItems(next.nodes[0])); assert.equal(next.nodes[0].data.items[0].binding,null)
  assert.throws(()=>appendGraph({...emptyDoc(),nodes:Array(399).fill(source.nodes[0])},source,{x:0,y:0}),/400/)
  assert.equal(source.nodes[0].source_key,'old')
})

test('search and status filtering keep matching names, content and groups independent from the document', () => {
  const doc=fixture(); const id=doc.nodes[0].id
  assert.equal(findCanvasNodes(doc.nodes,'速度','applied',{}).length,1)
  assert.equal(findCanvasNodes(doc.nodes,'测试组','running',{[id]:'running'}).length,1)
  assert.equal(findCanvasNodes(doc.nodes,'','failed',{[id]:'failed'}).length,1)
  assert.equal(findCanvasNodes(doc.nodes,'missing','all',{}).length,0)
})

test('400-node culling includes overscan and the editing focus even outside the viewport', () => {
  const nodes=Array.from({length:400},(_,i)=>createNode('rule',i*400,0,String(i)))
  const seen=viewportNodes(nodes,{x:0,y:0,zoom:1},{w:1000,h:600},{},new Set([nodes[399].id]))
  assert.ok(seen.length<10); assert.ok(seen.some(n=>n.id===nodes[399].id)); assert.ok(seen.some(n=>n.id===nodes[0].id))
  assert.equal(viewportNodes(nodes,{x:0,y:0,zoom:1},{w:0,h:0},{}).length,400)
})

test('structured rules generate readable summaries and retain the full expression in execution requests', () => {
  const structure=ruleStructure('开始','初始化'); structure.conditions=[{id:'c',field:'score',operator:'>=',value:'10'}]
  structure.actions.push({id:'bonus',kind:'add',target:'score',value:'20'})
  const text=ruleText(structure); assert.match(text.when,/score >= 10/); assert.match(text.then,/增减数值/)
  const node=createNode('rule',0,0,'奖励',{...text,structure,enabled:true})
  assert.match(syncPrompt('游戏',pendingChanges({...emptyDoc(),nodes:[node]}),new Set()),/"target":"score","value":"20"/)
  assert.throws(()=>syncPrompt('游戏',Array(50).fill({kind:'added',node}),new Set()),/单次上限/)
})

test('verification requires current successful playtest evidence and final QA; completion alone is insufficient', () => {
  const run={status:'completed',final_qa_id:'qa',tasks:[{id:'qa',qa:{passed:true},experience:{passed:true,revision:'r',evidence:[{ok:true,revision:'r',errors:[]}],unverified:[]}}]} as unknown as Run
  assert.equal(verificationState(run,'r',false),'passed')
  assert.equal(verificationState(run,'different',false),'stale'); assert.equal(verificationState(run,'r',true),'stale')
  run.tasks[0].qa!.passed=false; assert.equal(verificationState(run,'r',false),'failed')
  delete run.tasks[0].experience; assert.equal(verificationState(run,'r',false),'unverified')
})

test('the final playtest supersedes historical failures, and a playtest alone cannot replace QA', () => {
  const run={status:'completed',final_qa_id:'qa',final_playtest_id:'final',tasks:[
    {id:'old',experience:{passed:false,revision:'before',evidence:[],unverified:[]}},
    {id:'final',experience:{passed:true,revision:'r',evidence:[{ok:true,revision:'r',errors:[]}],unverified:[]}},
    {id:'qa',qa:{passed:true,issues:[]}},
  ]} as unknown as Run
  assert.equal(verificationState(run,'r',false),'passed')
  delete run.tasks[2].qa
  assert.equal(verificationState(run,'r',false),'unverified')
})
