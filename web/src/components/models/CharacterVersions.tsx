import type { CharacterVersion, CharacterWorkflowResponse } from '../../types'

export default function CharacterVersions({ state, viewing, disabled, view, restore }: {
  state: NonNullable<CharacterWorkflowResponse['workflow']>; viewing: string; disabled: boolean
  view: (id: string) => void; restore: (version: CharacterVersion) => void
}) {
  const pending = state.versions.some(v => v.stages.some(s => s.attempts.some(a => ['prepared', 'running', 'paused'].includes(a.status))))
  return <div className="cw-versions"><h3>版本与回退</h3><p className="cw-muted">查看并比较各版效果；恢复旧版本后，可以从其制作状态继续。最终模型通过“应用到画布”交付。</p>
    {state.versions.slice().reverse().map(v => <article key={v.id} data-current={v.id === state.active_version_id} className="cw-version-card"><header><strong>{v.name}</strong><span>{v.id === state.active_version_id ? '当前版本' : '历史版本'}</span></header><p>{v.stages.filter(s => s.approval).length} / {v.stages.length} 阶段已确认{v.final_asset_id ? ' · 已交付' : ''}</p><small>{new Date(v.created_at).toLocaleString()}{v.parent_id && ` · 来自${state.versions.find(p => p.id === v.parent_id)?.name ?? '早期版本'}`}</small>
      {v.stages.filter(s => s.approval?.notes).map(s => <p className="cw-version-note" key={s.id}>验收：{s.approval!.notes}</p>)}<div className="cw-button-row"><button aria-pressed={v.id === viewing} onClick={() => view(v.id)}>查看此版本</button>{v.id !== state.active_version_id && <button disabled={disabled || pending} onClick={() => restore(v)}>恢复为当前版本</button>}</div></article>)}
    {!!state.restorations?.length && <details><summary>回退记录</summary>{state.restorations.slice().reverse().map((r, i) => <p key={i}>{state.versions.find(v => v.id === r.from_version_id)?.name} → {state.versions.find(v => v.id === r.to_version_id)?.name} · {new Date(r.at).toLocaleString()}</p>)}</details>}
  </div>
}
