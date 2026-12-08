import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { BlenderRTExtension, CharacterExternalResult, CharacterPhase } from '../../types'
import { ResourceImage } from '../shared/Resource'
import { useMedia } from '../canvas/useCanvasMedia'

type Props = { nodeId: string; phase: CharacterPhase; editable: boolean; pending: boolean; busy: boolean
  partFeedback?: string; modular?: boolean
  prepare: () => void; edit: (feedback: string) => void; submit: (result: CharacterExternalResult, id: string) => void; changed: () => void }

export default function CharacterBlenderPanel({ nodeId, phase, editable, pending, busy, prepare, edit, submit, changed, partFeedback = '', modular }: Props) {
  const media = useMedia()!
  const [extension, setExtension] = useState<BlenderRTExtension | null>(null)
  const [status, setStatus] = useState('尚未检测连接'), [error, setError] = useState(''), [working, setWorking] = useState(false)
  const [feedback, setFeedback] = useState(partFeedback), [summary, setSummary] = useState(''), [modelId, setModelId] = useState('')
  const [frame, setFrame] = useState<{ url: string; captured_at: string; label: string } | null>(null)
  const alive = useRef(true), inFlight = useRef(false)
  useEffect(() => { alive.current = true; void api.blenderRt().then(v => { if (alive.current) setExtension(v) }).catch(e => { if (alive.current) setError(errMsg(e)) }); return () => { alive.current = false } }, [])
  const copy = phase.edits?.filter(edit => !edit.tool || edit.tool === 'blender').at(-1)
  useEffect(() => { setModelId(''); setSummary('') }, [copy?.id])
  const stale = copy?.base_attempt_id !== (phase.attempts.at(-1)?.id ?? null)
  const blendStage = !['references', 'candidates'].includes(phase.id)
  async function action(work: () => Promise<void>) {
    if (inFlight.current) return
    inFlight.current = true; setWorking(true); setError('')
    try { await work() } catch (e) { if (alive.current) setError(errMsg(e)) }
    finally { inFlight.current = false; if (alive.current) setWorking(false) }
  }
  return <div className="cw-blender-panel">
    <h3>Blender 编辑</h3><p className="cw-muted">在本机 Blender 中处理部件、比例、材质和骨架，导出的结果回到工作台确认。</p>
    <section className="cw-blender-connection"><label className="cw-toggle"><input type="checkbox" aria-label="工作台启用 Blender 实时通道" checked={extension?.enabled ?? false} disabled={!extension || working} onChange={e => { const enabled = e.target.checked; void action(async () => { setExtension(await api.toggleBlenderRt(extension!, enabled)); changed() }) }} />允许 Agent 使用 Blender 实时通道</label>
      <div className="cw-button-row"><button disabled={working} onClick={() => void action(async () => { const value = await api.startBlenderRt(); setStatus(value.summary) })}>启动并连接 Blender</button><button disabled={working} onClick={() => void action(async () => { const value = await api.testBlenderRt(); setStatus(value.summary) })}>检测连接</button></div><p role="status" className="cw-muted">{working ? '正在处理…' : status}</p></section>
    {error && <p className="cw-error" role="alert">{error}</p>}
    <section className="cw-blender-edit"><h3>由建模 Agent 修改</h3><label>本次修改要求<textarea aria-label="Blender 修改要求" rows={3} maxLength={2000} value={feedback} onChange={e => setFeedback(e.target.value)} placeholder="例如：从当前工程副本继续，将头部缩小 10%，保留纹理，检查正侧面并重新导出" /></label>
      <button className="cw-primary" disabled={working || busy || pending || !editable || !blendStage || !extension?.enabled || !feedback.trim()} onClick={() => edit(feedback)}>让 Agent 执行 Blender 修改</button>
      {!editable && <p className="cw-muted">已确认或历史阶段请先建立新版本，再继续编辑。</p>}{!blendStage && <p className="cw-muted">先完成多视图和头身候选选择，再进入 Blender 制作。</p>}</section>
    <section className="cw-manual-edit"><h3>手工编辑工程</h3><button disabled={working || busy || pending || !editable || !blendStage} onClick={prepare}>准备独立编辑副本</button>
      {copy && <><label>{/\.blend$/i.test(copy.absolute_path) ? '在 Blender 中打开此文件' : '在 Blender 中导入此模型'}<textarea readOnly rows={3} value={copy.absolute_path} onFocus={e => e.target.select()} /></label><div className="cw-button-row"><button onClick={() => void action(async () => { await navigator.clipboard.writeText(copy.absolute_path); setStatus('编辑输入路径已复制') })}>复制输入路径</button>{window.ruojing?.openPath && <button onClick={() => void action(async () => { const error = await window.ruojing!.openPath!(copy.directory); if (error) throw Error(error) })}>打开文件夹</button>}</div>
        <p className="cw-muted">修改后保存到 {copy.working_file}（关闭压缩），{phase.id === 'avatar' ? '让建模 Agent 使用 VRM 检查与导出工具，或用 VRM 插件导出与工作台作者信息一致的 VRM' : '从 Blender 导出 GLB'}，然后在下方导入。{modular && '导出时选中 Custom Properties，部件 ID 会随模型传回。'}</p>
        {copy.submitted_at ? <p className="cw-muted">此编辑副本已登记。继续修改请先准备新副本。</p> : stale ? <p className="cw-muted">阶段产物已更新，请从最新结果准备新副本。</p> : <form className="cw-manual-return" onSubmit={e => { e.preventDefault(); submit({ outputs: [{ slot: 'model', asset_id: modelId }], working_file: copy.working_file, summary, evidence_urls: [], limitations: [] }, copy.id) }}>
          <label className="cw-upload">导入编辑后的 {phase.id === 'avatar' ? 'VRM' : 'GLB'}<input aria-label="导入 Blender 编辑模型" type="file" accept={phase.id === 'avatar' ? '.vrm' : '.glb'} disabled={working || busy || pending || !editable} onChange={e => { const file = e.target.files?.[0]; if (file) void action(async () => { const model = await media.upload(file); setModelId(model.id) }); e.target.value = '' }} /></label>
          {modelId && <p className="cw-muted">已导入：{media.assets.find(a => a.id === modelId)?.name}</p>}<label>修改内容与已知问题<textarea aria-label="Blender 修改记录" rows={2} required minLength={2} maxLength={2000} value={summary} onChange={e => setSummary(e.target.value)} /></label><button type="submit" className="cw-primary" disabled={working || busy || pending || !editable || !modelId || summary.trim().length < 2}>将编辑结果送入效果确认</button></form>}
      </>}
    </section>
    <section className="cw-blender-frame"><h3>Blender 当前视口</h3><button disabled={working || !extension?.enabled} onClick={() => void action(async () => setFrame(await api.characterBlenderFrame(media.pid, nodeId)))}>获取当前视口</button>{frame && <><ResourceImage src={frame.url} alt="Blender 当前视口截图" /><p className="cw-muted">{frame.label} · {new Date(frame.captured_at).toLocaleTimeString()}</p></>}</section>
  </div>
}
