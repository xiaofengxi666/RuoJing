import { useEffect, useState } from 'react'
import { ArrowUpRight, Boxes, Clapperboard, FileCode2, Film, RefreshCw } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { MindAssetGraph } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './mind-assets.css'

type Asset = MindAssetGraph['assets'][number]
type Route = MindAssetGraph['routes'][number]
type Step = Route['steps'][number]
type Props = {
  pid: string; revision: string; canvasRevision: string | null; disabled: boolean
  onClose: () => void; onRefresh: () => void; onCanvas: (id: string) => void
  onOpenSource: (source: SourceLocation) => void; onPlay?: (view: 'machine' | 'regression') => void
}
type ShowStep = (route: Route, step: Step) => void
const tabs = [['assets', '资产依赖', Boxes], ['animation', '动画事件', Clapperboard], ['routes', '实机证据', Film]] as const
const kinds = { model: '模型', image: '图片', audio: '音频', video: '视频' }
const origins: Record<string, string> = {
  current: '来源一致', pending: '导入未完成', removed: '目标已移除', stale: '来源或目标已变更',
  unknown: '来源不可核对', untracked: '无模型导入回执',
}
const sources = { recorded: '原始录制', regression: '回归', goal: '目标复测', delivery: '交付试玩' }
const budget = { unmeasured: '未测量', over: '超出预算', within: '预算内' }
const markers = { matched: '标记一致', mismatch: '标记不符', unlinked: '未关联标记' }
const decisions = { keep: '保留', adjust: '调整', stop: '停止' }
const actionName: Record<string, string> = { wait: '等待', inspect: '观察', reload: '重载' }
const action = (step: Step) => actionName[step.action] ?? step.action
const short = (value: string) => value.slice(0, 10)

function Warnings({ items }: { items?: string[] }) {
  return items?.length ? <div className="ma-warning" role="status">{items.map(item => <p key={item}>{item}</p>)}</div> : null
}

function AssetDetails({ asset, data, choose, showStep, onOpenSource, onMotion }: {
  asset: Asset; data: MindAssetGraph; choose: (path: string) => void; showStep: ShowStep
  onOpenSource: Props['onOpenSource']; onMotion: () => void
}) {
  const links = data.routes.flatMap(r => r.steps.filter(s => s.rendered_models.includes(asset.path)
    || s.frame_assets.includes(asset.path)).map(s => ({ r, s })))
  const parents = data.assets.filter(a => a.dependencies?.includes(asset.path))
  const states = asset.asset_id ? data.animations.filter(a => a.source_id === asset.asset_id) : []
  const refs = asset.references ?? []
  return <section className="ma-stack">
    <div>
      <h3>{asset.path}</h3>
      <small>{kinds[asset.kind]} · {asset.size == null ? '缺少文件' : asset.size.toLocaleString() + ' 字节'}
        {asset.kind === 'model' && <> · <span data-state={asset.origin}>{origins[asset.origin ?? ''] ?? '来源待核对'}</span></>}
      </small>
    </div>
    <Warnings items={asset.warnings}/>
    <details className="ma-hashes"><summary>文件摘要 · {asset.sha256 ? short(asset.sha256) : '无'}</summary>
      {asset.asset_id && <p>资产 ID <code>{asset.asset_id}</code></p>}
      <p>目标 SHA-256 <code>{asset.sha256 ?? '缺失'}</code></p>
      {asset.asset_id && <><p>导入时 <code>{asset.imported_sha256}</code></p>
        <p>当前来源 <code>{asset.source_sha256 ?? '不可读'}</code></p></>}
    </details>
    {!!asset.slots?.length && <p><strong>素材槽</strong>　{asset.slots.join('、')}</p>}
    <div>
      <h4>源码引用候选</h4>
      {!refs.length && <small>扫描范围内没有找到路径字面量。动态加载需另行核对。</small>}
      <div className="ma-inline">{refs.map(ref => <button className="text-button" key={ref.file + ':' + ref.line}
        onClick={() => onOpenSource({ file: ref.file, line: ref.line, column: 1, symbol: '' })}>
        <FileCode2 size={14}/>{ref.file}:{ref.line}<ArrowUpRight size={13}/></button>)}</div>
    </div>
    {!!asset.dependencies?.length && <div><h4>模型外部依赖</h4><div className="ma-inline">
      {asset.dependencies.map(path => data.assets.some(a => a.path === path)
        ? <button className="text-button" key={path} onClick={() => choose(path)}>{path} ↗</button>
        : <code key={path}>{path}</code>)}</div></div>}
    {!!parents.length && <div><h4>引用此资源的模型</h4>{parents.map(a =>
      <button className="text-button" key={a.path} onClick={() => choose(a.path)}>{a.path} ↗</button>)}</div>}
    {asset.kind === 'model' && <div>
      <div className="ma-row"><h4>模型预算</h4>{asset.measurement_url &&
        <ResourceLink href={asset.measurement_url} target="_blank">测量报告 ↗</ResourceLink>}</div>
      {asset.budgets?.length ? asset.budgets.map(b => <p key={b.metric} className="ma-row">
        <span>{b.metric === 'triangles' ? '三角面' : '材质'}　{b.measured ?? '—'} / {b.maximum}</span>
        <strong data-state={b.status}>{budget[b.status]}</strong></p>) : <small>交付清单未设置三角面或材质上限。</small>}
      {asset.budgets?.some(b => b.status === 'unmeasured') &&
        <small>请核对导入来源并执行模型交付检查，生成本版测量报告。</small>}
      {!!asset.required_clips?.length && <p>要求片段　{asset.required_clips.join('、')}</p>}
      {!!states.length && <p>画布关联　{states.map(a => a.machine + ' / ' + a.state).join('、')}</p>}
      {(!!asset.clips?.length || !!states.length) && <p><button className="text-button" onClick={onMotion}>查看动画事件 ↗</button></p>}
    </div>}
    <div><h4>本版实测关联</h4>
      {!links.length ? <small>暂无对应的模型绘制记录或画面资源采样。</small> : <>
        <small>{asset.kind === 'model' ? '采样时模型仍在场景中，且此前已提交绘制。' : '截图采样时记录到此图片。'}</small>
        <div className="ma-inline">{links.slice(0, 12).map(({ r, s }) =>
          <button className="text-button" key={r.id + s.step} onClick={() => showStep(r, s)}>
            {sources[r.source]} · {r.name} · {s.step ? '第 ' + s.step + ' 步' : '初始画面'} ↗</button>)}</div>
        {links.length > 12 && <small>仅展示前 12 处，共 {links.length} 处。</small>}
      </>}
    </div>
  </section>
}

