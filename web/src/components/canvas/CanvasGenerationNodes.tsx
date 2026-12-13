import { memo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Box, Copy, Download, Expand, ImagePlus, Image as ImageIcon, LoaderCircle, Music, Sparkles, Type, Upload, Video } from 'lucide-react'
import { generationBusy, GENERATION_STATUS } from '../../canvas-generation'
import type { Asset, CanvasAudioKind, CanvasGenerationNode } from '../../types'
import Modal from '../shared/Modal'
import { ResourceAudio, ResourceImage, ResourceLink, useResourceUrl } from '../shared/Resource'
import { useMediaNode } from './useCanvasMedia'
import { useMeta } from '../../meta'

const ICONS = { text: Type, image: ImageIcon, video: Video, model3d: Box, audio: Music }
const AUDIO_LABELS = { sfx: '音效', music: '音乐', speech: '配音' }
const PLACEHOLDERS = {
  text: '描述你的想法，让 AI 写一段故事、分镜或生成提示词…',
  image: '描述画面的主体、场景、光线与风格…',
  video: '描述动作、镜头运动和画面氛围…',
  model3d: '描述造型、材质、风格与细节…',
  audio: '描述声音，或填写要朗读的台词',
}

export function ResourceVideo({ asset }: { asset: Asset }) {
  const { url, error, retry } = useResourceUrl(asset.url)
  const [failed, setFailed] = useState(false)
  return <div className="cv-video-player">
    {url && <video key={url} src={url} controls playsInline preload="metadata" aria-label={asset.name} onError={() => setFailed(true)} onLoadedData={() => setFailed(false)} />}
    {!url && !error && <span className="cv-media-loading"><LoaderCircle size={18} className="spin" />加载视频…</span>}
    {(error || failed) && <p role="alert">{error || '视频暂时无法播放，可下载后查看'}{error && <button onClick={retry}>重新加载</button>}</p>}
  </div>
}

export function GenerationPreview({ node, large = false }: { node: CanvasGenerationNode; large?: boolean }) {
  const media = useMediaNode(node.id)
  const [viewing, setViewing] = useState(false)
  const [copyState, setCopyState] = useState('')
  const asset = media?.asset
  const Icon = ICONS[node.type]
  const working = generationBusy(media?.job)
  if (node.type === 'audio') return <div className="cv-audio-preview">
    {asset?.kind === 'audio' ? <ResourceAudio src={asset.url} name={asset.name} /> : <p className="cv-hint">生成或上传音频后可试听</p>}
  </div>
  if (node.type === 'text') return <div className="cv-text-output">
    <div><span>生成结果</span>{node.data.output_text && <button title="复制生成文本" aria-label="复制生成文本" onClick={() => {
      void navigator.clipboard.writeText(node.data.output_text).then(() => setCopyState('已复制')).catch(() => setCopyState('请选中文本复制'))
    }}><Copy size={12} />{copyState || '复制'}</button>}</div>
    <textarea aria-label="生成文本结果" value={node.data.output_text} readOnly placeholder="从一个想法开始，文字会在这里生长。" rows={large ? 10 : 5} />
    {media?.job?.id === node.data.job_id && media.job.status === 'incomplete' && <details open>
      <summary>本次文本未完成，片段不会用于下游生成</summary>
      <textarea aria-label="未完成的文本片段" value={media.job.text} readOnly rows={large ? 10 : 5} />
    </details>}
  </div>
  return <>
    <div className={`cv-media-preview ${node.type}${asset ? ' has-asset' : ''}${large ? ' large' : ''}`}>
      {asset?.kind === 'image' ? <button className="cv-image-preview" title="放大查看图片" onClick={() => setViewing(true)}><ResourceImage src={asset.url} alt={asset.name} draggable={false} /><span><Expand size={14} /></span></button>
        : asset?.kind === 'video' ? <ResourceVideo asset={asset} />
          : node.type === 'model3d' && asset?.preview_url ? <button className="cv-image-preview" title="打开 3D 工作台" onClick={() => media?.openWorkbench(node.id)}><ResourceImage src={asset.preview_url} alt={asset.name} draggable={false} /><span><Box size={14} />查看模型</span></button>
            : <div className="cv-media-placeholder"><div className="cv-media-orbit"><Icon size={32} strokeWidth={1.2} /></div>
              <strong>{working ? '正在把灵感变成作品' : asset ? asset.name : node.type === 'image' ? '把想象变成画面' : node.type === 'video' ? '让画面动起来' : '从平面，走向立体'}</strong>
              <span>{working ? '生成任务在后台进行' : asset ? '在工作台中旋转、检查和下载模型' : node.type === 'image' ? '输入提示词，或上传一张图片' : node.type === 'video' ? '文字生成 · 图片生成' : '图生 3D · 文生 3D'}</span>
            </div>}
      {working && asset && <span className="cv-media-progress"><LoaderCircle size={12} className="spin" />生成新版本中</span>}
    </div>
    {viewing && asset && createPortal(<Modal title={asset.name} wide onClose={() => setViewing(false)}><ResourceImage className="cv-image-lightbox" src={asset.url} alt={asset.name} /></Modal>, document.body)}
  </>
}

