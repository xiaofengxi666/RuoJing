import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { Blocks, Box, ExternalLink, File, ImageIcon, LoaderCircle, Music, RefreshCw, Sparkles, Video } from 'lucide-react'
import { ResourceVideo } from '../canvas/CanvasGenerationNodes'
import { api, downloadResource, errMsg, fmtTime } from '../../api'
import { ResourceImage, ResourceLink, useResourceUrl } from '../shared/Resource'
import { useEvents, type Subscribe } from '../../events'
import { useMeta } from '../../meta'
import type { Asset, AssetKind, Project, SpeechProvider } from '../../types'
import Modal from '../shared/Modal'
import ProjectAssetLibrary from './ProjectAssetLibrary'

// three.js is heavy; load the viewer on demand.
const ModelViewer = lazy(() => import('../models/ModelViewer'))

type Props = { project: Project; subscribe: Subscribe; onOpenComponents: () => void }

const KINDS: { id: AssetKind | 'all'; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'image', label: '图片' },
  { id: 'model', label: '模型' },
  { id: 'video', label: '视频' },
  { id: 'audio', label: '音频' },
  { id: 'file', label: '其他' },
]

const PURPOSES = [
  { id: 'concept', label: '概念原画' },
  { id: 'sprite', label: '精灵 / 角色' },
  { id: 'texture', label: '贴图' },
  { id: 'ui', label: 'UI 元素' },
  { id: 'background', label: '背景' },
]

const SIZES = ['', '1024x1024', '1280x720', '720x1280', '1536x1024', '1024x1536', '512x512']

type ModelMode = 'parametric' | 'text' | 'image'
const MODEL_MODES: { id: ModelMode; label: string }[] = [
  { id: 'image', label: '图生 3D' },
  { id: 'text', label: '文生 3D' },
  { id: 'parametric', label: '低模参数化（Blender）' },
]

const KIND_ICON = { image: ImageIcon, model: Box, video: Video, audio: Music, file: File }
const KIND_LABEL: Record<string, string> = { image: '图片', model: '模型', video: '视频', audio: '音频', file: '文件' }