function MotionView({ data, asset, onSelect, onCanvas, showStep }: {
  data: MindAssetGraph; asset?: Asset; onSelect: (path: string) => void; onCanvas: Props['onCanvas']; showStep: ShowStep
}) {
  const models = data.assets.filter(a => a.clips?.length)
  const selected = asset?.clips?.length ? asset : models[0]
  const events = data.routes.flatMap(r => r.steps.flatMap(s => s.events.map(e => ({ r, s, e }))))
  return <div className="ma-stack">
    <small>文件声明、画布设计和游戏上报的事件分别展示。标记一致仍需通过实拍确认动作表现。</small>
    <div className="ma-grid">
      <section className="ma-stack">
        <h3>GLB 时间轴</h3>
        {selected ? <>
          <select value={selected.path} aria-label="选择动画模型" onChange={e => onSelect(e.target.value)}>
            {models.map(m => <option key={m.path}>{m.path}</option>)}
          </select>
          <Warnings items={selected.warnings}/>
          {selected.clips?.map((clip, i) => <div className="ma-clip" key={i}>
            <div className="ma-row"><strong>{clip.name || '未命名片段 ' + (i + 1)}</strong><span>{clip.duration_ms} ms</span></div>
            <div className="ma-track" aria-hidden>{clip.keyframes_ms.map(t => <i key={t} style={{ left: (t / (clip.duration_ms || 1)) * 100 + '%' }}/>)}
              {clip.markers.map((m, j) => <b key={j} style={{ left: (m.time_ms / (clip.duration_ms || 1)) * 100 + '%' }}/>)}</div>
            {clip.markers.length ? clip.markers.map((m, j) => <p key={j} className="ma-mark">◆ {m.time_ms} ms　{m.event}</p>)
              : <small>未声明事件标记</small>}
            <details><summary>{clip.keyframe_count} 个关键时刻 · {clip.nodes.join('、') || '无目标节点'}</summary>
              <small>{clip.keyframe_count > clip.keyframes_ms.length && '仅首 63 个与末个 · '}{clip.keyframes_ms.join(' / ')} ms</small>
            </details>
          </div>)}
        </> : <small>暂无可解析的动画片段。</small>}
        <h3>画布状态</h3>
        {!data.animations.length && <small>没有启用的画布动画。</small>}
        {data.animations.map((a, index) => <div key={index}>
          <button className="text-button" onClick={() => onCanvas(a.canvas_id)}>{a.machine} / {a.state} ↗</button>
          {a.source_id && <p>{a.source_type === 'model3d' ? '模型' : '精灵图'} · {a.source_id}</p>}
          {a.asset_id ? <p>VRMA {a.asset_id} · 片段索引 {a.clip_index}</p>
            : a.source_type === 'model3d' ? <p>模型片段 · {a.clip || '默认首个'}</p>
              : <p>{a.clip || '精灵动画'} · 起始帧 {a.first_frame} · {a.frames} 帧 · {a.fps} FPS</p>}
          {a.triggers.map((t, i) => <p key={i}><small>{t}</small></p>)}
        </div>)}
      </section>
      <section className="ma-stack"><h3>实测事件 · {events.length}</h3>
        {!events.length && <small>未找到连续编号的运行事件。录制时可用 event_seq 和 events 上报动作。</small>}
        {events.slice(0, 64).map(({ r, s, e }) => <div key={r.id + '-' + s.step + '-' + e.seq}>
          <div className="ma-row"><strong>{e.event}</strong><span data-state={e.marker}>{markers[e.marker ?? 'unlinked']}</span></div>
          {e.target && <p>{e.target} · {e.clip}{e.time_ms != null && ' · ' + e.time_ms + ' ms'}</p>}
          <button className="text-button" onClick={() => showStep(r, s)}>{sources[r.source]} · {r.name} · 第 {s.step} 步 ↗</button>
        </div>)}
        {events.length > 64 && <small>这里只列出前 64 条，可在实机证据中逐步查看其余事件。</small>}
      </section>
    </div>
  </div>
}

