import { lazy, Suspense, useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type Dispatch, type SetStateAction } from 'react'
import { Box, CircleAlert, FileCode2, FileText, FolderOpen, Image, Music, Package, Paperclip, RefreshCw, Video, WandSparkles, X, type LucideIcon } from 'lucide-react'
import { api, errMsg } from '../../api'
import { uploadRequestId } from '../../creation-recovery'
import type { EffectContext } from '../../effect-requests'
import type { PixelEffectSheet } from '../../pixel-effects'
import type { Asset, AssetKind, AttachmentRef, FileNode } from '../../types'
import type { PlusEntry } from './ComposerPlusMenu'
import './composer-attachments.css'

const EffectAttachmentPicker = lazy(() => import('../effects/EffectAttachmentPicker'))

export type DraftAttachment =
  | { key: string; kind: 'upload'; name: string; file: File; pixelEffect?: PixelEffectSheet; effectUsage?: string }
  | { key: string; kind: 'asset'; name: string; ref: string; assetKind: AssetKind; effect?: true; effectUsage?: string }
  | { key: string; kind: 'file'; name: string; ref: string }

// 与后端 UPLOAD_KINDS / UPLOAD_LIMIT / MAX_ATTACHMENTS 保持一致。
const UPLOAD_KINDS: Record<string, AssetKind> = { png: 'image', jpg: 'image', jpeg: 'image', webp: 'image', gif: 'image', glb: 'model', obj: 'model', fbx: 'model', mp3: 'audio', wav: 'audio', ogg: 'audio', txt: 'file', md: 'file', json: 'file', csv: 'file', docx: 'file' }
const UPLOAD_LIMIT = 20 * 1024 * 1024
export const MAX_ATTACHMENTS = 10
const MAX_FILE_OPTIONS = 300

const suffix = (name: string) => name.lastIndexOf('.') > 0 ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : ''
const KIND_ICON: Record<AssetKind, LucideIcon> = { image: Image, model: Box, video: Video, audio: Music, file: FileText }
const KIND_LABEL: Record<AssetKind, string> = { image: '图片', model: '3D 模型', video: '视频', audio: '音频', file: '资料' }
const CODE = new Set(['js', 'ts', 'mjs', 'gd', 'cs', 'cpp', 'h', 'html', 'css', 'json', 'tscn', 'tres', 'gdshader', 'py'])
const fileIcon = (name: string): LucideIcon => UPLOAD_KINDS[suffix(name)] && UPLOAD_KINDS[suffix(name)] !== 'file' ? KIND_ICON[UPLOAD_KINDS[suffix(name)]] : CODE.has(suffix(name)) ? FileCode2 : FileText
const isEffect = (item: DraftAttachment) => item.kind === 'upload' ? !!item.pixelEffect : item.kind === 'asset' && !!item.effect
const attachmentIcon = (item: DraftAttachment) => isEffect(item) ? WandSparkles : item.kind === 'asset' ? KIND_ICON[item.assetKind] : fileIcon(item.name)

function AttachmentChip({ item, disabled, onRemove }: { item: DraftAttachment; disabled?: boolean; onRemove: () => void }) {
  const file = item.kind === 'upload' && UPLOAD_KINDS[suffix(item.name)] === 'image' ? item.file : null
  const [preview, setPreview] = useState('')
  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  const Icon = attachmentIcon(item)
  const kind = isEffect(item) ? '特效' : item.kind === 'file' ? '文件' : item.kind === 'asset' ? '产物' : ''
  const dot = item.name.lastIndexOf('.')
  const extension = dot > 0 && item.name.length - dot <= 10 ? item.name.slice(dot) : ''
  return <span className="composer-attachment" title={item.name}>
    <span className="attachment-preview" aria-hidden="true">
      {file && preview ? <img src={preview} alt="" draggable={false} onError={() => setPreview('')}/> : <Icon size={16}/>}
    </span>
    {kind && <span className="attachment-kind">{kind}</span>}
    <span className="attachment-name"><span>{extension ? item.name.slice(0, dot) : item.name}</span>{extension}</span>
    <button type="button" disabled={disabled} aria-label={`移除 ${item.name}`} onClick={onRemove}><X size={14}/></button>
  </span>
}

