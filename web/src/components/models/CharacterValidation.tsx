import type { CharacterValidation as Report } from '../../types'
import CharacterImportRepair from './CharacterImportRepair'
import { ResourceLink } from '../shared/Resource'

const layerNames: Record<string, string> = { structure: '结构', measurement: '测量', visual: '画面与动作外观', tool: '来源工程' }
const statusNames: Record<string, string> = { passed: '通过', failed: '未通过', unknown: '待核对', manual: '人工确认', not_applicable: '不适用' }

export default function CharacterValidation({ report, busy, enabled, final, validate, repair }: {
  report?: Report; busy: boolean; enabled: boolean; final: boolean; validate: () => void; repair?: (clips: Partial<Record<'idle' | 'walk', number>>) => void
}) {
  return <section className="cw-validation"><h3>交付检查 {report && <span data-status={report.status}>{report.status === 'passed' ? '已通过' : '需处理'}</span>}</h3>
    <p className="cw-muted">检查交付模型的结构、贴图、尺度与动作数据；Blender 来源还会打开工程做深检查。{final ? '检查通过后，再确认最终外观。' : '可在确认前检查当前产物。'}</p>
    {enabled && <button disabled={busy} onClick={validate}>{busy ? '正在处理…' : report ? '重新检查当前产物' : '运行交付检查'}</button>}
    {report && <>{report.layers && <div className="cw-validation-layers" aria-label="分层检查范围">{Object.keys(layerNames).map(key => {
      const layer = report.layers?.[key]
      return layer && <div key={key} data-status={layer.status} title={layer.scope}><span>{layerNames[key]}</span><strong>{statusNames[layer.status] ?? layer.status}</strong></div>
    })}</div>}<ul>{report.checks.map(check => <li key={check.id} data-status={check.status}><strong>{check.status === 'passed' ? '✓' : check.status === 'failed' ? '!' : '—'} {check.title}</strong><span>{check.detail}</span></li>)}</ul>
      {report.repair && enabled && repair && <CharacterImportRepair key={report.checked_at} plan={report.repair} busy={busy} repair={repair} />}
      {report.warnings.map((warning, i) => <p className="cw-muted" key={i}>{warning}</p>)}<small>{report.scope}</small><ResourceLink href={report.url} download="character-validation.json">下载检查报告</ResourceLink></>}
  </section>
}