function Performance({ route, setFps }: { route: Route; setFps: (n: number) => void }) {
  const p = route.performance, comparison = route.comparison
  return <div className="ma-budget">
    <div className="ma-row">
      <h4>性能诊断 · {p.sampling === 'route' ? '整条路线' : (p.sampling === 'peak' ? '压力步骤' : '压力补测') + (p.source_step ?? '')}</h4>
      <select aria-label="诊断帧率目标" value={p.fps_target ?? 0} onChange={e => setFps(Number(e.target.value))}>
        <option value={0}>不设帧率</option>
        {[30, 60, 90, 120].map(fps => <option key={fps} value={fps}>{fps} FPS</option>)}
      </select>
    </div>
    <div className="ma-stats">
      <div><small>帧间隔数</small><strong>{p.count}</strong></div>
      <div><small>P95 帧间隔</small><strong>{p.p95_ms ?? '—'} ms</strong></div>
      <div><small>最长任务</small><strong>{p.max_task_ms ?? '—'} ms</strong></div>
    </div>
    <p><strong data-state={p.status}>{p.status !== 'unmeasured' ? budget[p.status] : p.fps_target ? '采样不足' : '未设帧率'}</strong>
      {' · '}{p.fps_target ? 'P95 ≤ ' + (1000 / p.fps_target).toFixed(1) + ' ms · ' : ''}最长任务 &lt; 200 ms</p>
    <small>至少 60 个帧间隔。浏览器采样仅供诊断，不能推断目标手机表现。</small>
    {comparison ? <div className="ma-compare">
      {comparison.baseline_url && <ResourceLink href={comparison.baseline_url} target="_blank">原始录制 {short(comparison.baseline_revision!)} ↗</ResourceLink>}
      {comparison.comparable && comparison.p95_delta_ms != null
        ? <p>相对同条件录制，P95 变化 {comparison.p95_delta_ms > 0 ? '+' : ''}{comparison.p95_delta_ms} ms</p>
        : <p>无法对照 · {comparison.reasons.join('、')}</p>}
    </div> : <small>暂无另一份同场景原始录制可对照。</small>}
  </div>
}

function Images({ frames, title }: { frames: Step['frames']; title: string }) {
  const [index, setIndex] = useState(0)
  const frame = frames[index] ?? frames[0]
  if (!frame) return <div className="ma-empty">该步骤没有独立截图</div>
  return <figure>
    <ResourceLink href={frame.url} target="_blank"><ResourceImage src={frame.url} alt={frame.label || title}/></ResourceLink>
    <figcaption className="ma-row">
      {frames.length > 1 ? <select aria-label={title} value={index} onChange={e => setIndex(Number(e.target.value))}>
        {frames.map((f, i) => <option key={i} value={i}>{f.label || title} · {f.elapsed_ms} ms</option>)}</select>
        : <span>{title} · {frame.elapsed_ms} ms</span>}
      <ResourceLink href={frame.url} title={frame.sha256} target="_blank">原图 ↗</ResourceLink>
    </figcaption>
  </figure>
}