export function assetAttachment(asset: Asset, source?: DraftAttachment): Extract<DraftAttachment, { kind: 'asset' }> {
  return { key: `asset:${asset.id}`, kind: 'asset', name: asset.name, ref: asset.id, assetKind: asset.kind,
    ...(asset.meta.pixel_effect ? { effect: true } : {}),
    ...(source && source.kind !== 'file' && source.effectUsage ? { effectUsage: source.effectUsage } : {}) }
}

const readBase64 = (file: File) => new Promise<string>((resolve, reject) => {
  const reader = new FileReader()
  reader.onload = () => resolve(String(reader.result).split(',', 2)[1] ?? '')
  reader.onerror = () => reject(reader.error ?? new Error('无法读取文件'))
  reader.readAsDataURL(file)
})

/** 先把待上传的本地文件存进项目资产库，再返回运行引用；首页在项目创建后调用。 */
export async function uploadAttachments(pid: string, items: DraftAttachment[], onUploaded?: (key: string, asset: Asset) => void, requestId?: string): Promise<AttachmentRef[]> {
  const refs: AttachmentRef[] = []
  for (const item of items) {
    const extra = item.kind !== 'file' && item.effectUsage ? { effect_usage: item.effectUsage } : {}
    if (item.kind !== 'upload') { refs.push({ kind: item.kind, ref: item.ref, ...extra }); continue }
    const id = requestId && items.length === 1 ? requestId : await uploadRequestId(requestId ?? pid, item.key)
    const data = await readBase64(item.file)
    const asset = item.pixelEffect ? await api.uploadPixelEffect(pid, item.name, data, item.pixelEffect, id) : await api.uploadAsset(pid, item.name, data, id)
    onUploaded?.(item.key, asset)
    refs.push({ kind: 'asset', ref: asset.id, ...extra })
  }
  return refs
}

const flatten = (nodes: FileNode[]): FileNode[] => nodes.flatMap(node => node.type === 'dir' ? flatten(node.children ?? []) : [node])

