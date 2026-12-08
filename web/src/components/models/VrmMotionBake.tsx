import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Asset } from '../../types'
import type { AvatarMotion } from '../../avatar-motion'
import { motionBakeRunning, type BakeMotion, type BakeWorkflow, type MotionBakeJob } from '../../avatar-bakes'
import { ResourceLink } from '../shared/Resource'
import { useMedia } from '../canvas/useCanvasMedia'

export default function VrmMotionBake({ model, motion, working, workflow, onJob, clips }: {
  model: Asset; motion?: AvatarMotion; working?: { assetId?: string; path?: string }; workflow?: BakeWorkflow
  onJob?: (job: MotionBakeJob) => void
  clips: string[]
}) {
  const media = useMedia()!, alive = useRef(true), submitting = useRef(false)
  const current = useRef({ media, onJob }); current.current = { media, onJob }
  const [jobs, setJobs] = useState<MotionBakeJob[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [action, setAction] = useState(''), [fps, setFps] = useState<24 | 30 | 60>(30)
  const [physics, setPhysics] = useState(true), [fbx, setFbx] = useState(false)
  const [source, setSource] = useState<'working' | 'vrm'>(working || workflow ? 'working' : 'vrm')
  const pending = useRef(new Set<string>()), retry = useRef<{ signature: string; id: string } | null>(null)
  const activeJob = jobs.find(motionBakeRunning)
  const baseName = 'VRMA_' + (motion?.name.replace(/\.vrma$/i, '').slice(0, 60) ?? 'motion')
  let suggestedName = baseName
  for (let number = 2; clips.includes(suggestedName); number++) suggestedName = baseName + '_' + number
  const receive = (incoming: MotionBakeJob[]) => {
    if (!alive.current) return
    setJobs(previous => [...incoming, ...previous.filter(job => motionBakeRunning(job) && !incoming.some(item => item.id === job.id))])
    for (const job of incoming) {
      current.current.media.rememberAssets(job.assets)
      if (pending.current.has(job.id) && !motionBakeRunning(job)) {
        pending.current.delete(job.id); current.current.onJob?.(job)
      }
    }
  }
  const receiveRef = useRef(receive); receiveRef.current = receive
  useEffect(() => {
    alive.current = true
    let disposed = false, timer: ReturnType<typeof setTimeout>
    const refresh = async () => {
      try {
        const value = await api.avatarMotionBakes(media.pid, model.id)
        if (!disposed) receiveRef.current(value.jobs)
      } catch (e) { if (!disposed) setError('保存任务读取失败：' + errMsg(e)) }
      finally { if (!disposed) timer = setTimeout(refresh, 2000) }
    }
    void refresh()
    return () => { disposed = true; alive.current = false; clearTimeout(timer) }
  }, [media.pid, model.id])

  async function save() {
    if (!motion || submitting.current || activeJob) return
    submitting.current = true; setBusy(true); setError('')
    const actualSource = working || workflow ? source : 'vrm'
    const settings: Omit<BakeMotion, 'request_id'> = {
      source_asset_id: model.id, motion_asset_id: motion.id, clip_index: motion.clipIndex ?? 0,
      action_name: action.trim() || suggestedName,
      fps, adjustment: { inPlace: motion.inPlace, heading: motion.heading ?? 0, hipsOffset: motion.hipsOffset ?? 0, plantFeet: motion.plantFeet ?? false },
      bake_physics: physics, export_fbx: fbx, source_mode: actualSource,
      ...(workflow ? { workflow } : actualSource === 'working' && working ? working.assetId ? { working_asset_id: working.assetId } : { working_file: working.path } : {}),
    }
    const signature = JSON.stringify({ ...settings, workflow: workflow ? { ...workflow, expected_revision: 0 } : undefined })
    const id = retry.current?.signature === signature ? retry.current.id : crypto.randomUUID()
    retry.current = { id, signature }
    try {
      const job = await api.bakeAvatarMotion(media.pid, { request_id: id, ...settings })
      if (!alive.current) return
      retry.current = null
      if (motionBakeRunning(job)) pending.current.add(job.id)
      setJobs(previous => [job, ...previous.filter(item => item.id !== job.id)])
      current.current.onJob?.(job)
    } catch (e) {
      if ((e as { status?: number }).status && (e as { status: number }).status < 500) retry.current = null
      if (alive.current) setError(errMsg(e))
    } finally { submitting.current = false; if (alive.current) setBusy(false) }
  }
  return <section className="vrm-motion-bake"><h4>保存动作到 Blender</h4>
    <p>{workflow ? '保存为新的角色版本，检查后仍需人工确认。' : '保存独立模型和工程，完成后可下载检查。'}原文件保留。</p>
    {motion && <>
      <label>新动作名称<input aria-label="烘焙动作名称" value={action} maxLength={100} placeholder={suggestedName} onChange={e => setAction(e.target.value)} /></label>
      {(working || workflow) && <label>工程来源<select aria-label="动作保存工程来源" value={source} onChange={e => setSource(e.target.value as 'working' | 'vrm')}>
        <option value="working">对应 Blender 工程的副本</option><option value="vrm">从 VRM 建立独立工程</option></select></label>}
      <label>采样帧率<select aria-label="动作采样帧率" value={fps} onChange={e => setFps(Number(e.target.value) as 24 | 30 | 60)}>
        {[24, 30, 60].map(value => <option key={value} value={value}>{value} fps</option>)}</select></label>
      <label className="vrm-motion-toggle"><input type="checkbox" checked={physics} onChange={e => setPhysics(e.target.checked)} />烘焙配饰摆动物理</label>
      <label className="vrm-motion-toggle"><input type="checkbox" checked={fbx} onChange={e => setFbx(e.target.checked)} />同时导出 FBX</label>
      <button disabled={busy || !!activeJob} onClick={() => void save()}>{busy ? '正在提交…' : activeJob ? '正在保存…' : workflow ? '保存为新的待验收版本' : '保存独立动作工程'}</button>
      <small>保存所选完整动作及上方校正。慢速播放、手动表情和物理拨动用于检查，不写入动作。</small>
    </>}
    {error && <p role="alert" className="vrm-motion-error">{error}</p>}
    {jobs.slice(0, 3).map(job => <div className="vrm-motion-job" key={job.id} data-status={job.status}>
      <strong>{job.action_name}</strong><p role="status">{job.progress}</p>
      {job.error && <p className="vrm-motion-error">{job.error}</p>}
      {job.validation && <small>{job.validation.status === 'passed' ? '文件重开检查通过，外观仍待确认。' : '部分检查未通过，请查看报告后重新保存。'}</small>}
      {job.assets.length > 0 && <div className="vrm-motion-downloads">{job.assets.map(asset => <ResourceLink key={asset.id} href={asset.url} download={asset.name}>
        下载 {asset.path.split('.').at(-1)?.toUpperCase()}</ResourceLink>)}
        {job.report_url && <ResourceLink href={job.report_url} download="motion-validation.json">检查报告</ResourceLink>}</div>}
      {job.workflow && !motionBakeRunning(job) && <button onClick={() => onJob?.(job)}>查看保存版本</button>}
    </div>)}
  </section>
}