export default function AssetsPanel({ project, subscribe, onOpenComponents }: Props) {
  const [assets, setAssets] = useState<Asset[]>([])
  const [filter, setFilter] = useState<AssetKind | 'all'>('all')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [viewing, setViewing] = useState<Asset | null>(null)
  const [gen, setGen] = useState<'image' | 'model' | 'speech' | 'audio'>('image')
  const [library, setLibrary] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setAssets(await api.assets(project.id))
      setError(null)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLoading(false)
    }
  }, [project.id])

  useEffect(() => {
    load()
  }, [load])

  const addAsset = (a: Asset) => setAssets((as) => [a, ...as.filter((x) => x.id !== a.id)])

  useEvents(subscribe, (ev) => {
    if (ev.type === 'connection.restored') load()
    if (ev.type === 'asset.created' && ev.data.asset) addAsset(ev.data.asset as Asset)
  })

  const sorted = useMemo(
    () => [...assets].sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)),
    [assets],
  )
  const visible = filter === 'all' ? sorted : sorted.filter((a) => a.kind === filter)
  const images = sorted.filter((a) => a.kind === 'image')

  const open = (a: Asset) => {
    if (a.kind === 'image' || a.kind === 'model' || a.kind === 'video' || a.kind === 'audio') setViewing(a)
    else void downloadResource(a.url, a.name).catch(e => setError(errMsg(e)))
  }

  return (
    <div className="assets-layout">
      <div className="assets-main">
        <div className="panel-toolbar">
          <div className="segmented">
            {KINDS.map((k) => (
              <button key={k.id} className={filter === k.id ? 'active' : ''} aria-pressed={filter === k.id} onClick={() => setFilter(k.id)}>
                {k.label}
                <span className="count">{k.id === 'all' ? assets.length : assets.filter((a) => a.kind === k.id).length}</span>
              </button>
            ))}
          </div>
          <span className="grow" />
          <button className="text-button" onClick={() => setLibrary(true)}>跨项目素材</button>
          <button className="text-button" onClick={onOpenComponents}><Blocks size={15} /> 游戏组件</button>
          <button className="text-button" onClick={load} disabled={loading}>
            <RefreshCw size={13} className={loading ? 'spin' : ''} /> 刷新
          </button>
        </div>
        {error && <div className="error-banner">{error}</div>}
        {visible.length === 0 ? (
          <div className="viewport">
            <div className="empty-viewport">
              <div className="orbital">
                <ImageIcon size={32} strokeWidth={1.6} />
                <span />
                <span />
              </div>
              <h2>{loading ? '正在读取资产…' : '让每一张图，都有它的位置。'}</h2>
              <p>协作中生成的素材会出现在这里，也可以直接生成图片、3D 模型、语音和游戏音频。</p>
            </div>
          </div>
        ) : (
          <div className="asset-grid">
            {visible.map((a) => {
              const Icon = KIND_ICON[a.kind] ?? File
              const thumb = a.kind === 'image' ? a.preview_url || a.url : a.preview_url
              return (
                <button key={a.id} className="asset-card" onClick={() => open(a)} title={a.prompt || a.name}>
                  <div className="asset-thumb">
                    {thumb ? <ResourceImage src={thumb} alt={a.name} loading="lazy" /> : <Icon size={30} strokeWidth={1.3} />}
                    <span>
                      <Icon size={11} /> {KIND_LABEL[a.kind] ?? a.kind}
                    </span>
                  </div>
                  <strong>{a.name}</strong>
                  <small>
                    {a.source} · {fmtTime(a.created_at)}
                  </small>
                </button>
              )
            })}
          </div>
        )}
      </div>

      <aside className="inspector">
        <div className="inspector-heading">
          <span>
            <Sparkles size={16} />
            生成资产
          </span>
          <span className="panel-indicator">{images.length} 张图片</span>
        </div>
        <div className="inspector-tabs">
          <button className={gen === 'image' ? 'active' : ''} aria-pressed={gen === 'image'} onClick={() => setGen('image')}>
            图片
          </button>
          <button className={gen === 'model' ? 'active' : ''} aria-pressed={gen === 'model'} onClick={() => setGen('model')}>
            3D 模型
          </button>
          <button className={gen === 'speech' ? 'active' : ''} aria-pressed={gen === 'speech'} onClick={() => setGen('speech')}>语音</button>
          <button className={gen === 'audio' ? 'active' : ''} aria-pressed={gen === 'audio'} onClick={() => setGen('audio')}>游戏音频</button>
        </div>
        <div className="inspector-body">
          {gen === 'image' ? (
            <ImageGenForm projectId={project.id} onCreated={addAsset} />
          ) : gen === 'speech' ? (
            <SpeechGenForm projectId={project.id} onCreated={addAsset}/>
          ) : gen === 'audio' ? (
            <GameAudioForm projectId={project.id} onCreated={addAsset}/>
          ) : (
            <ModelGenForm projectId={project.id} images={images} onCreated={addAsset} />
          )}
        </div>
      </aside>

      {library && <ProjectAssetLibrary key={project.id} pid={project.id} onClose={() => setLibrary(false)} onCopied={addAsset}/>}
      {viewing && (
        <Modal
          wide
          title={
            <>
              {viewing.name} <span className="muted small">{KIND_LABEL[viewing.kind]}</span>
            </>
          }
          onClose={() => setViewing(null)}
          footer={
            <ResourceLink className="secondary" href={viewing.url} target="_blank" rel="noreferrer">
              <ExternalLink size={14} /> 打开原文件
            </ResourceLink>
          }
        >
          {viewing.kind === 'audio' ? <AudioPlayer asset={viewing}/> : viewing.kind === 'video' ? <div style={{ height: 420, position: 'relative' }}><ResourceVideo asset={viewing} /></div> : viewing.kind === 'model' ? (
            <Suspense fallback={<div className="model-viewer" />}>
              <ModelViewer url={viewing.url} />
            </Suspense>
          ) : (
            <div className="image-viewer">
              <ResourceImage src={viewing.url} alt={viewing.name} />
            </div>
          )}
          {viewing.prompt && <div className="note asset-prompt">{viewing.prompt}</div>}
        </Modal>
      )}
    </div>
  )
}