/** 输入框附件：「+」菜单里的上传附件 / 项目文件 / 我的产物，以及输入框上方的附件标签。 */
export function useAttachments({ project, disabled, imagesOnly = false, effects, items: controlledItems, onItemsChange }: {
  project?: { id: string; name: string }; disabled?: boolean; imagesOnly?: boolean
  effects?: Omit<EffectContext, 'project_id'>
  items?: DraftAttachment[]; onItemsChange?: Dispatch<SetStateAction<DraftAttachment[]>>
}) {
  const picker = useRef<HTMLInputElement>(null)
  const [fileError, setFileError] = useState('')
  const [localItems, setLocalItems] = useState<DraftAttachment[]>([])
  const items = controlledItems ?? localItems
  const setItems = onItemsChange ?? setLocalItems
  const [files, setFiles] = useState<FileNode[] | null>(null)
  const [assets, setAssets] = useState<Asset[] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [effectContext, setEffectContext] = useState<EffectContext | null>(null)
  const loadId = useRef(0)
  const full = items.length >= MAX_ATTACHMENTS

  const refresh = () => {
    if (!project) return
    const id = ++loadId.current
    setLoading(true)
    Promise.all([imagesOnly ? Promise.resolve([]) : api.files(project.id), api.assets(project.id)])
      .then(([tree, list]) => { if (id === loadId.current) { setFiles(flatten(tree)); setAssets(imagesOnly ? list.filter(item => item.kind === 'image') : list); setError('') } })
      .catch(e => { if (id === loadId.current) setError(errMsg(e)) })
      .finally(() => { if (id === loadId.current) setLoading(false) })
  }

  const addFiles = (list: FileList | File[]) => {
    if (disabled) return
    const accepted: DraftAttachment[] = []
    const issues: string[] = []
    const limit = imagesOnly ? 8 * 1024 * 1024 : UPLOAD_LIMIT
    for (const file of Array.from(list)) {
      const ext = suffix(file.name)
      if (imagesOnly && UPLOAD_KINDS[ext] !== 'image') issues.push('请选择 PNG、JPEG、WebP 或 GIF 图片')
      else if (!Object.hasOwn(UPLOAD_KINDS, ext)) issues.push(`暂不支持「${file.name}」，可添加图片、3D 模型、音频、Word（.docx）或文本资料`)
      else if (Array.from(file.name).length > 120) issues.push('文件名超过 120 个字符，请缩短后重试')
      else if (file.size > limit) issues.push(`「${file.name}」超过 ${limit / 1024 / 1024} MB`)
      else if (!file.size) issues.push(`「${file.name}」是空文件`)
      else if (items.length + accepted.length >= MAX_ATTACHMENTS) issues.push(`每次最多附带 ${MAX_ATTACHMENTS} 个附件`)
      else accepted.push({ key: `upload:${crypto.randomUUID()}`, kind: 'upload', name: file.name, file })
    }
    setFileError(issues.length > 1 ? `${issues.length} 个文件未添加，${issues[0]}` : issues[0] ?? '')
    if (accepted.length) setItems(current => [...current, ...accepted].slice(0, MAX_ATTACHMENTS))
  }

  const toggle = (item: DraftAttachment) => setItems(current => current.some(x => x.key === item.key)
    ? current.filter(x => x.key !== item.key)
    : current.length >= MAX_ATTACHMENTS ? current : [...current, item])
  const attached = (key: string) => items.some(item => item.key === key)
  const status = { note: error ? `读取失败：${error}` : loading && !files ? '正在读取…' : undefined, warning: !!error,
    actions: error ? [{ label: '重新读取', icon: RefreshCw, onClick: refresh }] : undefined }

  const entries: PlusEntry[] = [
    { kind: 'action', id: 'upload', label: imagesOnly ? '上传图片' : '上传附件', icon: Paperclip, disabled: disabled || full, description: full ? `最多 ${MAX_ATTACHMENTS} 个附件` : imagesOnly ? 'PNG、JPEG、WebP、GIF' : '参考图、模型、音频、DOCX 或文本资料',
      onClick: () => picker.current?.click() },
    ...(effects && !imagesOnly ? [{ kind: 'action', id: 'effects', label: '关联特效', icon: WandSparkles,
      description: full ? `最多 ${MAX_ATTACHMENTS} 个附件` : '选用特效库预设，或用 AI 筛选和改作', disabled: disabled || full,
      onClick: () => setEffectContext({ ...effects, project_id: project?.id, context: effects.context.trim().slice(0, 8000) }),
    }] satisfies PlusEntry[] : []),
    ...(project && !imagesOnly ? [
      { kind: 'submenu', id: 'files', label: `${project.name} 的文件`, icon: FolderOpen, searchPlaceholder: '搜索工程文件…', ...status,
        groups: [{ options: (files ?? []).slice(0, MAX_FILE_OPTIONS).map(node => {
          const key = `file:${node.path}`
          return { id: key, label: node.name, description: node.path, icon: fileIcon(node.name), checked: attached(key), disabled: full && !attached(key),
            onSelect: () => toggle({ key, kind: 'file', name: node.name, ref: node.path }) }
        }) }],
        ...(files && !files.length && !error ? { note: '工程里还没有文件' } : {}) },
    ] satisfies PlusEntry[] : []),
    ...(project ? [
      { kind: 'submenu', id: 'assets', label: imagesOnly ? '项目图片' : '我的产物', icon: imagesOnly ? Image : Package, searchPlaceholder: imagesOnly ? '搜索项目图片…' : '搜索图片、模型等产物…', ...status,
        groups: [{ options: (assets ?? []).map(asset => {
          const key = `asset:${asset.id}`
          const effect = !imagesOnly && !!asset.meta.pixel_effect
          if (effect) return { id: key, label: asset.name, description: '特效图集', icon: WandSparkles,
            checked: attached(key), disabled: full && !attached(key), onSelect: () => toggle(assetAttachment(asset)) }
          return { id: key, label: asset.name, description: `${KIND_LABEL[asset.kind]} · ${asset.source === 'upload' ? '上传' : '生成'}`, icon: KIND_ICON[asset.kind],
            checked: attached(key), disabled: full && !attached(key), onSelect: () => toggle({ key, kind: 'asset', name: asset.name, ref: asset.id, assetKind: asset.kind }) }
        }) }],
        ...(assets && !assets.length && !error ? { note: imagesOnly ? '项目中暂无图片' : '还没有产物：专家生成的图片、模型和你上传的附件都会出现在这里' } : {}) },
    ] satisfies PlusEntry[] : []),
  ]

  const input = <input ref={picker} type="file" multiple hidden aria-label={imagesOnly ? '添加补充图片' : undefined}
    accept={Object.keys(UPLOAD_KINDS).filter(ext => !imagesOnly || UPLOAD_KINDS[ext] === 'image').map(ext => '.' + ext).join(',')}
    onChange={e => { if (e.target.files) addFiles(e.target.files); e.target.value = '' }}/>

  const chips = <>
    {items.length > 0 && <div className="composer-attachments attachment-list" role="group" aria-label="附件">
      {items.map(item => <AttachmentChip key={item.key} item={item} disabled={disabled} onRemove={() => {
        setItems(current => current.filter(x => x.key !== item.key))
        setFileError('')
      }}/>)}
    </div>}
    {fileError && <div className="attachment-error" role="alert">
      <CircleAlert size={15}/><span>{fileError}</span>
      <button type="button" aria-label="关闭附件提示" onClick={() => setFileError('')}><X size={14}/></button>
    </div>}
  </>

  /** 粘贴截图/文件、把文件拖进输入框都当作上传附件。 */
  const onPaste = (event: ClipboardEvent) => {
    if (disabled || !event.clipboardData.files.length) return
    event.preventDefault()
    addFiles(event.clipboardData.files)
  }
  const dropProps = {
    onDragOver: (event: DragEvent) => { if (!disabled && event.dataTransfer.types.includes('Files')) event.preventDefault() },
    onDrop: (event: DragEvent) => { if (disabled || !event.dataTransfer.files.length) return; event.preventDefault(); addFiles(event.dataTransfer.files) },
  }

  /** 项目页发送前上传：已上传的条目就地换成资产引用，失败重试不会重复上传。 */
  const resolve = (pid: string, onUploaded?: (key: string, asset: Asset) => void) => uploadAttachments(pid, items, (key, asset) => {
    setItems(current => current.map(item => item.key === key ? assetAttachment(asset, item) : item))
    onUploaded?.(key, asset)
  })

  const effectPicker = effectContext && effectContext.project_id === project?.id && <Suspense fallback={null}>
    <EffectAttachmentPicker context={effectContext} onClose={() => setEffectContext(null)} onAttach={(png, sheet, usage) => {
      if (full || disabled) throw Error(`当前无法添加特效，每次最多可附带 ${MAX_ATTACHMENTS} 个附件`)
      if (png.size > UPLOAD_LIMIT) throw Error('图集超过 20 MB，请选择时长较短的特效')
      const name = `${sheet.name.replace(/[\\/]/g, '_')}.png`
      const item: DraftAttachment = { key: `upload:${crypto.randomUUID()}`, kind: 'upload', name,
        file: new File([png], name, { type: 'image/png' }), pixelEffect: sheet, ...(usage ? { effectUsage: usage } : {}) }
      setItems(current => current.length < MAX_ATTACHMENTS ? [...current, item] : current)
      setEffectContext(null)
    }}/>
  </Suspense>

  return { items, entries, input, chips, effectPicker, onPaste, dropProps, refresh, resolve, clear: () => setItems([]) }
}
