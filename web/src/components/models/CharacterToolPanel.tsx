import { useEffect, useState } from 'react'
import { repairStages } from '../../character-workflow'
import type { CharacterExternalResult, CharacterPhase, CharacterTool } from '../../types'
import CharacterBlenderPanel from './CharacterBlenderPanel'
import { CharacterImportCheck } from './CharacterImportRepair'
import CharacterLocalImport from './CharacterLocalImport'
import { useMedia } from '../canvas/useCanvasMedia'
import { errMsg } from '../../api'

type Props = { nodeId: string; versionId: string; phase: CharacterPhase; tool: CharacterTool; exportNotes?: string; editable: boolean; pending: boolean; busy: boolean
  partFeedback?: string; modular?: boolean
  prepare: () => void; edit: (feedback: string) => void; submit: (result: CharacterExternalResult, id: string) => void; changed: () => void
  repair: (assetId: string, clips: Partial<Record<'idle' | 'walk', number>>) => void }

export default function CharacterToolPanel(props: Props) {
  if (props.tool === 'blender') return <CharacterBlenderPanel {...props} />
  return <ExternalToolPanel {...props} />
}

function ExternalToolPanel({ nodeId, versionId, phase, tool, exportNotes, editable, pending, busy, prepare, submit, repair }: Props) {
  const media = useMedia()!
  const [modelId, setModelId] = useState(''), [summary, setSummary] = useState(''), [project, setProject] = useState(''), [error, setError] = useState('')
  const [uploading, setUploading] = useState(false)
  const copy = phase.edits?.filter(edit => edit.tool === tool).at(-1)
  useEffect(() => { setModelId(''); setSummary(''); setProject(''); setError('') }, [copy?.id])
  const stale = copy?.base_attempt_id !== (phase.attempts.at(-1)?.id ?? null)
  const disabled = busy || pending || !editable || uploading
  return <section className="cw-blender-panel"><h3>工具与文件往返</h3><p className="cw-muted">在所选工具中打开独立输入文件，处理后导回模型。工程文件可选；切换工具从 GLB 继续。</p>
    {['references', 'candidates'].includes(phase.id) ? <p>请在效果确认中按槽位导入图片或模型。</p> : <><button disabled={disabled} onClick={prepare}>准备独立编辑副本</button>
      {copy && <><label>独立输入文件<textarea readOnly value={copy.absolute_path} rows={3} onFocus={e => e.target.select()} /></label>
        <p className="cw-muted">保留原文件。{phase.id !== 'avatar' && exportNotes ? exportNotes : `导出米制、Y 向上、贴图内嵌的 ${phase.id === 'avatar' ? 'VRM' : 'GLB'}。`}</p>
        {copy.submitted_at || stale ? <p className="cw-muted">此副本已登记或阶段产物已更新，请准备新副本。</p> : <form key={copy.id} onSubmit={e => { e.preventDefault(); submit({ outputs: [{ slot: 'model', asset_id: modelId }], summary, tool, working_file: '',
          project_file: project.trim() ? { tool, path: project.trim() } : null, evidence_urls: [], limitations: [] }, copy.id) }}>
          <label>导入处理后的模型<input type="file" accept={phase.id === 'avatar' ? '.vrm' : '.glb'} disabled={disabled} onChange={async e => { const file = e.target.files?.[0]; if (file) { setUploading(true); try { setModelId((await media.upload(file)).id) } catch (err) { setError(errMsg(err)) } finally { setUploading(false) } }; e.target.value = '' }} /></label>
          <CharacterLocalImport disabled={disabled} busyChanged={setUploading} imported={a => setModelId(a.id)} />
          {modelId && <p>已导入：{media.assets.find(a => a.id === modelId)?.name}</p>}
          {modelId && repairStages.includes(phase.id) && <CharacterImportCheck nodeId={nodeId} versionId={versionId} stage={phase.id} assetId={modelId} tool={tool} busy={disabled} repair={clips => repair(modelId, clips)} />}
          <label>工程在 game 目录内的相对路径（可选）<input value={project} onChange={e => setProject(e.target.value)} /></label>
          <label>实际修改与限制<textarea required minLength={2} maxLength={2000} value={summary} onChange={e => setSummary(e.target.value)} /></label>
          <button type="submit" disabled={disabled || !modelId || summary.trim().length < 2}>将编辑结果送入效果确认</button></form>}</>}
      {error && <p className="cw-error">{error}</p>}</>}
  </section>
}