export function GenerationSettings({ node }: { node: CanvasGenerationNode }) {
  const media = useMediaNode(node.id)
  const { settings } = useMeta()
  if (!media) return null
  const set = (patch: Partial<CanvasGenerationNode['data']>, key?: string) => media.set(node.id, patch, key)
  const { imageInputs, textInputs, images } = media
  const pixverse = node.type === 'video' && (node.data.provider || settings?.video.default) === 'pixverse'
  return <div className="cv-generation-settings">
    {node.type === 'model3d' && <div className="cv-generation-modes" aria-label="3D 生成方式">
      <button aria-pressed={node.data.mode === 'image'} onClick={() => set({ mode: 'image' })}><ImageIcon size={13} />图生 3D</button>
      <button aria-pressed={node.data.mode === 'text'} onClick={() => set({ mode: 'text' })}><Type size={13} />文生 3D</button>
    </div>}
    <label className="cv-generation-prompt"><span>提示词{textInputs > 0 && <small>已连接 {textInputs} 个文本输入</small>}</span>
      <textarea aria-label={`${node.name}提示词`} maxLength={node.type === 'audio' ? node.data.audio_kind === 'speech' ? 10000 : 800 : 4000} rows={3} value={node.data.prompt} placeholder={PLACEHOLDERS[node.type]} onChange={e => set({ prompt: e.target.value }, 'prompt')} />
    </label>
    <div className="cv-generation-options">
      {node.type === 'audio' ? <>
        <label><span>音频用途</span><select aria-label="音频用途" value={node.data.audio_kind} onChange={e => set({ audio_kind: e.target.value as CanvasAudioKind }, 'audio_kind')}>
          {Object.entries(AUDIO_LABELS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        {node.data.audio_kind !== 'speech' && <label><span>时长（秒）</span><input aria-label="音频时长" type="number" min={0.25} max={45} step="0.25" value={node.data.seconds} onChange={e => { if (e.target.validity.valid && e.target.value) set({ seconds: e.target.valueAsNumber }, 'seconds') }} /></label>}
      </> : node.type === 'text' ? <label><span>文本模型</span><input aria-label="文本生成模型" value={node.data.provider} maxLength={200} placeholder="使用默认模型" onChange={e => set({ provider: e.target.value }, 'provider')} /></label>
        : <label><span>生成服务</span><select aria-label={`${node.name}生成服务`} value={node.data.provider} onChange={e => {
          const provider = e.target.value
          set({ provider, ...(node.type === 'video' ? provider === 'pixverse' ? { reference_asset_id: null } : { reference_url: '' } : {}) })
        }}>
          <option value="">使用默认服务</option>
          {node.type === 'image' ? <><option value="qwen_maas">华为云 · 千问图片</option><option value="dashscope">通义万相</option><option value="openai">OpenAI 兼容</option><option value="comfyui">ComfyUI</option><option value="kling">可灵 AI</option></>
            : node.type === 'video' ? <><option value="vidu">华为云 · Vidu Q3</option><option value="pixverse">华为云 · PixVerse V6</option><option value="openai">Videos API</option><option value="kling">可灵 AI</option></>
              : <><option value="tripo">Tripo</option><option value="meshy">Meshy</option><option value="hunyuan3d_local">混元 3D</option></>}
        </select></label>}
      {node.type === 'image' && <label><span>画面尺寸</span><select aria-label="图片尺寸" value={node.data.size} onChange={e => set({ size: e.target.value })}>
        <option value="1024x1024">1:1 · 1024</option><option value="1536x1024">3:2 · 横图</option><option value="1024x1536">2:3 · 竖图</option><option value="1280x720">16:9 · 横屏</option><option value="720x1280">9:16 · 竖屏</option><option value="512x512">1:1 · 512</option>
      </select></label>}
      {node.type === 'video' && <><label><span>画幅</span><select aria-label="视频画幅" value={node.data.size} onChange={e => set({ size: e.target.value })}><option value="1280x720">16:9 横屏</option><option value="720x1280">9:16 竖屏</option></select></label>
        <label><span>时长</span><select aria-label="视频时长" value={node.data.seconds} onChange={e => set({ seconds: Number(e.target.value) as 4 | 8 | 12 })}><option value={4}>4 秒</option><option value={8}>8 秒</option><option value={12}>12 秒</option></select></label></>}
    </div>
    {node.type === 'audio' && media.audioChoices.length > 0 && <label className="cv-generation-reference"><span>采用音频</span>
      <select aria-label="采用音频" value={node.data.asset_id ?? ''} disabled={media.busy || generationBusy(media.job)} onChange={e => set({ asset_id: e.target.value || null }, 'asset_id')}>
        <option value="">选择项目音频</option>{media.audioChoices.map(a => <option key={a.id} value={a.id}>{a.name} · {a.id.slice(-6)}</option>)}
      </select></label>}
    {node.type === 'video' && pixverse && <label className="cv-generation-reference"><span>首帧图片链接（可选）</span>
      <input type="url" value={node.data.reference_url ?? ''} maxLength={4096} placeholder="https://…" onChange={e => set({ reference_url: e.target.value.trim() }, 'reference_url')}/>
    </label>}
    {(node.type === 'image' || (node.type === 'video' && !pixverse) || (node.type === 'model3d' && node.data.mode === 'image')) && <label className="cv-generation-reference"><span>{node.type === 'video' ? '首帧图片（可选）' : '参考图片'}</span>
      <select aria-label="生成参考图片" value={node.data.reference_asset_id ?? ''} onChange={e => set({ reference_asset_id: e.target.value || null })}>
        <option value="">{imageInputs ? `使用连入的图片（${imageInputs}）` : '选择项目中的图片'}</option>{images.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
      </select></label>}
    {node.type === 'text' && imageInputs > 0 && <p className="cv-generation-hint">已连接 {imageInputs} 张图片，将使用视觉模型理解图片。</p>}
  </div>
}

export function GenerationActions({ node, workbench = false }: { node: CanvasGenerationNode; workbench?: boolean }) {
  const media = useMediaNode(node.id)
  const input = useRef<HTMLInputElement>(null)
  if (!media) return null
  const { job, asset, provenance } = media
  const working = generationBusy(job) || media.busy
  const error = media.error || (job?.id === node.data.job_id ? job.error : '')
  const inputSnapshot = provenance?.input
  const fileType = node.type === 'image' ? 'image/png,image/jpeg,image/webp,image/gif' : node.type === 'video' ? 'video/mp4,video/webm' : node.type === 'audio' ? '.mp3,.wav,.ogg' : '.glb,.vrm'
  return <>
    <div className="cv-generation-actions">
      <button className="cv-generate-button" disabled={working} onClick={() => void media.generate(node.id)}>
        {working ? <LoaderCircle size={14} className="spin" /> : <Sparkles size={14} />}
        {working ? (job && generationBusy(job) ? GENERATION_STATUS[job.status] : media.workflowId ? '等待工作流…' : '正在处理…') : asset || node.data.output_text || job?.status === 'interrupted' ? '重新生成' : '开始生成'}
      </button>
      {job?.resumable && !job.workflow_id && <button disabled={working} onClick={() => void media.resume(node.id)}>接回生成结果</button>}
      {node.type !== 'text' && <><input ref={input} type="file" hidden accept={fileType} onChange={e => { const file = e.target.files?.[0]; if (file) void media.importToNode(node.id, file); e.target.value = '' }} />
        <button className="cv-media-icon-button" aria-label={node.type === 'image' ? '上传图片' : node.type === 'video' ? '上传视频' : node.type === 'audio' ? '上传音频' : '导入 GLB 或 VRM 模型'} title="从本地上传" disabled={working} onClick={() => input.current?.click()}>{node.type === 'image' ? <ImagePlus size={15} /> : <Upload size={15} />}</button></>}
      {asset && <ResourceLink className="cv-media-icon-button" href={asset.url} download={asset.path.split('/').pop()} aria-label="下载生成结果" title="下载原文件"><Download size={15} /></ResourceLink>}
    </div>
    {error && <p className="cv-generation-error" role="alert">{error}</p>}
    {job?.status === 'interrupted' && job.workflow_id && <p className="cv-generation-hint">请在「生成进度」中重试所属工作流，有完整回执的任务会接回原结果。</p>}
    {provenance?.stale && <p className="cv-generation-stale" role="status"><strong>结果待更新</strong>{provenance.reason}</p>}
    {(asset || node.data.output_text) && <details className="cv-generation-provenance">
      <summary>查看生成时输入</summary>
      {inputSnapshot ? <>
        <p>服务选择：{inputSnapshot.provider || '默认服务'}{inputSnapshot.size && ` · ${inputSnapshot.size}`}{inputSnapshot.seconds && ` · ${inputSnapshot.seconds} 秒`}{inputSnapshot.mode && ` · ${inputSnapshot.mode === 'image' ? '图生 3D' : '文生 3D'}`}</p>
        <textarea aria-label="生成时的完整提示词" readOnly rows={4} value={inputSnapshot.prompt} placeholder="仅使用参考图片生成" />
        {inputSnapshot.images.length > 0 && <div className="cv-generation-source-images">{inputSnapshot.images.map(id => {
          const image = media.inputAssets.find(item => item.id === id)
          return <div key={id}>{image && <ResourceImage src={image.url} alt={image.name} loading="lazy" />}<span>{image?.name || '参考图已不在当前资产库'}</span></div>
        })}</div>}
      </> : <p>{asset?.source === 'upload' ? '此结果由本地导入，没有生成输入记录。' : '此历史结果没有生成输入记录，暂时无法判断是否与当前输入一致。'}</p>}
    </details>}
    {node.type === 'model3d' && !workbench && <button className="cv-open-workbench" onClick={() => media.openWorkbench(node.id)}><Box size={15} /><span>打开 3D 工作台</span><Expand size={13} /></button>}
  </>
}

const GenerationNodeContent = memo(function GenerationNodeContent({ node, overview = false }: { node: CanvasGenerationNode; overview?: boolean }) {
  return <div className="cv-generation-content" onPointerDown={e => e.stopPropagation()}>
    <GenerationPreview node={node} />
    {!overview && <><GenerationSettings node={node} /><GenerationActions node={node} /></>}
  </div>
}, (a, b) => a.overview === b.overview && a.node.id === b.node.id && a.node.type === b.node.type && a.node.name === b.node.name && a.node.data === b.node.data)

export default GenerationNodeContent
