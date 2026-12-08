import type { BuildDiagnostic, BuildResult } from '../../types'
import './build-diagnostics.css'

export default function BuildDiagnostics({ diagnostics = [], onOpenFile, assetImport }: {
  diagnostics?: BuildDiagnostic[]
  onOpenFile?: (path: string) => void
  assetImport?: NonNullable<BuildResult['details']>['asset_import']
}) {
  if (!diagnostics.length && !assetImport?.required) return null
  const errors = diagnostics.filter(d => d.severity === 'error').length
  return (
    <div className="build-diagnostics">
      {!!assetImport?.required && <p role="status">{assetImport.complete ? '资产导入与引用检查通过' : assetImport.performed ? '资产导入未通过' : '资产待导入'} · {assetImport.required} 项</p>}
      {!!diagnostics.length && <details open>
        <summary>编译诊断：{errors} 项错误，{diagnostics.length - errors} 项警告</summary>
        <ul>
          {diagnostics.map((d, index) => (
            <li key={index} className={d.severity}>
              <strong>{d.severity === 'error' ? '错误' : '警告'} · {d.code}</strong>
              {d.file && (onOpenFile
                ? <button type="button" className="text-button" onClick={() => onOpenFile(d.file!)}>{d.file}{d.line ? `:${d.line}:${d.col ?? 1}` : ''}</button>
                : <span>{d.file}{d.line ? `:${d.line}:${d.col ?? 1}` : ''}</span>)}
              <p>{d.message}</p>
              {d.hint && <p className="muted">{d.hint}</p>}
            </li>
          ))}
        </ul>
      </details>}
    </div>
  )
}
