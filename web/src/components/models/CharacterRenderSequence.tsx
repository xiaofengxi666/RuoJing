import { useRef, useState } from 'react'
import { Film, Plus, Trash2 } from 'lucide-react'
import { errMsg } from '../../api'
import type { Asset, CharacterRenderSequence, CharacterVersion } from '../../types'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import { useMedia } from '../canvas/useCanvasMedia'

const renderers = { ue: 'Unreal Engine', unity: 'Unity', blender: 'Blender', other: '其他工具' }
const order = new Intl.Collator('zh-CN', { numeric: true })
const newRow = (name: string) => ({ id: crypto.randomUUID(), name, loop: true, files: [] as File[] })
type Row = ReturnType<typeof newRow>

export default function CharacterRenderSequence({ version, model, editable, busy, submit }: {
  version: CharacterVersion; model?: Asset; editable: boolean; busy: boolean
  submit: (value: CharacterRenderSequence, saved: () => void) => Promise<void>
}) {
  const media = useMedia()!
  const [renderer, setRenderer] = useState<CharacterRenderSequence['renderer']>('ue')
  const [view, setView] = useState<CharacterRenderSequence['view']>('three_quarter')
  const [fps, setFps] = useState(12), [anchor, setAnchor] = useState<[number, number]>([50, 100])
  const [rows, setRows] = useState(() => [newRow('idle')])
  const [uploading, setUploading] = useState(false), [error, setError] = useState('')
  const cached = useRef(new WeakMap<File, string>())
  const records = version.render_sheets ?? []
  const update = (id: string, patch: Partial<Row>) => setRows(current => current.map(row => row.id === id ? { ...row, ...patch } : row))
  async function pack() {
    if (uploading || busy) return
    setError('')
    const files = rows.flatMap(row => row.files)
    if (new Set(rows.map(row => row.name)).size !== rows.length) { setError('动作名不能重复'); return }
    if (files.length > 128 || files.reduce((sum, file) => sum + file.size, 0) > 128 * 1024 ** 2) { setError('每份精灵图最多 128 帧、128 MB'); return }
    setUploading(true)
    try {
      const animations = []
      for (const row of rows) {
        const frames = []
        for (const file of row.files) {
          let id = cached.current.get(file)
          if (!id) { id = (await media.upload(file)).id; cached.current.set(file, id) }
          frames.push(id)
        }
        animations.push({ name: row.name, loop: row.loop, frames })
      }
      await submit({ renderer, view, fps, anchor: [anchor[0] / 100, anchor[1] / 100], animations }, () => setRows([newRow('idle')]))
    } catch (err) { setError(errMsg(err)) } finally { setUploading(false) }
  }
  return <details className="cw-render-return"><summary><Film size={15} />外部渲染与精灵图{records.length ? ` · ${records.length}` : ''}</summary>
    {model && <ResourceLink href={model.url} download="character.glb">下载已确认的动作模型</ResourceLink>}
    {records.map((record, index) => <figure key={record.asset_id} className="cw-render-result">
      <ResourceImage src={record.url} alt={`第 ${index + 1} 份外部精灵图`} />
      <figcaption>{renderers[record.renderer]} · 图集 {index + 1} <ResourceLink href={record.url} download={record.url.split('/').pop()}>PNG</ResourceLink> · <ResourceLink href={record.json_url} download={record.json_url.split('/').pop()}>帧清单 JSON</ResourceLink></figcaption>
      {(media.assets.find(asset => asset.id === record.asset_id)?.meta.issues as { detail: string }[] | undefined)?.[0] && <small>部分帧的内容触及边缘，请检查裁切。</small>}
    </figure>)}
    {editable && records.length < 8 && <form onSubmit={event => { event.preventDefault(); void pack() }}><fieldset disabled={uploading || busy}>
      <div className="cw-form-pair"><label>渲染来源<select value={renderer} onChange={event => setRenderer(event.target.value as typeof renderer)}>{Object.entries(renderers).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label>视角<select value={view} onChange={event => setView(event.target.value as typeof view)}><option value="three_quarter">斜侧</option><option value="front">正面</option><option value="side">侧面</option><option value="turntable">环绕展示</option></select></label></div>
      <div className="cw-render-numbers"><label>帧率 (fps)<input type="number" required min={1} max={60} value={fps} onChange={event => setFps(Number(event.target.value))} /></label>
        {(['锚点 X (%)', '锚点 Y (%)'] as const).map((text, axis) => <label key={text}>{text}<input type="number" required min={0} max={100} step="any" value={anchor[axis]} onChange={event => setAnchor(axis === 0 ? [Number(event.target.value), anchor[1]] : [anchor[0], Number(event.target.value)])} /></label>)}</div>
      {rows.map((row, index) => <div className="cw-render-row" key={row.id}>
        <label>动作名<input required pattern="[a-z][a-z0-9_]{0,39}" maxLength={40} value={row.name} title="小写英文字母开头，可含数字、下划线" onChange={event => update(row.id, { name: event.target.value })} /></label>
        <label className="cw-render-loop"><input type="checkbox" checked={row.loop} onChange={event => update(row.id, { loop: event.target.checked })} />循环</label>
        <button type="button" disabled={rows.length === 1} aria-label={`移除动作 ${index + 1}`} title="移除动作" onClick={() => setRows(current => current.filter(item => item.id !== row.id))}><Trash2 size={14} /></button>
        <label className="cw-render-files">透明 PNG 序列<input type="file" multiple accept="image/png,.png" onChange={event => {
          const files = Array.from(event.target.files ?? []).sort((first, second) => order.compare(first.name, second.name))
          event.target.value = ''
          if (!files.length) return
          if (files.length > 64 || files.some(file => !/\.png$/i.test(file.name) || file.size > 20 * 1024 ** 2)) { setError('每个动作最多 64 张 PNG，单张最多 20 MB'); return }
          setError(''); update(row.id, { files })
        }} /></label>
        {!!row.files.length && <details className="cw-render-order"><summary>{row.files.length} 帧 · {row.files[0].name} → {row.files.at(-1)?.name}</summary><ol>{row.files.map((file, position) => <li key={position}>{file.name}</li>)}</ol></details>}
      </div>)}
      <button type="button" disabled={rows.length >= 9} onClick={() => setRows(current => [...current, newRow(current.length === 1 ? 'walk' : `clip_${current.length + 1}`)])}><Plus size={14} />添加动作</button>
      <button type="submit" className="cw-primary" disabled={rows.some(row => !row.files.length)}><Film size={14} />{uploading ? '正在登记…' : '回传并生成精灵图'}</button>
      {error && <p className="cw-error" role="alert">{error}</p>}
    </fieldset></form>}
  </details>
}
