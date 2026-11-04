import assert from 'node:assert/strict'
import { test } from 'node:test'
import { applyProposal, createNode, emptyDoc, estimateHeight, intersects, NODE_SPECS } from '../src/canvas.ts'
import { applyTemplateParameters, appendGraph, parameterKey, refreshRuleReferences, ruleStructure, templateParameters, viewportNodes } from '../src/canvas-workbench.ts'
import { canvasAIContext, edgeInView, moveRoutePoints, referenceEdges, relatedPath, routedPath } from '../src/canvas-graph.ts'
import { remapRule, resolveReference, ruleReferenceIssues } from '../src/canvas-rules.ts'
import { canvasCheckKey, canvasProblems } from '../src/canvas-diagnostics.ts'
import type { CanvasDoc, CanvasEdge } from '../src/types.ts'

function fixture(): CanvasDoc {
  const player = createNode('entity',0,0,'玩家',{description:'',items:[{id:'hp',key:'HP',label:'生命',kind:'number',value:3,min:0,max:10},{id:'active',key:'ACTIVE',label:'激活',kind:'boolean',value:true}]})
  player.id = 'player'
  const s = ruleStructure('碰撞','扣血'); s.event = {kind:'collision',subject:'旧名称',subject_ref:{node_id:'player'},detail:''}
  s.conditions = [{id:'alive',field:'旧属性',field_ref:{node_id:'player',item_id:'hp'},operator:'>',value:'0'}]
  s.actions = [{id:'damage',kind:'add',target:'旧属性',target_ref:{node_id:'player',item_id:'hp'},value:'-1'}]
  const rule = createNode('rule',400,0,'伤害',{when:'',then:'',enabled:true,structure:s}); rule.id='rule'
  return {...emptyDoc(),nodes:refreshRuleReferences([player,rule]),edges:[{id:'e',from:'player',to:'rule',kind:'influence',points:[{x:340,y:180}]}]}
}

test('ID references survive object/property renames without changing historical applied data', () => {
  const doc = fixture(), rule = doc.nodes[1]; assert.equal(rule.type,'rule')
  rule.synced = structuredClone(rule.data)
  doc.nodes[0].name='英雄'; if ('items' in doc.nodes[0].data) doc.nodes[0].data.items[0].label='血量'
  const nodes = refreshRuleReferences(doc.nodes), next = nodes[1]; assert.ok(next.type === 'rule')
  assert.match(next.data.when,/英雄 \/ 血量 > 0/); assert.match(next.data.then,/英雄 \/ 血量/)
  assert.equal(next.data.structure!.actions[0].target_ref!.node_id,'player')
  assert.equal(next.synced!.then,rule.data.then)
  assert.equal(refreshRuleReferences(nodes),nodes)
})

test('missing and wrongly typed references are diagnosed at the specific field; text rules stay compatible', () => {
  const doc = fixture(), n=doc.nodes[1]; assert.ok(n.type==='rule'); const s=n.data.structure!
  assert.deepEqual(ruleReferenceIssues(s,doc.nodes),[])
  s.conditions[0].field_ref!.item_id='active'; s.actions[0].target_ref!.item_id='active'
  assert.ok(ruleReferenceIssues(s,doc.nodes).some(e=>e.field==='比较方式 1'))
  assert.ok(ruleReferenceIssues(s,doc.nodes).some(e=>e.message.includes('数字属性')))
  assert.ok(ruleReferenceIssues(s,[n]).some(e=>e.field==='事件对象引用'))
  assert.ok(canvasProblems({...doc,nodes:[n]}).some(e=>e.severity==='error'&&e.nodeId==='rule'))
  assert.deepEqual(ruleReferenceIssues(ruleStructure('自定义','旧规则'),[]),[])
})

test('typed values reject empty, non-finite, non-decimal and invalid boolean literals', () => {
  const doc=fixture(), n=doc.nodes[1]; assert.ok(n.type==='rule'); const s=n.data.structure!
  for (const value of ['', 'Infinity', '1e999', '0x10', 'NaN']) { s.conditions[0].value=value; assert.ok(ruleReferenceIssues(s,doc.nodes).some(e=>e.field==='条件值 1')) }
  s.conditions[0].value='1e-2'; assert.equal(ruleReferenceIssues(s,doc.nodes).length,0)
  s.conditions[0].field_ref!.item_id='active'; s.conditions[0].operator='=='; s.conditions[0].value='true'
  assert.equal(ruleReferenceIssues(s,doc.nodes).length,0)
})

test('template insertion remaps internal node/property references and isolates external references', () => {
  const doc=fixture(), next=appendGraph(emptyDoc(),doc,{x:100,y:200}), rule=next.nodes[1]
  assert.ok(rule.type==='rule'); const ref=rule.data.structure!.conditions[0].field_ref!
  assert.equal(ref.node_id,next.nodes[0].id); assert.notEqual(ref.item_id,'hp'); assert.ok(resolveReference(next.nodes,ref))
  assert.deepEqual(next.edges[0].points,[{x:440,y:380}]); assert.deepEqual(doc.edges[0].points,[{x:340,y:180}])
  const external=appendGraph(doc,{...emptyDoc(),nodes:[doc.nodes[1]]},{x:0,y:0}).nodes.at(-1)!
  assert.ok(external.type==='rule'); assert.notEqual(external.data.structure!.event.subject_ref!.node_id,'player')
  assert.ok(ruleReferenceIssues(external.data.structure!,doc.nodes).length)
  const copied=remapRule(rule.data.structure!,new Map([[next.nodes[0].id,'copied']]),new Map())
  assert.equal(copied.event.subject_ref!.node_id,'copied')
})

