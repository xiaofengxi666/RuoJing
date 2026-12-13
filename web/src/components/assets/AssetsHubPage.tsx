import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import {
  Box,
  Download,
  ExternalLink,
  Eye,
  File,
  FolderOpen,
  ImageIcon,
  LayoutGrid,
  List,
  Music,
  Package,
  RefreshCw,
  SearchX,
  Video,
  WandSparkles,
} from 'lucide-react'
import { api, downloadResource, errMsg, fmtTime } from '../../api'
import type { AssetKind, Project, WorkspaceAsset } from '../../types'
import { engineShort, useToast } from '../../ui'
import { ResourceVideo } from '../canvas/CanvasGenerationNodes'
import LibraryTabs from '../shared/LibraryTabs'
import Modal from '../shared/Modal'
import { ResourceAudio, ResourceImage, ResourceLink } from '../shared/Resource'
import StudioPageHeading from '../shared/StudioPageHeading'
import StudioSearch from '../shared/StudioSearch'
import AssetTextPreview from './AssetTextPreview'
import './assets-hub.css'

const ModelViewer = lazy(() => import('../models/ModelViewer'))

type Props = {
  projects: Project[]
  onOpenProjectAssets: (pid: string) => void
  onOpenEffects: () => void
  onCreate: () => void
}

const KIND_ICON = { all: LayoutGrid, image: ImageIcon, model: Box, video: Video, audio: Music, file: File }
const KIND_LABEL = { all: '全部', image: '图片', model: '3D 模型', video: '视频', audio: '音频', file: '文件' }
const KINDS = (['all', 'image', 'model', 'video', 'audio', 'file'] as const).map(id => ({ id, label: KIND_LABEL[id], icon: KIND_ICON[id] }))

function canPreview(asset: WorkspaceAsset) {
  const path = asset.path || asset.name
  if (asset.kind === 'file') return /\.(txt|md|csv|json)$/i.test(path)
  if (asset.kind === 'model') return /\.(glb|gltf|vrm)$/i.test(path)
  return asset.kind === 'image' || asset.kind === 'video' || asset.kind === 'audio'
}

function AssetProject({ asset, onOpen }: { asset: WorkspaceAsset; onOpen: Props['onOpenProjectAssets'] }) {
  const engine = asset.project_engine && engineShort(asset.project_engine)
  return <button type="button" className="hub-project-chip" onClick={() => onOpen(asset.project_id)}
    title={`打开项目「${asset.project_name}」的资产页${engine ? ` · ${engine}` : ''}`}>
    <FolderOpen size={13} />
    <span>{asset.project_name}</span>
    {engine && <em>{engine}</em>}
  </button>
}

function AssetTime({ value }: { value: string }) {
  const time = fmtTime(value)
  return <time dateTime={value} title={time}>{time.replace(/:\d{2}$/, '')}</time>
}

