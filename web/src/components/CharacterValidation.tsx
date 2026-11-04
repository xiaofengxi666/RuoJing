import type { CharacterValidation as Report } from '../types'
import { ResourceLink } from './Resource'

export default function CharacterValidation({ report, busy, enabled, final, validate }: {
  report?: Report; busy: boolean; enabled: boolean; final: boolean; validate: () => void
}) {
  return <section className="cw-validation"><h3>交付检查 {report && <span data-status={report.status}>{report.status === 'passed' ? '已通过' : '需处理'}</span>}</h3>
    <p className="cw-muted">实际打开 Blender 工程与交付模型，检查贴图、尺度和动作。{final ? '检查通过后，再确认最终外观。' : '可在确认前检查当前产物。'}</p>
    {enabled && <button disabled={busy} onClick={validate}>{busy ? '正在处理…' : report ? '重新检查当前产物' : '运行 Blender 交付检查'}</button>}
    {report && <><ul>{report.checks.map(check => <li key={check.id} data-status={check.status}><strong>{check.status === 'passed' ? '✓' : check.status === 'failed' ? '!' : '—'} {check.title}</strong><span>{check.detail}</span></li>)}</ul>
      {report.warnings.map((warning, i) => <p className="cw-muted" key={i}>{warning}</p>)}<small>{report.scope}</small><ResourceLink href={report.url} download="character-validation.json">下载检查报告</ResourceLink></>}
  </section>
}