function GameAudioForm({ projectId, onCreated }: { projectId: string; onCreated: (asset: Asset) => void }) {
  const [kind, setKind] = useState<'music' | 'sfx'>('music')
  const [prompt, setPrompt] = useState('')
  const [seconds, setSeconds] = useState('12')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const duration = Number(seconds)
  const min = kind === 'music' ? 3 : .5
  const max = kind === 'music' ? 45 : 30
  const submit = async () => {
    setBusy(true)
    setError('')
    try { onCreated(await api.generateGameAudio(projectId, kind, prompt.trim(), duration)) }
    catch (error) { setError(errMsg(error)) }
    finally { setBusy(false) }
  }
  return <div className="form-stack">
    <label>音频类型<select value={kind} disabled={busy} onChange={event => {
      const next = event.target.value as 'music' | 'sfx'
      setKind(next)
      setSeconds(next === 'music' ? '12' : '1.5')
    }}><option value="music">背景音乐</option><option value="sfx">玩法音效</option></select></label>
    <label>声音描述<textarea rows={4} maxLength={800} disabled={busy} value={prompt}
      onChange={event => setPrompt(event.target.value)}/></label>
    <label>时长（秒）<input type="number" min={min} max={max} step="any" value={seconds} disabled={busy}
      onChange={event => setSeconds(event.target.value)}/></label>
    {error && <p className="job-error" role="alert">{error}</p>}
    <button className="primary full" disabled={busy || prompt.trim().length < 3 || !(duration >= min && duration <= max)}
      onClick={() => void submit()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <Music size={15}/>} {busy ? '正在生成…' : '生成并入库'}
    </button>
  </div>
}

function AudioPlayer({ asset }: { asset: Asset }) {
  const { url, error, retry } = useResourceUrl(asset.url)
  if (error) return <p role="alert">{error} <button onClick={retry}>重试</button></p>
  return url ? <audio src={url} controls aria-label={asset.name}/> : <p>正在读取音频…</p>
}

function SpeechGenForm({ projectId, onCreated }: { projectId: string; onCreated: (asset: Asset) => void }) {
  const { providers } = useMeta()
  const [text, setText] = useState('')
  const [provider, setProvider] = useState<SpeechProvider | ''>('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submit = async () => {
    setBusy(true); setError('')
    try { onCreated(await api.generateSpeech(projectId, text.trim(), provider || undefined)) }
    catch (reason) { setError(errMsg(reason)) }
    finally { setBusy(false) }
  }
  return <div className="form-stack">
    <label>台词或旁白<textarea rows={4} maxLength={10000} value={text} onChange={event => setText(event.target.value)}/></label>
    <label>语音服务商<select value={provider} onChange={event => setProvider(event.target.value as SpeechProvider | '')}>
      <option value="">使用设置中的默认服务</option>
      {providers.tts.map(item => <option key={item.id} value={item.id}>{item.name}{item.configured ? '' : '（未配置）'}</option>)}
    </select></label>
    {error && <p className="job-error" role="alert">{error}</p>}
    <button className="primary full" disabled={busy || !text.trim()} onClick={() => void submit()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <Music size={15}/>} {busy ? '生成中…' : '生成语音'}
    </button>
  </div>
}