export default function AssetsHubPage({ projects, onOpenProjectAssets, onOpenEffects, onCreate }: Props) {
  const notify = useToast()
  const [assets, setAssets] = useState<WorkspaceAsset[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [kind, setKind] = useState<AssetKind | 'all'>('all')
  const [projectId, setProjectId] = useState<string>('all')
  const [query, setQuery] = useState('')
  const [layout, setLayout] = useState<'grid' | 'list'>('grid')
  const [viewing, setViewing] = useState<WorkspaceAsset | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const items = await api.allAssets()
      setAssets(items)
      setProjectId(current => items.some(item => item.project_id === current) ? current : 'all')
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  const projectOptions = useMemo(() => {
    const map = new Map<string, { id: string; name: string; count: number }>()
    for (const item of assets ?? []) {
      const existing = map.get(item.project_id)
      if (existing) existing.count += 1
      else map.set(item.project_id, { id: item.project_id, name: item.project_name, count: 1 })
    }
    return Array.from(map.values()).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'zh-CN'))
  }, [assets])

  const byProject = useMemo(() => {
    const list = assets ?? []
    return projectId === 'all' ? list : list.filter(item => item.project_id === projectId)
  }, [assets, projectId])

  const counts = useMemo(() => {
    const totals = { all: byProject.length, image: 0, model: 0, video: 0, audio: 0, file: 0 }
    for (const asset of byProject) totals[asset.kind] += 1
    return totals
  }, [byProject])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return byProject.filter(item => {
      if (kind !== 'all' && item.kind !== kind) return false
      if (!q) return true
      return `${item.name} ${item.project_name} ${item.source} ${item.prompt} ${KIND_LABEL[item.kind] ?? item.kind}`.toLowerCase().includes(q)
    })
  }, [byProject, kind, query])

  const downloadAsset = (asset: WorkspaceAsset) => {
    void downloadResource(asset.url, asset.name).catch(e => notify(errMsg(e)))
  }

  const hasFilters = kind !== 'all' || projectId !== 'all' || !!query.trim()
  const resetFilters = () => { setKind('all'); setProjectId('all'); setQuery('') }

  return (
    <section className="studio-library-page library-browser assets-hub-page" aria-label="我的产物与资产" tabIndex={0}>
      <StudioPageHeading
        icon={Package}
        title="我的产物与资产"
        description="跨项目预览、下载和查找素材。"
      >
        <button className="text-button library-refresh" onClick={load} disabled={loading} aria-label="刷新我的产物" title="刷新我的产物">
          <RefreshCw size={14} className={loading ? 'spin' : ''} /> <span>刷新</span>
        </button>
      </StudioPageHeading>

      {!!assets?.length && !error && <>
        <div className="library-toolbar assets-hub-toolbar">
          <LibraryTabs label="产物类型" items={KINDS} counts={counts} value={kind} onChange={setKind} />
          <div className="library-tools">
            <StudioSearch label="搜索产物" placeholder="搜索文件名、项目或提示词" value={query} onChange={setQuery} />
          </div>
        </div>
        <div className="library-results assets-hub-controls">
          <div className="assets-project-filter">
            <FolderOpen size={15} aria-hidden="true" />
            <select
              className="assets-project-select"
              aria-label="按来源项目筛选"
              value={projectId}
              onChange={e => setProjectId(e.target.value)}
            >
              <option value="all">全部项目</option>
              {projectOptions.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}（{p.count}）
                </option>
              ))}
            </select>
          </div>
          {hasFilters && <button className="text-button" onClick={resetFilters}>重置筛选</button>}
          <span role="status">{filtered.length} 项产物</span>
          <div className="assets-view-toggle" role="group" aria-label="切换视图">
            <button
              type="button"
              className={layout === 'grid' ? 'active' : ''}
              aria-pressed={layout === 'grid'}
              title="网格视图"
              aria-label="网格视图"
              onClick={() => setLayout('grid')}
            >
              <LayoutGrid size={15} />
            </button>
            <button
              type="button"
              className={layout === 'list' ? 'active' : ''}
              aria-pressed={layout === 'list'}
              title="列表视图"
              aria-label="列表视图"
              onClick={() => setLayout('list')}
            >
              <List size={15} />
            </button>
          </div>
        </div>
      </>}

      {error ? (
        <div className="error-banner" role="alert">
          <span>{error}</span>
          <button className="text-button" onClick={load}>重试</button>
        </div>
      ) : assets === null ? (
        <p className="muted" role="status">正在汇总各项目产物…</p>
      ) : filtered.length === 0 ? (
        <div className="library-empty assets-hub-empty">
          {assets.length === 0 ? <div className="assets-empty-art" aria-hidden="true">
            <Music size={25} /><ImageIcon size={30} /><Box size={25} />
          </div> : <SearchX size={32} strokeWidth={1.5} aria-hidden="true" />}
          <strong>{assets.length === 0 ? '还没有项目产物' : '没有符合条件的产物'}</strong>
          <p>
            {assets.length === 0
              ? projects.length === 0
                ? '创建项目并生成素材后，图片、3D 模型、音视频和文件会自动汇集到这里。'
                : '在项目的资产面板生成图片、3D 模型、音视频或文件后，就能在这里跨项目查看。'
              : '试试切换产物类型、来源项目或清除搜索词。'}
          </p>
          <div className="assets-hub-empty-actions">
            {assets.length > 0 ? (
              <button className="secondary" onClick={resetFilters}>查看全部产物</button>
            ) : (
              <>
                <button className="primary" onClick={onCreate}>新建项目</button>
                <button className="secondary" onClick={onOpenEffects}><WandSparkles size={14} /> 浏览游戏特效</button>
              </>
            )}
          </div>
        </div>
      ) : layout === 'grid' ? (
        <div className="assets-hub-grid">
          {filtered.map(asset => {
            const Icon = KIND_ICON[asset.kind] ?? File
            const thumb = asset.kind === 'image' ? asset.preview_url || asset.url : asset.preview_url
            const previewable = canPreview(asset)
            const Thumbnail = previewable ? 'button' : 'div'
            return (
              <article className="hub-asset-card" key={`${asset.project_id}:${asset.id}`} data-kind={asset.kind}>
                <Thumbnail
                  type={previewable ? 'button' : undefined}
                  className="hub-asset-preview"
                  onClick={previewable ? () => setViewing(asset) : undefined}
                  aria-label={previewable ? `预览 ${asset.name}` : undefined}
                  title={asset.prompt || asset.name}
                >
                  <span className="hub-asset-icon" aria-hidden="true">
                    <Icon size={36} strokeWidth={1.5} />
                    {asset.name.match(/\.([a-z0-9]{1,6})$/i)?.[1].toUpperCase()}
                  </span>
                  {thumb && <ResourceImage src={thumb} alt="" loading="lazy"
                    onError={event => { event.currentTarget.hidden = true }}
                    onLoad={event => { event.currentTarget.hidden = false }} />}
                  <span className="hub-asset-badge">
                    <Icon size={11} /> {KIND_LABEL[asset.kind] ?? asset.kind}
                  </span>
                  {previewable && <span className="hub-preview-hint"><Eye size={14} /> 预览</span>}
                </Thumbnail>
                <div className="hub-asset-body">
                  <strong title={asset.name}>{asset.name}</strong>
                  <button type="button" className="icon-button" onClick={() => downloadAsset(asset)} aria-label={`下载 ${asset.name}`} title="下载">
                    <Download size={16} />
                  </button>
                  <div className="hub-asset-meta">
                    <AssetProject asset={asset} onOpen={onOpenProjectAssets} />
                    <AssetTime value={asset.created_at} />
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      ) : (
        <div className="assets-hub-list" role="table" aria-label="产物列表">
          <div className="hub-list-head" role="row">
            <span role="columnheader">名称</span>
            <span role="columnheader">类型</span>
            <span role="columnheader">所属项目</span>
            <span role="columnheader">生成时间</span>
            <span role="columnheader">操作</span>
          </div>
          {filtered.map(asset => {
            const Icon = KIND_ICON[asset.kind] ?? File
            const previewable = canPreview(asset)
            const Name = previewable ? 'button' : 'span'
            return (
              <div className="hub-list-row" role="row" key={`${asset.project_id}:${asset.id}`} data-kind={asset.kind}>
                <div role="cell" className="hub-list-title">
                  <Name type={previewable ? 'button' : undefined} className="hub-list-name"
                    onClick={previewable ? () => setViewing(asset) : undefined} title={asset.name}>
                    <Icon size={16} />
                    <span>{asset.name}</span>
                  </Name>
                </div>
                <span role="cell" className="hub-list-kind">{KIND_LABEL[asset.kind] ?? asset.kind}</span>
                <div role="cell" className="hub-list-project"><AssetProject asset={asset} onOpen={onOpenProjectAssets} /></div>
                <span role="cell" className="hub-list-time"><AssetTime value={asset.created_at} /></span>
                <span role="cell" className="hub-list-actions">
                  {previewable && <button type="button" className="text-button" onClick={() => setViewing(asset)} aria-label={`预览 ${asset.name}`} title="预览">
                    <Eye size={15} /><span>预览</span>
                  </button>}
                  <button type="button" className="text-button" onClick={() => downloadAsset(asset)} aria-label={`下载 ${asset.name}`} title="下载">
                    <Download size={15} /><span>下载</span>
                  </button>
                </span>
              </div>
            )
          })}
        </div>
      )}

      {viewing && (
        <Modal
          wide
          className="asset-preview-modal"
          title={
            <>
              {viewing.name} <span className="muted small">{KIND_LABEL[viewing.kind]} · {viewing.project_name}</span>
            </>
          }
          onClose={() => setViewing(null)}
          footer={
            <>
              <button
                className="secondary"
                onClick={() => {
                  const pid = viewing.project_id
                  setViewing(null)
                  onOpenProjectAssets(pid)
                }}
              >
                <FolderOpen size={14} /> 在项目中打开
              </button>
              {viewing.kind === 'file' ? <button type="button" className="secondary" onClick={() => downloadAsset(viewing)}>
                <Download size={14} /> 下载原文件
              </button> : <ResourceLink className="secondary" href={viewing.url} target="_blank" rel="noreferrer">
                <ExternalLink size={14} /> 打开原文件
              </ResourceLink>}
            </>
          }
        >
          {viewing.kind === 'file' ? (
            <AssetTextPreview key={viewing.url} src={viewing.url} />
          ) : viewing.kind === 'audio' ? (
            <ResourceAudio src={viewing.url} name={viewing.name} />
          ) : viewing.kind === 'video' ? (
            <div style={{ height: 420, position: 'relative' }}>
              <ResourceVideo asset={viewing} />
            </div>
          ) : viewing.kind === 'model' ? (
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
    </section>
  )
}
