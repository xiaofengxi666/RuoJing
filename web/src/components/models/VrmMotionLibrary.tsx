import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Asset, VrmMotionReport } from '../../types'
import type { AvatarMotion } from '../../avatar-motion'
import { useMedia } from '../canvas/useCanvasMedia'
import { ResourceLink } from '../shared/Resource'
import VrmMotionBake from './VrmMotionBake'
import type { BakeWorkflow, MotionBakeJob } from '../../avatar-bakes'
import './vrm-motion.css'

export default function VrmMotionLibrary({ model, value, change, clips, working, workflow, onBake }: {
  model: Asset; value?: AvatarMotion; change: (value?: AvatarMotion) => void; clips: string[]
  working?: { assetId?: string; path?: string }
  workflow?: BakeWorkflow; onBake?: (job: MotionBakeJob) => void
}) {
  const media = useMedia()!, input = useRef<HTMLInputElement>(null), alive = useRef(true), running = useRef(false)
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [chosen, setChosen] = useState(''), [source, setSource] = useState<'vrm' | 'blender'>('vrm')
  const [lookAt, setLookAt] = useState('')
  const exportSource = working ? source : 'vrm'
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const assets = media.assets.filter(asset => asset.kind === 'file' && /\.vrma$/i.test(asset.path))
  const selected = assets.find(asset => asset.id === value?.id), report = selected?.meta.vrma as VrmMotionReport | undefined
  async function act(work: () => Promise<void>) {
    if (running.current) return
    running.current = true
    setBusy(true); setError(''); setNotice('')
    try { await work() } catch (e) { if (alive.current) setError(errMsg(e)) }
    finally { running.current = false; if (alive.current) setBusy(false) }
  }
  const select = (asset?: Asset) => change(asset ? { id: asset.id, url: asset.url, name: asset.name, clipIndex: 0,
    inPlace: value?.inPlace ?? true, heading: value?.heading ?? 0, hipsOffset: value?.hipsOffset ?? 0, plantFeet: value?.plantFeet ?? false } : undefined)
  return <details className="vrm-motion-library"><summary>VRMA 动作库 <span>{assets.length} 个文件</span></summary>
    <p>动作可复用于不同 VRM 角色。选择后在预览的动画菜单中播放，不改动角色文件。</p>
    <div className="vrm-motion-buttons"><button disabled={busy} onClick={() => input.current?.click()}>导入 VRMA 动作</button>
      <button disabled={busy} onClick={() => void act(async () => { media.rememberAssets(await api.assets(media.pid)) })}>刷新动作库</button></div>
    <input ref={input} type="file" hidden accept=".vrma" aria-label="导入 VRMA 动作文件" disabled={busy} onChange={e => {
      const file = e.target.files?.[0]; e.target.value = ''
      if (file) void act(async () => { const asset = await media.upload(file); if (alive.current) { select(asset); setNotice('动作已保存到项目动作库。') } })
    }} />
    <label>动作文件<select aria-label="VRMA 动作文件" value={value?.id ?? ''} disabled={busy} onChange={e => select(assets.find(asset => asset.id === e.target.value))}>
      <option value="">仅使用模型自带动作</option>{assets.map(asset => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
    </select></label>
    {value && <>
      {!!report?.clips.length && <label>动作片段<select aria-label="VRMA 动作片段" value={value.clipIndex ?? 0} onChange={e => change({ ...value, clipIndex: Number(e.target.value) })}>
        {report.clips.map(clip => <option key={clip.index} value={clip.index}>{clip.name}</option>)}</select></label>}
      <label className="vrm-motion-toggle"><input type="checkbox" checked={value.inPlace} onChange={e => change({ ...value, inPlace: e.target.checked })} />原地预览（保留上下运动）</label>
      <div className="vrm-motion-corrections"><label>朝向（度）<input aria-label="动作朝向" type="number" min={-180} max={180} step={1} value={value.heading ?? 0} onChange={e => change({ ...value, heading: Math.max(-180, Math.min(180, Number(e.target.value))) })} /></label>
        <label>hips 高度偏移（米）<input aria-label="动作 hips 高度偏移" type="number" min={-.5} max={.5} step={.01} value={value.hipsOffset ?? 0} onChange={e => change({ ...value, hipsOffset: Math.max(-.5, Math.min(.5, Number(e.target.value))) })} /></label></div>
      <label className="vrm-motion-toggle"><input type="checkbox" checked={value.plantFeet ?? false} onChange={e => change({ ...value, plantFeet: e.target.checked })} />脚底接触校正（两骨 IK）</label>
      <small>脚底校正保留腿部长度；大幅高度变化仍需检查弯腿与穿插。</small>
    </>}
    {selected && <div className="vrm-motion-info">{report?.clips.map(clip => <span key={clip.index}>{clip.name} · {clip.duration.toFixed(2)} s · {clip.tracks} 个通道</span>)}
      <ResourceLink href={selected.url} download={selected.name}>下载 VRMA</ResourceLink>{report?.limitations?.map(text => <small key={text}>{text}</small>)}
      {!!report?.unexported_expressions?.length && <details className="vrm-motion-omitted"><summary>未导出的表情（{report.unexported_expressions.length}）</summary>
        {report.unexported_expressions.map(item => <small key={item.name}>{item.name}：{item.reason}</small>)}</details>}</div>}
    <div className="vrm-motion-export"><h4>保存独立人形动作</h4><label>导出来源<select aria-label="VRMA 导出来源" value={exportSource} disabled={busy} onChange={e => setSource(e.target.value as 'vrm' | 'blender')}>
      <option value="vrm">当前 VRM 模型</option>{working && <option value="blender">对应的 Blender 工程</option>}</select></label>
      <label>动作名称<input list={'vrma-clips-'+model.id} aria-label="VRMA 导出动作名称" maxLength={200} value={chosen} placeholder={clips[0] || '输入 Blender 中的动作名'} disabled={busy} onChange={e => setChosen(e.target.value)} />
        <datalist id={'vrma-clips-'+model.id}>{clips.map(name => <option value={name} key={name} />)}</datalist></label>
      {exportSource === 'blender' && <label>视线控制对象（可选）<input aria-label="VRMA 视线控制对象" value={lookAt} maxLength={200} placeholder="自动读取已保存的视线控制曲线" onChange={e => setLookAt(e.target.value)} /></label>}
      <button disabled={busy || !(chosen.trim() || clips[0])} onClick={() => void act(async () => {
        const result = await api.exportAvatarMotions(media.pid, { source_asset_id: model.id, clip_names: [chosen.trim() || clips[0]], look_at_node: exportSource === 'blender' ? lookAt.trim() : '',
          ...(exportSource === 'blender' && working ? working.assetId ? { working_asset_id: working.assetId } : { working_file: working.path } : {}) })
        media.rememberAssets(result.assets)
        if (alive.current) { select(result.assets[0]); setNotice('已保存独立 VRMA，原模型和工程保持不变。') }
      })}>{busy ? '正在处理…' : '导出到动作库'}</button>
      <small>导出人形旋转、hips 位移、可明确映射的表情和视线；配饰运动保存在工程与 GLB / FBX。</small></div>
    <VrmMotionBake model={model} motion={value} working={working} workflow={workflow} onJob={onBake} clips={clips} />
    {error && <p role="alert" className="vrm-motion-error">{error}</p>}{notice && <p role="status">{notice}</p>}
  </details>
}
