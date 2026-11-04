export type AvatarInfo = { expressions: string[]; springJoints: number; materials: number }
export type AvatarOptions = { physics: boolean; expression: string; strength: number }

export default function AvatarControls({ info, value, change, reset, nudge }: {
  info: AvatarInfo; value: AvatarOptions; change: (value: AvatarOptions) => void; reset: () => void; nudge: () => void
}) {
  return <details className="model-viewer-avatar-controls"><summary>VRM · {info.materials} 个 MToon 材质<span>表情与物理</span></summary>
    <div className="model-viewer-avatar-options"><span>{info.springJoints} 个摆动关节</span>
    <div><button aria-pressed={value.physics} disabled={!info.springJoints} onClick={() => change({ ...value, physics: !value.physics })}>物理{value.physics ? '开启' : '关闭'}</button><button onClick={nudge}>轻推模型</button><button onClick={reset}>重置物理</button></div>
    <label>表情<select aria-label="VRM 表情" value={value.expression} onChange={e => change({ ...value, expression: e.target.value })}><option value="">自然</option>{info.expressions.map(name => <option key={name} value={name}>{name}</option>)}</select><input aria-label="表情强度" type="range" min={0} max={1} step={.05} value={value.strength} onChange={e => change({ ...value, strength: Number(e.target.value) })} /></label>
    <small>暂停动作仍可观察物理；预览操作不修改交付文件。</small>
    </div></details>
}