function RouteDetails({ route, step, showStep, setFps, choose }: {
  route: Route; step: Step; showStep: ShowStep; setFps: (n: number) => void; choose: (path: string) => void
}) {
  const previous = route.steps[step.step - 1]
  const [recording, setRecording] = useState(false)
  return <>
    <div className="ma-row">
      <small>{route.device === 'desktop' ? '桌面' : '移动'}视口 {route.viewport} · 种子 {route.seed ?? '未固定'}
        {route.baseline_revision != null && ' · 体验锁 v' + route.baseline_revision}
        {route.goal_check && ' · 本轮目标复测'}{route.split_capture && ' · 截图与输入分次采集'}</small>
      <ResourceLink href={route.report_url} target="_blank">原始报告 ↗</ResourceLink>
    </div>
    <Warnings items={route.warnings}/>
    <div className="ma-grid ma-evidence">
      <section className="ma-stack">
        <select aria-label="选择实测步骤" value={step.step} onChange={e => { setRecording(false); showStep(route, route.steps[Number(e.target.value)]) }}>
          {route.steps.map(s => <option key={s.step} value={s.step}>{s.step ? s.step + ' · ' : ''}{action(s)}
            {s.duration_ms ? ' · ' + s.duration_ms + ' ms' : ''}{s.label && s.label !== action(s) ? ' · ' + s.label : ''}</option>)}
        </select>
        {recording && route.recording.length > 0
          ? <Images key="recording" frames={route.recording} title="路线录制帧"/>
          : <Images key={step.step} frames={step.frames} title="步骤截图"/>}
        <div className="ma-row">
          <button className="secondary" disabled={!previous} onClick={() => { setRecording(false); showStep(route, previous) }}>上一步</button>
          {!!route.recording.length && <button className="text-button" onClick={() => setRecording(!recording)}>
            {recording ? '返回步骤截图' : '查看路线录制帧'}</button>}
          <button className="secondary" disabled={step.step + 1 === route.steps.length}
            onClick={() => { setRecording(false); showStep(route, route.steps[step.step + 1]) }}>下一步</button>
        </div>
        {!!previous?.frames.length && <details><summary>对照上一步画面</summary>
          <Images key={previous.step} frames={previous.frames} title="上一步截图"/></details>}
      </section>
      <section className="ma-stack">
        <Performance route={route} setFps={setFps}/>
        <div><h4>状态变化</h4>
          {step.changes.length ? step.changes.map((c, i) => <p key={i}>{c}</p>) : <small>没有可对照的字段变化。</small>}
        </div>
        <div><h4>声音与画面</h4>
          <p>音乐峰值 {step.audio_peak.music ?? '—'}　音效峰值 {step.audio_peak.sfx ?? '—'}</p>
          {[...step.rendered_models, ...step.frame_assets].map(path => <button className="text-button" key={path}
            onClick={() => choose(path)}>{path} ↗</button>)}
          {!step.rendered_models.length && !step.frame_assets.length && <small>未关联到本步的模型或图片。</small>}
        </div>
        <div><h4>上报事件</h4>{step.events.length ? step.events.map(e => <p key={e.seq}>
          #{e.seq} {e.event} {e.clip} {e.time_ms != null && e.time_ms + ' ms'} · <span data-state={e.marker}>{markers[e.marker ?? 'unlinked']}</span>
        </p>) : <small>没有可核对的新事件。</small>}</div>
      </section>
    </div>
    <details><summary>追溯编号</summary>
      <p>试玩 {route.id}</p>{route.baseline_id && <p>体验锁 {route.baseline_id}</p>}
      {route.run_id && <p>制作任务 {route.run_id}</p>}{route.contract_hash && <p>验收契约 {route.contract_hash}</p>}
      <p>工程 {route.revision}</p>
    </details>
  </>
}

