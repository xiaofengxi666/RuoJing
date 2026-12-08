import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ArrowLeft, Box, Check, Download, Expand, Grid2X2, Image as ImageIcon, Layers3, LoaderCircle, Minimize, PanelLeftClose, PanelLeftOpen, Plus, RotateCw, Scan, Upload } from 'lucide-react'
import type { CanvasNode, ModelWorkbenchSettings } from '../../types'
import { generationBusy } from '../../canvas-generation'
import { GenerationActions, GenerationSettings } from '../canvas/CanvasGenerationNodes'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { useMedia } from '../canvas/useCanvasMedia'
import type { ModelInfo } from './ModelViewer'
import CharacterWorkflow from './CharacterWorkflow'
import VrmMotionLibrary from './VrmMotionLibrary'
import type { AvatarMotion } from '../../avatar-motion'
import { useToast } from '../../ui'

const ModelViewer = lazy(() => import('./ModelViewer'))
const VIEWS: [ModelWorkbenchSettings['view'], string][] = [['perspective', '透视'], ['front', '正面'], ['right', '右侧'], ['back', '背面'], ['top', '顶部']]

export default function ModelWorkbench({ node, close }: { node: Extract<CanvasNode, { type: 'model3d' }>; close: () => void }) {
  const media = useMedia()!
  const modeKey = `ruojing.workbench-mode:${media.pid}:${node.id}`
  const [mode, setMode] = useState(() => sessionStorage.getItem(modeKey) === 'character' ? 'character' : 'quick')
  const [startFromModel, setStartFromModel] = useState(false)
  const [tab, setTab] = useState<'references' | 'candidates'>('references')
  const [info, setInfo] = useState<ModelInfo | null>(null)
  const [motion, setMotion] = useState<AvatarMotion>()
  const [resetView, setResetView] = useState(0)
  const [showReference, setShowReference] = useState(true)
  const [focused, setFocused] = useState(false), [fullscreen, setFullscreen] = useState(false)
  const notify = useToast()
  useEffect(() => {
    const update = () => setFullscreen(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', update)
    return () => document.removeEventListener('fullscreenchange', update)
  }, [])
  const leave = () => { if (document.fullscreenElement) void document.exitFullscreen(); close() }
  const toggleFullscreen = async () => {
    try { if (document.fullscreenElement) await document.exitFullscreen(); else await document.documentElement.requestFullscreen() }
    catch { notify('浏览器未允许全屏，仍可使用全窗口工作台。') }
  }
  const referenceInput = useRef<HTMLInputElement>(null), modelInput = useRef<HTMLInputElement>(null)
  const asset = media.assets.find(a => a.id === node.data.asset_id)
  const images = media.assets.filter(a => a.kind === 'image')
  const candidates = node.data.candidates.map(id => media.assets.find(a => a.id === id)).filter(a => a?.kind === 'model')
  const linkedImages = media.doc.edges.filter(e => e.to === node.id).map(e => media.doc.nodes.find(n => n.id === e.from)).filter(n => n?.type === 'image')
  const referenceId = node.data.reference_asset_id || linkedImages[0]?.data.asset_id
  const reference = images.find(a => a.id === referenceId)
  const settings = node.data.workbench
  const setView = (patch: Partial<ModelWorkbenchSettings>) => media.set(node.id, { workbench: { ...settings, ...patch } }, 'workbench')
  const selectModel = (id: string) => { media.set(node.id, { asset_id: id, candidates: [...new Set([id, ...node.data.candidates])].slice(0, 40) }); setTab('candidates') }
  const busy = generationBusy(media.jobs[node.id]) || media.busy.has(node.id)
  return <Modal className={'model-workbench-modal' + (focused && mode === 'quick' ? ' mw-focused' : '')} wide fullWindow title={<div className="mw-title"><button className="mw-back" onClick={leave}><ArrowLeft size={16} />返回画布</button><span><Box size={20} /></span><div><strong>3D 工作台</strong><small>{node.name}</small></div></div>} onClose={leave} headerActions={<div className="mw-window-actions">{mode === 'quick' && <button aria-label={focused ? '恢复工作台侧栏' : '专注模型预览'} aria-pressed={focused} onClick={() => setFocused(value => !value)}>{focused ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}<span>{focused ? '恢复侧栏' : '专注预览'}</span></button>}<button aria-label={fullscreen ? '退出浏览器全屏' : '浏览器全屏'} onClick={() => void toggleFullscreen()}>{fullscreen ? <Minimize size={17} /> : <Expand size={17} />}<span>{fullscreen ? '退出全屏' : '全屏'}</span></button></div>}>
    <div className="mw-mode-tabs" role="tablist" aria-label="3D 制作方式">{[['quick', '快速生成'], ['character', '角色工作流']].map(([key, label]) => <button role="tab" key={key} aria-selected={mode === key} onClick={() => { setMode(key); sessionStorage.setItem(modeKey, key) }}>{label}</button>)}<span>按阶段制作 · 人工确认 · 版本保留</span></div>
    {mode === 'character' ? <CharacterWorkflow node={node} close={leave} startFromModel={startFromModel} /> : <>
    <div className="mw-steps"><span className={reference || node.data.mode === 'text' ? 'done' : 'active'}><i>{reference || node.data.mode === 'text' ? <Check size={12} /> : '1'}</i>参考与构思</span><b /><span className={asset ? 'done' : busy ? 'active' : ''}><i>{asset ? <Check size={12} /> : '2'}</i>生成模型</span><b /><span className={asset ? 'active' : ''}><i>3</i>检查与导出</span><small>与画布实时同步</small></div>
    <div className="mw-layout">
      <aside className="mw-library">
        <div className="mw-tabs" role="tablist" aria-label="工作台素材"><button role="tab" aria-selected={tab === 'references'} onClick={() => setTab('references')}><ImageIcon size={14} />参考图</button><button role="tab" aria-selected={tab === 'candidates'} onClick={() => setTab('candidates')}><Layers3 size={14} />模型候选</button></div>
        <input type="file" hidden ref={referenceInput} accept="image/png,image/jpeg,image/webp,image/gif" onChange={e => { const file = e.target.files?.[0]; if (file) void media.importToNode(node.id, file, true); e.target.value = '' }} />
        <input type="file" hidden ref={modelInput} accept=".glb,.vrm" onChange={e => { const file = e.target.files?.[0]; if (file) void media.importToNode(node.id, file); e.target.value = '' }} />
        {tab === 'references' ? <>
          <div className="mw-library-heading"><span>项目图片 <em>{images.length}</em></span><button aria-label="上传工作台参考图" title="上传参考图" disabled={busy} onClick={() => referenceInput.current?.click()}><Plus size={17} /></button></div>
          {reference ? <div className="mw-reference-selected"><ResourceImage src={reference.url} alt={reference.name} /><div><Check size={12} />当前参考图</div></div> : <button className="mw-upload-area" disabled={busy} onClick={() => referenceInput.current?.click()}><Upload size={24} /><strong>放入你的参考图</strong><span>全身、正面、清晰的轮廓<br />PNG / JPG / WebP · 20 MB 内</span></button>}
          <div className="mw-reference-grid">{images.map(image => <button key={image.id} aria-label={`使用参考图 ${image.name}`} aria-pressed={referenceId === image.id} title={image.name} onClick={() => media.set(node.id, { reference_asset_id: image.id, mode: 'image' })}><ResourceImage src={image.url} alt={image.name} loading="lazy" />{referenceId === image.id && <Check size={12} />}</button>)}</div>
          <p className="mw-tip">也可以把画布中的图片节点连接到 3D 节点，直接作为参考。</p>
        </> : <>
          <div className="mw-library-heading"><span>生成与导入 <em>{candidates.length}</em></span><button aria-label="导入工作台模型" title="导入 GLB / VRM" disabled={busy} onClick={() => modelInput.current?.click()}><Plus size={17} /></button></div>
          {!candidates.length && <div className="mw-empty-library"><Box size={28} /><p>生成的模型将保留在这里<br />可随时切换、对比和下载</p></div>}
          <div className="mw-candidates">{candidates.map((candidate, index) => candidate && <button key={candidate.id} className={asset?.id === candidate.id ? 'selected' : ''} onClick={() => selectModel(candidate.id)}>{candidate.preview_url ? <ResourceImage src={candidate.preview_url} alt={candidate.name} /> : <span><Box size={30} strokeWidth={1} /></span>}<div><strong>{candidate.name}</strong><small>候选 {index + 1} · {candidate.source === 'upload' ? '本地导入' : candidate.source}</small></div>{asset?.id === candidate.id && <Check size={14} />}</button>)}</div>
          <label className="mw-existing"><span>从项目资产选择</span><select aria-label="选择已有 3D 模型" value="" onChange={e => { if (e.target.value) selectModel(e.target.value) }}><option value="">选择一个模型…</option>{media.assets.filter(a => a.kind === 'model' && /\.(glb|vrm)$/i.test(a.path)).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          <button className="mw-import-model" disabled={busy} onClick={() => modelInput.current?.click()}><Upload size={14} />导入 GLB / VRM 模型</button>
        </>}
      </aside>
      <main className="mw-stage">
        <div className="mw-viewport-toolbar"><div className="mw-view-buttons" aria-label="模型视角">{VIEWS.map(([view, label]) => <button key={view} aria-pressed={settings.view === view} onClick={() => { setView({ view, auto_rotate: false }); setResetView(v => v + 1) }}>{label}</button>)}</div><button aria-label="居中模型" title="适配模型" onClick={() => setResetView(v => v + 1)}><Scan size={16} /></button></div>
        {asset ? <Suspense fallback={<div className="mw-stage-empty"><LoaderCircle className="spin" size={24} /><p>正在打开 3D 视图…</p></div>}><ModelViewer key={asset.id} url={asset.url} settings={settings} resetView={resetView} onInfo={setInfo} interactive motion={motion} cameraKey={`ruojing.model-camera:${media.pid}:${node.id}:${asset.id}`}
          onMotionClip={index => setMotion(value => value && value.clipIndex !== index ? { ...value, clipIndex: index } : value)} /></Suspense>
          : <div className="mw-stage-empty"><div className="mw-empty-cube"><Box size={78} strokeWidth={.7} /></div><span>YOUR NEXT DIMENSION</span><h2>让灵感拥有体积</h2><p>选择一张参考图，或描述你想创造的模型。<br />生成后，在这里自由旋转、检查每一个细节。</p><button onClick={() => { setTab('candidates'); modelInput.current?.click() }}><Upload size={14} />已有模型？导入 GLB / VRM</button></div>}
        {reference && showReference && <div className="mw-reference-overlay"><ResourceImage src={reference.url} alt="建模参考图" /><span>参考图</span></div>}
        <div className="mw-stage-tools"><button aria-pressed={settings.grid} onClick={() => setView({ grid: !settings.grid })}><Grid2X2 size={15} />网格</button><button aria-pressed={settings.wireframe} onClick={() => setView({ wireframe: !settings.wireframe })}><Box size={15} />线框</button><button aria-pressed={settings.auto_rotate} onClick={() => setView({ auto_rotate: !settings.auto_rotate })}><RotateCw size={15} />自动旋转</button>{reference && <button aria-pressed={showReference} onClick={() => setShowReference(v => !v)}><ImageIcon size={15} />参考图</button>}</div>
      </main>
      <aside className="mw-properties">
        {asset && /\.vrm$/i.test(asset.path) && <VrmMotionLibrary key={asset.id} model={asset} value={motion} change={setMotion} clips={info?.sourceAnimations ?? []} />}
        <section><div className="mw-section-heading"><SparkleMark /><h3>生成设置</h3></div><GenerationSettings node={node} /><GenerationActions node={node} workbench /><p className="mw-tip">使用设置中配置的生成服务。每次生成都会保留为新的候选模型。</p></section>
        <section><h3>查看设置</h3><label className="mw-exposure"><span>环境亮度 <b>{settings.exposure.toFixed(1)}</b></span><input type="range" aria-label="环境亮度" min={0.2} max={2} step={0.1} value={settings.exposure} onChange={e => setView({ exposure: Number(e.target.value) })} /></label><p className="mw-tip">视角、线框与亮度用于预览，下载保留模型原始数据。</p></section>
        <section className="mw-model-info"><h3>模型信息</h3>{info ? <dl><div><dt>三角面</dt><dd>{info.triangles.toLocaleString()}</dd></div><div><dt>网格</dt><dd>{info.meshes}</dd></div><div><dt>动画</dt><dd>{info.animations.length} 个</dd></div><div><dt>尺寸</dt><dd>{info.dimensions}</dd></div></dl> : <p className="mw-tip">加载模型后显示尺寸与网格信息</p>}</section>
        <div className="mw-export">{asset ? <ResourceLink href={asset.url} download={asset.path.split('/').pop()} className="mw-export-button"><Download size={16} />下载模型</ResourceLink> : <button className="mw-export-button" disabled><Download size={16} />生成后下载模型</button>}{asset?.kind === 'model' && /\.glb$/i.test(asset.path) && <button disabled={busy} onClick={() => { setStartFromModel(true); setMode('character'); sessionStorage.setItem(modeKey, 'character') }}><Layers3 size={15} />整理角色部件</button>}<button onClick={leave}>返回画布</button></div>
      </aside>
    </div>
    <div className="mw-statusbar"><span><i className={busy ? 'busy' : ''} />{busy ? '模型生成中，返回画布后任务会继续' : asset ? asset.name : '准备好创造你的第一个模型'}</span><small>左键旋转 · 右键平移 · 滚轮缩放</small></div>
    </>}
  </Modal>
}

function SparkleMark() { return <span className="mw-sparkle">✦</span> }
