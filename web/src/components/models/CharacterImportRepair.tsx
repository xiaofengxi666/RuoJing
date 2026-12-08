import { useEffect, useState } from 'react'
import { Wrench } from 'lucide-react'
import { api, errMsg } from '../../api'
import { repairSelection } from '../../character-workflow'
import type { CharacterImportReport, CharacterRepairPlan, CharacterTool } from '../../types'
import { useMedia } from '../canvas/useCanvasMedia'

type Clips = Partial<Record<'idle' | 'walk', number>>

export default function CharacterImportRepair({ plan, busy, repair }: { plan: CharacterRepairPlan; busy: boolean; repair: (clips: Clips) => void }) {
  const [chosen, setChosen] = useState<Partial<Record<string, number>>>({})
  const { options, clips, ready } = repairSelection(plan, chosen)
  return <div className="cw-import-repair"><h4>可自动修复的导入问题</h4>
    <ul>{plan.fixes.map(fix => <li key={fix.id}><strong>{fix.title}</strong><span>{fix.detail}</span></li>)}</ul>
    {plan.fixes.some(fix => fix.id === 'clip_names') && plan.needs.map(name => <label key={name}>作为 {name} 的动作<select aria-label={`作为 ${name} 的动作`} value={clips[name] ?? ''} disabled={busy}
      onChange={e => setChosen(value => ({ ...value, [name]: e.target.value === '' ? undefined : Number(e.target.value) }))}><option value="">请选择</option>
      {options.map(clip => <option key={clip.index} value={clip.index}>{clip.name || `第 ${clip.index + 1} 段`} · {clip.duration.toFixed(2)} 秒</option>)}</select></label>)}
    {plan.remaining.map((item, i) => <p className="cw-muted" key={i}>修复后仍需处理：{item}</p>)}
    <p className="cw-muted">修复结果另存为一次新尝试，原文件保留。只在根节点加变换或改动作名，不重写网格和蒙皮；朝向与外观仍需在预览中确认。</p>
    <button type="button" disabled={busy || !ready} onClick={() => repair(clips)}><Wrench size={14} />修复并另存为新尝试</button>
  </div>
}

/** 登记前实测已导入的模型：动作名不标准的文件无法登记，要先在这里看到原因和修复项。 */
export function CharacterImportCheck({ nodeId, versionId, stage, assetId, tool, busy, repair }: {
  nodeId: string; versionId: string; stage: string; assetId: string; tool: CharacterTool; busy: boolean; repair: (clips: Clips) => void
}) {
  const media = useMedia()!
  const [report, setReport] = useState<CharacterImportReport | null>(null), [error, setError] = useState('')
  useEffect(() => {
    let current = true
    setReport(null); setError('')
    void api.characterImportCheck(media.pid, nodeId, versionId, stage, assetId, tool)
      .then(value => { if (current) setReport(value) }).catch(e => { if (current) setError(errMsg(e)) })
    return () => { current = false }
  }, [media.pid, nodeId, versionId, stage, assetId, tool])
  if (error) return <p className="cw-error" role="alert">导入检查未完成：{error}</p>
  if (!report) return <p className="cw-muted" role="status">正在实测导入的模型…</p>
  const problems = report.checks.filter(check => check.status !== 'passed')
  return <div className="cw-import-check" data-status={report.status}>
    <p role="status">{report.status === 'passed' ? '导入检查通过：单位、轴向、落地和本阶段需要的动作数据符合约定。' : report.status === 'unknown' ? '导入检查无法判断，登记后不能作为最终交付通过。' : '导入检查发现问题：'}</p>
    {problems.length > 0 && <ul>{problems.map(check => <li key={check.id}><strong>{check.title}</strong><span>{check.detail}</span></li>)}</ul>}
    {report.repair && <CharacterImportRepair key={assetId} plan={report.repair} busy={busy} repair={repair} />}
  </div>
}