export default function MindAssetsDialog({ pid, revision, canvasRevision, disabled, onClose, onRefresh,
  onOpenSource, onCanvas, onPlay }: Props) {
  const [data, setData] = useState<MindAssetGraph>()
  const [tab, setTab] = useState<typeof tabs[number][0]>('assets')
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [path, setPath] = useState('')
  const [query, setQuery] = useState('')
  const [focus, setFocus] = useState<{ id: string; step?: number }>()
  const [fps, setFps] = useState(60)

  useEffect(() => {
    setData(undefined); setError('')
    if (disabled) return
    const request = new AbortController()
    void api.mindAssets(pid, revision, fps || undefined, request.signal).then(graph => {
      if (request.signal.aborted) return
      if (graph.revision !== revision || graph.canvas_revision !== canvasRevision) return setError('工程或画布已改变，请刷新概览。')
      setData(graph)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, revision, canvasRevision, disabled, fps, refresh])

  const filtered = data?.assets.filter(a => [a.path, a.asset_id, ...a.slots ?? []].join(' ').toLowerCase().includes(query.trim().toLowerCase())) ?? []
  const asset = filtered.find(a => a.path === path) ?? filtered[0]
  const route = data?.routes.find(r => r.id === focus?.id) ?? data?.routes[0]
  const step = route && (route.steps.find(s => route.id === focus?.id && s.step === focus.step)
    ?? route.steps.find(s => s.step && s.frames.length) ?? route.steps[1] ?? route.steps[0])
  const choose = (value: string) => { setTab('assets'); setPath(value); setQuery('') }
  const showStep: ShowStep = (r, s) => { setTab('routes'); setFocus({ id: r.id, step: s.step }) }

  return <Modal portal wide className="mind-assets" title={<><Boxes size={18}/>资产与实测</>} onClose={onClose}
    headerActions={<button className="icon-btn" title="重新读取" aria-label="重新读取" disabled={disabled}
      onClick={() => setRefresh(n => n + 1)}><RefreshCw size={16}/></button>}
    footer={<><small title={revision}>工程 {short(revision)}{canvasRevision && ' · 画布 ' + short(canvasRevision)}</small>
      {(disabled || error) ? <button className="secondary" onClick={onRefresh}>刷新概览</button>
        : onPlay && <div className="ma-inline"><button className="secondary" onClick={() => onPlay('machine')}>录制试玩</button>
          <button className="primary" onClick={() => onPlay('regression')}>体验锁与回归</button></div>}</>}>
    {disabled ? <p role="status">项目正在制作或版本已变化，请刷新概览后重新打开。</p>
      : error ? <p role="alert">{error}</p> : !data ? <p role="status">正在核对文件、报告和原始截图…</p>
      : <div className="ma-stack">
        <nav aria-label="资产与实测视图">{tabs.map(([key, label, Icon]) =>
          <button data-view={key} key={key} aria-pressed={tab === key} onClick={() => setTab(key)}><Icon size={15}/>{label}</button>)}</nav>
        <Warnings items={data.warnings}/>
        {tab === 'assets' && (data.assets.length ? <div className="ma-grid">
          <section className="ma-stack">
            <div className="ma-row"><h3>工程资产</h3><small>{filtered.length} / {data.assets.length}</small></div>
            <input type="search" aria-label="搜索工程资产" placeholder="搜索路径、资产 ID 或素材槽" value={query}
              onChange={e => setQuery(e.target.value)}/>
            <div className="ma-list">
              {filtered.map(a => <button key={a.path} aria-pressed={asset === a} onClick={() => setPath(a.path)}>
                <span>{a.path}</span><small>{kinds[a.kind]}{a.warnings?.length || a.budgets?.some(b => b.status === 'over')
                  || (a.origin !== 'current' && a.origin !== 'untracked') ? ' · 需核对' : ''}</small>
              </button>)}
              {!asset && <small>没有匹配项，请修改搜索条件。</small>}
            </div>
          </section>
          {asset && <AssetDetails key={asset.path} asset={asset} data={data} choose={choose} showStep={showStep}
            onOpenSource={source => { onClose(); onOpenSource(source) }} onMotion={() => { setPath(asset.path); setTab('animation') }}/>}
        </div> : <div className="ma-empty"><strong>尚未找到工程资产</strong>导入 GLB 或将图片、音频、视频加入工程后，重新读取即可查看依赖。</div>)}
        {tab === 'animation' && <MotionView data={data} asset={asset} onSelect={value => { setPath(value); setQuery('') }}
          onCanvas={id => { onClose(); onCanvas(id) }} showStep={showStep}/>}
        {tab === 'routes' && <>
          {data.goal && <div className="ma-goal"><strong>体验目标</strong>　{data.goal}
            <p>作者判断　{data.human ? decisions[data.human.decision] + ' · ' + data.human.reason : '待确认'}</p></div>}
          {route && step ? <>
            <select aria-label="选择实测路线" value={route.id} onChange={e => setFocus({ id: e.target.value })}>
              {data.routes.map(r => <option key={r.id} value={r.id}>{sources[r.source]} · {r.name}</option>)}
            </select>
            <RouteDetails key={route.id} route={route} step={step} showStep={showStep} choose={choose} setFps={setFps}/>
          </> : <div className="ma-empty"><strong>暂无可核对的本版实测</strong>
            {onPlay ? '录制一条带断言的试玩路线，或对现有体验锁运行回归。' : '需要可试玩的网页版本和经核对的完整报告。'}</div>}
        </>}
      </div>}
  </Modal>
}