test('parameter interfaces are validated and applied atomically without changing their template', () => {
  const doc=fixture(), p={label:'初始生命',ref:{node_id:'player',item_id:'hp'}}
  assert.deepEqual(templateParameters(doc,[p,p,{label:'missing',ref:{node_id:'player',item_id:'missing'}}]),[p])
  const next=applyTemplateParameters(doc,[p],{[parameterKey(p)]:'5'})
  assert.equal(resolveReference(next.nodes,p.ref)!.item!.value,5); assert.equal(resolveReference(doc.nodes,p.ref)!.item!.value,3)
  for (const value of ['', '11', 'Infinity']) assert.throws(()=>applyTemplateParameters(doc,[p],{[parameterKey(p)]:value}),/有效数字/)
})

test('directional highlighting terminates on cycles and does not include sibling branches', () => {
  const edges:CanvasEdge[]=[{id:'ab',from:'a',to:'b',kind:'influence'},{id:'bc',from:'b',to:'c',kind:'influence'},{id:'db',from:'d',to:'b',kind:'influence'},{id:'ca',from:'c',to:'a',kind:'influence'},{id:'task',from:'c',to:'t',kind:'dependency'}]
  assert.deepEqual([...relatedPath(edges,new Set(['a']),'downstream','influence').nodes].sort(),['a','b','c'])
  assert.ok(relatedPath(edges,new Set(['b']),'upstream','influence').nodes.has('d'))
  assert.equal(relatedPath(edges,new Set(['a']),'off').edges.size,0)
  assert.equal(edgeInView(edges[0],'dependency'),false); assert.equal(edgeInView({id:'old',from:'a',to:'b'},'dependency'),true)
})

test('reroute geometry connects continuous curve segments and leaves diagnostic validity intact', () => {
  const doc=fixture(), key=canvasCheckKey(doc), path=routedPath(doc.edges[0],doc.nodes[0],doc.nodes[1])
  assert.equal((path.match(/M /g)||[]).length,1); assert.equal((path.match(/C /g)||[]).length,2); assert.match(path,/340 180/)
  doc.edges[0].points![0].y=300
  assert.equal(canvasCheckKey(doc),key)
  doc.edges[0].to='player'; assert.notEqual(canvasCheckKey(doc),key)
})

test('AI context prioritizes explicit semantics and field IDs and reports omitted whole entries', () => {
  const doc=fixture(), context=canvasAIContext(doc,new Set(['rule']))
  assert.match(context,/influence: player/); assert.match(context,/"item_id":"hp"/); assert.match(context,/\[number\] = 3/)
  const short=canvasAIContext(doc,new Set(['rule']),200); assert.ok(short.length<=200); assert.match(short,/未包含/)
  doc.edges=[]
  assert.match(canvasAIContext(doc,new Set(['player'])),/引用 rule/)
  assert.ok(relatedPath(referenceEdges(doc.nodes),new Set(['player']),'downstream','influence').nodes.has('rule'))
  assert.equal(relatedPath(referenceEdges(doc.nodes),new Set(['player']),'downstream','dependency').nodes.has('rule'),false)
})

test('reroutes travel once with a jointly moved selection and stay fixed when only one endpoint moves', () => {
  const doc=fixture(), origin={player:{x:0,y:0},rule:{x:400,y:0}}
  const once=moveRoutePoints(doc.edges,doc.edges,origin,20,30)
  assert.deepEqual(once[0].points,[{x:360,y:210}])
  assert.deepEqual(moveRoutePoints(once,doc.edges,origin,40,60)[0].points,[{x:380,y:240}])
  assert.equal(moveRoutePoints(doc.edges,doc.edges,{player:{x:0,y:0}},20,30),doc.edges)
})

test('two template instances cannot accidentally merge their layout or expert task groups', () => {
  const doc=fixture(); for(const n of doc.nodes) { n.layout_group='共享设计'; n.exec={group:'共享任务'} }
  const first=appendGraph(emptyDoc(),doc,{x:0,y:0}), second=appendGraph(first,doc,{x:1000,y:0})
  assert.equal(second.nodes[0].layout_group,second.nodes[1].layout_group)
  assert.notEqual(second.nodes[0].layout_group,second.nodes[2].layout_group)
  assert.equal(second.nodes[0].exec!.group,second.nodes[1].exec!.group)
  assert.notEqual(second.nodes[0].exec!.group,second.nodes[2].exec!.group)
})

test('a wide annotation intersecting the viewport is not culled by its small original note width', () => {
  const frame=createNode('note',-1000,0); frame.frame={width:1600,height:300,color:'blue'}
  const nodes=[frame,...Array.from({length:80},()=>createNode('rule',5000,5000))]
  assert.ok(viewportNodes(nodes,{x:0,y:0,zoom:1},{w:800,h:600},{}).some(n=>n.id===frame.id))
})

test('new AI suggestions avoid existing cards and each other instead of hiding behind them', () => {
  const doc=fixture(), draft={type:'rule' as const,name:'新建议',data:{when:'收集',then:'奖励',enabled:true}}
  const result=applyProposal(doc,{base:{},summary:'',changes:[],new_nodes:[draft,draft]},{x:400,y:0})
  const rect=(n:typeof doc.nodes[number])=>({x:n.x,y:n.y,w:NODE_SPECS[n.type].width,h:estimateHeight(n)})
  const added=result.doc.nodes.filter(n=>result.added.includes(n.id))
  for(const n of added) for(const other of result.doc.nodes.filter(o=>o.id!==n.id)) assert.equal(intersects(rect(n),rect(other)),false)
})