function ImageGenForm({ projectId, onCreated }: { projectId: string; onCreated: (a: Asset) => void }) {
  const { providers } = useMeta()
  const [prompt, setPrompt] = useState('')
  const [purpose, setPurpose] = useState('concept')
  const [size, setSize] = useState('')
  const [provider, setProvider] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      onCreated(
        await api.generateImage(projectId, {
          prompt: prompt.trim(),
          purpose,
          size: size || undefined,
          provider: provider || undefined,
        }),
      )
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="form-stack">
      <label>
        画面描述
        <textarea rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="例如：像素风橘猫主角，侧面站立，透明背景" />
      </label>
      <div className="form-columns">
          <label>
            用途
            <select value={purpose} onChange={(e) => setPurpose(e.target.value)}>
              {PURPOSES.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            尺寸
            <select value={size} onChange={(e) => setSize(e.target.value)}>
              {SIZES.map((s) => (
                <option key={s} value={s}>
                  {s || '默认'}
                </option>
              ))}
            </select>
          </label>
      </div>
      <label>
          服务商
          <select value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="">默认</option>
            {providers.image.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.configured ? '' : '（未配置）'}
              </option>
            ))}
          </select>
        </label>
      {error && <p className="job-error">{error}</p>}
      <button className="primary full" disabled={busy || !prompt.trim()} onClick={submit}>
        {busy ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />} {busy ? '生成中…' : '生成图片'}
      </button>
    </div>
  )
}

function ModelGenForm({
  projectId,
  images,
  onCreated,
}: {
  projectId: string
  images: Asset[]
  onCreated: (a: Asset) => void
}) {
  const { providers } = useMeta()
  // Reference-conditioned generation is the safe default for character assets.
  // Parametric Blender output is intentionally opt-in because it only produces primitives.
  const [mode, setMode] = useState<ModelMode>(() => images.length > 0 ? 'image' : 'text')
  const [prompt, setPrompt] = useState('')
  const [imageId, setImageId] = useState('')
  const [provider, setProvider] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const modeProviders = providers.model3d.filter((p) => !p.modes || p.modes.includes(mode))
  useEffect(() => {
    if (provider && !modeProviders.some((p) => p.id === provider)) setProvider('')
  }, [mode, provider, modeProviders])

  useEffect(() => {
    if (images.length > 0 && mode === 'text' && !prompt.trim() && !imageId) setMode('image')
  }, [images.length, mode, prompt, imageId])

  const canSubmit = !busy && (mode === 'image' ? !!imageId : !!prompt.trim())

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      onCreated(
        await api.generateModel(projectId, {
          mode,
          prompt: prompt.trim(),
          image_asset_id: mode === 'image' ? imageId : undefined,
          provider: provider || undefined,
        }),
      )
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  const selectedImage = images.find((i) => i.id === imageId)

  return (
    <div className="form-stack">
        <div className="segmented full">
          {MODEL_MODES.map((m) => (
            <button key={m.id} className={mode === m.id ? 'active' : ''} onClick={() => setMode(m.id)}>
              {m.label}
            </button>
          ))}
        </div>
        <label>
          {mode === 'image' ? '补充说明' : '模型描述'}
        <textarea
          rows={4}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder={
            mode === 'parametric'
              ? '描述要建模的物体，例如：低多边形风格的木质宝箱'
              : mode === 'text'
                ? '模型描述…'
                : '补充说明（可选）'
          }
        />
        </label>
        {mode === 'image' && (
          <label>
            参考图片
            <select value={imageId} onChange={(e) => setImageId(e.target.value)}>
              <option value="">选择图片资产…</option>
              {images.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
            {selectedImage && <ResourceImage className="ref-thumb" src={selectedImage.preview_url || selectedImage.url} alt="" />}
            {images.length === 0 && <small className="field-hint">资产库中还没有图片，可先生成一张。</small>}
          </label>
        )}
        {mode !== 'parametric' && (
          <label>
            服务商
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="">默认</option>
              {modeProviders.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.configured ? '' : '（未配置）'}
                </option>
              ))}
            </select>
          </label>
        )}
        {mode === 'parametric' && (
          <div className="note">
            <Box size={14} />
            <span>仅适合硬表面或低多边形道具。角色、头发和服装请使用图生 3D；此模式会调用 Blender，不能还原参考图细节。</span>
          </div>
        )}
        {error && <p className="job-error">{error}</p>}
        <button className="primary full" disabled={!canSubmit} onClick={submit}>
          {busy ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />} {busy ? '建模中…' : '生成模型'}
        </button>
    </div>
  )
}
