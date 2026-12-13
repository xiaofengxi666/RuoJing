import { useEffect, useState } from 'react'
import { Crosshair, Link2, Workflow } from 'lucide-react'
import { api, errMsg } from '../../api'
import { bindingText, connectionError, hasItems, isGenerationNode, NODE_SPECS, pendingChanges } from '../../canvas'
import { same } from '../../canvas-reliability'
import type { CanvasEditSource } from '../../canvas'
import { verificationState } from '../../canvas-workbench'
import type { CanvasBindingCheck, CanvasCompile, CanvasDoc, CanvasEdge, CanvasItem, CanvasNode, CanvasNodeExec, Project, ProjectVersion, Role, Run, Skill, TaskDiffs, VersionDetail } from '../../types'
import ExperienceDetails from '../project/ExperienceDetails'
import Modal from '../shared/Modal'
import { NodeFields } from './CanvasNodes'
import CanvasBalance from './CanvasBalance'
import CanvasExperience from './CanvasExperience'

type Props = {
  project: Project; doc: CanvasDoc; node?: CanvasNode; edge?: CanvasEdge
  editSources?: Record<string, CanvasEditSource>
  onAttachAI: (id: string, instruction?: string) => void
  update: (id: string, fn: (node: CanvasNode) => CanvasNode) => void
  edit: (id: string, patch: Partial<CanvasNode['data']>, key?: string) => void
  updateEdge: (id: string, kind: CanvasEdge['kind']) => void
  reconnect: (id: string, from: string, to: string) => void
  clearRoute: (id: string) => void
  dependency: (from: string, to: string) => void
  locate: (id: string) => void
  compile: () => Promise<CanvasCompile>
  flush: () => Promise<{ revision: string | null }>
  restore: (id: string, revision: string) => Promise<void>
  sourceState: string; sourcePending: boolean
  balanceRequest: number; experienceRequest: number; designPending: boolean
}
export default function CanvasInspector(props: Props) {
  const { project, doc, node, edge, update, locate } = props
  const [roles, setRoles] = useState<Role[]>([]), [skills, setSkills] = useState<Skill[]>([])
  const [plan, setPlan] = useState<CanvasCompile | null>(null), [checks, setChecks] = useState<CanvasBindingCheck[] | null>(null)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [target, setTarget] = useState('')
  useEffect(() => { let live = true; void Promise.allSettled([api.roles(), api.skills(project.id)]).then(([r, s]) => {
    if (!live) return
    if (r.status === 'fulfilled') setRoles(r.value)
    setSkills(s.status === 'fulfilled' ? s.value : [])
    if (r.status === 'rejected' || s.status === 'rejected') setError('部分角色或技能未能读取，请重新打开检查器刷新')
  }); return () => { live = false } }, [project.id])
  const planKey = JSON.stringify([doc.nodes, doc.edges])
  const bindingKey = props.sourceState + JSON.stringify(doc.nodes.map(n => [n.id, hasItems(n) ? n.data.items.map(i => [i.id, i.kind, i.binding]) : []]))
  const [planAt, setPlanAt] = useState(''), [checksAt, setChecksAt] = useState('')
  const [toolsText, setToolsText] = useState('')
  const exec = node?.exec ?? {}
  const aiExample = node?.type === 'rule' ? '为连击补充暴击触发与冷却时间' : node && hasItems(node) ? '添加一个二段跳冷却时间' : node?.type === 'game' ? '让前 30 秒更容易上手' : '补全设定并与当前玩法保持一致'
  useEffect(() => { setToolsText(node?.exec?.tools?.join(', ') ?? '') }, [node?.id, node?.exec?.tools])
  const setExec = (patch: Partial<CanvasNodeExec>) => node && update(node.id, n => ({ ...n, exec: { ...n.exec, ...patch } }))
  async function inspect(bindings: boolean) {
    setBusy(true); setError('')
    try {
      if (bindings) { const saved = await props.flush(); setChecks((await api.canvasBindings(project.id, saved.revision)).items); setChecksAt(bindingKey) }
      else { setPlan(await props.compile()); setPlanAt(planKey) }
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <div className="cv-workbench cv-inspector">
    {!node && !edge && <div className="cv-overview">
      <h3>画布概览</h3>
      <div className="cv-overview-counts">
        <span><Workflow size={15} />节点<strong>{doc.nodes.length}</strong></span>
        <span><Link2 size={15} />连线<strong>{doc.edges.length}</strong></span>
      </div>
      {doc.nodes.length > 0 && <div className="cv-overview-nodes" aria-label="定位画布节点">
        {doc.nodes.slice(0, 5).map(item => <button type="button" key={item.id} onClick={() => locate(item.id)} title={`定位到「${item.name}」`}>
          <span>{item.name}</span><small>{NODE_SPECS[item.type].label}</small><Crosshair size={14} />
        </button>)}
      </div>}
      <p>{doc.nodes.length > 5 ? '在「结构与复用」中搜索全部节点。' : '选中节点查看配置和试玩证据，选中连线可修改关系。'}</p>
    </div>}
    {(project.engine === 'dsl' || project.engine === 'web') && <CanvasExperience key={`experience:${project.id}`} pid={project.id} sourceState={props.sourceState}
      sourcePending={props.sourcePending} designPending={props.designPending} openRequest={props.experienceRequest} />}
    {project.engine === 'dsl' && <CanvasBalance key={project.id} pid={project.id} doc={doc} node={node}
      sourceState={props.sourceState} designPending={props.designPending} openRequest={props.balanceRequest} locate={locate} />}
    {error && <p role="alert" className="cv-workbench-error">{error}</p>}
    {edge && <section><h3>连线含义</h3><label className="cv-field"><span>{doc.nodes.find(n => n.id === edge.from)?.name} → {doc.nodes.find(n => n.id === edge.to)?.name}</span>
      <select aria-label="连线含义" value={edge.kind ?? 'legacy'} onChange={e => props.updateEdge(edge.id, e.target.value as CanvasEdge['kind'])}>
        <option value="legacy">旧版：同时用于分组和依赖</option><option value="influence">玩法影响（不安排执行顺序）</option><option value="dependency">任务依赖（前项完成后执行）</option>
      </select></label>
      {(['from', 'to'] as const).map(end => <label className="cv-field" key={end}><span>{end === 'from' ? '起点' : '终点'}</span>
        <select aria-label={end === 'from' ? '连线起点' : '连线终点'} value={edge[end]} onChange={e => props.reconnect(edge.id, end === 'from' ? e.target.value : edge.from, end === 'to' ? e.target.value : edge.to)}>
          {doc.nodes.map(n => { const reason = connectionError(doc.nodes, doc.edges.filter(e => e.id !== edge.id), end === 'from' ? n.id : edge.from, end === 'to' ? n.id : edge.to, edge.kind)
            return <option key={n.id} value={n.id} disabled={!!reason && n.id !== edge[end]}>{n.name}{reason && n.id !== edge[end] ? ` · ${reason}` : ''}</option> })}
        </select></label>)}
      <p className="cv-hint">右键连线可添加重路由点，选中连线后拖动圆点调整路径，双击圆点删除。</p>
      {!!edge.points?.length && <button className="btn" onClick={() => props.clearRoute(edge.id)}>清除重路由点</button>}
      </section>}
    {node ? <>
      <h3>{node.name} · 节点检查器</h3>
      <section className="cv-inspector-fields" key={node.id}><h3>节点内容</h3>
        <label className="cv-field"><span>名称</span><input aria-label="节点名称" maxLength={40} value={node.name} onChange={e => update(node.id, n => ({ ...n, name: e.target.value }))} /></label>
        <NodeFields node={node} nodes={doc.nodes} editSources={props.editSources} set={(patch, key) => props.edit(node.id, patch, key)} />
        {node.type === 'note' && <label className="cv-check"><input type="checkbox" checked={!!node.frame} onChange={e => update(node.id, n => ({ ...n, frame: e.target.checked ? { width: 600, height: 360, color: 'amber' } : null }))} />显示为可调整大小的注释框</label>}
        {node.frame && <label className="cv-field"><span>注释颜色</span><select aria-label="注释颜色" value={node.frame.color} onChange={e => update(node.id, n => ({ ...n, frame: { ...n.frame!, color: e.target.value as NonNullable<CanvasNode['frame']>['color'] } }))}>{Object.entries({amber:'琥珀',blue:'蓝色',green:'绿色',purple:'紫色'}).map(([key,value]) => <option key={key} value={key}>{value}</option>)}</select></label>}
      </section>
      <label className="cv-field"><span>画布分组</span><input aria-label="画布分组" maxLength={60} value={node.layout_group ?? ''} placeholder="用于整理和折叠画布" onChange={e => update(node.id, n => ({ ...n, layout_group: e.target.value || null }))} /></label>
      {node.type !== 'note' && node.type !== 'game' && node.type !== 'playtest' && !isGenerationNode(node) && <section><h3>执行配置</h3>
        <label className="cv-field"><span>专家角色</span><select aria-label="专家角色" value={exec.role ?? ''} onChange={e => setExec({ role: e.target.value || null })}>
          <option value="">项目默认工程师</option>{roles.map(r => <option key={r.id} value={r.id}>{r.name} · {r.id}</option>)}
          {exec.role && !roles.some(r => r.id === exec.role) && <option value={exec.role}>{exec.role}（当前不可用）</option>}
        </select></label>
        <label className="cv-field"><span>任务分组</span><input aria-label="任务分组" maxLength={60} value={exec.group ?? ''} placeholder="同名分组的节点合并成一个任务" onChange={e => setExec({ group: e.target.value || null })} /></label>
        <label className="cv-field"><span>模型</span><input aria-label="节点模型" maxLength={200} value={exec.model ?? ''} placeholder="留空使用角色默认模型" onChange={e => setExec({ model: e.target.value || null })} /></label>
        <label className="cv-field"><span>失败重试次数</span><input aria-label="失败重试次数" type="number" min={0} max={3} value={exec.retries ?? 0} onChange={e => { const retries = Number(e.target.value); if (Number.isInteger(retries) && retries >= 0 && retries <= 3) setExec({ retries }) }} /></label>
        <details><summary>技能（{exec.skill_ids?.length ?? 0}）</summary>
          {skills.filter(s => s.enabled && (!s.engines.length || s.engines.includes(project.engine))).map(s => <label className="cv-check" key={s.id}><input type="checkbox" checked={exec.skill_ids?.includes(s.id) ?? false} onChange={e => setExec({ skill_ids: e.target.checked ? [...(exec.skill_ids ?? []), s.id] : exec.skill_ids?.filter(id => id !== s.id) })} />{s.name}</label>)}
          {exec.skill_ids?.filter(id => !skills.some(s => s.id === id)).map(id => <label key={id} className="cv-check"><input type="checkbox" checked onChange={() => setExec({ skill_ids: exec.skill_ids?.filter(v => v !== id) })} />{id}（未找到，可取消）</label>)}
        </details>
        <label className="cv-field"><span>允许工具（逗号分隔，离开输入框时保存）</span><input aria-label="节点工具" value={toolsText} onChange={e => setToolsText(e.target.value)} onBlur={() => setExec({ tools: [...new Set(toolsText.split(/[,，]/).map(s => s.trim()).filter(Boolean))].slice(0, 30) })} /></label>
        <label className="cv-check"><input type="checkbox" checked={!!exec.approval} onChange={e => setExec({ approval: e.target.checked })} />执行前确认</label>
        <label className="cv-check"><input type="checkbox" checked={!!exec.review_after} onChange={e => setExec({ review_after: e.target.checked })} />完成后确认</label>
        <label className="cv-field"><span>阶段 Token 上限（0 为不设）</span><input type="number" min={0} max={100000000} value={exec.max_stage_tokens ?? 0} onChange={e => { const n = Number(e.target.value); if (Number.isSafeInteger(n) && n >= 0 && n <= 100000000) setExec({ max_stage_tokens: n }) }} /></label>
        <label className="cv-field"><span>让下列节点在「{node.name}」之后执行</span><select aria-label="依赖目标" value={target} onChange={e => setTarget(e.target.value)}><option value="">选择后续节点</option>{doc.nodes.filter(n => n.id !== node.id && !['note','game'].includes(n.type)).map(n => <option value={n.id} key={n.id}>{n.name}</option>)}</select></label>
        <button className="btn" disabled={!target} onClick={() => props.dependency(node.id, target)}>添加任务依赖</button>
        <p className="cv-hint">玩法影响只说明设计关系；任务依赖控制执行先后。任务分组决定哪些节点一起交给同一位专家。</p>
      </section>}
      {hasItems(node) && <section><h3>源码绑定</h3>{node.data.items.filter(i => i.kind !== 'text').map(item => <BindingEditor key={item.id} pid={project.id} engine={project.engine} item={item}
        check={checksAt === bindingKey ? checks?.find(c => c.node_id === node.id && c.item_id === item.id) : undefined}
        onBind={(binding, value) => update(node.id, n => {
          if (!hasItems(n)) return n
          const latest = n.data.items.find(i => i.id === item.id)
          if (!latest || !same(latest.binding, item.binding) || latest.kind !== item.kind) throw Error('该项已在请求期间修改，请重新关联')
          const data = { ...n.data, items: n.data.items.map(i => i.id === item.id ? { ...i, binding } : i) }
          const synced = n.synced ? { ...n.synced, items: [...n.synced.items.filter(i => i.id !== item.id), { ...latest, binding, value }] } : n.synced
          return { ...n, data, synced } as CanvasNode
        })} />)}</section>}
      {node.type !== 'note' && <div className="cv-inspector-ai">
        <p className="cv-hint">让 AI 改「{node.name}」，比如「{aiExample}」</p>
        <button type="button" className="btn" onClick={() => props.onAttachAI(node.id, aiExample)}>在 AI 对话中修改此节点</button>
      </div>}
      {!isGenerationNode(node) && <CanvasEvidence key={`${node.id}:${node.evidence?.run_id ?? ''}`} project={project} node={node} restore={props.restore} locate={() => locate(node.id)} sourceState={props.sourceState} sourcePending={props.sourcePending} />}
    </> : null}
    <section><h3>检查整个画布</h3><div className="cv-workbench-actions"><button className="btn" disabled={busy} onClick={() => void inspect(false)}>查看实际任务分组</button><button className="btn" disabled={busy} onClick={() => void inspect(true)}>检查源码绑定</button></div>
      {plan && planAt === planKey && <div className="cv-task-groups">{plan.warnings.map((w,i) => <p className="cv-workbench-error" key={i}>{w}</p>)}{plan.tasks.map(t => <article key={t.id}><strong>{t.title}</strong><small>{t.role} · {t.model || '默认模型'} · 重试 {t.retries} 次</small><div>{t.canvas_node_ids.map(id => <button key={id} onClick={() => locate(id)}>{doc.nodes.find(n => n.id === id)?.name ?? id}</button>)}</div><p className="cv-hint">{t.depends_on.length ? `前置任务：${t.depends_on.map(id => plan.tasks.find(p => p.id === id)?.title ?? id).join('、')}` : '无前置任务'}</p></article>)}</div>}
      {checks && checksAt === bindingKey && <div className="cv-binding-results"><p>{checks.filter(c => c.ok).length} / {checks.length} 项绑定有效</p>{checks.filter(c => !c.ok).map(c => <button key={`${c.node_id}:${c.item_id}`} onClick={() => locate(c.node_id)}>{doc.nodes.find(n => n.id === c.node_id)?.name} / {(() => { const n = doc.nodes.find(n => n.id === c.node_id); return n && hasItems(n) ? n.data.items.find(i => i.id === c.item_id)?.label : c.item_id })()}：{c.error} · 重新关联</button>)}</div>}
    </section>
  </div>
}

function BindingEditor({ pid, engine, item, check, onBind }: { pid: string; engine: Project['engine']; item: CanvasItem; check?: CanvasBindingCheck; onBind: (binding: NonNullable<CanvasItem['binding']>, value: number | boolean) => void }) {
  const savedFile = item.binding?.file ?? '', savedText = item.binding ? bindingText(item.binding) : ''
  const [file, setFile] = useState(savedFile), [anchor, setAnchor] = useState(savedText)
  const semantic = engine === 'dsl' && item.kind === 'number' && file.endsWith('.rj')
  const tuning = engine === 'web' && item.kind === 'number' && file === 'tuning.json'
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  useEffect(() => { setFile(savedFile); setAnchor(savedText) }, [savedFile, savedText])
  async function bind() {
    if (item.kind === 'text') return
    setBusy(true); setError('')
    try {
      const binding = tuning && /^[a-z][a-z0-9_]{0,39}$/.test(anchor) ? { file: 'tuning.json' as const, parameter: anchor }
        : semantic ? { file, target: anchor } : { file, anchor }
      const result = await api.validateCanvasBinding(pid, binding, item.kind)
      onBind(result.binding, result.value)
    }
    catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <details className="cv-binding-editor" open={check?.ok === false}>
    <summary>{item.label} · {check ? check.ok ? '绑定有效' : check.error : item.binding ? '已关联' : '未关联'}</summary>
    {check?.candidates.length ? <select aria-label={`${item.label}关联候选`} value="" onChange={e => { const c = check.candidates[Number(e.target.value)]; if (c) { setFile(c.binding.file); setAnchor(bindingText(c.binding)) } }}><option value="">选择源码候选</option>{check.candidates.map((c,i) => <option key={i} value={i}>{c.binding.file} · {'target' in c.binding ? c.binding.target : c.key} = {String(c.value)}</option>)}</select> : null}
    <input aria-label={`${item.label}源码文件`} maxLength={300} placeholder={engine === 'dsl' ? 'main.rj' : 'src/main.js'} value={file} onChange={e => setFile(e.target.value)} />
    <textarea aria-label={`${item.label}${tuning ? '玩法参数或源码锚点' : semantic ? 'DSL 属性' : '源码锚点'}`} maxLength={200}
      placeholder={tuning ? '参数 ID 或源码中的唯一片段' : semantic ? 'Player.speed 或 lives' : '源码中的唯一片段，例如 const SPEED = 10'} value={anchor} onChange={e => setAnchor(e.target.value)} />
    <button className="btn" disabled={busy || !file || !anchor} onClick={() => void bind()}>校验并关联</button>
    <p className="cv-hint">关联后以源码当前值作为同步基线，保留画布上的目标值。</p>{error && <p role="alert" className="cv-workbench-error">{error}</p>}
  </details>
}

function CanvasEvidence({ project, node, restore, locate, sourceState, sourcePending }: { project: Project; node: CanvasNode; restore: Props['restore']; locate: () => void; sourceState: string; sourcePending: boolean }) {
  const [run, setRun] = useState<Run | null>(null), [versions, setVersions] = useState<ProjectVersion[]>([]), [revision, setRevision] = useState('')
  const [loadedState, setLoadedState] = useState('')
  const [diffs, setDiffs] = useState<Record<string, TaskDiffs>>({}), [detail, setDetail] = useState<VersionDetail | null>(null)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  async function refresh() {
    if (!node.evidence) return
    setBusy(true); setError('')
    try { const [r, v] = await Promise.all([api.run(node.evidence.run_id), api.versions(project.id)]); setRun(r); setVersions(v.versions); setRevision(v.current_revision); setLoadedState(sourceState) }
    catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  useEffect(() => { let live = true; if (node.evidence) void Promise.all([api.run(node.evidence.run_id), api.versions(project.id)]).then(([r, v]) => { if (live) { setRun(r); setVersions(v.versions); setRevision(v.current_revision); setLoadedState(sourceState) } }).catch(e => { if (live) setError(errMsg(e)) }); return () => { live = false } }, [project.id, node.evidence?.run_id, sourceState])
  const state = run ? verificationState(run, loadedState === sourceState ? revision : '', sourcePending || !!pendingChanges({ version:1,nodes:[node],edges:[],removed:[] }).length) : 'unverified'
  const related = run?.tasks.filter(t => !t.superseded && (node.evidence?.task_ids?.includes(t.id) || t.canvas_node_ids?.includes(node.id))) ?? []
  return <section className="cv-node-evidence"><h3>试玩与验收</h3>
    {!node.evidence ? <p className="cv-hint">此节点还没有关联执行记录。同步后可查看本次任务差异和整轮试玩证据。</p> : <>
      <strong className={`cv-verification ${state}`}>{{ passed:'本次运行整体验证通过', failed:'试玩发现问题', stale:'证据已过期，需重新验证', unverified:'尚未获得有效试玩验收' }[state]}</strong>
      <p className="cv-hint">节点修改完成与验证通过分别记录。以下试玩覆盖本次运行，具体检查范围见操作记录。</p>
      <div className="cv-workbench-actions"><button className="btn" disabled={busy} onClick={() => void refresh()}>刷新证据</button><button className="btn" onClick={locate}>定位节点</button></div>
      {run?.error && <p className="cv-workbench-error">{run.error}</p>}
      {related.map(t => <article key={t.id}><strong>{t.title} · {t.status}</strong>{t.error && <p className="cv-workbench-error">{t.error}</p>}<p>{t.result?.slice(0, 1200)}</p>
        <button className="btn" onClick={() => { void api.taskChanges(run!.id, t.id).then(d => setDiffs(old => ({ ...old, [t.id]:d }))).catch(e => setError(errMsg(e))) }}>查看文件差异</button>
        {diffs[t.id] && <div>{diffs[t.id].changes.map((d,i) => <details key={i}><summary>{d.path} · {d.status}</summary><pre>{d.diff || d.reason || (d.binary ? '二进制文件' : '无文本差异')}</pre>{d.truncated && <small>差异已截断</small>}</details>)}{(diffs[t.id].incomplete || diffs[t.id].limited) && <p>部分文件差异不可用，请结合工程版本检查。</p>}</div>}
      </article>)}
      {run?.tasks.filter(t => !t.superseded && (t.experience || t.playtests?.length || t.strategy_comparisons?.length)).map(t => <ExperienceDetails key={t.id} report={t.experience} attempts={t.playtests} comparisons={t.strategy_comparisons} runId={run.id} feedbackEnabled={false} />)}
      {versions.filter(v => v.run_id === run?.id || v.id === versions.find(v => v.run_id === run?.id)?.parent_id).map(v => <button className="btn" key={v.id} onClick={() => { void api.version(project.id, v.id).then(setDetail).catch(e => setError(errMsg(e))) }}>比较 / 恢复：{v.label}</button>)}
    </>}
    {error && <p role="alert" className="cv-workbench-error">{error}</p>}
    {detail && <Modal wide title={`恢复工程版本：${detail.label}`} onClose={() => { if (!busy) setDetail(null) }} footer={<><button className="btn" disabled={busy} onClick={() => setDetail(null)}>取消</button><button className="btn primary" disabled={busy} onClick={() => { setBusy(true); void restore(detail.id, revision).then(() => { setDetail(null); void refresh() }).catch(e => setError(errMsg(e))).finally(() => setBusy(false)) }}>恢复此版本并保留当前备份</button></>}>
      <p>将恢复整个游戏工程。恢复前自动备份当前源码；画布保留当前设计并重新标为待同步。运行中不能恢复。</p>
      <p className="cv-hint">以下为该版本相对其父版本的历史差异。恢复会以所选版本的完整源码为准。</p>
      {detail.changes.map(c => <details key={c.path}><summary>{c.path} · {c.status}</summary><pre>{c.diff || (c.binary ? '二进制文件' : '无文本差异')}</pre></details>)}
      {error && <p role="alert">{error}</p>}
    </Modal>}
  </section>
}
